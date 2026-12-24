"""Tests for `app.mops_financial_analysis`.

覆蓋：
  * `_parse_float` — 千分位 / 空白 / N/A / 全形破折 / 不適用
  * `parse_t51sb02_html` — 21 欄完整列 / 標頭略過 / 金融業空欄 / 欄位不足略過
  * `get_annual_financial_analysis` — sii found / otc fallback / not_listed /
    no_market_data / stock_id trim

公司、代號與數字都是虛構的（MOPS 的內容不放進 repo）。
"""
from __future__ import annotations

import asyncio
import functools
import gzip
import json
from pathlib import Path
from typing import Any

import pytest

import app.mops_annual_statements as mas
import app.mops_financial_analysis as mfa
from app.mops_financial_analysis import (
    _parse_float,
    parse_t51sb02_html,
)


# =============================================================================
# _parse_float
# =============================================================================

class TestParseFloat:
    def test_normal_number(self):
        assert _parse_float("12.34") == 12.34

    def test_negative_number(self):
        assert _parse_float("-5.67") == -5.67

    def test_comma_number(self):
        assert _parse_float("1,234.56") == 1234.56

    def test_empty_returns_none(self):
        assert _parse_float("") is None

    def test_whitespace_returns_none(self):
        assert _parse_float("   ") is None

    def test_full_width_space(self):
        assert _parse_float("\u30001.5") == 1.5

    def test_dash_returns_none(self):
        assert _parse_float("-") is None

    def test_double_dash_returns_none(self):
        assert _parse_float("--") is None

    def test_full_width_dash_returns_none(self):
        assert _parse_float("－") is None

    def test_em_dash_returns_none(self):
        assert _parse_float("—") is None

    def test_na_returns_none(self):
        assert _parse_float("N/A") is None

    def test_not_applicable_returns_none(self):
        assert _parse_float("不適用") is None

    def test_none_input(self):
        assert _parse_float(None) is None

    def test_garbage_returns_none(self):
        assert _parse_float("abc") is None

    def test_zero(self):
        assert _parse_float("0") == 0.0


# =============================================================================
# parse_t51sb02_html
# =============================================================================

def _row_html(*cells: str) -> str:
    tds = "".join(f"<td>{c}</td>" for c in cells)
    return f"<tr>{tds}</tr>"


def _table_html(rows: list[str]) -> str:
    body = "".join(rows)
    return f'<html><body><table class="hasBorder">{body}</table></body></html>'


class TestParseT51sb02Html:
    def test_empty_html_returns_empty_dict(self):
        assert parse_t51sb02_html("") == {}

    def test_no_hasborder_table_returns_empty_dict(self):
        html = "<html><body><table><tr><td>0001</td></tr></table></body></html>"
        assert parse_t51sb02_html(html) == {}

    def test_full_row_parses(self):
        cells = [
            "0001", "虛構甲",
            "31.25", "42.50", "210.40", "160.30", "1050.5",
            "10.20", "35.78", "7.30", "50.00",
            "1.70", "0.55",
            "12.35", "18.45", "95.60", "21.70",
            "11.40",
            "88.10", "1050.5", "14.25",
        ]
        html = _table_html([_row_html(*cells)])
        result = parse_t51sb02_html(html)
        assert "0001" in result
        row = result["0001"]
        assert row["stock_id"] == "0001"
        assert row["company_name"] == "虛構甲"
        assert row["debt_ratio"] == 31.25
        assert row["current_ratio"] == 210.40
        assert row["quick_ratio"] == 160.30
        assert row["interest_coverage"] == 1050.5
        assert row["ar_turnover"] == 10.20
        assert row["avg_collection_days"] == 35.78
        assert row["inventory_turnover"] == 7.30
        assert row["fixed_asset_turnover"] == 1.70
        assert row["total_asset_turnover"] == 0.55
        assert row["roa"] == 12.35
        assert row["roe"] == 18.45
        assert row["net_profit_margin"] == 21.70
        assert row["eps"] == 11.40
        assert row["cash_reinvestment_ratio"] == 14.25

    def test_skips_header_row_with_nondigit_stock_id(self):
        header = _row_html(
            "公司代號", "公司名稱",
            *["負債比率"] * 19,
        )
        cells = ["0001", "虛構甲"] + ["1.0"] * 19
        html = _table_html([header, _row_html(*cells)])
        result = parse_t51sb02_html(html)
        assert list(result.keys()) == ["0001"]

    def test_skips_rows_with_too_few_columns(self):
        short = _row_html("0001", "虛構甲", "1.0")  # 只有 3 欄
        cells = ["0003", "虛構丙"] + ["2.0"] * 19
        html = _table_html([short, _row_html(*cells)])
        result = parse_t51sb02_html(html)
        assert "0001" not in result
        assert "0003" in result

    def test_financial_industry_na_columns_become_none(self):
        """金融業 current_ratio / quick_ratio / inventory_turnover 常為空白"""
        cells = [
            "0013", "虛構金",
            "91.20",  # debt_ratio
            "47.10",  # lt_fund_to_ppe_ratio
            "",       # current_ratio (金融業空白)
            "",       # quick_ratio (金融業空白)
            "N/A",    # interest_coverage
            "1.5",    # ar_turnover
            "240.0",  # avg_collection_days
            "－",     # inventory_turnover (全形破折)
            "不適用", # avg_sales_days
            "5.6",    # fixed_asset_turnover
            "0.05",   # total_asset_turnover
            "0.85",   # roa
            "7.4",    # roe
            "125.0",  # pretax_profit_to_capital_ratio
            "12.5",   # net_profit_margin
            "2.6",    # eps
            "10.5",   # cash_flow_ratio
            "80.0",   # cash_flow_adequacy_ratio
            "5.2",    # cash_reinvestment_ratio
        ]
        html = _table_html([_row_html(*cells)])
        result = parse_t51sb02_html(html)
        assert "0013" in result
        row = result["0013"]
        assert row["debt_ratio"] == 91.20
        assert row["current_ratio"] is None
        assert row["quick_ratio"] is None
        assert row["interest_coverage"] is None
        assert row["inventory_turnover"] is None
        assert row["avg_sales_days"] is None
        assert row["roe"] == 7.4
        assert row["eps"] == 2.6

    def test_multiple_rows(self):
        r1 = _row_html("0001", "虛構甲", *["1.0"] * 19)
        r2 = _row_html("0002", "虛構乙", *["2.0"] * 19)
        r3 = _row_html("0003", "虛構丙", *["3.0"] * 19)
        html = _table_html([r1, r2, r3])
        result = parse_t51sb02_html(html)
        assert set(result.keys()) == {"0001", "0002", "0003"}
        assert result["0002"]["roa"] == 2.0
        assert result["0003"]["roe"] == 3.0

    def test_comma_number_in_interest_coverage(self):
        cells = ["0001", "虛構甲", "1.0", "1.0", "1.0", "1.0",
                 "1,234.56"] + ["1.0"] * 14
        html = _table_html([_row_html(*cells)])
        result = parse_t51sb02_html(html)
        assert result["0001"]["interest_coverage"] == 1234.56


# =============================================================================
# get_annual_financial_analysis (async, monkeypatched fetcher)
# =============================================================================

def _make_row(stock_id: str, name: str, **overrides: Any) -> dict:
    row: dict[str, Any] = {"stock_id": stock_id, "company_name": name}
    for c in mfa._COLUMNS[2:]:
        row[c] = 1.0
    row.update(overrides)
    return row


class _PatchedFetchers:
    """monkeypatch `_fetch_mops_t51sb02`、基本資料表與查核財報下載。"""

    @pytest.fixture(autouse=True)
    def _patch_fetcher(self, monkeypatch, tmp_path):
        """設 cache dir 為 tmp，避免污染真實 /tmp/valuation_cache"""
        monkeypatch.setattr(mfa, "CACHE_ROOT", tmp_path / "mops_t51sb02")

        self._sii_payloads: dict[int, dict] = {}
        self._otc_payloads: dict[int, dict] = {}

        async def _fake_fetch(market: str, year_tw: int) -> dict:
            if market == "sii":
                return self._sii_payloads.get(year_tw, {})
            if market == "otc":
                return self._otc_payloads.get(year_tw, {})
            return {}

        monkeypatch.setattr(mfa, "_fetch_mops_t51sb02", _fake_fetch)

        self._basic: dict[str, dict] = {}

        async def _fake_basic() -> dict:
            return self._basic

        monkeypatch.setattr(mfa, "load_basic_table", _fake_basic)

        # 查核財報（I041、I046）：預設 MOPS 有回應但沒有這家公司 → audited_status="not_filed"
        self._statements: dict[tuple[str, str, int], Any] = {}

        async def _fake_summary(kind: str, market: str, year_tw: int):
            return self._statements.get((kind, market, year_tw), {})

        monkeypatch.setattr(mas, "fetch_summary", _fake_summary)

class TestGetAnnualFinancialAnalysis(_PatchedFetchers):
    """monkeypatch `_fetch_mops_t51sb02` 測所有 branch。"""

    @pytest.mark.asyncio
    async def test_found_on_sii(self):
        self._sii_payloads[112] = {
            "0001": _make_row("0001", "虛構甲", roe=18.45, eps=11.40),
        }
        result = await mfa.get_annual_financial_analysis("0001", 2023)
        assert result["found"] is True
        assert result["year"] == 2023
        assert result["stock_id"] == "0001"
        assert result["reason"] is None
        assert result["data"]["market"] == "sii"
        assert result["data"]["stock_id"] == "0001"
        assert result["data"]["company_name"] == "虛構甲"
        assert result["data"]["roe"] == 18.45
        assert result["data"]["eps"] == 11.40

    @pytest.mark.asyncio
    async def test_fallback_to_otc(self):
        """sii 找不到 → 試 otc"""
        self._sii_payloads[112] = {"0001": _make_row("0001", "虛構甲")}
        self._otc_payloads[112] = {
            "0004": _make_row("0004", "虛構丁", roe=15.5),
        }
        result = await mfa.get_annual_financial_analysis("0004", 2023)
        assert result["found"] is True
        assert result["data"]["market"] == "otc"
        assert result["data"]["roe"] == 15.5

    @pytest.mark.asyncio
    async def test_stock_id_not_listed_in_either_market(self):
        self._sii_payloads[112] = {"0001": _make_row("0001", "虛構甲")}
        self._otc_payloads[112] = {"0004": _make_row("0004", "虛構丁")}
        result = await mfa.get_annual_financial_analysis("9999", 2023)
        assert result["found"] is False
        assert result["reason"] == "stock_id_not_listed"
        assert result["data"] is None
        assert result["stock_id"] == "9999"

    @pytest.mark.asyncio
    async def test_no_market_data_when_both_empty(self):
        """sii 與 otc 都空 payload → no_market_data"""
        # 不塞任何 year_tw=112 payload
        result = await mfa.get_annual_financial_analysis("0001", 2023)
        assert result["found"] is False
        assert result["reason"] == "no_market_data"
        assert result["data"] is None

    @pytest.mark.asyncio
    async def test_stock_id_trimmed(self):
        self._sii_payloads[112] = {"0001": _make_row("0001", "虛構甲")}
        result = await mfa.get_annual_financial_analysis("  0001  ", 2023)
        assert result["found"] is True
        assert result["stock_id"] == "0001"

    @pytest.mark.asyncio
    async def test_year_conversion_western_to_minguo(self):
        """西元 2023 → 民國 112"""
        self._sii_payloads[112] = {"0001": _make_row("0001", "虛構甲")}
        result = await mfa.get_annual_financial_analysis("0001", 2023)
        assert result["found"] is True
        # 民國 111 = 西元 2022，不該找得到
        self._sii_payloads[111] = {"0002": _make_row("0002", "虛構乙")}
        result_2022 = await mfa.get_annual_financial_analysis("0002", 2022)
        assert result_2022["found"] is True
        assert result_2022["year"] == 2022

    @pytest.mark.asyncio
    async def test_source_field_present(self):
        self._sii_payloads[112] = {"0001": _make_row("0001", "虛構甲")}
        result = await mfa.get_annual_financial_analysis("0001", 2023)
        assert "MOPS t51sb02" in result["source"]

    @pytest.mark.asyncio
    async def test_all_data_fields_present_in_response(self):
        """完整資料列時 data dict 有所有 19 個數值欄位"""
        self._sii_payloads[112] = {
            "0001": _make_row(
                "0001", "虛構甲",
                debt_ratio=31.25, current_ratio=210.40,
                roa=12.35, roe=18.45, eps=11.40,
            ),
        }
        result = await mfa.get_annual_financial_analysis("0001", 2023)
        assert result["found"] is True
        data = result["data"]
        for col in mfa._NUMERIC_COLUMNS:
            assert col in data, f"missing column {col}"

    @pytest.mark.asyncio
    async def test_sii_hit_does_not_query_otc(self):
        """sii 找到就不要再打 otc（減少上游 request）"""
        self._sii_payloads[112] = {"0001": _make_row("0001", "虛構甲")}
        # otc 塞不同 payload 用來偵測有沒有被呼叫
        otc_called = {"count": 0}
        original_fetch = mfa._fetch_mops_t51sb02

        async def _counting_fetch(market: str, year_tw: int) -> dict:
            if market == "otc":
                otc_called["count"] += 1
            return await original_fetch(market, year_tw)

        mfa._fetch_mops_t51sb02 = _counting_fetch  # type: ignore[assignment]
        try:
            await mfa.get_annual_financial_analysis("0001", 2023)
        finally:
            mfa._fetch_mops_t51sb02 = original_fetch  # type: ignore[assignment]
        assert otc_called["count"] == 0


    @pytest.mark.asyncio
    async def test_otc_listed_stock_queries_otc_first(self):
        """上櫃股先打 otc，不白打整個 sii 市場（CI 冷 cache 時多一次全市場下載會逾時）"""
        self._basic["0005"] = {"market": "上櫃"}
        self._otc_payloads[101] = {"0005": _make_row("0005", "測試")}
        calls: list[str] = []
        original_fetch = mfa._fetch_mops_t51sb02

        async def _recording_fetch(market: str, year_tw: int) -> dict:
            calls.append(market)
            return await original_fetch(market, year_tw)

        mfa._fetch_mops_t51sb02 = _recording_fetch  # type: ignore[assignment]
        try:
            result = await mfa.get_annual_financial_analysis("0005", 2012)
        finally:
            mfa._fetch_mops_t51sb02 = original_fetch  # type: ignore[assignment]
        assert result["found"] is True
        assert result["data"]["market"] == "otc"
        assert calls == ["otc"]

    @pytest.mark.asyncio
    async def test_otc_listed_stock_falls_back_to_sii(self):
        """目前上櫃、但該年度當時在上市的公司仍找得到"""
        self._basic["0005"] = {"market": "上櫃"}
        self._sii_payloads[101] = {"0005": _make_row("0005", "測試")}
        result = await mfa.get_annual_financial_analysis("0005", 2012)
        assert result["found"] is True
        assert result["data"]["market"] == "sii"

    @pytest.mark.asyncio
    async def test_slow_upstream_returns_upstream_timeout(self, monkeypatch):
        async def _slow_fetch(market: str, year_tw: int) -> dict:
            await asyncio.sleep(5)
            return {}

        monkeypatch.setattr(mfa, "_fetch_mops_t51sb02", _slow_fetch)
        monkeypatch.setattr(
            mfa, "run_within_budget",
            functools.partial(mfa.run_within_budget, budget_s=0.05),
        )
        result = await mfa.get_annual_financial_analysis("0001", 2023)
        assert result["found"] is False
        assert result["reason"] == "upstream_timeout"


# =============================================================================
# 磁碟 cache 行為
# =============================================================================

class TestCacheRoundTrip:
    def test_cache_write_then_read(self, monkeypatch, tmp_path):
        monkeypatch.setattr(mfa, "CACHE_ROOT", tmp_path / "mops_t51sb02")
        payload = {
            "0001": {"stock_id": "0001", "company_name": "虛構甲", "roe": 18.45},
        }
        mfa._cache_write("sii", 112, payload)
        cached = mfa._cache_read("sii", 112)
        assert cached == payload

    def test_cache_read_missing_returns_none(self, monkeypatch, tmp_path):
        monkeypatch.setattr(mfa, "CACHE_ROOT", tmp_path / "mops_t51sb02")
        assert mfa._cache_read("sii", 999) is None

    def test_cache_read_corrupt_returns_none_and_removes(
        self, monkeypatch, tmp_path
    ):
        monkeypatch.setattr(mfa, "CACHE_ROOT", tmp_path / "mops_t51sb02")
        # 直接寫壞掉的 gzip
        p = mfa._cache_path("sii", 111)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"not a gzip file")
        assert mfa._cache_read("sii", 111) is None
        assert not p.exists()


# =============================================================================
# 自填值與查核值並列（I041、I046）
# =============================================================================

class TestAuditedColumns(_PatchedFetchers):
    """t51sb02 自填值原樣回傳；查核財報重算值放 `_audited`，不一致列在 audited_mismatch_fields。"""

    def _statements_for(self, stk: str, market: str, year_tw: int, income: dict, balance: dict, balance_prev: dict):
        self._statements[("income", market, year_tw)] = {stk: income}
        self._statements[("balance", market, year_tw)] = {stk: balance}
        self._statements[("balance", market, year_tw - 1)] = {stk: balance_prev}

    @pytest.mark.asyncio
    async def test_filed_diluted_eps_is_kept_and_flagged(self):
        """I041：t51sb02 的 EPS 7.90 填的是稀釋 EPS；損益表基本 EPS 是 8.25。"""
        self._sii_payloads[114] = {"0011": _make_row(
            "0011", "虛構科技", debt_ratio=55.17, current_ratio=124.48, roe=9.96,
            pretax_profit_to_capital_ratio=102.44, net_profit_margin=6.64, eps=7.90)}
        self._statements_for(
            "0011", "sii", 114,
            {"revenue": 512_345_678, "pretax_income": 42_000_000, "net_income": 34_000_000,
             "parent_net_income": 33_000_000, "eps_basic": 8.25},
            {"total_assets": 803_000_000, "total_liabilities": 443_000_000, "current_assets": 300_000_000,
             "current_liabilities": 241_000_000, "share_capital": 41_000_000, "total_equity": 360_000_000},
            {"total_equity": 322_500_000},
        )
        result = await mfa.get_annual_financial_analysis("0011", 2025)
        data = result["data"]
        assert result["found"] is True
        assert data["eps"] == 7.90  # 自填值不改
        assert data["eps_audited"] == 8.25
        assert data["eps_matches_audited"] is False
        assert data["audited_mismatch_fields"] == ["eps"]
        assert data["roe_audited"] == 9.96 and data["debt_ratio_audited"] == 55.17
        assert data["audited_status"] == "ok"
        assert data["audited_inputs"]["net_income"] == 34_000_000
        assert "未經查核" in result["source"]

    @pytest.mark.asyncio
    async def test_ratios_100x_too_small_are_flagged(self):
        """I046：自填的比率全部小 100 倍（負債比 0.52，財報 52.08）。"""
        self._otc_payloads[114] = {"0012": _make_row(
            "0012", "虛構軟體", debt_ratio=0.52, current_ratio=3.06, roe=0.17,
            pretax_profit_to_capital_ratio=0.88, net_profit_margin=0.20, eps=6.15)}
        self._basic["0012"] = {"market": "上櫃"}
        self._statements_for(
            "0012", "otc", 114,
            {"revenue": 900_000, "pretax_income": 210_000, "net_income": 180_000, "eps_basic": 6.15},
            {"total_assets": 2_400_000, "total_liabilities": 1_250_000, "current_assets": 1_100_000,
             "current_liabilities": 360_000, "share_capital": 240_000, "total_equity": 1_150_000},
            {"total_equity": 1_010_000},
        )
        data = (await mfa.get_annual_financial_analysis("0012", 2025))["data"]
        assert data["debt_ratio"] == 0.52
        assert data["debt_ratio_audited"] == 52.08
        assert data["current_ratio_audited"] == 305.56
        assert data["audited_mismatch_fields"] == [
            "debt_ratio", "current_ratio", "roe", "pretax_profit_to_capital_ratio", "net_profit_margin"]
        assert data["eps_matches_audited"] is True

    @pytest.mark.asyncio
    async def test_statement_download_failure_is_upstream_error_not_blank_audited(self):
        """查核財報下載失敗時整筆回 upstream_error（502，會重試），不回一筆 _audited 空白的資料。"""
        self._sii_payloads[114] = {"0001": _make_row("0001", "虛構甲")}
        self._statements[("income", "sii", 114)] = None
        result = await mfa.get_annual_financial_analysis("0001", 2025)
        assert result["found"] is False
        assert result["reason"] == "upstream_error"
        assert result["data"] is None

    @pytest.mark.asyncio
    async def test_company_missing_from_statements_is_not_filed(self):
        self._sii_payloads[114] = {"0001": _make_row("0001", "虛構甲", eps=10.0)}
        data = (await mfa.get_annual_financial_analysis("0001", 2025))["data"]
        assert data["audited_status"] == "not_filed"
        assert data["eps_audited"] is None
        assert data["eps_matches_audited"] is None
        assert data["audited_mismatch_fields"] == []
        assert data["eps"] == 10.0
