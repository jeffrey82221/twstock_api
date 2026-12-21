"""I039: Yahoo dropped the "Basic EPS" row for Taiwan stocks (2026-12-01..05), so every yfinance
EPS / EPS TTM became NULL. Quarters without Basic EPS now fall back to
`Ticker.earnings_history.epsActual` (latest 4 quarters, Q4 included)."""
from __future__ import annotations

import asyncio
import sys
import types
from datetime import date

import pandas as pd
import pytest

import app.service as svc
import app.yfinance_source as yfs

QUARTERS = ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"]


def _quarterly(rows: dict[str, list]) -> pd.DataFrame:
    return pd.DataFrame(rows, index=pd.to_datetime(QUARTERS)).T


# 2026-12-05 shape of 2330.TW: no EPS row at all
QF_NO_EPS = _quarterly({
    "Net Income": [452.3e9, 398.3e9, 361.6e9, 374.7e9, 325.3e9],
    "Operating Income": [500e9, 450e9, 420e9, 430e9, 380e9],
    "Total Revenue": [990e9, 930e9, 840e9, 870e9, 760e9],
})
# 2026-12-05 2330.TW earnings_history (verbatim epsActual)
EH_2330 = pd.DataFrame(
    {"epsActual": [19.50, 22.08, 27.25, 29.43], "epsEstimate": [18.15, 20.96, 24.23, 28.45]},
    index=pd.Index(pd.to_datetime(["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]), name="quarter"),
)


class FakeTicker:
    def __init__(self, qf, eh=None, eh_error=None):
        self.quarterly_financials = qf
        self._eh, self._eh_error = eh, eh_error

    @property
    def earnings_history(self):
        if self._eh_error:
            raise self._eh_error
        return self._eh


def _use(monkeypatch, ticker):
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=lambda sym: ticker))


def _eps(rows):
    return {r["date"]: r["value"] for r in rows if r["type"] == "EPS"}


def test_missing_basic_eps_falls_back_to_earnings_history(monkeypatch):
    _use(monkeypatch, FakeTicker(QF_NO_EPS, EH_2330))
    rows = yfs._fetch_yfinance_sync("2330.TW")
    assert _eps(rows) == {"2025-12-31": 19.50, "2026-03-31": 22.08, "2026-06-30": 27.25, "2026-09-30": 29.43}
    assert {r["type"] for r in rows} == {"EPS", "IncomeAfterTaxes", "OperatingIncome", "Revenue"}


def test_basic_eps_wins_and_fallback_only_fills_gaps(monkeypatch):
    # Before 2026-12: Basic EPS present except Q4 (I016). Fallback fills only 2025-12-31.
    qf = _quarterly({
        "Basic EPS": [29.40, 27.20, 22.00, float("nan"), 17.40],
        "Net Income": [1.0] * 5,
    })
    _use(monkeypatch, FakeTicker(qf, EH_2330))
    eps = _eps(yfs._fetch_yfinance_sync("2330.TW"))
    assert eps["2026-09-30"] == 29.40 and eps["2026-03-31"] == 22.00     # Basic EPS kept
    assert eps["2025-12-31"] == 19.50                                     # gap filled
    assert eps["2025-09-30"] == 17.40


def test_no_earnings_history_leaves_eps_missing(monkeypatch):
    _use(monkeypatch, FakeTicker(QF_NO_EPS, None))
    rows = yfs._fetch_yfinance_sync("2330.TW")
    assert _eps(rows) == {} and len(rows) == 15


def test_earnings_history_error_records_source_error_and_keeps_other_rows(monkeypatch):
    recorded = []
    monkeypatch.setattr(yfs, "_record_source_error", recorded.append)
    _use(monkeypatch, FakeTicker(QF_NO_EPS, eh_error=RuntimeError("Too Many Requests")))
    rows = yfs._fetch_yfinance_sync("2330.TW")
    assert _eps(rows) == {} and len(rows) == 15
    assert len(recorded) == 1 and "earnings_history" in recorded[0].url


def test_query_financials_yfinance_found_again_with_fallback(monkeypatch):
    """End to end: as_of 2026-11-27 (expected quarter 2026Q3) -> EPS TTM from the 4 fallback quarters."""
    _use(monkeypatch, FakeTicker(QF_NO_EPS, EH_2330))
    yfs._yf_cache.clear()

    async def fake_basic(stock_id):
        return {"market": "上市"}

    monkeypatch.setattr(svc, "_get_basic", fake_basic)
    out = asyncio.run(svc.query_financials_yfinance("2330", "2026-11-27"))
    assert out["found"] is True and out["reason"] is None
    assert out["eps"]["ttm"] == pytest.approx(98.26) and repr(out["eps"]["ttm"]) == "98.26"
    assert out["eps"]["latest_quarter_value"] == 29.43
    assert out["eps"]["latest_quarter_date"] == "2026-09-30"
    yfs._yf_cache.clear()


# I059：Yahoo 2026-12 把台股營收列「Total Revenue」改名成「Operating Revenue」
QF_OPERATING_REVENUE = _quarterly({
    "Net Income": [77.5e9, 60.0e9, 49.9e9, 45.2e9, 57.7e9],
    "Operating Income": [115.4e9, 94.8e9, 75.6e9, 85.6e9, 70.5e9],
    "Operating Revenue": [3015.6e9, 2525.9e9, 2119.5e9, 2606.4e9, 2058.9e9],
})


def _revenue(rows):
    return {r["date"]: r["value"] for r in rows if r["type"] == "Revenue"}


def test_operating_revenue_label_is_used_when_total_revenue_missing(monkeypatch):
    _use(monkeypatch, FakeTicker(QF_OPERATING_REVENUE, EH_2330))
    rows = yfs._fetch_yfinance_sync("2317.TW")
    assert _revenue(rows) == dict(zip(QUARTERS, [3015.6e9, 2525.9e9, 2119.5e9, 2606.4e9, 2058.9e9]))


def test_total_revenue_wins_when_both_labels_exist(monkeypatch):
    both = _quarterly({
        "Total Revenue": [990e9, 930e9, 840e9, 870e9, 760e9],
        "Operating Revenue": [1.0, 1.0, 1.0, 1.0, 1.0],
    })
    _use(monkeypatch, FakeTicker(both, EH_2330))
    assert _revenue(yfs._fetch_yfinance_sync("2330.TW"))["2026-09-30"] == 990e9
