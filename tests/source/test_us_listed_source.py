"""app/us_listed_source.py: one snapshot a day, what changed, and what is refused. All data is invented."""
import asyncio
import gzip
import json
from datetime import date

import pytest

from app import sec_client, us_listed_source as src
from tests.us_listed_data import ALFA, BETA, CEDAR, DELTA, EPSI, FIRST, GONE, NEXT, at, body, fill_store
from tools import us_listed_update as tool


def day(text):
    return date.fromisoformat(text)


def test_days_without_a_change_and_missed_days_can_be_told_apart(monkeypatch):
    fill_store(monkeypatch)
    first, same, later = (src.read_check(d) for d in src.check_dates())
    assert (first["is_new_list"], first["previous_date"], first["missed_days"], first["ticker_count"]) == (True, None, 0, 9)
    assert (same["is_new_list"], same["list_date"], same["changes"]) == (False, "2026-03-02", [])       # only the order differs
    assert same["list_sha256"] == first["list_sha256"] != later["list_sha256"]
    assert (later["previous_date"], later["missed_days"], later["list_date"]) == ("2026-03-03", 2, "2026-03-06")
    assert len(list((src.STORE_DIR / "lists").iterdir())) == 2
    assert first["missing_exchange"] == 1 and first["exchanges"] == {"NYSE": 3, "Nasdaq": 4, "OTC": 1, "none": 1}


def test_changes(monkeypatch):
    fill_store(monkeypatch)
    got = {(c["change_type"], c["ticker"], c["cik"]): c for c in src.get_check(day("2026-03-06"))["changes"]}
    assert set(got) == {("added", "QDLT", DELTA), ("removed", "QDELW", DELTA), ("changed", "QALF", ALFA),
                        ("added", "QGON", NEXT), ("removed", "QGON", GONE), ("removed", "QGNX", GONE),
                        ("added", "QEPS", EPSI), ("added", "QEPSW", EPSI), ("changed", "QEPSU", EPSI)}
    unit = got[("changed", "QEPSU", EPSI)]
    assert (unit["previous_security_kind"], unit["security_kind"]) == (None, "unit")      # the row itself did not change
    assert got[("added", "QDLT", DELTA)]["related_ticker"] == "QDELW" and got[("removed", "QDELW", DELTA)]["related_ticker"] == "QDLT"
    assert got[("removed", "QGON", GONE)]["related_ticker"] is None and got[("removed", "QGON", GONE)]["company_name"] == "Gone Invented Co"
    moved = got[("changed", "QALF", ALFA)]
    assert (moved["exchange"], moved["previous_exchange"]) == ("Nasdaq", "NYSE")
    whole = src.get_check(day("2026-03-02"))
    assert whole["change_count"] == 9 and {c["change_type"] for c in whole["changes"]} == {"first"}


def test_replaying_the_changes_gives_every_list(monkeypatch):
    fill_store(monkeypatch)
    state = {}
    for d in src.check_dates():
        for c in src.get_check(d)["changes"]:
            state.pop((c["ticker"], c["cik"]), None)
            if c["change_type"] != "removed":
                state[(c["ticker"], c["cik"])] = (c["company_name"], c["exchange"], c["security_kind"], c["kind_basis"])
        assert state == {(i["ticker"], i["cik"]): (i["company_name"], i["exchange"], i["security_kind"], i["kind_basis"]) for i in src.get_list(d)["items"]}


def test_as_of_never_uses_a_later_list(monkeypatch):
    fill_store(monkeypatch)
    with pytest.raises(src.NoData, match="first one was obtained on 2026-03-02"):
        src.get_list(day("2026-03-01"))
    before = src.get_ticker("QGON", day("2026-03-05"))
    assert (before["items"][0]["cik"], before["available_date"], before["days_old"]) == (GONE, "2026-03-03", 2)
    assert before["history"] == []
    after = src.get_ticker("qgon", day("2026-03-06"))                     # the ticker now belongs to another company
    assert [i["cik"] for i in after["items"]] == [NEXT] and {c["change_type"] for c in after["history"]} == {"added", "removed"}
    gone, never = src.get_ticker("QGNX", day("2026-03-06")), src.get_ticker("QQQQ", day("2026-03-06"))
    assert (gone["found"], gone["reason"]) == (False, "removed") and (never["found"], never["reason"]) == (False, "never_in_list")


@pytest.mark.parametrize("text", ["QBET.B", "qbet/b", " QBET-B ", "QBET B"])
def test_every_way_to_write_a_share_class(monkeypatch, text):
    fill_store(monkeypatch)
    assert src.get_ticker(text, day("2026-03-02"))["items"][0]["cik"] == BETA


def test_kinds_are_only_what_the_ticker_shows():
    rows = [(1, "", t, "NYSE") for t in ("A-P", "A-PA", "A-WT", "A-WTA", "A-UN", "A-RI", "A-WI", "A-B", "A-XYZ", "ABCDW")]
    got = {t: k for (t, _), k in src.classify(rows).items()}
    assert [got[t][0] for t in ("A-P", "A-PA", "A-WT", "A-WTA", "A-UN", "A-RI", "A-WI", "A-B", "A-XYZ", "ABCDW")] == \
        ["preferred", "preferred", "warrant", "warrant", "unit", "right", "when_issued", "share_class", None, None]
    nasdaq = src.classify([tuple(r) for r in FIRST])
    assert nasdaq[("QCEDW", CEDAR)] == ("warrant", "nasdaq_fifth_letter")
    assert nasdaq[("QDELW", DELTA)] == (None, None)                       # the company has no QDEL: W may be part of the name


def test_reading_twice_a_day_keeps_the_first(monkeypatch):
    monkeypatch.setattr(src, "MIN_ROWS", 1)
    first, new = src.store(body(FIRST), at("2026-03-02"))
    again, newer = src.store(body(FIRST[:5]), at("2026-03-02", "20:10"))
    assert new and not newer and again == first and len(src.check_dates()) == 1
    with pytest.raises(ValueError, match="before the newest"):
        src.store(body(FIRST), at("2026-03-01"))


def test_the_day_is_the_day_in_taipei(monkeypatch):
    from datetime import datetime
    monkeypatch.setattr(src, "MIN_ROWS", 1)
    assert src.store(body(FIRST), datetime.fromisoformat("2026-03-01T17:00:00+00:00"))[0]["obtained_date"] == "2026-03-02"


@pytest.mark.parametrize("content, problem", [
    (b"", "not a complete list"), (b"<html>busy</html>", "not a complete list"), (body(FIRST)[:-20], "not a complete list"),
    (b"[]", "not a complete list"), (body([r[:3] for r in FIRST]), "not a complete list"),
    (body(FIRST, ("cik", "title", "ticker", "exchange")), "not a complete list"), (body([]), "only 0 tickers"),
    (body(FIRST[:7]), "7 tickers after 9"), (body([*FIRST[:7], [None, "x", "QX", "NYSE"]]), "no CIK"),
    (body([[*r[:3], "OTC" if r[3] == "NYSE" else r[3]] for r in FIRST]), "0 tickers on NYSE after 3")])
def test_an_incomplete_file_is_a_failure_and_not_a_wave_of_removals(monkeypatch, content, problem):
    monkeypatch.setattr(src, "MIN_ROWS", 1)
    monkeypatch.setattr(src, "LARGE_EXCHANGE", 3)
    src.store(body(FIRST), at("2026-03-02"))
    with pytest.raises(src.IncompleteList, match=problem):
        src.store(content, at("2026-03-03"))
    assert src.check_dates() == [day("2026-03-02")] and len(list((src.STORE_DIR / "lists").iterdir())) == 1
    with pytest.raises(src.IncompleteList):
        src.store(content, at("2026-03-03", "13:10"))
    kept, = src.rejected_files()                                          # once a day, as it arrived
    assert kept.name.startswith("2026-03-03T081000-") and gzip.decompress(kept.read_bytes()) == content


def test_a_person_can_import_a_refused_file_later(monkeypatch, capsys):
    """Fewer tickers than MIN_ROWS, most of them gone and many rows without a CIK: nothing but an empty list is refused then."""
    monkeypatch.setattr(src, "MIN_ROWS", len(FIRST))
    src.store(body(FIRST), at("2026-03-02"))
    with pytest.raises(src.IncompleteList):
        src.store(body([*FIRST[:5], [None, "x", "QX", "NYSE"]]), at("2026-03-03"))
    kept, = src.rejected_files()
    assert tool.main([]) == 0 and kept.name in capsys.readouterr().out
    command = ["import", str(kept), "--obtained-at", "2026-03-03T08:10:00+08:00"]
    assert tool.main(command) == 1 and tool.main([*command, "--accept-drop"]) == 0
    got = src.read_check(day("2026-03-03"))
    assert (got["removed_count"], got["missing_cik"], got["missed_days"]) == (4, 1, 0)
    with pytest.raises(src.IncompleteList, match="only 0 tickers"):
        src.store(body([]), at("2026-03-04"), accept_drop=True)


def test_incomplete_rows_are_counted(monkeypatch):
    monkeypatch.setattr(src, "MIN_ROWS", 1)
    monkeypatch.setattr(src, "MAX_INCOMPLETE", 1)
    got = src.store(body([*FIRST, FIRST[0], [0, "No number", "QNON", "NYSE"], [7, "No ticker", "", "NYSE"], [8, None, "QNAM", "NYSE"]]),
                    at("2026-03-02"))[0]
    assert (got["duplicate_rows"], got["missing_cik"], got["missing_ticker"], got["missing_name"], got["ticker_count"]) == (1, 1, 1, 1, 10)


def test_download_sends_one_request_a_day(monkeypatch):
    sent = []

    async def fetch(url, **kwargs):
        sent.append((url, kwargs))
        return body(FIRST)

    monkeypatch.setattr(src, "MIN_ROWS", 1)
    monkeypatch.setattr(sec_client, "fetch", fetch)
    monkeypatch.setattr(src, "taipei_now", lambda: at("2026-03-02"))
    assert asyncio.run(src.download())[1] and not asyncio.run(src.download())[1]
    assert sent == [(src.TICKERS_URL, {})]                                 # without the cache of the SEC client


def test_tool(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(src, "MIN_ROWS", 1)
    assert tool.main([]) == 0 and "0 days stored" in capsys.readouterr().out
    saved = tmp_path / "copy.json.gz"
    saved.write_bytes(gzip.compress(body(FIRST)))
    assert tool.main(["import", str(saved), "--obtained-at", "2026-03-02T15:21:40+08:00"]) == 0
    assert src.read_check(day("2026-03-02"))["obtained_at"] == "2026-03-02T15:21:40+08:00"
    with pytest.raises(SystemExit):
        tool.main(["import", str(saved), "--obtained-at", "2026-03-02T15:21:40"])
    assert tool.main(["download"]) == 1 and "SEC_USER_AGENT" in capsys.readouterr().err

    async def refused(url, **kwargs):
        raise sec_client.SecBlocked("refused")

    monkeypatch.setattr(sec_client, "fetch", refused)
    assert tool.main(["download"]) == 2 and len(src.check_dates()) == 1


def test_stored_files_hold_every_raw_field(monkeypatch):
    fill_store(monkeypatch)
    stored = src.read_list(src.read_check(day("2026-03-02")))
    assert sorted(map(json.dumps, stored)) == sorted(map(json.dumps, FIRST))
