from __future__ import annotations

import asyncio
import functools

import app.service as service


def test_query_revenue_twse_times_out_within_budget(monkeypatch):
    """Cold MOPS t21sc03 fan-out (up to 26 pages) must not exceed the budget
    that keeps the API below Postgres's 45s http.timeout_msec (PR #80 CI)."""

    async def fake_basic(stock_id):
        return {"market": "上市"}

    async def slow_t187ap05(market_code):
        await asyncio.sleep(5)
        return []

    monkeypatch.setattr(service, "_get_basic", fake_basic)
    monkeypatch.setattr(service, "get_twse_monthly_revenue_all", slow_t187ap05)
    monkeypatch.setattr(
        service, "run_within_budget", functools.partial(service.run_within_budget, budget_s=0.05)
    )

    result = asyncio.run(service.query_revenue_twse("2330", "2010-01-01"))
    assert result["found"] is False
    assert result["reason"] == "upstream_timeout"
    assert result["as_of"] == "2010-01-01"


# --- I002: point-in-time -- a month counts only from its filing deadline (10th of next month) ---

def _patch_revenue(monkeypatch, months):
    """months: {(year, month): revenue_in_yuan}; MOPS history honours the base month like the real one."""
    import calendar
    calls = {}

    async def fake_basic(stock_id):
        return {"market": "上市"}

    async def no_t187ap05(market_code):
        return []

    async def fake_history(stock_id, market_code, as_of_year, as_of_month, months=26):
        calls["base"] = (as_of_year, as_of_month)
        rows, y, m = [], as_of_year, as_of_month - 1
        for _ in range(months):
            if m == 0:
                y, m = y - 1, 12
            if (y, m) in months_data:
                rows.append({"date": f"{y:04d}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}",
                             "revenue_year": y, "revenue_month": m, "revenue": months_data[(y, m)]})
            m -= 1
        return rows

    months_data = months
    import app.sources as sources
    monkeypatch.setattr(service, "_get_basic", fake_basic)
    monkeypatch.setattr(service, "get_twse_monthly_revenue_all", no_t187ap05)
    monkeypatch.setattr(sources, "get_mops_revenue_history", fake_history)
    return calls


def test_revenue_twse_hides_month_before_its_deadline(monkeypatch):
    calls = _patch_revenue(monkeypatch, {(2026, 9): 300, (2026, 10): 400})
    result = asyncio.run(service.query_revenue_twse("2330", "2026-11-01"))
    assert result["latest_month_label"] == "2026/09"      # October revenue is due 11-10
    assert result["data_date"] == "2026-09-30"
    assert result["available_date"] == "2026-10-10"
    assert calls["base"] == (2026, 10)                   # history starts at September


def test_revenue_twse_shows_month_on_its_deadline(monkeypatch):
    _patch_revenue(monkeypatch, {(2026, 9): 300, (2026, 10): 400})
    result = asyncio.run(service.query_revenue_twse("2330", "2026-11-10"))
    assert result["latest_month_label"] == "2026/10"
    assert result["available_date"] == "2026-11-10"


def test_mops_revenue_parser_accepts_pre_2013_ten_column_rows():
    """Pre-IFRS t21sc03 pages (2010-01..2012-12) have 10 columns (no 備註); requiring 11
    turned every one of them into "no revenue"."""
    from app.sources import _parse_mops_revenue_html

    def page(cells_per_row):
        rows = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in cells_per_row)
        return f"<html><table>{rows}</table></html>"

    old = ["1103", "嘉泥", "112,508", "94,668", "84,001", "18.84", "33.93", "1,284,176", "877,339", "46.37"]
    new = ["1103", "嘉泥", "288,455", "不適用", "355,452", "不適用", "-18.84", "288,455", "355,452", "-18.84", "-"]
    assert _parse_mops_revenue_html(page([old]))["1103"]["當月營收"] == "112,508"
    assert _parse_mops_revenue_html(page([old]))["1103"]["備註"] == ""
    assert _parse_mops_revenue_html(page([new]))["1103"]["備註"] == "-"


# --- I027: TTM must use 12 consecutive months / 4 consecutive quarters; a gap must not pull in an older period ---

def _months_back(y, m, n):
    out = []
    for _ in range(n):
        out.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


def test_revenue_twse_ttm_none_when_a_month_is_missing(monkeypatch):
    months = {k: 100 for k in _months_back(2026, 10, 26)}
    del months[(2026, 9)]                       # I023: the truncated MOPS page lost September
    _patch_revenue(monkeypatch, months)
    result = asyncio.run(service.query_revenue_twse("2308", "2026-11-10"))
    assert result["latest_month_label"] == "2026/10"
    assert result["ttm_value"] is None          # was 2025/10–2026/10 minus 2026/09 before the fix
    assert result["ttm_yoy_pct"] is None


def test_revenue_twse_ttm_present_when_months_are_consecutive(monkeypatch):
    _patch_revenue(monkeypatch, {k: 100 for k in _months_back(2026, 10, 26)})
    result = asyncio.run(service.query_revenue_twse("2308", "2026-11-10"))
    assert result["ttm_value"] == 1200
    assert result["ttm_yoy_pct"] == 0


def test_quarterly_ttm_requires_four_consecutive_quarters():
    from datetime import date
    gap = {"2000-09-30": {"eps": 1}, "2000-06-30": {"eps": 1}, "1999-12-31": {"eps": 1}, "1999-09-30": {"eps": 1}}
    value, quarters = service._ttm_value(gap, date(2001, 1, 1), "eps")
    assert value is None and len(quarters) == 4        # I027: 2000Q1 missing → no TTM
    ok = {"2000-09-30": {"eps": 1}, "2000-06-30": {"eps": 1}, "2000-03-31": {"eps": 1}, "1999-12-31": {"eps": 1}}
    assert service._ttm_value(ok, date(2001, 1, 1), "eps")[0] == 4


def test_finmind_revenue_ttm_none_when_a_month_is_missing(monkeypatch):
    """I027: the FinMind monthly-revenue path had the same eligible[:12] pattern."""
    import calendar

    def rows(skip=()):
        out = []
        for y, m in _months_back(2026, 10, 26):
            if (y, m) in skip:
                continue
            out.append({"date": f"{y:04d}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}",
                        "revenue_year": y, "revenue_month": m, "revenue": 100})
        return out

    async def gapped(stock_id, start, end):
        return rows(skip={(2026, 9)})

    async def full(stock_id, start, end):
        return rows()

    monkeypatch.setattr(service, "get_month_revenue", gapped)
    result = asyncio.run(service.query_revenue("2330", "2026-11-10"))
    assert result["ttm_value"] is None and result["ttm_yoy_pct"] is None

    async def gap_in_prior_year(stock_id, start, end):
        return rows(skip={(2025, 3)})

    monkeypatch.setattr(service, "get_month_revenue", gap_in_prior_year)
    result = asyncio.run(service.query_revenue("2330", "2026-11-10"))
    assert result["ttm_value"] == 1200 and result["ttm_yoy_pct"] is None

    monkeypatch.setattr(service, "get_month_revenue", full)
    result = asyncio.run(service.query_revenue("2330", "2026-11-10"))
    assert result["ttm_value"] == 1200 and result["ttm_yoy_pct"] == 0
