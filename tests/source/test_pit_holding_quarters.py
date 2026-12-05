"""I045: financial holding companies (app/pit.py FINANCIAL_HOLDING_CODES) have 60-day Q1 / Q3 filing
deadlines (05-30, 11-29). The yfinance and FinMind financials paths used 45 days for everyone, so
2882 as_of 2026-11-14 already saw 2026Q3 (PIT audit K1 = 1)."""
import asyncio
from datetime import date

import app.service as svc

QUARTERS = ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]


def _rows(quarters):
    out = []
    for q in quarters:
        for t in ("EPS", "Revenue", "IncomeAfterTaxes", "OperatingIncome"):
            out.append({"date": q, "type": t, "value": 1.0 if t == "EPS" else 100.0})
    return out


def test_expected_quarter_for_holding_waits_until_11_29():
    assert svc._yf_expected_quarter(date(2026, 11, 14)) == "2026-09-30"
    assert svc._yf_expected_quarter(date(2026, 11, 14), holding=True) == "2026-06-30"
    assert svc._yf_expected_quarter(date(2026, 11, 28), holding=True) == "2026-06-30"
    assert svc._yf_expected_quarter(date(2026, 11, 29), holding=True) == "2026-09-30"
    assert svc._yf_expected_quarter(date(2026, 5, 29), holding=True) == "2025-12-31"
    assert svc._yf_expected_quarter(date(2026, 5, 30), holding=True) == "2026-03-31"
    # Q2 / Q4 deadlines are the same for holding companies
    assert svc._yf_expected_quarter(date(2026, 8, 31), holding=True) == "2026-06-30"
    assert svc._yf_expected_quarter(date(2026, 3, 31), holding=True) == "2025-12-31"


def test_is_quarter_before_holding():
    assert svc._is_quarter_before("2026-09-30", date(2026, 11, 14))
    assert not svc._is_quarter_before("2026-09-30", date(2026, 11, 14), holding=True)
    assert svc._is_quarter_before("2026-09-30", date(2026, 11, 29), holding=True)


def _query_yf(monkeypatch, stock_id, as_of):
    async def fake_basic(_):
        return {"market": "上市"}

    async def fake_fs(_sid, _market):
        return _rows(QUARTERS)

    monkeypatch.setattr(svc, "_get_basic", fake_basic)
    monkeypatch.setattr(svc, "get_financial_statements_yf", fake_fs)
    return asyncio.run(svc.query_financials_yfinance(stock_id, as_of))


def test_yfinance_2882_as_of_11_14_does_not_see_q3(monkeypatch):
    out = _query_yf(monkeypatch, "2882", "2026-11-14")
    assert out["expected_quarter"] == "2026-06-30"
    assert out["eps"]["latest_quarter_date"] == "2026-06-30"
    assert out["net_income"]["latest_quarter_date"] == "2026-06-30"
    assert out["eps"]["ttm_quarters"][0] == "2026-06-30"


def test_yfinance_2882_as_of_11_29_sees_q3(monkeypatch):
    out = _query_yf(monkeypatch, "2882", "2026-11-29")
    assert out["expected_quarter"] == "2026-09-30" and out["found"] is True
    assert out["eps"]["latest_quarter_date"] == "2026-09-30"


def test_yfinance_non_holding_unchanged(monkeypatch):
    out = _query_yf(monkeypatch, "2330", "2026-11-14")
    assert out["expected_quarter"] == "2026-09-30" and out["found"] is True
    assert out["eps"]["latest_quarter_date"] == "2026-09-30"


def test_finmind_ttm_holding_excludes_q3_before_deadline():
    qmap = svc._build_quarter_map(_rows(QUARTERS))
    _, quarters = svc._ttm_value(qmap, date(2026, 11, 14), "EPS", holding=True)
    assert quarters[0] == "2026-06-30"
    _, latest = svc._latest_quarter_value(qmap, date(2026, 11, 14), "EPS", holding=True)
    assert latest == "2026-06-30"
    _, quarters = svc._ttm_value(qmap, date(2026, 11, 14), "EPS")
    assert quarters[0] == "2026-09-30"
