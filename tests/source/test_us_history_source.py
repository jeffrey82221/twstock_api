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
    ((2, 8, 14, 26, 32, 38), [1] * 6, 1),
    ((2, 14, 26, 50, 62, 74), [1] * 6, 1),                        # once a year
    ((2, 5, 8, 11, 14, 17, 32, 35, 38, 41), [1] * 10, 0),         # four in a row: a suspension
    ((2, 14, 26, 29, 32, 35, 38, 41, 44), [1] * 9, 0),            # once, later four times a year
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


def test_damaged_download_starts_again():
    asked = []

    def answer(request):
        asked.append(request.headers.get("range"))
        return httpx.Response(200, content=b"damaged")
    for _ in range(2):
        with pytest.raises(files.UpstreamFetchError, match="SHA-256"):
            files.download_prices(client(answer), lambda s: None)
    assert asked == [None, None]


# ---------- a later build that knows more, or less ----------
def edit_prices(change):
    with open(files.prices_file(), newline="") as handle:
        header, *rows = csv.reader(handle)
    with open(files.prices_file(), "w", newline="") as out:
        csv.writer(out).writerows([header, *sorted(change(rows), key=lambda r: (r[0], r[1]))])


def test_company_keeps_its_id_when_earlier_prices_are_added(built):
    edit_prices(lambda rows: rows + [["2020-12-31", "TWTR", 50, 51, 49, 50, 300000], ["2020-12-31", "FB", 200, 201, 199, 200, 300000]])
    again = src.build(data.EXTRA, date(2026, 2, 2))
    assert {r["security"]["security_id"] for r in again["results"]} == set(built[1]) and again["saved"]["bars"] < 20
    assert "removed" not in again["saved"] and src.get_update("TWTR-20210104", date(2026, 2, 2))["items"][0]["trade_date"] == "2020-12-31"


def test_second_build_of_a_day_keeps_the_ids_of_the_first(built):
    edit_prices(lambda rows: rows + [["2020-12-31", s, p, p + 1, p - 1, p, 300000] for s, p in (("TWTR", 50), ("FB", 200))])
    again = src.build(data.EXTRA, date(2026, 1, 2))
    assert {r["security"]["security_id"] for r in again["results"]} == set(built[1])
    assert src.get_update("FB-20210104", date(2026, 1, 2))["items"][0]["trade_date"] == "2020-12-31"


def test_company_keeps_its_id_when_an_earlier_symbol_becomes_known(built, monkeypatch):
    known = src.renames()
    edit_prices(lambda rows: [[r[0], "OLDT", *r[2:]] if r[1] == "TWTR" and r[0] < "2021-06-01" else r for r in rows])
    monkeypatch.setattr(src, "renames", lambda: known + [{"old_symbol": "OLDT", "new_symbol": "TWTR", "change_date": "2021-06-01"}])
    again = src.build(data.EXTRA, date(2026, 2, 2))
    assert {r["security"]["security_id"] for r in again["results"]} == set(built[1])
    assert src.get_prices("OLDT", date(2021, 5, 20))["security_id"] == src.get_prices("TWTR", date(2022, 5, 20))["security_id"] == "TWTR-20210104"


def test_two_stored_halves_that_turn_out_to_be_one_company(monkeypatch):
    known = src.renames()
    data.make_files()
    edit_prices(lambda rows: [[r[0], "OLDQ", *r[2:]] if r[1] == "QQQQ" and r[0] < "2021-06-01" else r for r in rows])
    extra = {*data.EXTRA, "OLDQ"}
    src.build(extra, date(2026, 1, 2))
    monkeypatch.setattr(src, "renames", lambda: known + [{"old_symbol": "OLDQ", "new_symbol": "QQQQ", "change_date": "2021-06-01"}])
    assert src.build(extra, date(2026, 2, 2))["saved"]["removed"] == 1
    assert src.get_prices("OLDQ", date(2021, 5, 20))["security_id"] == src.get_prices("QQQQ", date(2022, 1, 20))["security_id"] == "QQQQ-20210601"
    gone = src.get_update("OLDQ-20210104", date(2026, 2, 2))
    assert gone["coverage"][0]["end_status"] == "removed" and {i["change_type"] for i in gone["items"]} == {"removed"}
    assert len(src.get_prices("OLDQ-20210104", date(2026, 2, 1))["items"]) > 1
    with pytest.raises(src.NoData):
        src.get_prices("OLDQ-20210104", date(2026, 2, 2))


def test_price_that_the_source_takes_back(built):
    edit_prices(lambda rows: [r for r in rows if r[:2] != ["2022-06-15", "TWTR"]])
    src.build(data.EXTRA, date(2026, 2, 2))
    update = src.get_update("TWTR-20210104", date(2026, 2, 2))
    gone = next(i for i in update["items"] if i["trade_date"] == "2022-06-15")
    assert gone["change_type"] == "removed" and gone["close"] is None and gone["symbol"] == "TWTR" and gone["available_date"] == "2026-02-02"
    assert "2022-06-15" in update["coverage"][0]["missing_days"]

    def days(as_of):
        return {i["trade_date"] for i in src.get_prices("TWTR", as_of, 500)["items"]}
    assert days(date(2026, 2, 1)) - days(date(2026, 2, 2)) == {"2022-06-15"}
    assert "removed" not in src.build(data.EXTRA, date(2026, 3, 2))["saved"]
    with pytest.raises(src.NoData):                 # it is taken back once, not at every build
        src.get_update("TWTR-20210104", date(2026, 3, 2))


def test_symbol_belongs_to_the_new_company_before_its_first_price():
    data.make_files()
    edit_prices(lambda rows: [r for r in rows if not (r[1] == "META" and data.RENAMED <= r[0] < "2022-06-20")])
    src.build(data.EXTRA, date(2026, 1, 2))
    seen = {d: src.get_prices("META", date.fromisoformat(d)) for d in ("2022-06-08", data.RENAMED, "2022-06-15", "2022-07-01")}
    assert [x["security_id"] for x in seen.values()] == ["META-20210706", *["FB-20210104"] * 3]
    assert seen["2022-06-15"]["data_date"] == "2022-06-08"


def test_symbol_of_a_removed_company_still_works_for_an_earlier_day(built):
    edit_prices(lambda rows: [r for r in rows if r[1] != "QQQQ"] + [r for r in rows if r[1] == "QQQQ"][:3])
    assert src.build(data.EXTRA, date(2026, 2, 2))["saved"]["removed"] == 1
    assert src.get_prices("QQQQ", date(2026, 2, 1))["data_date"] == "2022-03-01"
    with pytest.raises(src.NoData):
        src.get_prices("QQQQ", date(2026, 2, 2))
    data.make_files()                                       # and back again: the same company
    assert "QQQQ-20210104" in {r["security"]["security_id"] for r in src.build(data.EXTRA, date(2026, 3, 2))["results"]}
    assert src.get_prices("QQQQ", date(2026, 3, 2))["data_date"] == "2022-03-01"


# ---------- events ----------
def test_events_filed_under_another_symbol_of_the_company():
    """Filed under META before Facebook had it. While the other holder of META had prices, a dividend is its own."""
    data.make_files()
    path = files.dolt_file("dividend")
    path.write_text(path.read_text() + "META,2021-03-10,0.3\nMETA,2021-09-10,0.4\nMETA,2022-04-12,0.5\nFB,2022-04-13,0.5\nFB,2022-09-12,0.6\n")
    found = {r["security"]["security_id"]: r for r in src.build(data.EXTRA, date(2026, 1, 2))["results"]}
    paid = {b["trade_date"]: b["dividend"] for b in found["FB-20210104"]["bars"] if b["dividend"]}
    assert paid == {"2021-03-10": 0.3, "2022-04-13": 0.5, "2022-09-12": 0.6}
    assert {b["trade_date"] for b in found["META-20210706"]["bars"] if b["dividend"]} == {"2021-09-10"}


def security(*days_and_closes):
    rows = [("AAA", "AAA", (d, c, c, c, c, 1000)) for d, c in days_and_closes]
    return {"chain": [("AAA", "", "9999")], "rows": rows}


def computed(table, dividends=None, by_hand=None, splits=None, bars=None):
    """`by_hand`: {day: ratio of a share split, or (kind, ratio)}."""
    known = {d: k if isinstance(k, tuple) else ("share_split", k) for d, k in (by_hand or {}).items()}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(src, "events", lambda: {"AAA": {d: {"kind": kind, "share_ratio": k} for d, (kind, k) in known.items()}})
        days = src.trading_days(date(2021, 1, 4), date(2021, 1, 29))
        return src.compute(table, {"AAA": splits or {}}, {"AAA": dividends or {}}, set(), days, bars or {})["bars"]


def test_events_that_meet_after_a_gap():
    bars = computed(security(("2021-01-04", 60.0), ("2021-01-07", 10.0)), {"2021-01-06": 0.1, "2021-01-07": 0.2}, {"2021-01-05": 2.0, "2021-01-06": 3.0})
    assert bars[1]["split_ratio"] == bars[1]["split_factor"] == 6 and bars[1]["dividend"] == pytest.approx(0.3)
    assert bars[1]["total_return_factor"] == pytest.approx(6 / (1 - 0.3 / 10))


@pytest.mark.parametrize("other", ["spin_off", "different_security"])
@pytest.mark.parametrize("other_day,split_day", [("2021-01-05", "2021-01-06"), ("2021-01-06", "2021-01-05")])
def test_split_does_not_hide_an_event_without_a_value(other, other_day, split_day):
    bar = computed(security(("2021-01-04", 60.0), ("2021-01-07", 20.0)), by_hand={other_day: (other, None), split_day: 2.0})[1]
    assert (bar["event_kind"], bar["split_ratio"]) == (other, 2)
    assert bar["return_status"] == {"spin_off": "value_missing", "different_security": "unclassified"}[other]


def test_split_listed_before_the_first_price():
    prices = security(("2021-01-04", 100.0), ("2021-01-05", 50.0), ("2021-01-06", 50.0))
    bars = computed(prices, splits={"2020-12-31": 2.0})
    assert [b["split_factor"] for b in bars] == [1, 2, 2] and bars[1]["total_return_factor"] == 2
    assert computed(prices, splits={"2020-10-01": 2.0})[-1]["split_factor"] == 1          # too long ago to be this one
    earlier = {"AAA": [("2020-12-30", 9, 9, 9, 9, 1000)]}                                 # the split of whoever had the symbol before
    assert computed(prices, splits={"2020-12-31": 2.0}, bars=earlier)[-1]["split_factor"] == 1
    flat = src.compute(security(("2021-01-04", 50.0), ("2021-01-05", 50.0)), {"AAA": {"2020-12-31": 2.0}}, {}, set(),
                       src.trading_days(date(2021, 1, 4), date(2021, 1, 29)), {})
    assert flat["rejected_splits"] == [] and flat["bars"][1]["split_factor"] == 1


def test_events_of_the_first_day_are_shown_and_change_no_factor():
    first = computed(security(("2021-01-04", 60.0), ("2021-01-05", 60.0)), {"2021-01-04": 0.5}, {"2021-01-04": 2.0})[0]
    assert (first["dividend"], first["split_ratio"], first["split_factor"], first["total_return_factor"]) == (0.5, 2, 1, 1)


def test_doubtful_dividend_keeps_its_amount():
    bar = computed(security(("2021-01-04", 10.0), ("2021-01-05", 10.0)), {"2021-01-05": 12.0})[1]
    assert (bar["return_status"], bar["dividend"], bar["total_return_factor"]) == ("dividend_doubtful", 12, 1)


def basis(listed, ratios=None, second=None):
    """{day: (cash, basis)}"""
    return {d: (pytest.approx(e["cash"]), e["basis"]) for d, e in src.settle_dividends(listed, ratios or {}, second).items()}


def test_same_dividend_listed_twice_counts_once():
    assert basis({"2018-12-04": 0.5, "2018-12-05": 0.5, "2018-12-06": 0.5, "2018-12-18": 2.0, "2019-03-06": 0.5}) == {
        "2018-12-04": (0, "duplicate"), "2018-12-05": (0, "duplicate"), "2018-12-06": (0.5, "listed"), "2018-12-18": (2, "listed"), "2019-03-06": (0.5, "listed")}
    monthly = {f"2019-{m:02d}-10": 0.1 for m in range(1, 13)}
    assert {b for _, b in basis(monthly).values()} == {"listed"}


def test_duplicates_that_meet_on_the_next_trading_day_are_not_added():
    bar = computed(security(("2021-01-04", 10.0), ("2021-01-07", 10.0)), {"2021-01-06": 0.1, "2021-01-07": 0.1})[1]
    assert (bar["dividend"], bar["dividend_listed"], bar["dividend_basis"]) == (0.1, 0.1, "listed")
    assert bar["total_return_factor"] == pytest.approx(1 / 0.99)


@pytest.mark.parametrize("amounts,ratio,fixed", [
    ((1, 1, 1, 0.25, 0.25, 0.25), 4, {3: 1}),               # the last one before a split, per new share
    ((1, 1, 1, 1, 1, 0.25), 4, {4: 0.25}),                  # the first one after it, per old share
    ((1, 1, 1, 1.3, 0.33, 0.33), 4, {}),                    # right, and raised
    ((0.13, 0.13, 1.13, 0.0867, 0.6, 0.1), 1.5, {3: 0.13005}),  # specials paid with the regular ones
    ((0.65, 0.65, 0.65, 0.15, 0.61, 0.11), 1.5, {}),
    ((1, 1, 1, 0.5, 0.05, 0.05), 10, {}),                   # a cut
    ((1, 1, 1, 1, 8, 8), 1 / 8, {}),                        # fewer shares
    ((1, 1, 1, 8, 8, 8), 1 / 8, {3: 1}),
    ((1, 1, 1, 0.97, 0.97, 0.97), 1.03, {}),                # too small to tell
])
def test_dividend_per_share_of_the_other_side_of_a_split(amounts, ratio, fixed):
    days = ["2021-02-10", "2021-05-10", "2021-08-10", "2021-11-10", "2022-02-10", "2022-05-10"]
    found = basis(dict(zip(days, amounts)), {"2021-12-15": ratio})
    assert found == {d: (fixed.get(i, a), "split_basis" if i in fixed else "listed") for i, (d, a) in enumerate(zip(days, amounts))}


def test_second_source_decides_where_it_has_the_company():
    second = {"first": "2021-01-04", "last": "2021-12-31", "unsure": {"2021-10-01"},
              "paid": {"2021-02-10": 0.5, "2021-05-10": 0.7, "2021-08-10": 0.5, "2021-10-01": 9.0, "2022-02-10": 0.5}}
    listed = {"2021-01-04": 0.5, "2021-02-10": 0.499, "2021-05-10": 0.5, "2021-06-01": 0.5, "2021-10-01": 0.4, "2022-02-11": 0.5}
    found = src.settle_dividends(listed, {}, second)
    assert {d: (e["cash"], e["listed"], e["basis"]) for d, e in found.items()} == {
        "2021-01-04": (0.5, 0.5, "listed"), "2021-02-10": (0.499, 0.499, "confirmed"), "2021-05-10": (0.7, 0.5, "second_source"),
        "2021-06-01": (0, 0.5, "not_paid"), "2021-08-10": (0.5, None, "second_source"), "2021-10-01": (0.4, 0.4, "listed"), "2022-02-11": (0.5, 0.5, "listed")}


@pytest.mark.parametrize("listed,other,used,why", [
    (0.0375, 0.038, 0.0375, "confirmed"), (0.0375, 0.0385, 0.0385, "second_source"), (0.01, 0.0104, 0.0104, "second_source"), (1.41, 1.396, 1.396, "second_source"), (1.41, 1.3965, 1.41, "confirmed")])
def test_rounded_amount_does_not_replace_an_exact_one(listed, other, used, why):
    second = {"first": "2021-01-04", "last": "2021-12-31", "unsure": set(), "paid": {"2021-02-10": other}}
    assert src.settle_dividends({"2021-02-10": listed}, {}, second)["2021-02-10"] == {"cash": used, "listed": listed, "basis": why}


def test_build_checks_dividends_against_the_other_store(built, monkeypatch):
    """The source value stays, the factor follows the used one, no gap is marked where the other source was asked; another company is no witness."""
    from app import us_price_source
    bars = [{**{k: None for k in us_price_source.BAR_COLUMNS}, **{k: b[k] for k in ("trade_date", "open", "high", "low", "close", "volume")}, "split_factor": 1.0,
             "total_return_factor": 1.0, "return_status": "ok", "price_check": "cents", "dividend": {"2022-05-11": 0.6, "2022-08-10": 0.5}.get(b["trade_date"])}
            for b in built[1]["PAYS-20210104"]["bars"]]
    us_price_source.save("PAYS", bars, [], {})
    us_price_source.save("TWTR", [b | {"close": b["close"] * 2} for b in bars], [], {})
    results = {r["security"]["security_id"]: r for r in src.build(data.EXTRA, date(2026, 1, 5))["results"]}
    pays = results["PAYS-20210104"]
    day = by_day(pays)
    assert (day["2022-05-11"]["dividend"], day["2022-05-11"]["dividend_listed"], day["2022-05-11"]["dividend_basis"]) == (0.6, None, "second_source")
    assert (day["2022-08-10"]["dividend"], day["2022-08-10"]["dividend_basis"]) == (0.5, "confirmed")
    assert (day["2022-11-09"]["dividend"], day["2022-11-09"]["dividend_listed"], day["2022-11-09"]["dividend_basis"]) == (None, 0.5, "not_paid")
    assert pays["coverage"]["dividend_gap_days"] == [] and pays["coverage"]["dividends_checked_until"] == "2023-06-30"
    assert results["TWTR-20210104"]["coverage"]["dividends_checked_until"] is None
    before = None
    for b in pays["bars"]:                                  # whoever recomputes the factor from the columns gets the same one
        if before:
            k = b["split_ratio"] or 1
            assert b["total_return_factor"] / before["total_return_factor"] == pytest.approx(k / (1 - (b["dividend"] or 0) * k / before["close"]))
        before = b


@pytest.mark.parametrize("low,high,check", [(49.0, 101.0, "bad_range"), (51.0, 101.0, "ok"), (99.0, 201.0, "bad_range"), (99.0, 199.0, "ok")])
def test_impossible_low_or_high_is_marked(low, high, check):
    table = {"chain": [("AAA", "", "9999")], "rows": [("AAA", "AAA", ("2021-01-04", 100.0, high, low, 100.0, 1000))]}
    assert computed(table)[0]["price_check"] == check


def test_store_of_an_earlier_version_gets_the_new_columns():
    path = src.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with src.store(write=True) as db:
        for name in ("dividend_listed", "dividend_basis"):
            db.execute(f"ALTER TABLE bar DROP COLUMN {name}")
    with src.store(write=True) as db:
        assert [r["name"] for r in db.execute("PRAGMA table_info(bar)")][-2:] == ["dividend_listed", "dividend_basis"]


@pytest.mark.parametrize("symbol,last,file_end,status", [
    ("META", "2022-01-28", "2022-01-31", "symbol_changed"),     # looked up: us_history_endings.csv
    ("GONE", "2022-01-28", "2022-01-31", "acquired"),
    ("GONE", "2022-01-31", "2022-01-31", "trading"),            # it still had a price
    ("ELSE", "2022-01-28", "2022-01-31", "trading"),
])
def test_known_reason_comes_before_the_days_of_tolerance(symbol, last, file_end, status):
    changes = [{"date": "2022-02-01", "action": "remove", "ticker": "GONE", "reason": "acquired", "source": ""}]
    assert src.ending({"chain": [(symbol, "", "9999")]}, last, file_end, changes)["end_status"] == status
