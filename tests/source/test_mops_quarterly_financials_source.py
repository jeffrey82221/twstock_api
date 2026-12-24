"""app/mops_quarterly_financials.py — parsers, single-quarter differencing, filing deadlines, failure rules.

Every company, code and number is made up (MOPS content is not kept in the repo): 0001 general company,
0082 financial holding company, 0081 financial company that is not a holding company."""
import asyncio
from datetime import date

import httpx
import pytest

import app.mops_quarterly_financials as mqf
from app import pit


@pytest.fixture(autouse=True)
def _made_up_holding_company(monkeypatch):
    monkeypatch.setattr(pit, "FINANCIAL_HOLDING_CODES", frozenset({"0082"}))


def _table(headers, values):
    head = "".join(f"<th>{value}</th>" for value in headers)
    cells = "".join(f"<td>{value}</td>" for value in values)
    return f'<table class="hasBorder"><tr>{head}</tr><tr>{cells}</tr></table>'


def test_parse_operating_analysis_html():
    headers = ["公司代號", "公司名稱", "營業收入", "毛利率", "營業利益率", "稅前純益率", "稅後純益率"]
    html = _table(headers, ["0001", "虛構甲", "1,000.50", "51.25", "40.10", "41.20", "33.30"])
    assert mqf.parse_operating_analysis_html(html)["0001"]["gross_margin_pct"] == 51.25


def test_parse_income_statement_html_extracts_eps():
    headers = ["公司代號", "公司名稱"] + [f"欄位{i}" for i in range(27)] + ["基本每股盈餘（元）"]
    values = ["0001", "虛構甲"] + ["--"] * 27 + ["12.34"]
    assert mqf.parse_income_statement_html(_table(headers, values))["0001"]["eps"] == 12.34


def test_period_is_latest_quarter_already_public():
    # Point-in-time (I002): Q1 2024 is due 05-15, so on 05-10 the latest public quarter is 2023 Q4.
    assert mqf._period_for(date(2024, 5, 10)) == (112, 4, date(2023, 12, 31))
    assert mqf._period_for(date(2024, 5, 15)) == (113, 1, date(2024, 3, 31))


def test_period_rejects_before_first_quarter_is_public():
    assert mqf.QUARTERLY_MIN_DATE == date(2013, 5, 15)
    with pytest.raises(ValueError):
        mqf._period_for(date(2013, 5, 14))


def test_previous_period_crosses_year_boundary():
    assert mqf._previous_period(113, 1) == (112, 4, date(2023, 12, 31))


def test_get_quarterly_financials_uses_market_and_combines_sources(monkeypatch):
    async def fake_basic():
        return {"0001": {"market": "上市"}}

    async def fake_fetch(kind, market, year_tw, quarter):
        if kind == "operating":
            return {"0001": {"stock_id": "0001", "company_name": "虛構甲", "gross_margin_pct": 51.0}}
        return {"0001": {"eps": 12.34}}

    monkeypatch.setattr(mqf, "load_basic_table", fake_basic)
    monkeypatch.setattr(mqf, "_fetch", fake_fetch)
    result = asyncio.run(mqf.get_quarterly_financials(" 0001 ", date(2024, 5, 15)))
    assert result["found"] is True
    assert result["data_date"] == "2024-03-31"
    assert result["available_date"] == "2024-05-15"
    assert result["data"]["eps"] == 12.34


def test_due_quarter_missing_from_mops_is_not_yet_published_not_previous_quarter(monkeypatch):
    """I019: Q2 2024 was due 08-14; on 08-20 MOPS has no Q2 row for the company. Answering with
    Q1 (the old fallback) froze a duplicate quarter into pop."""
    async def fake_basic():
        return {"0001": {"market": "上市"}}

    async def fake_fetch(kind, market, year_tw, quarter):
        if quarter == 2:
            return {}
        if kind == "operating":
            return {"0001": {"stock_id": "0001", "company_name": "虛構甲", "gross_margin_pct": 50.0}}
        return {"0001": {"eps": 10.0}}

    monkeypatch.setattr(mqf, "load_basic_table", fake_basic)
    monkeypatch.setattr(mqf, "_fetch", fake_fetch)
    result = asyncio.run(mqf.get_quarterly_financials("0001", date(2024, 8, 20)))
    assert result["found"] is False and result["reason"] == "not_yet_published"
    assert (result["fiscal_year"], result["quarter"]) == (2024, 2)
    assert result["latest_filed_quarter"] == {"fiscal_year": 2024, "quarter": 1}

def _patch_basic(monkeypatch, market="上市"):
    async def fake_basic():
        return {"0001": {"market": market}}

    monkeypatch.setattr(mqf, "load_basic_table", fake_basic)


def test_get_quarterly_financials_caps_lookback(monkeypatch):
    """An unfiled / absent stock must not walk back to 2013 (two full-market
    MOPS downloads per quarter)."""
    _patch_basic(monkeypatch)
    calls = []

    async def fake_fetch(kind, market, year_tw, quarter):
        calls.append((kind, year_tw, quarter))
        return {}

    monkeypatch.setattr(mqf, "_fetch", fake_fetch)
    result = asyncio.run(mqf.get_quarterly_financials("0001", date(2024, 5, 10)))
    assert result["found"] is False
    assert result["reason"] == "not_found"
    assert len({(y, q) for _, y, q in calls}) == mqf.MAX_LOOKBACK_QUARTERS


def test_get_quarterly_financials_stops_on_upstream_failure(monkeypatch):
    """A failed download (`None`) is not "stock absent": stop instead of
    scanning further back."""
    _patch_basic(monkeypatch)
    calls = []

    async def fake_fetch(kind, market, year_tw, quarter):
        calls.append((year_tw, quarter))
        return None

    monkeypatch.setattr(mqf, "_fetch", fake_fetch)
    result = asyncio.run(mqf.get_quarterly_financials("0001", date(2024, 5, 15)))
    assert result["found"] is False
    assert result["reason"] == "upstream_error"
    assert set(calls) == {(113, 1)}


def test_get_quarterly_financials_times_out_within_budget(monkeypatch):
    import functools

    _patch_basic(monkeypatch)

    async def slow_fetch(kind, market, year_tw, quarter):
        await asyncio.sleep(5)
        return {}

    monkeypatch.setattr(mqf, "_fetch", slow_fetch)
    monkeypatch.setattr(mqf, "run_within_budget", functools.partial(mqf.run_within_budget, budget_s=0.05))
    result = asyncio.run(mqf.get_quarterly_financials("0001", date(2024, 5, 15)))
    assert result["found"] is False
    assert result["reason"] == "upstream_timeout"
    assert result["data_date"] == "2024-03-31"


def test_fetch_failure_returns_none_and_is_not_cached(monkeypatch, tmp_path):
    monkeypatch.setattr(mqf, "CACHE_ROOT", tmp_path)

    class _FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, *args, **kwargs):
            raise httpx.ConnectTimeout("boom")

    monkeypatch.setattr(httpx, "AsyncClient", _FailingClient)
    assert asyncio.run(mqf._fetch("operating", "sii", 113, 1)) is None
    assert not list(tmp_path.rglob("*.gz"))


# --- I001: MOPS tables are year-to-date; `data` must be the single quarter ---

def _ytd(rev, gm, eps):
    return {"stock_id": "0001", "company_name": "虛構甲", "revenue_millions": rev, "gross_margin_pct": gm,
            "operating_margin_pct": gm, "pretax_margin_pct": gm, "net_margin_pct": gm, "eps": eps}


def test_single_quarter_differences_amounts_and_ratios():
    # Q1 YTD 1,000.25 / 5.05; H1 YTD 2,250.75 / 11.30.
    q2 = mqf.single_quarter(_ytd(2250.75, 62.4, 11.3), _ytd(1000.25, 60.15, 5.05))
    assert q2["revenue_millions"] == 1250.5
    assert q2["eps"] == 6.25
    # Gross profit H1 - Q1 over Q2 revenue, not the YTD ratio.
    expected = round((62.4 * 2250.75 - 60.15 * 1000.25) / 1250.5, 2)
    assert q2["gross_margin_pct"] == expected
    assert q2["gross_margin_pct"] != 62.4


def test_single_quarter_is_null_when_previous_quarter_missing():
    q = mqf.single_quarter(_ytd(2250.75, 62.4, 11.3), None)
    assert q["revenue_millions"] is None and q["eps"] is None and q["gross_margin_pct"] is None


def _fake_tables(tables):
    async def fake_fetch(kind, market, year_tw, quarter):
        return tables.get((kind, quarter), {})
    return fake_fetch


def test_q4_returns_single_quarter_and_full_year_ytd(monkeypatch):
    _patch_basic(monkeypatch)
    tables = {
        ("operating", 4): {"0001": _ytd(4600.8, 61.2, None)},
        ("income", 4): {"0001": {"eps": 23.4}},
        ("operating", 3): {"0001": _ytd(3400.35, 60.5, None)},
        ("income", 3): {"0001": {"eps": 17.15}},
    }
    monkeypatch.setattr(mqf, "_fetch", _fake_tables(tables))
    result = asyncio.run(mqf.get_quarterly_financials("0001", date(2026, 3, 31)))
    assert (result["fiscal_year"], result["quarter"]) == (2025, 4)
    assert result["available_date"] == "2026-03-31"
    assert result["data_ytd"]["eps"] == 23.4          # full year, as MOPS reports it
    assert result["data"]["eps"] == round(23.4 - 17.15, 2)
    assert result["data"]["revenue_millions"] == round(4600.8 - 3400.35, 2)


def test_q1_data_equals_ytd_without_extra_fetch(monkeypatch):
    _patch_basic(monkeypatch)
    calls = []
    tables = {("operating", 1): {"0001": _ytd(1000.25, 60.15, None)}, ("income", 1): {"0001": {"eps": 5.05}}}

    async def fake_fetch(kind, market, year_tw, quarter):
        calls.append(quarter)
        return tables.get((kind, quarter), {})

    monkeypatch.setattr(mqf, "_fetch", fake_fetch)
    result = asyncio.run(mqf.get_quarterly_financials("0001", date(2026, 5, 20)))
    assert result["data"] == result["data_ytd"]
    assert set(calls) == {1}


def test_previous_quarter_download_failure_is_upstream_error(monkeypatch):
    _patch_basic(monkeypatch)

    async def fake_fetch(kind, market, year_tw, quarter):
        if quarter == 1:
            return None
        return {"0001": _ytd(2250.75, 62.4, None)} if kind == "operating" else {"0001": {"eps": 11.3}}

    monkeypatch.setattr(mqf, "_fetch", fake_fetch)
    result = asyncio.run(mqf.get_quarterly_financials("0001", date(2026, 8, 20)))
    assert result["found"] is False and result["reason"] == "upstream_error"


# --- I009: financial companies are only in t163sb04 (EPS), not t163sb06 ---

def test_financial_company_found_with_eps_only(monkeypatch):
    async def fake_basic():
        return {"0082": {"market": "上市"}}

    tables = {
        ("operating", 3): {"0001": _ytd(3400.35, 60.5, None)},   # 0082 absent
        ("income", 3): {"0082": {"stock_id": "0082", "company_name": "虛構金控", "eps": 6.3}},
        ("operating", 2): {},
        ("income", 2): {"0082": {"stock_id": "0082", "company_name": "虛構金控", "eps": 4.1}},
    }
    monkeypatch.setattr(mqf, "load_basic_table", fake_basic)
    monkeypatch.setattr(mqf, "_fetch", _fake_tables(tables))
    result = asyncio.run(mqf.get_quarterly_financials("0082", date(2025, 11, 29)))   # 金控 Q3 due 11-29 (I019)
    assert result["found"] is True
    assert result["company_name"] == "虛構金控"
    assert result["data"]["eps"] == 2.2
    assert result["data"]["revenue_millions"] is None and result["data"]["gross_margin_pct"] is None


# --- I002: point-in-time -- never return a quarter before its filing deadline ---

def _two_quarters(code="0001", op=True):
    ytd_q1, ytd_q2 = _ytd(100.0, 50.0, None), _ytd(220.0, 50.0, None)
    return {
        ("operating", 1): {code: ytd_q1} if op else {},
        ("income", 1): {code: {"stock_id": code, "eps": 1.0}},
        ("operating", 2): {code: ytd_q2} if op else {},
        ("income", 2): {code: {"stock_id": code, "eps": 2.5}},
    }


def test_quarter_filed_in_mops_but_not_yet_due_is_not_returned(monkeypatch):
    # MOPS today has Q2 2025, but on 2025-08-13 Q2 was not yet due (08-14): return Q1.
    _patch_basic(monkeypatch)
    monkeypatch.setattr(mqf, "_fetch", _fake_tables(_two_quarters()))
    result = asyncio.run(mqf.get_quarterly_financials("0001", date(2025, 8, 13)))
    assert (result["quarter"], result["available_date"]) == (1, "2025-05-15")


def test_general_company_q2_public_on_aug_14(monkeypatch):
    _patch_basic(monkeypatch)
    monkeypatch.setattr(mqf, "_fetch", _fake_tables(_two_quarters()))
    result = asyncio.run(mqf.get_quarterly_financials("0001", date(2025, 8, 14)))
    assert (result["quarter"], result["available_date"]) == (2, "2025-08-14")
    assert result["data"]["eps"] == 1.5


def test_financial_company_q2_waits_for_aug_31(monkeypatch):
    async def fake_basic():
        return {"0082": {"market": "上市"}}

    monkeypatch.setattr(mqf, "load_basic_table", fake_basic)
    monkeypatch.setattr(mqf, "_fetch", _fake_tables(_two_quarters("0082", op=False)))
    early = asyncio.run(mqf.get_quarterly_financials("0082", date(2025, 8, 20)))
    assert (early["quarter"], early["available_date"]) == (1, "2025-05-30")      # 金控 Q1: 60 days (I019)
    due = asyncio.run(mqf.get_quarterly_financials("0082", date(2025, 8, 31)))
    assert (due["quarter"], due["available_date"]) == (2, "2025-08-31")


# --- I019: financial holding companies file Q1 / Q3 within 60 days; late filers are not replaced ---

def _q2_q3(code, q3=True):
    t = {
        ("operating", 2): {}, ("income", 2): {code: {"stock_id": code, "company_name": "x", "eps": 4.1}},
        ("operating", 1): {}, ("income", 1): {code: {"stock_id": code, "company_name": "x", "eps": 1.8}},
        ("operating", 3): {"0001": _ytd(1.0, 1.0, None)},
        ("income", 3): {code: {"stock_id": code, "company_name": "x", "eps": 6.3}} if q3 else {"0001": {"eps": 1.0}},
    }
    return t


def test_holding_company_q3_not_due_on_nov_14(monkeypatch):
    async def fake_basic():
        return {"0082": {"market": "上市"}}

    monkeypatch.setattr(mqf, "load_basic_table", fake_basic)
    monkeypatch.setattr(mqf, "_fetch", _fake_tables(_q2_q3("0082")))
    nov14 = asyncio.run(mqf.get_quarterly_financials("0082", date(2026, 11, 14)))
    assert (nov14["found"], nov14["quarter"], nov14["available_date"]) == (True, 2, "2026-08-31")
    nov29 = asyncio.run(mqf.get_quarterly_financials("0082", date(2026, 11, 29)))
    assert (nov29["quarter"], nov29["available_date"]) == (3, "2026-11-29")


def test_holding_company_late_q3_is_not_yet_published(monkeypatch):
    async def fake_basic():
        return {"0082": {"market": "上市"}}

    monkeypatch.setattr(mqf, "load_basic_table", fake_basic)
    monkeypatch.setattr(mqf, "_fetch", _fake_tables(_q2_q3("0082", q3=False)))
    r = asyncio.run(mqf.get_quarterly_financials("0082", date(2026, 11, 30)))
    assert (r["found"], r["reason"], r["quarter"]) == (False, "not_yet_published", 3)


def test_non_holding_financial_keeps_45_day_q3(monkeypatch):
    async def fake_basic():
        return {"0081": {"market": "上市"}}

    monkeypatch.setattr(mqf, "load_basic_table", fake_basic)
    monkeypatch.setattr(mqf, "_fetch", _fake_tables(_q2_q3("0081")))
    r = asyncio.run(mqf.get_quarterly_financials("0081", date(2026, 11, 14)))
    assert (r["quarter"], r["available_date"]) == (3, "2026-11-14")


def test_quarter_saved_before_late_filers_expires_but_settled_quarter_does_not(tmp_path):
    import os
    import time
    path = tmp_path / "t.json.gz"
    path.write_bytes(b"x")

    def saved_on(day):
        stamp = time.mktime(day.timetuple())
        os.utime(path, (stamp, stamp))

    saved_on(date(2024, 11, 20))
    assert mqf._cache_stale(path, 113, 3) is True      # 2024Q3 saved a week after the deadline
    saved_on(date(2025, 4, 1))
    assert mqf._cache_stale(path, 113, 3) is False     # saved more than 180 days after the quarter: kept for good
    os.utime(path, None)
    assert mqf._cache_stale(path, 189, 3) is False     # not settled, but a fresh download
