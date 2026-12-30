"""app/us_valuation.py with invented reports: only what was public, on the split basis of the day, and a reason for every blank."""
from datetime import date, datetime, timezone

import pytest

from app import sec_edgar_source, us_fx_source, us_price_source as prices, us_valuation as val
from tests.us_stock_data import ETF, SYMBOL, counts, fill_store, report, year


def bar(day, close=50.0, **event):
    return {"trade_date": day, "close": close, "event_kind": None, "share_ratio": None, "price_check": "cents", **event}


def one(versions, day, close=50.0, bars=(), issues=(), **options):
    """The valuation of one day. The shares have been listed since 2000."""
    rows = [bar("2000-01-03"), *bars, bar(day, close)]
    got = val.valuations(sorted(rows, key=lambda b: b["trade_date"]), val.bases(versions, [d.isoformat() for d in issues], **options), "2099-01-01", issues)
    return next(r for r in got if r["trade_date"] == day)


def test_multiples():
    got = one(year(), "2020-03-02")
    assert (got["market_cap"], got["pe_ttm"], got["pb"], got["ps_ttm"]) == (50e6, 1.25, 0.25, 0.125)
    assert {got[k] for k in got if k.endswith("status")} == {"ok"}


def test_report_counts_from_the_day_it_was_public():
    """Filed on 2020-02-10 after noon in New York: used from the next trading day."""
    versions = year()
    assert one(versions, "2020-02-10")["pe_status"] == "missing_net_income"          # only three quarters so far
    assert one(versions, "2020-02-11")["pe_status"] == "ok"


def test_later_restatement_does_not_reach_back():
    versions = year() + report(9, "2020-04-15", ("2019-01-01", "2019-12-31"), "10-K/A", net_income=(20e6, 40e6))
    assert one(versions, "2020-04-15")["pe_ttm"] == 1.25
    assert one(versions, "2020-04-16")["pe_ttm"] == 2.5


def test_four_quarters_and_year_to_date_give_the_same():
    quarter = report(5, "2020-05-01", ("2020-01-01", "2020-03-31"), net_income=14e6, revenue=110e6, diluted_shares=1e6)
    found = val.bases(year() + quarter)[-1]
    assert (found["net_income_ttm"], found["net_income_method"]) == (44e6, "year_to_date")     # 40 + 14 - 10
    fourth = report(4, "2020-02-10", ("2019-10-01", "2019-12-31"), "10-K", net_income=10e6)
    found = val.bases(year() + fourth + quarter)[-1]
    assert (found["net_income_ttm"], found["net_income_method"]) == (44e6, "quarters")


def test_trailing_twelve_months_of_a_10q_are_used_as_they_are():
    quarter = report(5, "2020-05-01", ("2020-01-01", "2020-03-31"), net_income=14e6, revenue=110e6, diluted_shares=1e6)
    twelve = [{**r, "period_type": "trailing_12m"} for r in report(5, "2020-05-01", ("2019-04-01", "2020-03-31"), net_income=45e6)]
    assert val.bases(year() + quarter + twelve)[-1]["net_income_ttm"] == 45e6


@pytest.mark.parametrize("ex_date, shares, cap", [("2020-02-20", 4e6, 200e6), ("2020-02-05", 1e6, 50e6), ("2020-03-20", 1e6, 50e6)])
def test_split_after_the_filing_moves_the_shares(ex_date, shares, cap):
    """4-for-1: after the filing, before it (the report already has the new shares), and after the day itself."""
    versions = year() if ex_date > "2020-02-10" else year()[:-5] + report(
        4, "2020-02-10", ("2019-01-01", "2019-12-31"), "10-K", net_income=40e6, diluted_shares=1e6)
    if ex_date == "2020-02-05":
        versions = [v for v in versions if v["metric"] != "diluted_shares" or v["period_type"] == "annual"]
    got = one(versions, "2020-03-02", bars=[bar(ex_date, event_kind="share_split", share_ratio=4.0)])
    assert (got["shares"], got["market_cap"]) == (shares, cap)


def test_spin_off_does_not_move_the_shares():
    assert one(year(), "2020-03-02", bars=[bar("2020-02-20", event_kind="spin_off", share_ratio=1.0)])["shares"] == 1e6


@pytest.mark.parametrize("versions, day, status", [
    (year(net_income=-1e6), "2020-03-02", {"pe": "loss"}),
    (year()[:-1] + report(4, "2020-02-10", ("2019-01-01", "2019-12-31"), "10-K", equity=-5e6), "2020-03-02", {"pb": "negative_equity"}),
    (year(revenue=0), "2020-03-02", {"ps": "no_revenue"}),
    ([v for v in year() if v["metric"] != "equity"], "2020-03-02", {"pb": "missing_equity"}),
    ([v for v in year() if v["metric"] != "revenue"], "2020-03-02", {"ps": "missing_revenue"}),
    ([v for v in year() if v["metric"] != "diluted_shares"], "2020-03-02", dict.fromkeys(("market_cap", "pe", "pb", "ps"), "missing_shares")),
    (year(), "2020-08-01", dict.fromkeys(("market_cap", "pe", "pb", "ps"), "stale")),
    ([{**v, "form": "20-F"} for v in year()], "2020-03-02", dict.fromkeys(("market_cap", "pe", "pb", "ps"), "foreign_filer")),
    ([{**v, "unit": "EUR" if v["unit"] == "USD" else v["unit"]} for v in year()], "2020-03-02", {"market_cap": "not_usd"}),
    (year(eps_diluted=5.0), "2020-03-02", dict.fromkeys(("market_cap", "pe"), "share_count_conflict")),       # 10 / 5 = 2 million shares
])
def test_every_blank_has_its_reason(versions, day, status):
    got = one(versions, day)
    for name, why in status.items():
        assert got[f"{name}_status"] == why and got[{"market_cap": "market_cap", "pb": "pb"}.get(name, f"{name}_ttm")] is None
    for name in {"market_cap", "pe", "pb", "ps"} - set(status):
        if "market_cap" not in status:
            assert got[f"{name}_status"] == "ok"


def test_shares_in_thousands_are_not_used():
    versions = [{**v, "value": 1e3} if v["metric"] == "diluted_shares" and v["period_end"] == "2019-09-30" else v for v in year()]
    assert val.bases(versions)[2]["status"]["diluted_shares"] == "share_count_conflict"


@pytest.mark.parametrize("event", [
    {"event_kind": "unclassified"}, {"event_kind": "recapitalization"}])
def test_unknown_share_change_leaves_a_blank_until_a_full_period_has_passed(event):
    changed = bar("2020-02-20", **event)
    assert one(year(), "2020-03-02", bars=[changed])["market_cap_status"] == "share_count_changed"
    later = year() + report(5, "2020-08-01", ("2020-04-01", "2020-06-30"), net_income=10e6, diluted_shares=3e6)
    assert one(later, "2020-08-03", bars=[changed])["shares"] == 3e6


def test_merger_paid_with_shares_and_other_securities():
    assert one(year(), "2020-03-02", issues=[date(2020, 2, 20)])["market_cap_status"] == "share_count_changed"
    assert one(year(), "2020-03-02", bars=[bar("2020-04-01", event_kind="different_security")])["market_cap_status"] == "different_security"


def test_average_from_before_the_listing_is_not_used():
    got = val.valuations([bar("2019-08-01"), bar("2020-03-02")], val.bases(year()), "2099-01-01")[-1]
    assert got["market_cap_status"] == "share_count_changed"


def test_price_that_could_not_be_verified_gives_no_value():
    bars = [bar("2000-01-03"), {**bar("2020-03-02"), "price_check": "failed"}]
    assert val.valuations(bars, val.bases(year()), "2099-01-01")[-1]["market_cap_status"] == "price_unverified"


def cover(day, count, filed="2020-02-10", number=4):
    return report(number, filed, (day, day), "10-K", cover_shares=count)


def test_cover_page_first_then_balance_sheet_then_diluted_average():
    exact = year() + counts(basic_shares=0.98e6, balance_shares=0.97e6)
    got = one(exact + cover("2020-02-03", 0.96e6), "2020-03-02")
    assert (got["shares"], got["shares_source"], got["market_cap"], got["pb"]) == (960_000, "cover", 48e6, 0.24)
    assert got["pe_ttm"] == 1.25                                    # the price over the diluted EPS, whatever the count
    assert [one(v, "2020-03-02")["shares_source"] for v in (exact, year())] == ["balance_sheet", "diluted_average"]


@pytest.mark.parametrize("basic, diluted, count, used", [
    (0.98e6, 1e6, 0.7e6, (0.98e6, "basic_average")),        # one of two classes
    (0.98e6, 1e6, 0.96e9, (0.98e6, "basic_average")),       # thousands
    (0.3e6, 1e6, 0.31e6, (1e6, "diluted_average")),         # the basic average has one class only, the diluted one has both
])
def test_count_that_is_not_the_whole_company_is_not_used(basic, diluted, count, used):
    got = one(year(diluted_shares=diluted) + counts(basic_shares=basic) + cover("2020-02-03", count), "2020-03-02")
    assert (got["shares"], got["shares_source"]) == used


@pytest.mark.parametrize("events", [{"issues": [date(2019, 11, 20)]}, {"bars": [bar("2019-11-20", event_kind="recapitalization")]}])
def test_basic_average_from_before_a_merger_is_not_used(events):
    got = one(year() + counts(basic_shares=0.98e6), "2020-03-02", **events)
    assert (got["market_cap_status"], got["shares"]) == ("share_count_changed", None)


def test_split_after_the_filing_moves_the_basic_average():
    got = one(year() + counts(basic_shares=0.98e6), "2020-03-02", bars=[bar("2020-02-20", event_kind="share_split", share_ratio=4.0)])
    assert (got["shares"], got["shares_source"]) == (3.92e6, "basic_average")


@pytest.mark.parametrize("count, classes, status", [(1.1e6, 2, "ok"), (1.1e6, None, "missing_shares"), (1.1e9, 2, "missing_shares")])
def test_cover_page_with_every_class_is_enough_without_an_average(count, classes, status):
    """The company never gives one average for all classes. A count far from the earlier ones is a slip."""
    def by_class(row):
        return [{**row[0], "classes": classes}]
    versions = [v for v in year() if v["metric"] != "diluted_shares"]
    versions += [r for n, (day, filed) in enumerate([("2019-04-20", "2019-05-01"), ("2019-07-20", "2019-08-01"), ("2019-10-20", "2019-11-01")], 1)
                 for r in by_class(cover(day, 1e6, filed, n))] + by_class(cover("2020-02-03", count))
    assert one(versions, "2020-03-02")["market_cap_status"] == status


def test_sum_of_classes_with_units_of_a_subsidiary_is_not_used():
    versions = year() + counts(basic_shares=0.98e6, balance_shares=0.99e6)
    both = [{**v, "classes": 3} for v in cover("2020-02-03", 2e6)]
    assert one(versions + both, "2020-03-02")["shares_source"] == "balance_sheet"
    assert one(versions + cover("2020-02-03", 2e6), "2020-03-02")["shares_source"] == "cover"


def test_foreign_company_that_reports_like_a_domestic_one():
    versions = [{**v, "form": "6-K"} for v in year()]
    assert one(versions, "2020-03-02", like_domestic=True)["pe_ttm"] == 1.25


def test_large_buyback_needs_both_counts():
    versions = year() + counts(basic_shares=1e6, balance_shares=0.76e6) + cover("2020-02-03", 0.75e6)
    assert one(versions, "2020-03-02")["shares"] == 750_000
    assert one(versions, "2020-03-02", one_class=True)["shares_source"] == "basic_average"         # ONE_CLASS


def test_diluted_average_is_the_yardstick_when_there_is_no_basic_one():
    assert one(year() + cover("2020-02-03", 0.96e6), "2020-03-02")["shares_source"] == "cover"
    assert one(year() + cover("2020-02-03", 0.8e6), "2020-03-02")["shares_source"] == "diluted_average"


def test_without_any_average_the_two_counts_must_agree():
    rest = [v for v in year() if v["metric"] != "diluted_shares"]
    got = one(rest + counts(balance_shares=0.95e6) + cover("2020-02-03", 0.96e6), "2020-03-02")
    assert (got["shares"], got["pe_status"], got["pb_status"]) == (960_000, "missing_shares", "ok")
    assert one(rest + counts(balance_shares=0.7e6) + cover("2020-02-03", 0.96e6), "2020-03-02")["market_cap_status"] == "missing_shares"
    assert one(rest + cover("2020-02-03", 0.96e6), "2020-03-02")["market_cap_status"] == "missing_shares"


def test_rounded_cover_count_gives_way_to_the_balance_sheet():
    versions = year() + counts(basic_shares=0.98e6, balance_shares=987_654) + cover("2020-02-03", 0.99e6)
    assert one(versions, "2020-03-02")["shares"] == 987_654


def test_cover_count_older_than_the_report_is_not_used():
    versions = year() + counts(basic_shares=1e6) + cover("2019-11-01", 0.95e6, filed="2019-11-01", number=3)
    assert one(versions, "2020-01-02")["shares_source"] == "cover"
    assert one(versions, "2020-03-02")["shares_source"] == "basic_average"


@pytest.mark.parametrize("ex_date, shares", [("2020-02-20", 3.84e6), ("2020-02-05", 0.96e6)])
def test_split_moves_the_exact_count_only_after_the_filing(ex_date, shares):
    versions = year() + counts(basic_shares=0.98e6) + cover("2020-02-03", 0.96e6)
    assert one(versions, "2020-03-02", bars=[bar(ex_date, event_kind="share_split", share_ratio=4.0)])["shares"] == shares


def test_exact_count_after_a_merger_or_the_listing_fills_the_market_value_but_not_pe():
    """The average began before, the count is from after: up to 50 times the average is believed."""
    versions = year() + counts(basic_shares=0.98e6) + cover("2020-02-03", 9e6)
    assert one(versions, "2020-03-02")["shares_source"] == "basic_average"                         # no known reason: a slip
    got = one(versions, "2020-03-02", issues=[date(2020, 1, 20)])
    assert (got["shares"], got["pe_status"]) == (9e6, "share_count_changed")
    assert one(versions, "2020-03-02", issues=[date(2020, 2, 20)])["market_cap_status"] == "share_count_changed"
    first = bar("2020-01-20")
    got = val.valuations([first, bar("2020-03-02")], val.bases(versions, ["2020-01-20"]), "2099-01-01")[-1]
    assert (got["shares"], got["pe_status"]) == (9e6, "share_count_changed")


def test_balance_sheet_from_before_the_listing_is_not_used():
    versions = year() + counts(basic_shares=0.98e6, balance_shares=0.97e6)
    got = val.valuations([bar("2020-01-20"), bar("2020-03-02")], val.bases(versions, ["2020-01-20"]), "2099-01-01")[-1]
    assert got["market_cap_status"] == "share_count_changed"


def test_equity_from_the_total():
    versions = [v for v in year() if v["metric"] != "equity"] + counts(equity_from_total=100e6 / 4)
    found = val.bases(versions)[-1]
    assert (found["equity"], found["equity_basis"], val.bases(year())[-1]["equity_basis"]) == (100e6, "from_total", "parent")


def test_quarters_on_two_bases_are_not_added():
    """The company sold a business and restated the year-ago quarter, but not yet the other three."""
    versions = year() + report(5, "2020-05-01", ("2020-01-01", "2020-03-31"), net_income=6e6, revenue=60e6, diluted_shares=1e6) \
        + report(5, "2020-05-01", ("2019-01-01", "2019-03-31"), revenue=(55e6, 100e6), net_income=(10e6, 10e6))
    got = one(versions, "2020-05-04")
    assert (got["ps_status"], got["pe_status"]) == ("restated_basis", "ok")


def test_sums_that_disagree_are_not_used():
    """The annual report gives the quarters of the two years the wrong way round."""
    swapped = report(4, "2020-02-10", ("2019-04-01", "2019-06-30"), "10-K", revenue=(150e6, 100e6))
    versions = year() + report(4, "2020-02-10", ("2019-10-01", "2019-12-31"), "10-K", revenue=100e6) + swapped \
        + report(5, "2020-05-01", ("2020-01-01", "2020-03-31"), net_income=10e6, revenue=100e6, diluted_shares=1e6)
    got = one(versions, "2020-05-04")
    assert (got["ps_status"], got["ps_ttm"], got["pe_status"]) == ("restated_basis", None, "ok")


def test_net_income_from_eps_when_only_the_group_total_is_tagged():
    versions = [v for v in year(eps_diluted=10.0) if v["metric"] != "net_income"]
    found = val.bases(versions)[-1]
    assert found["net_income_basis"] == "eps_x_shares" and found["net_income_ttm"] == 40e6


def test_share_jump_is_pointed_out_unless_it_is_known():
    versions = year() + report(5, "2020-05-01", ("2020-01-01", "2020-03-31"), net_income=1e6, diluted_shares=2e6)
    found, bars = val.bases(versions), [bar("2000-01-03"), bar("2020-06-01")]
    assert val.share_jumps(found, bars, []) == [("2020-05-02", 2.0)]
    assert val.share_jumps(found, bars, [date(2020, 1, 15)]) == []
    split = [*bars[:1], bar("2020-03-01", event_kind="share_split", share_ratio=2.0), *bars[1:]]
    assert val.share_jumps(found, split, []) == []


# ---------- foreign companies ----------
def annual(number=1, last=2019, currency="TWD", filed=None, **values):
    """A 20-F: 40 million of the currency in profit, 400 million in revenue, 200 million in equity, 5 million ordinary shares."""
    numbers = {"net_income": 40e6, "revenue": 400e6, "equity": 200e6, "eps_diluted": 8.0, "basic_shares": 5e6, "diluted_shares": 5e6,
               "cover_shares": 5e6, **values}
    rows = report(number, filed or f"{last + 1}-04-15", (f"{last}-01-01", f"{last}-12-31"), "20-F", **{k: v for k, v in numbers.items() if v is not None})
    return [{**r, "unit": r["unit"].replace("USD", currency)} for r in rows]


@pytest.fixture
def rates(monkeypatch):
    monkeypatch.setattr(us_fx_source, "rate_known_on", lambda currency, day: ("2020-05-22", 30.0) if currency == "TWD" else None)


FIVE = [("", 5.0)]


def test_foreign_company_uses_the_annual_report_in_its_currency(rates):
    """5 million shares are 1 million units: 50 million dollars, 1,500 million in the currency of the report."""
    got = one(annual(), "2020-06-01", ratios=FIVE)
    assert (got["shares"], got["market_cap"], got["pe_ttm"], got["pb"], got["ps_ttm"]) == (1e6, 50e6, 37.5, 7.5, 3.75)
    assert (got["report_frequency"], got["fx_date"], got["fx_rate"]) == ("annual", "2020-05-22", 30.0)
    basis = val.bases(annual(), ratios=FIVE)[0]
    assert (basis["currency"], basis["shares_per_unit"], basis["net_income_ttm"]) == ("TWD", 5.0, 40e6)


def test_translation_into_dollars_is_not_used(rates):
    dollars = [r for r in annual(currency="USD", net_income=1e6, eps_diluted=0.2, revenue=10e6, equity=5e6) if r["unit"].startswith("USD")]
    assert one(annual() + dollars, "2020-06-01", ratios=FIVE)["pe_ttm"] == 37.5


def test_foreign_company_in_dollars_needs_no_rate(rates):
    got = one(annual(currency="USD"), "2020-06-01", ratios=FIVE)
    assert (got["pe_ttm"], got["fx_rate"]) == (1.25, None)


def test_without_a_rate_only_the_market_value(rates):
    got = one(annual(currency="RUB"), "2020-06-01", ratios=FIVE)
    assert got["market_cap"] == 50e6
    assert {got[f"{k}_status"] for k in ("pe", "pb", "ps")} == {"missing_exchange_rate"}


def test_annual_report_is_used_until_the_next_one(rates):
    assert one(annual(), "2021-05-14", ratios=FIVE)["market_cap_status"] == "ok"
    assert one(annual(), "2021-05-15", ratios=FIVE)["market_cap_status"] == "stale"


def test_quarters_of_a_foreign_company_are_not_used(rates):
    quarter = [{**r, "form": "6-K"} for r in report(2, "2020-05-10", ("2020-01-01", "2020-03-31"), net_income=99e6, revenue=99e6)]
    assert one(annual() + quarter, "2020-06-01", ratios=FIVE)["pe_ttm"] == 37.5


@pytest.mark.parametrize("changed, units", [("2020-05-20", 200_000), ("2020-04-01", 200_000)])
def test_ratio_on_the_filing_date_then_the_events(rates, changed, units):
    """From 5 to 25 shares in a unit (a 1-for-5 reverse split of the units), after and before the filing."""
    ratios, event = [("", 5.0), (changed, 25.0)], bar(changed, event_kind="share_split", share_ratio=0.2)
    assert one(annual(), "2020-06-01", bars=[event], ratios=ratios)["shares"] == units


@pytest.mark.parametrize("values, diluted", [
    ({"diluted_shares": 5e3}, 5e6), ({"diluted_shares": 5e9, "basic_shares": 5e9}, 5e6),             # wrong by 1,000 times
    ({"diluted_shares": None, "basic_shares": None}, 5e6),                                          # net income / EPS
    ({"diluted_shares": None, "net_income": 0.2e6, "eps_diluted": 0.04, "basic_shares": 4.9e6}, 4.9e6),       # EPS has one digit
    ({"diluted_shares": None, "net_income": 0.2e6, "eps_diluted": 0.08, "basic_shares": None}, None),         # and does not agree
    ({"diluted_shares": None, "net_income": -40e6, "eps_diluted": -8.0, "basic_shares": 4.9e6}, 4.9e6),
])
def test_faults_of_annual_share_averages(rates, values, diluted):
    found = val.bases(annual(**values), ratios=[("", 1.0)])[0]
    assert found["diluted_shares"] == (diluted and pytest.approx(diluted))
    assert found["outstanding_shares"] == 5e6 or diluted is None


def test_balance_sheet_in_thousands_next_to_an_exact_cover_page(rates):
    later = report(2, "2020-05-10", ("2019-01-01", "2019-12-31"), "6-K", balance_shares=5.1e3)
    got = one(annual(cover_shares=5e6) + later, "2020-06-01", ratios=[("", 1.0)])
    assert got["shares"] in (5_000_000, 5_100_000)


def test_loss_is_the_reason_even_without_a_share_count(rates):
    got = one(annual(net_income=-40e6, eps_diluted=None, diluted_shares=None, basic_shares=None, balance_shares=5e6), "2020-06-01", ratios=FIVE)
    assert (got["market_cap"], got["pe_status"]) == (50e6, "loss")


def test_ratio_file():
    """Every foreign company of the list has a ratio; the newest row counts."""
    assert val.depositary_ratios("TSM") == [("", 5.0)] and val.depositary_ratios("ASX") == [("", 5.0), ("2018-04-18", 2.0)]
    assert not val.depositary_ratios("AAPL")
    with open(val.DEPOSITARY_FILE, encoding="utf-8") as handle:
        symbols = {line.split(",")[0] for line in handle.readlines()[1:]}
    assert symbols <= set(prices.symbols()) and all(val.depositary_ratios(s)[0][0] == "" for s in symbols)


# ---------- store ----------
@pytest.fixture
def stored(monkeypatch):
    monkeypatch.setattr(prices, "_now", lambda: datetime(2026, 1, 2, tzinfo=timezone.utc))
    return fill_store(monkeypatch)


def test_stored_valuation_and_its_basis(stored):
    got = val.get_valuation(SYMBOL, date(2020, 3, 2))
    assert got["data_date"] == "2020-02-28" and got["basis"]["net_income_ttm"] == 40e6
    assert got["item"]["market_cap"] == round(got["close"] * 0.99e6) and got["item"]["shares_source"] == "balance_sheet"
    assert got["item"]["available_date"] == "2020-02-29"
    assert val.compute(SYMBOL)["valuation"] == 0                             # nothing changed: nothing is written


def test_report_that_arrives_late_is_a_new_version(stored, monkeypatch):
    """The old answer for a past day stays as it was; the corrected one counts from the day we computed it."""
    versions = tuple(year(net_income=20e6))
    monkeypatch.setattr(sec_edgar_source, "versions", lambda cik: versions)
    monkeypatch.setattr(prices, "_now", lambda: datetime(2026, 2, 1, tzinfo=timezone.utc))
    assert val.compute(SYMBOL)["valuation"] > 0
    update = val.get_update(SYMBOL, date(2026, 2, 1))
    assert {i["change_type"] for i in update["items"]} == {"revised"}
    assert {i["available_date"] for i in update["items"]} == {"2026-02-01"}
    old, new = (val.get_valuation(SYMBOL, d) for d in (date(2020, 3, 2), date(2026, 2, 1)))
    assert old["basis"]["net_income_ttm"] == 40e6 and new["basis"]["net_income_ttm"] == 80e6
    assert {"symbol": SYMBOL, "obtained_date": "2026-02-01"} in prices.list_updates()["updates"]


def test_basis_that_no_longer_exists_gets_the_numbers_before_it(stored, monkeypatch):
    """A day whose only change was a wrong number: after the correction nothing changed on that day."""
    def basis_rows(day):
        return {r["basis_date"]: r for r in val.get_update(SYMBOL, day)["bases"]}
    right = tuple(year())
    wrong = {**right[-1], "available_date": "2020-02-20", "available_at": "2020-02-20T12:00:00", "accession_number": "wrong", "value": right[-1]["value"] * 1000}
    monkeypatch.setattr(sec_edgar_source, "versions", lambda cik: (*right, wrong))
    monkeypatch.setattr(prices, "_now", lambda: datetime(2026, 2, 1, tzinfo=timezone.utc))
    val.compute(SYMBOL)
    assert "2020-02-20" in basis_rows(date(2026, 2, 1))
    monkeypatch.setattr(sec_edgar_source, "versions", lambda cik: right)
    monkeypatch.setattr(prices, "_now", lambda: datetime(2026, 3, 1, tzinfo=timezone.utc))
    val.compute(SYMBOL)
    row = basis_rows(date(2026, 3, 1))["2020-02-20"]
    assert row["change_type"] == "revised" and row["newest_accession"] != "wrong"
    assert val.compute(SYMBOL)["basis"] == 0                    # written once


def test_days_after_the_last_sec_download_are_left_out(stored, monkeypatch):
    monkeypatch.setattr(sec_edgar_source, "last_checked", lambda cik: datetime(2020, 3, 2, tzinfo=timezone.utc))
    assert val.compute(SYMBOL)["until"] == "2020-03-01"


def test_etf_has_no_valuation(stored):
    assert val.get_update(ETF, date(2026, 1, 2))["items"] == []
    with pytest.raises(prices.NoData):
        val.get_valuation(ETF, date(2026, 1, 2))


def test_net_income_from_eps_has_no_floating_point_noise():
    versions = [v for v in year(eps_diluted=0.29, diluted_shares=50_669_793.1) if v["metric"] != "net_income"]
    found = val.bases(versions)[-1]
    assert found["net_income_basis"] == "eps_x_shares" and found["net_income_ttm"] == int(found["net_income_ttm"])
    noisy = {"net_income_basis": "eps_x_shares", "net_income_ttm": 14694240.000000002}
    assert val._whole_dollars(noisy)["net_income_ttm"] == 14694240.0                       # an old row is not a revision
    assert val._whole_dollars({"net_income_basis": "net_income", "net_income_ttm": 1.5})["net_income_ttm"] == 1.5
