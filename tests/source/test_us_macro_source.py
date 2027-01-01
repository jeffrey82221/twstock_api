"""app/us_macro_source.py: parsing, change files, revisions and point in time. Made-up data; nothing is sent."""
import asyncio
import json
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app import pit
from app import us_macro_source as src
from app.errors import UpstreamFetchError
from tests.source.us_macro_data import FIRST, eia_days, h15_days, make_eia, make_h15, make_zip

D = date.fromisoformat


class Upstream:
    """Both files, the clock, and a count of downloads."""

    def __init__(self):
        self.now = datetime(2026, 12, 26, 12, tzinfo=timezone(timedelta(hours=8)))
        self.files = {src.H15_URL: make_h15(h15_days({"2026-12-21": 2.5, "2026-12-22": 2.6})),
                      src.EIA_URL: make_eia(eia_days(_2026_12_23=70.5))}
        self.calls = []

    async def download(self, url):
        self.calls.append(url)
        content = self.files[url]
        if isinstance(content, Exception):
            raise content
        return content

    def day(self, text, hour=12):
        self.now = self.now.replace(year=int(text[:4]), month=int(text[5:7]), day=int(text[8:]), hour=hour)


@pytest.fixture
def upstream(monkeypatch):
    fake = Upstream()
    monkeypatch.setattr(src, "_download", fake.download)
    monkeypatch.setattr(src, "_now", lambda: fake.now)
    return fake


def get(series, as_of, start=None, end=None):
    return asyncio.run(src.get_series(series, D(as_of), start and D(start), end and D(end)))


# ---------- parsing ----------
def test_parse_h15_reads_three_series_and_keeps_nd_as_none():
    out = src.parse_h15(make_h15(h15_days({"2026-12-24": 0, "2026-12-25": None}, US2Y={"2026-12-24": -0.25})))
    assert set(out) == {"US2Y", "US10Y", "US30Y"}
    assert out["US2Y"][D("2026-12-24")] == -0.25 and out["US10Y"][D("2026-12-24")] == 0
    assert out["US10Y"][D("2026-12-25")] is None


def test_parse_eia_takes_the_key_in_lower_case():
    assert src.parse_eia(make_eia(eia_days(_2026_12_23=70.5), key="rwtc")) == src.parse_eia(make_eia(eia_days(_2026_12_23=70.5)))


@pytest.mark.parametrize("shared", [False, True])
def test_parse_eia_reads_the_wti_column(shared):
    out = src.parse_eia(make_eia(eia_days(_2020_04_20=-12.34, _2026_12_23=70.10000000000001, _2026_11_26=None), shared=shared))
    assert out == {"WTI": {D(FIRST["WTI"]): 11.11, D("2020-04-20"): -12.34, D("2026-12-23"): 70.1, D("2026-11-26"): None}}


@pytest.mark.parametrize("parse, content, text", [
    (src.parse_h15, b"<html>blocked</html>", "not a complete ZIP"),
    (src.parse_h15, make_zip({"other.xml": "<x/>"}), "_data.xml"),
    (src.parse_h15, make_zip({"H15_data.xml": "<a><b>"}), "damaged"),
    (src.parse_h15, make_h15(h15_days(), status="E"), "unknown OBS_STATUS"),
    (src.parse_h15, make_h15(h15_days({"2026-12-24": ""})), "could not convert"),
    (src.parse_h15, make_h15(h15_days({"2026-13-24": 1})), "month"),
    (src.parse_eia, b"PK broken", "not a complete ZIP"),
    (src.parse_eia, make_eia(eia_days(), key="RENAMED"), "no sheet with Sourcekey RWTC"),
    (src.parse_eia, make_eia(eia_days(_2026_12_23="-")), "could not convert")])
def test_a_changed_or_broken_file_raises(parse, content, text):
    with pytest.raises(ValueError, match=text):
        parse(content)


def test_a_repeated_day_raises():
    row = '<frb:Obs OBS_STATUS="A" OBS_VALUE="1" TIME_PERIOD="1962-01-02"/>'
    xml = f'<m xmlns:frb="urn:f"><Series SERIES_NAME="RIFLGFCY10_N.B">{row}{row}</Series></m>'
    with pytest.raises(ValueError, match="appears twice"):
        src.parse_h15(make_zip({"H15_data.xml": xml}))


@pytest.mark.parametrize("days, text", [
    ({D("1986-01-03"): 1.0}, "history starts on"), ({D("1986-01-02"): None}, "history starts on"), ({}, "history starts on"),
    ({D("1986-01-02"): 1.0, D("2027-01-01"): 1.0}, "future"),
    ({D("1986-01-02"): 1.0, D("2026-01-02"): 5000.0}, "outside"),
    ({D("1986-01-02"): 1.0, D("2026-01-02"): float("nan")}, "outside")])
def test_impossible_values_are_rejected(days, text):
    with pytest.raises(ValueError, match=text):
        src.check_values({"WTI": days}, D("2026-12-26"))


# ---------- release rules ----------
@pytest.mark.parametrize("observed, following, available", [
    ("2026-12-21", "2026-12-22", "2026-12-23"),       # Monday, posted Tuesday 16:15 in the US = Wednesday in Taipei
    ("2026-12-18", "2026-12-21", "2026-12-22"),       # Friday, posted Monday
    ("2026-12-22", None, None),
    ("1997-10-15", "1997-10-16", "1997-10-17"),       # first day of the daily era
    ("1997-10-14", "1997-10-15", "1997-10-22"),       # weekly release: Wednesday of the next week
    ("1973-12-21", "1973-12-26", "1973-12-27"),       # Monday and Tuesday of the next week had no market either
    ("1962-01-05", None, "1962-01-10")])
def test_h15_available_date(observed, following, available):
    assert pit.h15_available_date(D(observed), following and D(following)) == (available and D(available))


@pytest.mark.parametrize("observed, available", [
    ("2023-07-10", "2023-07-15"),                     # Monday: in that week's Wednesday release
    ("2023-07-11", "2023-07-22"),                     # Tuesday: the 2023-07-12 release ended on Monday
    ("2010-07-01", "2010-07-10")])                    # released on Thursday 2010-07-08 because of the holiday
def test_eia_spot_available_date(observed, available):
    assert pit.eia_spot_available_date(D(observed)) == D(available)


# ---------- point in time ----------
def test_first_values_follow_the_schedule_and_the_newest_is_obtained(upstream):
    body = get("US10Y", "2026-12-26", start="2026-12-01")
    assert [(str(i["observation_date"]), str(i["available_date"]), i["available_basis"]) for i in body["items"]] == [
        ("2026-12-21", "2026-12-23", "release_schedule"), ("2026-12-22", "2026-12-26", "obtained")]
    assert body["value"] == 2.6 and body["data_date"] == D("2026-12-22") and body["unit"] == "percent_per_year"
    assert src.versions("US10Y")[0]["available_basis"] == "assumed"


def test_a_past_as_of_sees_only_what_was_public(upstream):
    assert get("US10Y", "2026-12-25")["data_date"] == D("2026-12-21")
    assert get("US10Y", "2026-12-23")["data_date"] == D("2026-12-21")
    assert get("US10Y", "2026-12-22")["data_date"] == D(FIRST["US10Y"])
    assert get("WTI", "2026-12-26")["value"] == 70.5                       # obtained before the weekly rule says so
    assert get("WTI", "2026-12-25")["data_date"] == D(FIRST["WTI"])


def test_a_revision_is_visible_only_from_the_day_it_was_obtained(upstream):
    get("US10Y", "2026-12-26")
    upstream.day("2026-12-29")
    upstream.files[src.H15_URL] = make_h15(h15_days({"2026-12-21": 9.9, "2026-12-22": 2.6, "2026-12-23": 2.7}))
    new = get("US10Y", "2026-12-29", start="2026-12-21")
    old = get("US10Y", "2026-12-28", start="2026-12-21")
    assert [i["value"] for i in new["items"]] == [9.9, 2.6, 2.7]
    assert [i["value"] for i in old["items"]] == [2.5, 2.6]
    assert [str(v["available_date"]) for v in src.versions("US10Y") if v["observation_date"] == D("2026-12-21")] == [
        "2026-12-23", "2026-12-29"]
    first = json.dumps(src.get_changes("US10Y", D("2026-12-26")), default=str)
    assert "9.9" not in first and src.get_changes("US10Y", D("2026-12-29"))["count"] == 2


def test_a_late_check_still_dates_new_values_by_the_schedule(upstream):
    get("US10Y", "2026-12-26")
    upstream.day("2027-01-20")
    upstream.files[src.H15_URL] = make_h15(h15_days(
        {"2026-12-21": 2.5, "2026-12-22": 2.6, "2026-12-23": 2.7, "2026-12-24": 2.8}))
    get("US10Y", "2027-01-20")
    rows = {str(v["observation_date"]): (str(v["available_date"]), v["available_basis"]) for v in src.versions("US10Y")}
    assert rows["2026-12-22"] == ("2026-12-26", "obtained")                # what was stored does not move
    assert rows["2026-12-23"] == ("2026-12-25", "release_schedule") and rows["2026-12-24"] == ("2027-01-20", "obtained")


def test_a_value_removed_upstream_disappears_from_then_on(upstream):
    get("WTI", "2026-12-26")
    upstream.day("2026-12-28")
    upstream.files[src.EIA_URL] = make_eia(eia_days())
    assert get("WTI", "2026-12-28")["data_date"] == D(FIRST["WTI"])
    assert get("WTI", "2026-12-27")["value"] == 70.5


def test_missing_values_are_skipped_not_zero_and_the_estimate_is_flagged(upstream):
    upstream.files[src.H15_URL] = make_h15(h15_days({"2002-02-15": 3.1, "2002-02-19": 3.2, "2002-02-20": None, "2002-02-21": 3.3}))
    ten, thirty = get("US10Y", "2002-02-22", start="2002-01-01"), get("US30Y", "2002-02-22", start="2002-01-01")
    assert [i["value"] for i in ten["items"]] == [3.1, 3.2] and not ten["is_estimated"]
    assert [i["is_estimated"] for i in thirty["items"]] == [False, True] and thirty["is_estimated"]


def test_nothing_public_yet(upstream):
    upstream.files[src.H15_URL] = make_h15(h15_days({"1977-02-16": 1.2}, US10Y={"1962-01-03": 1.2}))
    with pytest.raises(src.NoData):
        get("US10Y", "1962-01-09")
    assert get("US10Y", "1962-01-10")["data_date"] == D("1962-01-02")
    assert {s: str(src.earliest_as_of(s)) for s in ("US10Y", "WTI")} == {"US10Y": "1962-01-10", "WTI": "1986-01-11"}


# ---------- reading upstream ----------
def test_upstream_is_read_once_a_day_and_unchanged_files_add_nothing(upstream):
    upstream.files[src.H15_URL] = make_h15(h15_days({"1977-02-16": 1.2}, US10Y={"1962-01-03": 1.2}))
    for _ in range(3):
        get("US10Y", "2026-12-26")
    get("US10Y", "2020-01-01")
    assert upstream.calls == [src.H15_URL]
    upstream.day("2026-12-27", hour=5)                                     # before the 04:15 / 05:15 release settles
    get("US10Y", "2026-12-27")
    assert len(upstream.calls) == 1
    upstream.day("2026-12-27", hour=6)
    get("US10Y", "2026-12-27")
    assert len(upstream.calls) == 2 and src.change_dates("h15") == [D("2026-12-26")]


def test_parallel_callers_share_one_download(upstream):
    async def both():
        return await asyncio.gather(*(src.get_series("US10Y", D("2026-12-26")) for _ in range(5)))
    assert len(asyncio.run(both())) == 5 and len(upstream.calls) == 1


def test_a_broken_file_is_not_stored_and_is_recorded(upstream):
    get("US10Y", "2026-12-26")
    upstream.day("2026-12-28")
    upstream.files[src.H15_URL] = b"<html>blocked</html>"
    with pytest.raises(UpstreamFetchError, match="FederalReserveH15"):
        get("US10Y", "2026-12-28")
    assert src.last_checked("h15") == D("2026-12-26") and src.change_dates("h15") == [D("2026-12-26")]
    assert get("US10Y", "2026-12-25")["value"] == 2.5                      # what is stored still answers the past


def test_a_zip_with_damaged_content_is_an_upstream_error(upstream):
    good = make_eia(eia_days(_2026_12_23=70.5))
    at = good.index(b"RWTC")                               # stored uncompressed: the CRC no longer matches
    upstream.files[src.EIA_URL] = good[:at] + b"XXXX" + good[at + 4:]
    with pytest.raises(UpstreamFetchError, match="EIA"):
        get("WTI", "2026-12-26")
    assert src.change_dates("eia") == []


def test_a_file_that_lost_its_history_is_rejected(upstream):
    many = {str(D("2020-01-01") + timedelta(days=n)): 2.0 for n in range(100)}
    upstream.files[src.H15_URL] = make_h15(h15_days(many))
    get("US10Y", "2026-12-26")
    upstream.day("2026-12-28")
    upstream.files[src.H15_URL] = make_h15(h15_days({"2020-01-01": 2.0}))
    with pytest.raises(UpstreamFetchError, match="known values are missing"):
        get("US10Y", "2026-12-28")


def test_one_failing_source_does_not_hide_the_other(upstream):
    upstream.files[src.EIA_URL] = httpx.ConnectTimeout("slow")
    body = asyncio.run(src.list_changes())
    assert [(r["series_id"], r["count"]) for r in body["changes"]] == [("US2Y", 3), ("US10Y", 3), ("US30Y", 3)]
    assert len(body["source_errors"]) == 1 and "eia.gov" in body["source_errors"][0]
    upstream.day("2026-12-28")
    upstream.files[src.H15_URL] = httpx.ConnectTimeout("slow")
    with pytest.raises(UpstreamFetchError):
        asyncio.run(src.list_changes())


@pytest.mark.parametrize("status, calls", [(403, 1), (429, 1), (500, 2)])
def test_only_server_errors_are_tried_again(monkeypatch, status, calls):
    seen = []

    async def no_wait(_):
        return None

    def answer(request):
        seen.append(request)
        return httpx.Response(status, request=request)

    client = httpx.AsyncClient
    monkeypatch.setattr(src.asyncio, "sleep", no_wait)
    monkeypatch.setattr(src.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(answer)))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(src._download(src.EIA_URL))
    assert len(seen) == calls


def test_store_dir_is_outside_the_repo_and_can_be_set():
    code = "from app import us_macro_source as m; print(m.STORE_DIR)"
    out = subprocess.run([sys.executable, "-W", "ignore", "-c", code], capture_output=True, text=True, check=True,
                         env={"HOME": "/nowhere", "PATH": "/usr/bin"}).stdout.strip()
    assert out == "/nowhere/.local/share/twstock_api/us_macro"


def test_nothing_is_read_from_fred():
    assert not any("stlouisfed" in s.url for s in src.SOURCES.values())
