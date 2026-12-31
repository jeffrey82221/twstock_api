"""I087：公司股數大幅變動前後，本益比、淨值比、殖利率的每股基準能不能用。數字是合成的，倍數照官方案例。"""
import asyncio
from datetime import date

import pytest

import app.foreign_ownership_source as fo
import app.valuation_source as vs
from app.schemas import CompanyValuationConstituent
from app.sources import UpstreamFetchError


def row(price, eps, bvps, dps):
    return {"close_price": price, "eps_ttm": eps, "bvps": bvps, "dps": dps}


BEFORE = row(100.0, 5.0, 40.0, 4.0)


def statuses(now, ratio, before=BEFORE):
    s = vs.basis_status(now, before, ratio)
    return s["shares_status"], s["per_basis_status"], s["pbr_basis_status"], s["dividend_yield_basis_status"]


@pytest.mark.parametrize("name,now,ratio,expected", [
    ("nothing changed", row(110, 5.2, 41, 4), 1.0, ("ok", "ok", "ok", "ok")),
    ("small rights issue", row(100, 5, 40, 4), 1.1, ("ok", "ok", "ok", "ok")),
    ("split, book value not updated yet (5904 2026-09-04)", row(10, .5, 40, .4), 10.0,
     ("changed", "ok", "shares_changed", "ok")),
    ("before the split, earnings already in new shares (5904 2026-07-29)", row(100, .5, 40, 4), 1.0,
     ("ok", "eps_moved_5x", "ok", "ok")),
    ("new shares, nothing updated, dividend above the price (5314 2026-10-05)", row(30, 5, 40, 33), 4.12,
     ("changed", "shares_changed", "shares_changed", "dividend_exceeds_price")),
    ("next report is out, only the dividend is still wrong (5314 2026-12-04)", row(20, 5, 40, 31), 1.0,
     ("ok", "ok", "ok", "dividend_exceeds_price")),
    ("split fully updated, earnings grew too (5314 2025-04-02)", row(8, .45, 2.8, .2), 20.0,
     ("changed", "ok", "ok", "ok")),
    ("dividend divided too often", row(8, .25, 2, .001), 20.0, ("changed", "ok", "ok", "shares_changed")),
    ("capital reduction, updated at once", row(200, 10, 80, 8), .5, ("changed", "ok", "ok", "ok")),
    ("capital reduction, not updated", row(160, 5, 40, 4), .6,
     ("changed", "shares_changed", "shares_changed", "shares_changed")),
    ("bonus shares", row(80, 5, 40, 4), 1.3, ("changed", "shares_changed", "shares_changed", "shares_changed")),
    ("official count has one digit too many (3689 2026-05)", row(120, 5, 40, 4), 10.49, ("suspect", "ok", "ok", "ok")),
    ("official count lost a digit (4572 2025-09)", row(103, 5, 40, 4), .103, ("suspect", "ok", "ok", "ok")),
    ("earnings really doubled (8932)", row(110, 10.5, 42, 4), 1.0, ("ok", "ok", "ok", "ok")),
    ("dividend really rose tenfold (8932 2025-06)", row(100, 5, 40, 40), 1.0, ("ok", "ok", "ok", "ok")),
    ("very high but real yield", row(100, 60, 200, 65), 1.0, ("ok", "eps_moved_5x", "ok", "ok")),
    ("loss, no dividend", row(100, None, 40, 0.0), 1.0, ("ok", "no_value", "ok", "ok")),
    ("no dividend after a split", row(10, None, 40, 0.0), 10.0, ("changed", "no_value", "shares_changed", "ok")),
    ("no reference day", row(100, 5, 40, 4), None, ("unknown", "unknown", "unknown", "unknown")),
])
def test_status_of_each_ratio(name, now, ratio, expected):
    assert statuses(now, ratio) == expected


def test_shares_changed_without_a_reference_table_is_unknown_not_ok():
    assert statuses(BEFORE, 2.0, before=None) == ("changed", "unknown", "unknown", "unknown")
    assert statuses(BEFORE, 1.0, before=None) == ("ok", "ok", "ok", "ok")


@pytest.mark.parametrize("period,day", [
    ("115/1", date(2026, 3, 31)), ("115/2", date(2026, 6, 30)), ("99/4", date(2010, 12, 31)),
    (None, None), ("", None), ("115/5", None), ("115Q3", None),
])
def test_report_quarter_end(period, day):
    assert vs.report_quarter_end(period) == day


DAY, QUARTER_END = date(2026, 9, 4), date(2026, 6, 30)


def pe_row(price, per, pbr, yld, period="115/2"):
    return {"stock_name": "x", "close_price": price, "per": per, "pbr": pbr, "dividend_yield": yld,
            "dividend_year": "114", "financial_report_period": period}


@pytest.fixture
def official(monkeypatch):
    """Official day files by date; `asked` lists the dates read for shares."""
    asked = []

    def install(tables, shares, market="上櫃"):
        async def basic():
            return {"9999": {"market": market, "short_name": "測試", "paid_in_capital": 1000.0}}

        async def table(d):
            return tables.get(d, {})

        async def share_day(d):
            asked.append(d)
            if isinstance(shares.get(d), Exception):
                raise shares[d]
            return {"9999": {"issued_shares": shares[d]}} if d in shares else {}

        monkeypatch.setattr(vs, "load_basic_table", basic)
        for name in ("_fetch_tpex_pe_day", "_fetch_twse_bwibbu_day"):
            monkeypatch.setattr(vs, name, table)
        for name in ("_fetch_tpex_day", "_fetch_day"):
            monkeypatch.setattr(fo, name, share_day)
        return asked
    return install


def value(d=DAY):
    return asyncio.run(vs.get_company_valuation("9999", d))["constituent"]


@pytest.mark.parametrize("market", ["上市", "上櫃"])
def test_company_valuation_reports_the_split_and_keeps_official_values(official, market):
    official({DAY: {"9999": pe_row(10.0, 20.0, .25, 4.0)}, QUARTER_END: {"9999": pe_row(100.0, 20.0, 2.5, 4.0, "115/1")}},
             {DAY: 1000.0, QUARTER_END: 100.0}, market)
    c = value()
    assert (c["per"], c["pbr"], c["dividend_yield_pct"], c["estimated_shares"]) == (20.0, .25, 4.0, 1000.0)
    assert (c["basis_reference_date"], c["shares_change_ratio"]) == ("2026-06-30", 10.0)
    assert (c["shares_status"], c["per_basis_status"], c["pbr_basis_status"], c["dividend_yield_basis_status"]) == (
        "changed", "ok", "shares_changed", "ok")
    CompanyValuationConstituent(**c)


def test_quarter_end_on_a_holiday_uses_the_trading_day_before(official):
    friday = date(2026, 6, 26)
    asked = official({DAY: {"9999": pe_row(10.0, 20.0, 1.0, 4.0)}, friday: {"9999": pe_row(10.0, 20.0, 1.0, 4.0)}},
                     {DAY: 100.0, friday: 100.0})
    assert value()["basis_reference_date"] == "2026-06-26"
    assert max(d for d in asked if d != DAY) == QUARTER_END     # never a day after the quarter ended


def test_without_a_report_period_nothing_is_claimed_and_nothing_extra_is_read(official):
    asked = official({DAY: {"9999": pe_row(10.0, 20.0, 1.0, 4.0, None)}}, {DAY: 100.0})
    c = value()
    assert asked == [DAY]
    assert c["basis_reference_date"] is None and c["shares_change_ratio"] is None
    assert {c[k] for k in ("shares_status", "per_basis_status", "pbr_basis_status", "dividend_yield_basis_status")} == {"unknown"}


def test_company_listed_after_the_quarter_end_is_unknown(official, monkeypatch):
    official({DAY: {"9999": pe_row(10.0, 20.0, 1.0, 4.0)}, QUARTER_END: {"1111": pe_row(10.0, 20.0, 1.0, 4.0)}}, {DAY: 100.0})
    real = fo._fetch_tpex_day

    async def share_day(d):
        return {"1111": {"issued_shares": 5.0}} if d == QUARTER_END else await real(d)
    monkeypatch.setattr(fo, "_fetch_tpex_day", share_day)
    c = value()
    assert c["basis_reference_date"] == "2026-06-30" and c["shares_status"] == "unknown"


def test_failed_reference_download_is_an_error_not_unknown(official):
    """A stored "unknown" would be permanent, so a failed download must fail the request."""
    official({DAY: {"9999": pe_row(10.0, 20.0, 1.0, 4.0)}}, {DAY: 100.0, QUARTER_END: UpstreamFetchError("TPEx down")})
    with pytest.raises(UpstreamFetchError, match="TPEx down"):
        value()
    official({DAY: {"9999": pe_row(10.0, 20.0, 1.0, 4.0)}, QUARTER_END: None}, {DAY: 100.0, QUARTER_END: 100.0})
    with pytest.raises(UpstreamFetchError, match="2026-06-30"):
        value()
