"""US prices with companies that are gone (app/us_history_source.py), over invented files (tests/us_history_data.py)."""
import csv
from datetime import date

import httpx
import pytest

from app import us_history_files as files, us_history_source as src
from tests import us_history_data as data


@pytest.fixture
def built():
    data.make_files()
    found = src.build(data.EXTRA, date(2026, 1, 2))
    return found, {r["security"]["security_id"]: r for r in found["results"]}


def by_day(result):
    return {b["trade_date"]: b for b in result["bars"]}


def test_a_company_keeps_its_id_and_a_symbol_does_not_name_a_company(built):
    _, results = built
    assert set(results) == {"FB-20210104", "META-20210706", "TWTR-20210104", "QQQQ-20210104", "PAYS-20210104"}
    social = results["FB-20210104"]
    assert social["symbols"] == ["FB", "META"] and social["coverage"]["name"] == "Example Social"
    days = by_day(social)
    assert days["2022-06-08"]["symbol"] == "FB" and days[data.RENAMED]["symbol"] == "META"
    assert results["META-20210706"]["last_date"] == "2022-01-28" and results["META-20210706"]["coverage"]["name"] is None


def test_split_counts_on_the_day_the_price_shows_it(built):
    _, results = built
    days = by_day(results["FB-20210104"])
    assert days[data.SPLIT_LISTED]["split_ratio"] is None and days[data.SPLIT_SEEN]["split_ratio"] == 4
    assert days["2021-08-11"]["split_factor"] == 1 and days[data.SPLIT_SEEN]["split_factor"] == days["2023-06-30"]["split_factor"] == 4
    adjusted = [b["close"] * b["split_factor"] for b in results["FB-20210104"]["bars"] if b["price_check"] == "ok"]
    assert all(0.85 < b / a < 1.15 for a, b in zip(adjusted, adjusted[1:]))


def test_split_without_a_price_move_is_not_used(built):
    pays = built[1]["PAYS-20210104"]
    assert pays["rejected_splits"] == ["2022-02-01"] and all(b["split_factor"] == 1 for b in pays["bars"])


def test_total_return_factor_is_the_one_of_us_stock_daily(built):
    bars = built[1]["PAYS-20210104"]["bars"]
    i = next(i for i, b in enumerate(bars) if b["trade_date"] == "2021-02-10")
    assert bars[0]["total_return_factor"] == 1 and bars[i]["dividend"] == 0.5
    assert bars[i]["total_return_factor"] == pytest.approx(1 / (1 - 0.5 / bars[i - 1]["close"]))


def test_skipped_dividend_is_marked_and_not_filled(built):
    pays = built[1]["PAYS-20210104"]
    assert pays["coverage"]["dividend_gap_days"] == ["2022-05-11"]
    day = by_day(pays)["2022-05-11"]
    assert day["return_status"] == "dividend_gap" and day["dividend"] is None


@pytest.mark.parametrize("months,amounts,marked", [
    ((2, 5, 8, 11, 14, 17, 26, 29, 32), [1] * 9, 2),              # two in a row
    ((2, 5, 8, 11, 14, 17, 23, 26, 29), [1] * 6 + [0.5] * 3, 0),  # a cut
    ((2, 5, 8, 11, 14, 17, 20, 23, 26), [1] * 9, 0),
    ((2, 8, 14, 20, 26, 32), [1] * 6, 0),                         # pays twice a year
])
def test_dividend_gaps(months, amounts, marked):
    paid = {f"{2020 + (m - 1) // 12}-{(m - 1) % 12 + 1:02d}-10": a for m, a in zip(months, amounts)}
    assert len(src.dividend_gaps(paid, "2099-01-01")) == marked


def test_days_with_old_closes_and_missing_days(built):
    found, results = built
    assert found["stale"] == [data.STALE]
    days = by_day(results["TWTR-20210104"])
    assert days[data.STALE]["price_check"] == "stale_close" and results["TWTR-20210104"]["coverage"]["stale_close_days"] == 1
    assert results["TWTR-20210104"]["missing_days"] == [data.MISSING] and days["2021-05-04"]["days_since_previous"] == 2


def test_why_prices_end(built):
    found, results = built
    ends = {sid: r["coverage"] for sid, r in results.items()}
    assert ends["TWTR-20210104"]["end_status"] == "acquired" and ends["TWTR-20210104"]["end_index_date"] == "2022-11-01"
    assert ends["TWTR-20210104"]["last_date"] == data.GONE and ends["TWTR-20210104"]["last_trade_date"] is None      # nobody looked it up
    assert ends["QQQQ-20210104"]["end_status"] == "ended_unknown" and ends["PAYS-20210104"]["end_status"] == "trading"
    assert ends["META-20210706"]["end_status"] == "symbol_changed" and ends["META-20210706"]["last_trade_date"] == "2022-01-28"


def test_members_point_to_companies(built):
    members = {(m["symbol"], m["start_date"]): m for m in built[0]["members"]}
    assert members["FB", "2013-12-23"]["security_id"] == members["META", data.RENAMED]["security_id"] == "FB-20210104"
    assert members["OLDX", "1996-01-02"]["security_id"] is None and members["OLDX", "1996-01-02"]["price_days"] == 0


def test_one_interval_of_two_companies_is_cut(monkeypatch):
    rows = lambda symbol, first, last: [(symbol, symbol, (d,)) for d in src.trading_days(first, last)]  # noqa: E731
    old = {"security_id": "old", "chain": [("FOX", "", "9999")], "rows": rows("FOX", date(2018, 9, 7), date(2019, 3, 18))}
    new = {"security_id": "new", "chain": [("FOX", "", "9999")], "rows": rows("FOX", date(2019, 3, 19), date(2020, 1, 2))}
    monkeypatch.setattr(src, "member_intervals", lambda: [{"ticker": "FOX", "company": "F", "start_date": "2013-07-01", "end_date": ""}])
    assert [(m["security_id"], m["start_date"], m["end_date"]) for m in src.membership([new, old])] == \
        [("old", "2013-07-01", "2019-03-19"), ("new", "2019-03-19", None)]


def test_second_build_stores_only_changes(built):
    path = files.dolt_file("dividend")
    path.write_text(path.read_text() + "PAYS,2022-05-11,0.5\n")
    again = src.build(data.EXTRA, date(2026, 2, 2))
    assert again["saved"]["securities"] == 1 and "members" not in again["saved"]
    items = src.get_update("PAYS-20210104", date(2026, 2, 2))["items"]
    assert items[0]["trade_date"] == "2022-05-11" and {i["change_type"] for i in items} == {"revised"}
    assert items[0]["available_date"] == "2026-02-02"
    # an observer before the correction still sees the first version
    old = {i["trade_date"]: i for i in src.get_prices("PAYS", date(2022, 6, 1), 30)["items"]}
    assert old["2022-05-11"]["dividend"] is None
    with pytest.raises(src.NoData):
        src.get_update("TWTR-20210104", date(2026, 2, 2))
    assert src.build(data.EXTRA, date(2026, 3, 2))["saved"] == {"bars": 0}


def test_factors_do_not_know_the_future(built):
    """The factors of a day are the same when everything after it is cut off."""
    full = by_day(built[1]["FB-20210104"])
    path = files.prices_file()
    rows = [r for r in csv.reader(open(path)) if r[0] == "date" or r[0] <= "2022-01-31"]
    with open(path, "w", newline="") as out:
        csv.writer(out).writerows(rows)
    short = next(r for r in src.build(data.EXTRA, date(2026, 1, 2))["results"] if r["security"]["security_id"] == "FB-20210104")
    for bar in short["bars"]:
        assert (bar["split_factor"], bar["total_return_factor"]) == (full[bar["trade_date"]]["split_factor"], full[bar["trade_date"]]["total_return_factor"])


@pytest.mark.parametrize("day,closed", [("2018-12-05", True), ("2025-01-09", True), ("2021-06-18", False), ("2022-06-20", True), ("2021-12-31", False),
                                        ("2023-01-02", True), ("2024-03-29", True), ("2020-07-03", True), ("2024-11-28", True), ("2018-01-15", True)])
def test_exchange_holidays(day, closed):
    assert (day not in src.trading_days(date.fromisoformat(day), date.fromisoformat(day))) is closed


def test_lists_of_the_repository_are_sound():
    renames = src.renames()
    assert len({(r["old_symbol"], r["change_date"]) for r in renames}) == len(renames)
    assert all(e["kind"] in ("share_split", "spin_off", "different_security") and (e["kind"] != "share_split" or e["share_ratio"])
               for days in src.events().values() for e in days.values())
    with open(src.ENDINGS_FILE) as handle:
        for r in csv.DictReader(handle):
            assert r["status"] in src.END_STATUSES and r["source"].startswith("http")
            date.fromisoformat(r["last_price_date"])
            assert not r["last_trade_date"] or date.fromisoformat(r["last_trade_date"])


def test_not_built():
    with pytest.raises(src.NotBuilt):
        src.get_prices("FB", date(2022, 1, 3))
    with pytest.raises(src.NotBuilt):
        src.build(())
    assert src.list_updates()["count"] == 0


# ---------- downloads: no test reads a source ----------
def client(answer):
    return httpx.Client(transport=httpx.MockTransport(answer))


def test_dolt_pages_and_does_not_ask_twice():
    asked = []

    def answer(request):
        sql = request.url.params["q"]
        asked.append(sql)
        rows = []
        if "`split`" in sql:
            rows = [{"act_symbol": "AAA", "ex_date": f"d{i:04d}", "to_factor": "2", "for_factor": "1"} for i in range(files.PAGE)] if " > " not in sql else \
                [{"act_symbol": "BBB", "ex_date": "d1", "to_factor": "3", "for_factor": "1"}]
        return httpx.Response(200, json={"query_execution_status": "Success", "rows": rows})
    files.download_dolt(client(answer), ["BBB", "AAA"], lambda s: None)
    assert len(asked) == 4 and "act_symbol > 'AAA' OR (act_symbol = 'AAA' AND ex_date > 'd0999')" in asked[1]
    assert len(files.dolt_file("split").read_text().splitlines()) == files.PAGE + 2
    files.download_dolt(client(answer), ["AAA", "BBB"], lambda s: None)
    assert len(asked) == 4


@pytest.mark.parametrize("response", [httpx.Response(403), httpx.Response(429), httpx.Response(200, html="<p>log in</p>")])
def test_a_refusal_stops_at_once(response):
    asked = []
    with pytest.raises(files.SourceRefused):
        files.download_dolt(client(lambda request: asked.append(1) or response), ["AAA"], lambda s: None)
    assert len(asked) == 1
    with pytest.raises(files.SourceRefused):
        files.download_members(client(lambda request: response), lambda s: None)
    with pytest.raises(files.SourceRefused):
        files.download_prices(client(lambda request: response), lambda s: None)


def test_wrong_price_file_is_not_used():
    with pytest.raises(files.UpstreamFetchError, match="SHA-256"):
        files.download_prices(client(lambda request: httpx.Response(200, content=b"date,act_symbol")), lambda s: None)
    assert not files.prices_file().exists()


def test_symbols_cannot_carry_sql():
    with pytest.raises(ValueError):
        files.download_dolt(client(lambda request: httpx.Response(500)), ["A' OR 1=1 --"], lambda s: None)
