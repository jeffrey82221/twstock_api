"""app/us_listed_source.py: today's list, read live; what is refused. All data is invented."""
import asyncio
import json
from datetime import date

import pytest

from app import sec_client, us_listed_source as src
from tests.us_listed_data import ALFA, BETA, CEDAR, FIRST, SECOND, at, body, small_lists

TODAY = date(2026, 3, 2)


def answers(monkeypatch, content, *clocks):
    """The SEC answers `content`; the clock shows `clocks` in turn. Returns the URLs that were asked for."""
    asked, times = [], iter(clocks)

    async def fetch(url, **kwargs):
        asked.append((url, kwargs))
        return content

    monkeypatch.setattr(sec_client, "fetch", fetch)
    monkeypatch.setattr(src, "taipei_now", lambda: next(times))
    return asked


def test_today_is_read_once_and_never_from_a_cache(monkeypatch):
    small_lists(monkeypatch)
    asked = answers(monkeypatch, body(FIRST), at("2026-03-02"), at("2026-03-02", "08:10:03"))
    got = asyncio.run(src.get_check(TODAY))
    assert asked == [(src.TICKERS_URL, {})]
    assert (got["obtained_date"], got["available_date"], got["obtained_at"]) == ("2026-03-02", "2026-03-02", "2026-03-02T08:10:03+08:00")
    assert (got["ticker_count"], got["company_count"], got["missing_exchange"]) == (9, 6, 1) and len(got["securities"]) == 9
    assert got["exchanges"] == {"NYSE": 3, "Nasdaq": 4, "OTC": 1, "none": 1}


@pytest.mark.parametrize("day", [date(2026, 3, 1), date(2026, 3, 3)])
def test_another_day_is_refused_without_a_request(monkeypatch, day):
    asked = answers(monkeypatch, body(FIRST), at("2026-03-02"))
    with pytest.raises(src.NotToday, match=f"not {day}"):
        asyncio.run(src.get_check(day))
    assert asked == []


def test_an_answer_after_midnight_is_not_filed_under_the_day_before(monkeypatch):
    small_lists(monkeypatch)
    answers(monkeypatch, body(FIRST), at("2026-03-02", "23:59:59"), at("2026-03-03", "00:00:01"))
    with pytest.raises(src.NotToday):
        asyncio.run(src.get_check(TODAY))


def test_a_slow_sec_is_named_before_postgres_gives_up(monkeypatch):
    async def never(url):
        await asyncio.sleep(5)

    answers(monkeypatch, b"", at("2026-03-02"))
    monkeypatch.setattr(sec_client, "fetch", never)
    assert src.TOTAL_BUDGET_S < 45
    monkeypatch.setattr(src, "TOTAL_BUDGET_S", 0.05)
    with pytest.raises(src.UpstreamFetchError, match="^SEC: .*company_tickers_exchange.json not ready"):
        asyncio.run(src.get_check(TODAY))


def test_the_order_of_the_file_does_not_count(monkeypatch):
    small_lists(monkeypatch)
    one, same, other = (src.answer(body(r), at("2026-03-02")) for r in (FIRST, FIRST[::-1], SECOND))
    assert one == same and one["list_sha256"] != other["list_sha256"]


def test_kinds_are_read_from_the_ticker_and_only_when_it_shows():
    rows = [(ALFA, "", t, "NYSE") for t in ("QALF", "QALF-PA", "QALF-P", "QALF-WT", "QALF-U", "QALF-RI", "QALF-WI", "QALF-B", "QALF-XYZ")]
    rows += [(CEDAR, "", t, "Nasdaq") for t in ("QCED", "QCEDW", "QCEDR", "QCEDU")] + [(BETA, "", "QBETW", "Nasdaq"), (BETA, "", "QBTAW", "NYSE")]
    kinds = {t: k for (t, _), (k, _) in src.classify(rows).items()}
    assert kinds == {"QALF": None, "QALF-PA": "preferred", "QALF-P": "preferred", "QALF-WT": "warrant", "QALF-U": "unit", "QALF-RI": "right",
                     "QALF-WI": "when_issued", "QALF-B": "share_class", "QALF-XYZ": None, "QCED": None, "QCEDW": "warrant", "QCEDR": "right",
                     "QCEDU": "unit", "QBETW": None, "QBTAW": None}


def test_a_unit_shows_only_when_its_parts_trade(monkeypatch):
    small_lists(monkeypatch)
    kinds = [{s["ticker"]: s["security_kind"] for s in src.answer(body(r), at("2026-03-02"))["securities"]} for r in (FIRST, SECOND)]
    assert (kinds[0]["QEPSU"], kinds[1]["QEPSU"], kinds[1]["QEPSW"], kinds[1]["QEPS"]) == (None, "unit", "warrant", None)


def test_what_is_left_out_is_counted():
    rows, left_out = src.parse(body([*FIRST, FIRST[0], [None, "x", "QX", "NYSE"], [0, "x", "QY", "NYSE"], [ALFA, "x", " ", "NYSE"], [ALFA, None, "qz", ""]]))
    assert left_out == {"missing_cik": 2, "missing_ticker": 1, "duplicate_rows": 1}
    assert len(rows) == 10 and (ALFA, "", "QZ", None) in rows


@pytest.mark.parametrize("content", [b"", b"<html>", b"[]", b'{"fields": ["cik"], "data": []}', body(FIRST)[:-20], body(FIRST, ("cik", "name", "symbol", "exchange"))])
def test_a_cut_or_changed_file_is_refused(content):
    with pytest.raises(src.IncompleteList, match="not a complete list"):
        src.answer(content, at("2026-03-02"))


def listed(nasdaq, nyse, other=0, no_cik=0):
    spread = [("Nasdaq", nasdaq), ("NYSE", nyse), ("OTC", other)]
    return [[n + 1, "x", f"Q{e[:2].upper()}{n}", e] for e, count in spread for n in range(count)] + [[None, "x", f"QN{n}", "OTC"] for n in range(no_cik)]


@pytest.mark.parametrize("rows, problem", [
    ([], "only 0 tickers"), (listed(4000, 3000, 999), "only 7999 tickers"), (listed(2999, 3000, 3000), "2999 on Nasdaq"),
    (listed(4000, 2199, 3000), "2199 on NYSE"), (listed(4000, 3000, 1000, 81), "81 rows have no CIK")])
def test_a_list_that_cannot_be_whole_is_refused(rows, problem):
    with pytest.raises(src.IncompleteList, match=problem):
        src.answer(json.dumps({"fields": src.FIELDS, "data": rows}).encode(), at("2026-03-02"))


def test_a_list_at_the_limits_is_taken():
    assert src.answer(body(listed(3000, 2200, 2800, 80)), at("2026-03-02"))["ticker_count"] == 8000
