"""app/us_valuation.py with invented reports: only what was public, on the split basis of the day, and a reason for every blank."""
from datetime import date, datetime, timezone

import pytest

from app import sec_edgar_source, us_price_source as prices, us_valuation as val
from tests.us_stock_data import ETF, SYMBOL, fill_store, report, year


def bar(day, close=50.0, **event):
    return {"trade_date": day, "close": close, "event_kind": None, "share_ratio": None, "price_check": "cents", **event}


def one(versions, day, close=50.0, bars=(), issues=()):
    """The valuation of one day. The shares have been listed since 2000."""
    rows = [bar("2000-01-03"), *bars, bar(day, close)]
    got = val.valuations(sorted(rows, key=lambda b: b["trade_date"]), val.bases(versions), "2099-01-01", issues)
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
    assert val.bases(versions)[2]["status"]["shares"] == "share_count_conflict"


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


# ---------- store ----------
@pytest.fixture
def stored(monkeypatch):
    monkeypatch.setattr(prices, "_now", lambda: datetime(2026, 1, 2, tzinfo=timezone.utc))
    return fill_store(monkeypatch)


def test_stored_valuation_and_its_basis(stored):
    got = val.get_valuation(SYMBOL, date(2020, 3, 2))
    assert got["data_date"] == "2020-02-28" and got["basis"]["net_income_ttm"] == 40e6
    assert got["item"]["market_cap"] == round(got["close"] * 1e6)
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


def test_days_after_the_last_sec_download_are_left_out(stored, monkeypatch):
    monkeypatch.setattr(sec_edgar_source, "last_checked", lambda cik: datetime(2020, 3, 2, tzinfo=timezone.utc))
    assert val.compute(SYMBOL)["until"] == "2020-03-01"


def test_etf_has_no_valuation(stored):
    assert val.get_update(ETF, date(2026, 1, 2))["items"] == []
    with pytest.raises(prices.NoData):
        val.get_valuation(ETF, date(2026, 1, 2))
