"""app/us_trade_source.py: key handling, parsing, change files, revisions and point in time. Made-up data; nothing is sent."""
import asyncio
import logging
import traceback
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app import us_trade_source as src
from app.errors import UpstreamFetchError
from app.sources import SourceError
from tests.source.us_trade_data import FakeCensus, amounts, answer, full_history

KEY = "made-up-key-0123456789"
JAN = date(2012, 1, 1)


@pytest.fixture
def now(monkeypatch):
    """Set the Taipei date: now(2012, 5, 11)."""
    def set_to(*day):
        monkeypatch.setattr(src, "_now", lambda: datetime(*day, 12, tzinfo=timezone(timedelta(hours=8))))
    set_to(2012, 5, 11)
    return set_to


@pytest.fixture
def census(monkeypatch, now):
    fake = FakeCensus(full_history())
    monkeypatch.setattr(src, "_send", fake)
    monkeypatch.setenv(src.KEY_NAME, KEY)
    monkeypatch.setattr(src, "ATTEMPTS", 1)
    monkeypatch.setattr(src, "RELEASE_DATES", {
        "2010-01": date(2010, 3, 11), "2010-12": date(2011, 2, 11), "2011-04": date(2011, 6, 9),
        "2011-12": date(2012, 2, 10), "2012-01": date(2012, 3, 9), "2012-02": date(2012, 4, 12),
        "2012-03": date(2012, 5, 10), "2012-04": date(2012, 6, 8)})
    return fake


def run(coroutine):
    return asyncio.run(coroutine)


def series(flow="imports", hs4="8542", as_of=(2012, 5, 11), **kwargs):
    return run(src.get_series(flow, hs4, date(*as_of), **kwargs))


# ---------- the key stays inside ----------
@pytest.mark.parametrize("fail", [
    httpx.ReadTimeout(f"timed out https://x/?key={KEY}"), httpx.ConnectError(f"no route to https://x/?key={KEY}"),
    (500, {}), (429, {}), (400, {}), (302, {"location": f"https://x/invalid_key.html?key={KEY}"})])
def test_no_error_or_log_shows_the_key(census, caplog, fail):
    caplog.set_level(logging.DEBUG)
    census.fail = fail
    with pytest.raises(UpstreamFetchError) as caught:
        run(src.list_changes())
    shown = "".join(traceback.format_exception(caught.value)) + caplog.text + repr(census.fail and caught.value.args)
    assert KEY in str(census.sent) and KEY not in shown
    assert "CTY_CODE" in str(caught.value)                          # still says which request failed


def test_unexpected_answers_do_not_show_the_key(census, monkeypatch):
    async def echo(url, params):
        return httpx.Response(200, json={"error": f"bad key {params['key']}"}, request=httpx.Request("GET", url))
    monkeypatch.setattr(src, "_send", echo)
    with pytest.raises(UpstreamFetchError) as caught:
        run(src.list_changes())
    assert KEY not in str(caught.value) and "not a table" in str(caught.value)


def test_httpx_request_log_hides_the_key(caplog):
    """httpx itself logs each URL at INFO level."""
    caplog.set_level(logging.INFO, logger="httpx")
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=[]))
    with httpx.Client(transport=transport) as client:
        client.get("https://example.org/x", params={"a": "1", "key": KEY, "b": "2"})
    assert "a=1" in caplog.text and "b=2" in caplog.text and "key=***" in caplog.text and KEY not in caplog.text


def test_nothing_stored_contains_the_key(census):
    run(src.list_changes())
    import gzip
    files = [p for p in src.STORE_DIR.rglob("*") if p.is_file()]
    assert files
    for path in files:
        data = path.read_bytes()
        text = gzip.decompress(data) if path.suffix == ".gz" else data
        assert KEY.encode() not in text and KEY not in str(path)


def test_key_from_the_env_file(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(f"OTHER=1\n# {src.KEY_NAME}=commented\nexport {src.KEY_NAME}='{KEY}'\n")
    monkeypatch.setenv("TWSTOCK_ENV_FILE", str(env))
    assert src._api_key() == KEY
    monkeypatch.setenv(src.KEY_NAME, "from-environment")
    assert src._api_key() == "from-environment"


def test_without_a_key_only_stored_data_is_served(census, now, monkeypatch):
    run(src.list_changes())
    monkeypatch.delenv(src.KEY_NAME)
    now(2012, 5, 12)
    monkeypatch.setattr(src, "_lock", asyncio.Lock())
    body = series(as_of=(2012, 5, 12))
    assert body["data_month"] == date(2012, 3, 1) and src.KEY_NAME in body["source_errors"][0]


def test_without_a_key_and_without_data(now):
    with pytest.raises(UpstreamFetchError, match="CENSUS_API_KEY is not set"):
        run(src.list_changes())


# ---------- parsing ----------
def parsed(values, change=None, year=2012, flow="imports"):
    base = {"CTY_CODE": list(src.COUNTRIES), "get": "GEN_VAL_MO,CON_VAL_MO,MONTH"}
    detail = src._rows(answer(flow, year, values, {**base, "COMM_LVL": "HS4"}))
    totals = src._rows(answer(flow, year, values, base))
    if change:
        change(detail, totals)
    return src.parse_year(flow, year, detail, totals)


def test_parse_year():
    rows = parsed(amounts([1, 2]))
    assert len(rows) == 2 * (3 + 2)                                 # Taiwan has no row for 0101
    assert ["2012-01", "5830", "8542", 301, 301, "ELECTRONIC INTEGRATED CIRCUITS"] in rows


@pytest.mark.parametrize("change, message", [
    (lambda d, t: d.pop(), "do not add up"),
    (lambda d, t: t.pop(), "do not add up"),
    (lambda d, t: d.append(dict(d[0])), "appears twice"),
    (lambda d, t: d[0].update(GEN_VAL_MO="-5"), "GEN_VAL_MO is '-5'"),
    (lambda d, t: d[0].update(GEN_VAL_MO=None), "GEN_VAL_MO is None"),
    (lambda d, t: d[0].update(CTY_CODE="5XXX"), "unexpected row"),   # a country grouping
    (lambda d, t: d[0].update(COMM_LVL="HS6"), "unexpected row"),
    (lambda d, t: d[0].pop("MONTH"), "unexpected row"),
    (lambda d, t: d[0].update(I_COMMODITY="85"), "unexpected row")])
def test_a_wrong_answer_is_rejected(change, message):
    with pytest.raises(ValueError, match=message):
        parsed(amounts([1, 2]), change)


def test_missing_month_and_taiwan_above_the_total():
    with pytest.raises(ValueError, match="a month or a partner is missing"):
        parsed(amounts([1, 3]))
    with pytest.raises(ValueError, match="Taiwan exceeds all countries"):
        parsed(amounts([1], taiwan=5000))


def test_repeated_columns():
    assert src._rows([["A", "B", "A"], ["1", "2", "1"]]) == [{"A": "1", "B": "2"}]
    with pytest.raises(ValueError, match="repeated column"):
        src._rows([["A", "A"], ["1", "2"]])
    with pytest.raises(ValueError, match="not a table"):
        src._rows([["A", "B"], ["1"]])


# ---------- loading ----------
def test_first_load_then_one_small_request_a_day(census, now):
    body = run(src.list_changes())
    assert (body["newest_month"], body["years_to_load"], body["source_errors"]) == ("2012-03", 0, [])
    assert len(body["changes"]) == 2 * 27 and {c["count"] for c in body["changes"]} == {5}
    assert len(census.sent) == 1 + 2 * 2 * 3                        # newest month, then two requests per flow and year
    run(src.list_changes())
    assert len(census.sent) == 13                                   # nothing more on the same day
    now(2012, 5, 12)
    run(src.list_changes())
    assert len(census.sent) == 14


def test_a_new_month_is_loaded_and_old_files_stay(census, now):
    run(src.list_changes())
    before = {p: p.read_bytes() for p in src.STORE_DIR.rglob("*.gz")}
    now(2012, 6, 9)
    for flow in src.FLOWS:
        census.data[flow, 2012] = amounts(range(1, 5))
    census.data["imports", 2011][12, src.TAIWAN, "8542"] += 1        # a revision
    body = run(src.list_changes())
    new = [c for c in body["changes"] if c["obtained_date"] == date(2012, 6, 9)]
    assert [(c["flow"], c["data_month"], c["count"]) for c in new] == [
        ("imports", date(2011, 12, 1), 1), ("imports", date(2012, 4, 1), 5), ("exports", date(2012, 4, 1), 5)]
    assert all(p.read_bytes() == data for p, data in before.items())


def test_january_reads_last_year(census, now):
    now(2013, 1, 20)
    assert run(src.list_changes())["newest_month"] == "2012-03"


def test_a_failure_stops_and_waits_before_asking_again(census, monkeypatch):
    census.fail = httpx.ReadTimeout("slow")
    for _ in range(3):
        with pytest.raises(UpstreamFetchError, match="ReadTimeout"):
            run(src.list_changes())
    assert len(census.sent) == 1
    census.fail = None
    monkeypatch.setattr(src, "RETRY_AFTER_S", 0)
    assert run(src.list_changes())["years_to_load"] == 0


def test_timeouts_and_server_errors_are_tried_again(census, monkeypatch):
    async def no_wait(_):
        return None
    monkeypatch.setattr(src, "ATTEMPTS", 3)
    monkeypatch.setattr(src.asyncio, "sleep", no_wait)
    census.fail = (503, {})
    with pytest.raises(UpstreamFetchError, match="HTTP 503"):
        run(src._newest_month())
    assert len(census.sent) == 3
    census.fail = (400, {})
    with pytest.raises(UpstreamFetchError, match="HTTP 400"):
        run(src._newest_month())
    assert len(census.sent) == 4                                    # a refusal is not


def test_rate_limit_is_recorded(census, monkeypatch):
    recorded: list[SourceError] = []
    monkeypatch.setattr(src, "_record_source_error", recorded.append)
    census.fail = (429, {})
    with pytest.raises(UpstreamFetchError):
        run(src._newest_month())
    assert recorded[0].is_rate_limited and recorded[0].status_code == 429 and KEY not in str(recorded[0])


def test_exports_without_the_new_month_are_not_accepted(census):
    census.data["exports", 2012] = amounts([1, 2])
    body = run(src.list_changes())
    assert "exports 2012 ends at 2012-02" in body["source_errors"][0] and body["years_to_load"] > 0


def test_many_values_gone_is_an_error_not_a_revision():
    old = {("2012-01", "-", f"{n:04d}"): (5, 5, "X") for n in range(100)}
    rows = [["2012-01", "-", f"{n:04d}", 5, 5, "X"] for n in range(94)]
    with pytest.raises(ValueError, match="6 of 100 known values are missing"):
        src.find_changes(old, rows)
    assert src.find_changes(old, rows + [["2012-01", "-", f"{n:04d}", 5, 5, "NEW NAME"] for n in range(94, 99)]) == [
        ["2012-01", "-", "0099", None, None, "X"]]


# ---------- point in time ----------
def test_as_of_sees_only_released_months(census):
    run(src.list_changes())
    for as_of, month in [((2010, 3, 11), (2010, 1, 1)), ((2012, 3, 8), (2011, 12, 1)), ((2012, 3, 9), (2012, 1, 1)),
                         ((2012, 5, 9), (2012, 2, 1)), ((2012, 5, 10), (2012, 3, 1))]:
        body = series(as_of=as_of, start=date(2010, 1, 1))
        assert body["data_month"] == date(*month) and body["available_date"] <= date(*as_of)
        assert all(i["available_date"] <= date(*as_of) for i in body["items"])
    with pytest.raises(src.NoData):
        series(as_of=(2010, 3, 10))


def test_history_obtained_after_a_revision_is_marked(census):
    run(src.list_changes())                                         # on 2012-05-11, after the revision of 2011-06-09
    items = {i["data_month"]: i for i in series(start=date(2010, 1, 1))["items"]}
    old, new = items[date(2010, 1, 1)], items[JAN]
    assert (old["available_date"], old["vintage_date"], old["is_revised_history"]) == (date(2010, 3, 11), date(2011, 6, 9), True)
    assert (new["available_date"], new["vintage_date"], new["is_revised_history"]) == (date(2012, 3, 9), date(2012, 3, 9), False)
    assert old["available_basis"] == new["available_basis"] == "official_release"


def test_a_revision_never_replaces_the_first_value(census, now):
    run(src.list_changes())
    now(2012, 6, 9)
    for flow in src.FLOWS:
        census.data[flow, 2012] = amounts(range(1, 5))
    census.data["imports", 2012][1, src.TAIWAN, "8542"] = 999
    run(src.list_changes())
    before = series(as_of=(2012, 6, 8), start=JAN, end=JAN)["items"][0]
    after = series(as_of=(2012, 6, 9), start=JAN, end=JAN)["items"][0]
    assert (before["taiwan_value_usd"], after["taiwan_value_usd"]) == (301, 999)
    assert (after["available_basis"], after["available_date"], after["is_revised_history"]) == ("obtained", date(2012, 6, 9), False)
    # April is out on 06-08 by the official list although it was obtained a day later
    assert series(as_of=(2012, 6, 8))["data_month"] == date(2012, 4, 1)


def test_a_month_without_a_listed_release_date_counts_from_the_day_obtained(census, monkeypatch):
    monkeypatch.delitem(src.RELEASE_DATES, "2012-03")
    run(src.list_changes())
    assert series(as_of=(2012, 5, 10))["data_month"] == date(2012, 2, 1)
    body = series()
    assert (body["data_month"], body["available_basis"], body["available_date"]) == (date(2012, 3, 1), "obtained", date(2012, 5, 11))


def test_a_revision_with_an_unlisted_date_gets_the_safe_vintage(monkeypatch):
    monkeypatch.setattr(src, "RELEASE_DATES", {"2011-04": date(2011, 6, 9)})
    assert src._year_vintage(2010, date(2011, 6, 8)) is None
    assert src._year_vintage(2010, date(2012, 5, 31)) == date(2011, 6, 9)
    assert src._year_vintage(2010, date(2012, 7, 1)) == date(2012, 7, 1)
    assert src._year_vintage(2010, date(2026, 7, 1)) == date(2026, 7, 1)


# ---------- queries ----------
def test_series_values(census):
    body = series(start=date(2012, 2, 1), end=date(2012, 2, 1))
    assert body["count"] == 1 and body["notice"] == src.NOTICE
    item = body["items"][0]
    assert (item["taiwan_value_usd"], item["all_countries_value_usd"], item["taiwan_share_pct"]) == (302, 3002, 10.06)
    assert series(flow="exports")["taiwan_consumption_value_usd"] is None


def test_no_taiwan_row_is_null_not_zero(census):
    body = series(hs4="0101")
    assert body["taiwan_value_usd"] is None and body["taiwan_share_pct"] is None and body["all_countries_value_usd"] == 1003
    with pytest.raises(src.NoData):
        series(hs4="9999")


def test_a_year_that_is_not_loaded_is_an_error_not_a_gap(census):
    run(src.list_changes())
    for path in src._files("imports", 2011):
        path.unlink()
    with pytest.raises(UpstreamFetchError, match="2011 is not loaded yet"):
        series(as_of=(2012, 5, 10))


def test_get_changes(census):
    run(src.list_changes())
    body = src.get_changes("imports", JAN, date(2012, 5, 11))
    assert body["count"] == len(body["items"]) == 5 and {i["country_code"] for i in body["items"]} == {"-", "5830"}
    for month, day in [(JAN, date(2012, 5, 12)), (date(2012, 4, 1), date(2012, 5, 11)), (date(2009, 1, 1), date(2012, 5, 11))]:
        with pytest.raises(src.NoData):
            src.get_changes("imports", month, day)


def test_release_dates_are_complete_and_plausible():
    from app.us_trade_release_dates import RELEASE_DATES
    months = sorted(RELEASE_DATES)
    expected, (y, m) = [], (2010, 1)
    while f"{y}-{m:02d}" <= months[-1]:
        expected.append(f"{y}-{m:02d}")
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    assert months == expected and months[-1] >= "2026-10"
    days = [RELEASE_DATES[m] for m in months]
    assert days == sorted(set(days)) and all(d.weekday() < 5 for d in days)
    for month, day in RELEASE_DATES.items():                        # latest: the 2013, 2018-19 and 2025 shutdowns
        assert 30 <= (day - date.fromisoformat(f"{month}-01")).days <= 115
