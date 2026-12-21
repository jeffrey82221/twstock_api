"""app.valuation_source 純函式單元測試。

不依賴實網、不依賴 company_basic_info；用假 payload 直接驗證：
    1. TWSE payload parser 欄位對映
    2. 反推每股淨值 / 每股純益 / 每股股利公式
    3. 全市場加總 + 市值加權 PER / PBR / 殖利率
    4. 缺值 / 異常值排除規則
    5. 日期序列 helper

跑法（sandbox）：
    cd /path/to/twstock_api
    python -m pytest tests/source/test_valuation_source.py -v
"""
from __future__ import annotations

import asyncio
from datetime import date

import pytest

import app.foreign_ownership_source as fo
import app.valuation_source as vs
from app.valuation_source import (
    PAR_VALUE,
    _parse_bwibbu_payload,
    _parse_float,
    aggregate_market_summary,
    build_constituent_row,
    derive_per_share,
    iter_month_dates,
)


# =============================================================================
# _parse_float
# =============================================================================

class TestParseFloat:
    @pytest.mark.parametrize("raw,expected", [
        ("15.78", 15.78),
        ("1,234.56", 1234.56),
        (" 20.5 ", 20.5),
        (20.5, 20.5),
        (None, None),
        ("", None),
        ("-", None),
        ("--", None),
        ("N/A", None),
        ("abc", None),
    ])
    def test_parse_float(self, raw, expected):
        assert _parse_float(raw) == expected


# =============================================================================
# _parse_bwibbu_payload
# =============================================================================

class TestParseBwibbuPayload:
    """BWIBBU_d fields 順序：
    [代號, 名稱, 收盤價, 殖利率(%), 股利年度, 本益比, 股價淨值比, 財報年/季]
    """

    def test_parses_valid_payload(self):
        payload = {
            "stat": "OK",
            "data": [
                ["2330", "台積電", "1180.00", "1.36", 113, "24.03", "6.14", "114/1"],
                ["1101", "台泥", "24.15", "4.14", 113, "19.02", "0.73", "114/1"],
            ],
        }
        out = _parse_bwibbu_payload(payload)
        assert set(out.keys()) == {"2330", "1101"}
        r = out["2330"]
        assert r["stock_name"] == "台積電"
        assert r["close_price"] == 1180.0
        assert r["dividend_yield"] == 1.36
        assert r["dividend_year"] == "113"
        assert r["per"] == 24.03
        assert r["pbr"] == 6.14
        assert r["financial_report_period"] == "114/1"

    def test_empty_payload_returns_empty_dict(self):
        # 非交易日 TWSE 回 stat != OK
        assert _parse_bwibbu_payload({"stat": "very error", "data": []}) == {}
        assert _parse_bwibbu_payload({}) == {}
        assert _parse_bwibbu_payload({"stat": "OK"}) == {}

    def test_skips_malformed_rows(self):
        payload = {
            "stat": "OK",
            "data": [
                ["2330", "台積電", "1180", "1.36", 113, "24.03", "6.14", "114/1"],
                ["", "", "", "", "", "", "", ""],  # 空代號被略
                ["1101", "台泥"],  # 欄位不足被略
            ],
        }
        assert set(_parse_bwibbu_payload(payload).keys()) == {"2330"}

    def test_handles_missing_ratios(self):
        payload = {
            "stat": "OK",
            "data": [
                ["9999", "假想虧損股", "10.00", "0.00", 113, "-", "0.85", "114/1"],
            ],
        }
        r = _parse_bwibbu_payload(payload)["9999"]
        assert r["close_price"] == 10.0
        assert r["per"] is None
        assert r["dividend_yield"] == 0.0
        assert r["pbr"] == 0.85


# =============================================================================
# derive_per_share
# =============================================================================

class TestDerivePerShare:
    def test_full_valid(self):
        # close=100, PER=20, PBR=2, yield=3%
        # EPS = 100/20 = 5, BVPS = 100/2 = 50, DPS = 100*3/100 = 3
        r = derive_per_share(100.0, 20.0, 2.0, 3.0)
        assert r["eps"] == pytest.approx(5.0)
        assert r["bvps"] == pytest.approx(50.0)
        assert r["dps"] == pytest.approx(3.0)

    def test_zero_yield_is_valid(self):
        # yield=0 表示不配息但仍算入市值加權殖利率分母 → DPS=0 有效
        r = derive_per_share(100.0, 20.0, 2.0, 0.0)
        assert r["dps"] == 0.0

    def test_negative_per_excluded(self):
        r = derive_per_share(100.0, -5.0, 2.0, 1.0)
        assert r["eps"] is None  # PER<=0 不成立
        assert r["bvps"] == pytest.approx(50.0)

    def test_zero_pbr_excluded(self):
        r = derive_per_share(100.0, 20.0, 0.0, 1.0)
        assert r["bvps"] is None
        assert r["eps"] == pytest.approx(5.0)

    def test_missing_close_excludes_all(self):
        assert derive_per_share(None, 20.0, 2.0, 3.0) == {"eps": None, "bvps": None, "dps": None}
        assert derive_per_share(0.0, 20.0, 2.0, 3.0) == {"eps": None, "bvps": None, "dps": None}

    def test_missing_per_pbr_yield(self):
        r = derive_per_share(100.0, None, None, None)
        assert r == {"eps": None, "bvps": None, "dps": None}


# =============================================================================
# aggregate_market_summary
# =============================================================================

class TestAggregateMarketSummary:
    """假資料驗證公式：
       * A 全欄位有效，PER=10, PBR=2, yield=5%, close=100, 資本額=1000元 → 100股
       * B 缺 PER (虧損)，PBR=1.5, yield=0, close=50, 資本額=500元 → 50股
       * C 缺 paid_in_capital → 完全排除
       * D 缺 close → 完全排除

       手算：
         A: shares=100, mv=100*100=10000, eps=100/10=10, bvps=100/2=50, dps=100*5/100=5
            → contribute per=+10000/1000=10, pbr=+10000/5000=2, yield=+500/10000=5%
         B: shares=50,  mv=50*50=2500,    eps=None,     bvps=50/1.5=33.33, dps=0
            → PER 分子分母皆 skip；PBR 分子 +2500, 分母 +50*33.33=1666.67；yield 分子 +0, 分母 +2500
    """

    @pytest.fixture
    def fixture_payload(self):
        return {
            "A": {"close_price": 100.0, "per": 10.0, "pbr": 2.0, "dividend_yield": 5.0, "stock_name": "A股"},
            "B": {"close_price": 50.0, "per": None, "pbr": 1.5, "dividend_yield": 0.0, "stock_name": "B股"},
            "C": {"close_price": 30.0, "per": 15.0, "pbr": 1.0, "dividend_yield": 2.0, "stock_name": "C股"},
            "D": {"close_price": None, "per": 20.0, "pbr": 2.0, "dividend_yield": 1.0, "stock_name": "D股"},
        }

    @pytest.fixture
    def fixture_basic(self):
        return {
            "A": {"paid_in_capital": 1000, "short_name": "A公司"},
            "B": {"paid_in_capital": 500, "short_name": "B公司"},
            # C 沒有 paid_in_capital → excluded_no_shares
            "D": {"paid_in_capital": 400, "short_name": "D公司"},
        }

    def test_counts(self, fixture_payload, fixture_basic):
        agg = aggregate_market_summary(fixture_payload, fixture_basic, sample_size=10)
        assert agg["total_rows"] == 4
        assert agg["constituent_count"] == 2  # 只 A + B
        assert agg["excluded_count"] == 2
        assert agg["excluded_no_price"] == 1  # D
        assert agg["excluded_no_shares"] == 1  # C
        assert agg["per_included"] == 1  # 只 A
        assert agg["pbr_included"] == 2  # A + B
        assert agg["yield_included"] == 2  # A + B

    def test_totals(self, fixture_payload, fixture_basic):
        # shares_A = 1000 / PAR_VALUE
        # shares_B = 500 / PAR_VALUE
        shares_A = 1000 / PAR_VALUE
        shares_B = 500 / PAR_VALUE
        mv_A = 100.0 * shares_A
        mv_B = 50.0 * shares_B

        agg = aggregate_market_summary(fixture_payload, fixture_basic)

        assert agg["total_market_cap"] == pytest.approx(mv_A + mv_B)
        assert agg["total_market_cap_per_basis"] == pytest.approx(mv_A)  # 只 A
        assert agg["total_market_cap_pbr_basis"] == pytest.approx(mv_A + mv_B)
        assert agg["total_market_cap_yield_basis"] == pytest.approx(mv_A + mv_B)

        # 純益：只 A: EPS=10, shares=100 → 1000
        assert agg["total_net_income"] == pytest.approx(10.0 * shares_A)
        # 淨值：A: BVPS=50 * 100 = 5000; B: BVPS=50/1.5 * 50 = 1666.67
        expected_bv = 50.0 * shares_A + (50.0 / 1.5) * shares_B
        assert agg["total_book_value"] == pytest.approx(expected_bv)
        # 股利：A: DPS=5 * 100 = 500; B: DPS=0 * 50 = 0
        assert agg["total_cash_dividend"] == pytest.approx(5.0 * shares_A)

    def test_ratios(self, fixture_payload, fixture_basic):
        agg = aggregate_market_summary(fixture_payload, fixture_basic)
        # PER = 10000 / 1000 = 10
        assert agg["market_per"] == pytest.approx(10.0)
        # PBR = 12500 / (5000 + 1666.67) = 12500 / 6666.67 ≈ 1.875
        assert agg["market_pbr"] == pytest.approx(12500 / (50.0 * 100 + (50.0 / 1.5) * 50))
        # yield = 500 / 12500 * 100 = 4.0%
        assert agg["market_dividend_yield_pct"] == pytest.approx(500.0 / 12500.0 * 100.0)

    def test_sample_size_limit(self, fixture_payload, fixture_basic):
        agg = aggregate_market_summary(fixture_payload, fixture_basic, sample_size=1)
        assert len(agg["sample_constituents"]) == 1

    def test_sample_zero(self, fixture_payload, fixture_basic):
        agg = aggregate_market_summary(fixture_payload, fixture_basic, sample_size=0)
        assert agg["sample_constituents"] == []

    def test_all_excluded_returns_none_ratios(self):
        # 全部無 close/shares → 分母全 0 → ratios 為 None
        payload = {"X": {"close_price": None, "per": 10.0, "pbr": 2.0, "dividend_yield": 3.0}}
        agg = aggregate_market_summary(payload, {}, sample_size=5)
        assert agg["market_per"] is None
        assert agg["market_pbr"] is None
        assert agg["market_dividend_yield_pct"] is None
        assert agg["constituent_count"] == 0

    def test_stock_name_prefers_basic_short_name(self, fixture_payload, fixture_basic):
        agg = aggregate_market_summary(fixture_payload, fixture_basic, sample_size=10)
        names = {c["stk_code"]: c["stock_name"] for c in agg["sample_constituents"]}
        assert names["A"] == "A公司"  # 用 basic 而非 payload 的 "A股"


# =============================================================================
# iter_month_dates
# =============================================================================

class TestIterMonthDates:
    def test_february_leap_year(self):
        dates = list(iter_month_dates(2024, 2))
        assert dates[0] == date(2024, 2, 1)
        assert dates[-1] == date(2024, 2, 29)  # 2024 閏年
        assert len(dates) == 29

    def test_january(self):
        dates = list(iter_month_dates(2025, 1))
        assert len(dates) == 31
        assert dates[0] == date(2025, 1, 1)
        assert dates[-1] == date(2025, 1, 31)

    def test_invalid_month(self):
        with pytest.raises(ValueError):
            list(iter_month_dates(2025, 13))

    def test_invalid_year(self):
        with pytest.raises(ValueError):
            list(iter_month_dates(1999, 1))


# =============================================================================
# build_constituent_row（單股共用建構）
# =============================================================================

class TestBuildConstituentRow:
    def _basic(self, pic=10_000_000_000, name="台積電"):
        return {"paid_in_capital": pic, "short_name": name}

    def _row(self, close=1180.0, per=27.5, pbr=6.8, yld=1.4, name=None):
        return {
            "close_price": close, "per": per, "pbr": pbr,
            "dividend_yield": yld,
            **({"stock_name": name} if name else {}),
        }

    def test_full_valid(self):
        c, r = build_constituent_row("2330", self._row(), self._basic())
        assert r is None
        assert c is not None
        assert c["stk_code"] == "2330"
        assert c["stock_name"] == "台積電"
        assert c["close_price"] == 1180.0
        assert c["estimated_shares"] == 10_000_000_000 / PAR_VALUE
        assert c["market_cap"] == pytest.approx(1180.0 * 10_000_000_000 / PAR_VALUE)
        assert c["eps_ttm"] == pytest.approx(1180.0 / 27.5)
        assert c["bvps"] == pytest.approx(1180.0 / 6.8)
        assert c["dps"] == pytest.approx(1180.0 * 1.4 / 100.0)
        assert c["included_in_per"] is True
        assert c["included_in_pbr"] is True
        assert c["included_in_yield"] is True

    def test_missing_price(self):
        c, r = build_constituent_row("2330", self._row(close=None), self._basic())
        assert c is None
        assert r == "no_price"

    def test_zero_price(self):
        c, r = build_constituent_row("2330", self._row(close=0), self._basic())
        assert c is None
        assert r == "no_price"

    def test_missing_shares(self):
        c, r = build_constituent_row("2330", self._row(), {"paid_in_capital": None})
        assert c is None
        assert r == "no_shares"

    def test_missing_basic_entry_entirely(self):
        c, r = build_constituent_row("2330", self._row(), None)
        assert c is None
        assert r == "no_shares"

    def test_partial_ratios_flags(self):
        # PER 缺（虧損公司）→ EPS None、included_in_per False，PBR/yield 仍 True
        c, r = build_constituent_row("9999", self._row(per=None), self._basic(name="虧損股"))
        assert r is None
        assert c["eps_ttm"] is None
        assert c["included_in_per"] is False
        assert c["included_in_pbr"] is True
        assert c["included_in_yield"] is True

    def test_name_fallback_to_payload(self):
        c, r = build_constituent_row(
            "2330",
            self._row(name="TSMC-payload"),
            {"paid_in_capital": 10_000_000_000, "short_name": ""},
        )
        assert r is None
        assert c["stock_name"] == "TSMC-payload"

    def test_zero_yield_still_included(self):
        c, r = build_constituent_row("1234", self._row(yld=0.0), self._basic(name="無配息"))
        assert r is None
        assert c["dps"] == 0.0
        assert c["included_in_yield"] is True


# =============================================================================
# get_company_valuation（by-company 對外主函式）
# =============================================================================

class TestGetCompanyValuation:
    """用 monkeypatch stub 上游 fetcher 與 basic loader，測所有 branch。"""

    D = date(2025, 8, 1)

    _fake_payload = {
        "2330": {
            "stk_code": "2330",
            "stock_name": "台積電",
            "close_price": 1180.0,
            "per": 27.5, "pbr": 6.8,
            "dividend_yield": 1.4,
        },
        "1101": {
            "stk_code": "1101",
            "stock_name": "台泥",
            "close_price": 24.15,
            "per": 19.02, "pbr": 0.73,
            "dividend_yield": 4.14,
        },
        "9999": {
            "stk_code": "9999",
            "stock_name": "虧損股",
            "close_price": 12.0,
            "per": None,        # 虧損
            "pbr": 1.2,
            "dividend_yield": 0.0,
        },
        "1234": {
            "stk_code": "1234",
            "stock_name": "缺價股",
            "close_price": None,
            "per": 10.0, "pbr": 1.0, "dividend_yield": 3.0,
        },
    }

    _fake_basic = {
        "2330": {"paid_in_capital": 259_303_804_580, "short_name": "台積電"},
        "1101": {"paid_in_capital": 77_231_817_420, "short_name": "台泥"},
        "9999": {"paid_in_capital": 5_000_000_000, "short_name": "虧損股"},
        "1234": {"paid_in_capital": 1_000_000_000, "short_name": "缺價股"},
        "5555": {"paid_in_capital": None, "short_name": "缺股數股"},
    }

    @pytest.fixture(autouse=True)
    def _patch(self, monkeypatch):
        async def _fake_fetch(d):
            return dict(self._fake_payload)

        async def _fake_basic_loader():
            return dict(self._fake_basic)

        async def _fake_qfiis(d):
            # 當天的發行股數日檔（I050）：與 paid_in_capital / 10 相同，舊斷言不受影響
            return {k: {"issued_shares": v["paid_in_capital"] / 10}
                    for k, v in self._fake_basic.items() if v["paid_in_capital"]}

        monkeypatch.setattr(vs, "_fetch_twse_bwibbu_day", _fake_fetch)
        monkeypatch.setattr(vs, "load_basic_table", _fake_basic_loader)
        monkeypatch.setattr(fo, "_fetch_day", _fake_qfiis)

    @pytest.mark.asyncio
    async def test_found_full(self):
        r = await vs.get_company_valuation("2330", self.D)
        assert r["found"] is True
        assert r["stock_id"] == "2330"
        assert r["reason"] is None
        assert r["date"] == "2025-08-01"
        assert r["calculation_method"].startswith("estimated_market_cap_weighted")
        c = r["constituent"]
        assert c["stk_code"] == "2330"
        assert c["stock_name"] == "台積電"
        assert c["close_price"] == 1180.0
        assert c["eps_ttm"] == pytest.approx(1180.0 / 27.5)
        assert c["included_in_per"] is True

    @pytest.mark.asyncio
    async def test_stock_id_trimmed(self):
        r = await vs.get_company_valuation("  2330  ", self.D)
        assert r["found"] is True
        assert r["stock_id"] == "2330"

    @pytest.mark.asyncio
    async def test_empty_stock_id(self):
        r = await vs.get_company_valuation("   ", self.D)
        assert r["found"] is False
        assert r["reason"] == "stock_id_not_listed"
        assert r["constituent"] is None

    @pytest.mark.asyncio
    async def test_stock_id_not_listed(self):
        r = await vs.get_company_valuation("0000", self.D)
        assert r["found"] is False
        assert r["reason"] == "stock_id_not_listed"
        assert r["constituent"] is None

    @pytest.mark.asyncio
    async def test_no_market_data(self, monkeypatch):
        async def _empty(d):
            return {}
        monkeypatch.setattr(vs, "_fetch_twse_bwibbu_day", _empty)
        r = await vs.get_company_valuation("2330", self.D)
        assert r["found"] is False
        assert r["reason"] == "no_market_data"
        assert r["constituent"] is None

    @pytest.mark.asyncio
    async def test_no_price_reason(self):
        r = await vs.get_company_valuation("1234", self.D)
        assert r["found"] is False
        assert r["reason"] == "no_price"
        assert r["constituent"] is None

    @pytest.mark.asyncio
    async def test_no_shares_reason(self):
        # 5555 在 basic 有但 paid_in_capital=None，且不在 payload → 先 not_listed
        # 這裡改用 9999 但把它的 basic 拿掉來測 no_shares
        r = await vs.get_company_valuation("5555", self.D)
        # 5555 不在 payload
        assert r["found"] is False
        assert r["reason"] == "stock_id_not_listed"

    @pytest.mark.asyncio
    async def test_no_shares_when_basic_missing_pic(self, monkeypatch):
        # 讓 payload 有這檔但 basic pic=None
        payload = dict(self._fake_payload)
        payload["8888"] = {
            "stk_code": "8888", "stock_name": "PIC 缺股",
            "close_price": 50.0, "per": 10.0, "pbr": 1.5, "dividend_yield": 2.0,
        }
        basic = dict(self._fake_basic)
        basic["8888"] = {"paid_in_capital": None, "short_name": "PIC 缺股"}

        async def _fake_fetch(d):
            return payload

        async def _fake_basic_loader():
            return basic

        monkeypatch.setattr(vs, "_fetch_twse_bwibbu_day", _fake_fetch)
        monkeypatch.setattr(vs, "load_basic_table", _fake_basic_loader)

        r = await vs.get_company_valuation("8888", self.D)
        assert r["found"] is False
        assert r["reason"] == "no_shares"

    @pytest.mark.asyncio
    async def test_partial_ratios_still_found(self):
        # 9999 虧損但 close/shares 齊 → found=True，included_in_per=False
        r = await vs.get_company_valuation("9999", self.D)
        assert r["found"] is True
        c = r["constituent"]
        assert c["eps_ttm"] is None
        assert c["included_in_per"] is False
        assert c["included_in_pbr"] is True
        assert c["included_in_yield"] is True  # yield=0 也計入

    @pytest.mark.asyncio
    async def test_constituent_matches_market_sample(self):
        """同一天同一檔：by-company 的 constituent 與 by-market sample 對應 row 完全一致。"""
        by_company = await vs.get_company_valuation("2330", self.D)
        # aggregate 用同一份 payload / basic
        agg = aggregate_market_summary(self._fake_payload, self._fake_basic, sample_size=50)
        matched = [c for c in agg["sample_constituents"] if c["stk_code"] == "2330"]
        assert len(matched) == 1
        m = matched[0]
        c = by_company["constituent"]
        # 檢查關鍵欄位一致
        for k in ("close_price", "per", "pbr", "dividend_yield_pct",
                  "estimated_shares", "market_cap", "eps_ttm", "bvps", "dps",
                  "included_in_per", "included_in_pbr", "included_in_yield"):
            assert c[k] == m[k], f"mismatch on {k}"


# =============================================================================
# 回溯最近交易日（_fetch_latest_trading_day + by-company / by-market）
# =============================================================================

class TestLatestTradingDayFallback:
    """查詢日為週末 / 休市日時回溯最近交易日；上游失敗時立即停止回溯。"""

    FRIDAY = date(2026, 9, 4)
    SATURDAY = date(2026, 9, 5)
    MONDAY = date(2026, 9, 7)

    _payload = {
        "2330": {"stock_name": "台積電", "close_price": 1000.0,
                 "per": 25.0, "pbr": 8.0, "dividend_yield": 1.0},
    }
    _basic = {"2330": {"paid_in_capital": 259_303_804_580, "short_name": "台積電"}}

    def _patch_days(self, monkeypatch, days: dict):
        """days: date -> payload（dict 或 None 代表上游失敗）；未列出的日期回 {}（非交易日）。"""
        calls: list[date] = []

        async def _fake_fetch(d):
            calls.append(d)
            return days.get(d, {})

        async def _fake_basic_loader():
            return dict(self._basic)

        monkeypatch.setattr(vs, "_fetch_twse_bwibbu_day", _fake_fetch)
        monkeypatch.setattr(vs, "load_basic_table", _fake_basic_loader)
        return calls

    @pytest.mark.asyncio
    async def test_trading_day_no_lookback(self, monkeypatch):
        calls = self._patch_days(monkeypatch, {self.FRIDAY: self._payload})
        r = await vs.get_company_valuation("2330", self.FRIDAY)
        assert r["found"] is True
        assert r["date"] == r["data_date"] == "2026-09-04"
        assert calls == [self.FRIDAY]

    @pytest.mark.asyncio
    async def test_weekend_falls_back_to_friday(self, monkeypatch):
        calls = self._patch_days(monkeypatch, {self.FRIDAY: self._payload})
        r = await vs.get_company_valuation("2330", self.SATURDAY)
        assert r["found"] is True
        assert r["date"] == "2026-09-05"
        assert r["data_date"] == "2026-09-04"
        assert r["constituent"]["per"] == 25.0
        assert calls == [self.SATURDAY, self.FRIDAY]

    @pytest.mark.asyncio
    async def test_upstream_error_stops_lookback(self, monkeypatch):
        calls = self._patch_days(monkeypatch, {self.SATURDAY: None, self.FRIDAY: self._payload})
        r = await vs.get_company_valuation("2330", self.SATURDAY)
        assert r["found"] is False
        assert r["reason"] == "upstream_error"
        assert r["data_date"] is None
        assert calls == [self.SATURDAY]

    @pytest.mark.asyncio
    async def test_lookback_exhausted(self, monkeypatch):
        calls = self._patch_days(monkeypatch, {})
        r = await vs.get_company_valuation("2330", self.MONDAY)
        assert r["found"] is False
        assert r["reason"] == "no_market_data"
        assert len(calls) == vs.MAX_LOOKBACK_DAYS + 1

    @pytest.mark.asyncio
    async def test_stock_missing_on_trading_day_does_not_look_further(self, monkeypatch):
        calls = self._patch_days(monkeypatch, {self.FRIDAY: self._payload})
        r = await vs.get_company_valuation("0000", self.SATURDAY)
        assert r["found"] is False
        assert r["reason"] == "stock_id_not_listed"
        assert r["data_date"] == "2026-09-04"
        assert calls == [self.SATURDAY, self.FRIDAY]

    @pytest.mark.asyncio
    async def test_market_summary_falls_back(self, monkeypatch):
        self._patch_days(monkeypatch, {self.FRIDAY: self._payload})
        from app import foreign_ownership_source

        async def fake_qfiis_day(day):
            return {"2330": {"issued_shares": 10}}

        monkeypatch.setattr(foreign_ownership_source, "_fetch_day", fake_qfiis_day)
        r = await vs.get_market_valuation_summary(self.SATURDAY)
        assert r["found"] is True
        assert r["date"] == "2026-09-05"
        assert r["data_date"] == "2026-09-04"
        assert r["summary"]["constituent_count"] == 1

    @pytest.mark.asyncio
    async def test_market_summary_upstream_error(self, monkeypatch):
        self._patch_days(monkeypatch, {self.SATURDAY: None})
        r = await vs.get_market_valuation_summary(self.SATURDAY)
        assert r["found"] is False
        assert r["reason"] == "upstream_error"
        assert r["summary"] is None


# =============================================================================
# I010：只有 TWSE 明確回「沒有符合條件的資料」才快取成非交易日
# =============================================================================

def _serve_json(monkeypatch, tmp_path, payload):
    import httpx

    monkeypatch.setattr(vs, "CACHE_ROOT", tmp_path)

    async def fake_get(self, url, **kwargs):
        return httpx.Response(200, request=httpx.Request("GET", url), json=payload)

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)


class TestBwibbuPayloadState:
    D = date(2007, 11, 2)   # a trading day that was cached as empty on 2026-11-23

    def test_throttle_answer_is_failure_and_not_cached(self, monkeypatch, tmp_path):
        import asyncio
        _serve_json(monkeypatch, tmp_path, {"stat": "查詢過於頻繁"})
        assert asyncio.run(vs._fetch_twse_bwibbu_day(self.D)) is None
        assert not list(tmp_path.rglob("*.json.gz"))

    def test_no_data_stat_is_cached_empty(self, monkeypatch, tmp_path):
        import asyncio
        _serve_json(monkeypatch, tmp_path, {"stat": "很抱歉，沒有符合條件的資料!"})
        assert asyncio.run(vs._fetch_twse_bwibbu_day(date(2024, 4, 4))) == {}
        assert vs._cache_read(date(2024, 4, 4)) == {}


# =============================================================================
# I005：上櫃股走 TPEx peQryDate + dailyQuotes
# =============================================================================

TPEX_PE = {
    "stat": "ok", "date": "20240403",
    "tables": [{"date": "113/04/03", "data": [
        ["6488", "環球晶          ", "20.10", "16.00000000", 112, "3.53", "2.82"],
        ["9998", "虧損上櫃        ", "N/A", "0.00000000", 112, "0.00", "1.10"],
    ]}],
}


class TestTpexValuation:
    D = date(2024, 4, 3)
    BASIC = {"6488": {"market": "上櫃", "paid_in_capital": 4_350_000_000, "short_name": "環球晶"}}

    @pytest.fixture(autouse=True)
    def _no_live_tpex_qfii(self, monkeypatch):
        """Since I050 an OTC valuation reads issued shares from TPEx qfii. tests/source must
        never reach upstream (the CI runner gets Cloudflare 52x / timeouts: PR #90 run
        50832212158 failed test_company_valuation_routes_otc_to_tpex this way), so every test
        in this class gets a stub; a test that needs other shares sets its own."""

        async def fake_tpex_qfii_day(d):
            return {"6488": {"issued_shares": 435_000_000.0}}

        monkeypatch.setattr(fo, "_fetch_tpex_day", fake_tpex_qfii_day)

    def _patch(self, monkeypatch, tmp_path, pe=TPEX_PE, quotes=None):
        monkeypatch.setattr(vs, "CACHE_ROOT", tmp_path)

        async def fake_http_get(url, **kwargs):
            return pe

        async def fake_quotes(d):
            return quotes

        async def fake_basic():
            return dict(self.BASIC)

        import app.ohlcv_source as ohlcv
        monkeypatch.setattr(vs, "_http_get", fake_http_get)
        monkeypatch.setattr(ohlcv, "fetch_tpex_daily_quotes_checked", fake_quotes)
        monkeypatch.setattr(vs, "load_basic_table", fake_basic)

    def test_pe_rows_get_close_from_daily_quotes_and_are_cached(self, monkeypatch, tmp_path):
        import asyncio
        self._patch(monkeypatch, tmp_path, quotes={"6488": {"close": 453.0}})
        rows = asyncio.run(vs._fetch_tpex_pe_day(self.D))
        assert rows["6488"] == {
            "stock_name": "環球晶", "close_price": 453.0, "dividend_yield": 3.53, "dividend_year": "112",
            "per": 20.10, "pbr": 2.82, "financial_report_period": None,
        }
        assert rows["9998"]["per"] is None
        assert vs._cache_read(self.D, vs._TPEX_CACHE) == rows

    def test_quotes_failure_is_failure_and_not_cached(self, monkeypatch, tmp_path):
        import asyncio
        self._patch(monkeypatch, tmp_path, quotes=None)
        assert asyncio.run(vs._fetch_tpex_pe_day(self.D)) is None
        assert not list(tmp_path.rglob("*.json.gz"))

    def test_payload_for_another_date_is_failure(self, monkeypatch, tmp_path):
        import asyncio
        stale = {"stat": "ok", "date": "20261125", "tables": [{"date": "115/11/25", "data": TPEX_PE["tables"][0]["data"]}]}
        self._patch(monkeypatch, tmp_path, pe=stale, quotes={"6488": {"close": 453.0}})
        assert asyncio.run(vs._fetch_tpex_pe_day(self.D)) is None

    def test_before_tpex_floor_is_no_data_without_request(self, monkeypatch, tmp_path):
        import asyncio

        async def boom(url, **kwargs):
            raise AssertionError("must not request before TPEX_VALUATION_MIN_DATE")

        monkeypatch.setattr(vs, "_http_get", boom)
        assert asyncio.run(vs._fetch_tpex_pe_day(date(2006, 12, 29))) == {}

    def test_company_valuation_routes_otc_to_tpex(self, monkeypatch, tmp_path):
        import asyncio
        self._patch(monkeypatch, tmp_path, quotes={"6488": {"close": 453.0}})

        async def twse_must_not_be_called(d):
            raise AssertionError("OTC stock must not use BWIBBU_d")

        monkeypatch.setattr(vs, "_fetch_twse_bwibbu_day", twse_must_not_be_called)
        out = asyncio.run(vs.get_company_valuation("6488", self.D))
        assert out["found"] is True
        assert out["source"] == vs._SOURCE_TPEX
        assert out["data_date"] == "2024-04-03"
        c = out["constituent"]
        assert c["per"] == 20.10 and c["close_price"] == 453.0
        assert c["eps_ttm"] == pytest.approx(453.0 / 20.10)
        assert c["dps"] == pytest.approx(453.0 * 3.53 / 100)

    def test_odd_lot_only_day_walks_back_to_last_close(self, monkeypatch, tmp_path):
        """1264 德麥 2025-09-05：只有零股成交、收盤「---」→ 往前找有收盤價的交易日。"""
        import asyncio
        days = {
            date(2024, 4, 3): {"6488": {"close_price": None, "per": 20.1, "pbr": 2.8, "dividend_yield": 3.5},
                               "3105": {"close_price": 90.2, "per": 30.0, "pbr": 2.0, "dividend_yield": 1.0}},
            date(2024, 4, 2): {"6488": {"close_price": 450.0, "per": 20.0, "pbr": 2.8, "dividend_yield": 3.5}},
        }

        async def fake_pe_day(d):
            return days.get(d, {})

        async def fake_basic():
            return dict(self.BASIC)

        monkeypatch.setattr(vs, "_fetch_tpex_pe_day", fake_pe_day)
        monkeypatch.setattr(vs, "load_basic_table", fake_basic)
        out = asyncio.run(vs.get_company_valuation("6488", self.D))
        assert out["found"] is True and out["data_date"] == "2024-04-02"
        assert out["constituent"]["close_price"] == 450.0

    def test_otc_halted_day_walks_back_to_last_listed_day(self, monkeypatch, tmp_path):
        """I056：TPEx peQryDate 不列停止買賣的上櫃股（8932 2026-03-02 ～ 03-06）→ 往前找有列的交易日。"""
        import asyncio
        days = {
            date(2024, 4, 3): {"3105": {"close_price": 90.2, "per": 30.0, "pbr": 2.0, "dividend_yield": 1.0}},
            date(2024, 4, 2): {"3105": {"close_price": 90.0, "per": 30.0, "pbr": 2.0, "dividend_yield": 1.0}},
            date(2024, 3, 29): {"6488": {"close_price": 448.0, "per": 19.9, "pbr": 2.7, "dividend_yield": 3.6},
                                "3105": {"close_price": 89.0, "per": 30.0, "pbr": 2.0, "dividend_yield": 1.0}},
        }

        async def fake_pe_day(d):
            return days.get(d, {})

        async def fake_basic():
            return dict(self.BASIC)

        shares_days = []

        async def fake_tpex_qfii_day(d):
            # 發行股數（I050）：不可打到 TPEx qfii（CI runner 會拿到 Cloudflare 522）
            shares_days.append(d)
            return {"6488": {"issued_shares": 435_000_000.0}}

        from app import foreign_ownership_source as fo
        monkeypatch.setattr(vs, "_fetch_tpex_pe_day", fake_pe_day)
        monkeypatch.setattr(vs, "load_basic_table", fake_basic)
        monkeypatch.setattr(fo, "_fetch_tpex_day", fake_tpex_qfii_day)
        out = asyncio.run(vs.get_company_valuation("6488", self.D))
        assert out["found"] is True and out["data_date"] == "2024-03-29"
        assert out["constituent"]["close_price"] == 448.0
        assert shares_days == [date(2024, 3, 29)]   # 股數用回溯後的資料日

    def test_otc_not_listed_in_whole_window_is_not_listed(self, monkeypatch, tmp_path):
        import asyncio
        calls = []

        async def fake_pe_day(d):
            calls.append(d)
            return {"3105": {"close_price": 90.2, "per": 30.0, "pbr": 2.0, "dividend_yield": 1.0}} if d.weekday() < 5 else {}

        async def fake_basic():
            return dict(self.BASIC)

        monkeypatch.setattr(vs, "_fetch_tpex_pe_day", fake_pe_day)
        monkeypatch.setattr(vs, "load_basic_table", fake_basic)
        out = asyncio.run(vs.get_company_valuation("6488", self.D))
        assert out["found"] is False and out["reason"] == "stock_id_not_listed"
        assert min(calls) >= self.D - vs.timedelta(days=vs.MAX_LOOKBACK_DAYS)

    def test_twse_missing_code_does_not_walk_back(self, monkeypatch, tmp_path):
        """上市不變：BWIBBU_d 列出全部上市股，當天沒有就是不在涵蓋範圍，不往前找。"""
        import asyncio
        calls = []

        async def fake_bwibbu_day(d):
            calls.append(d)
            return {"2330": {"close_price": 900.0, "per": 20.0, "pbr": 5.0, "dividend_yield": 2.0}}

        async def fake_basic():
            return {"1234": {"market": "上市", "paid_in_capital": 1_000_000_000}}

        monkeypatch.setattr(vs, "_fetch_twse_bwibbu_day", fake_bwibbu_day)
        monkeypatch.setattr(vs, "load_basic_table", fake_basic)
        out = asyncio.run(vs.get_company_valuation("1234", self.D))
        assert out["reason"] == "stock_id_not_listed" and len(calls) == 1

    def test_no_close_column_does_not_walk_back(self, monkeypatch, tmp_path):
        """舊版 BWIBBU_d 沒有收盤價欄：不往前找（避免白打 14 天）。"""
        import asyncio
        calls = []

        async def fake_twse_day(d):
            calls.append(d)
            return {"2330": {"close_price": None, "per": 15.9, "pbr": 3.2, "dividend_yield": 4.9}}

        async def fake_basic():
            return {"2330": {"market": "上市", "paid_in_capital": 259_000_000_000}}

        monkeypatch.setattr(vs, "_fetch_twse_bwibbu_day", fake_twse_day)
        monkeypatch.setattr(vs, "load_basic_table", fake_basic)
        out = asyncio.run(vs.get_company_valuation("2330", date(2016, 6, 6)))
        assert out["found"] is False and out["reason"] == "no_price"
        assert calls == [date(2016, 6, 6)]


def test_bwibbu_pre_2017_04_layout_is_parsed_by_field_name():
    """I010: before ~2017-04-12 BWIBBU_d has 5 columns in another order and no close price."""
    out = _parse_bwibbu_payload({"stat": "OK", "fields": ["證券代號", "證券名稱", "本益比", "殖利率(%)", "股價淨值比"],
                                 "data": [["2330", "台積電", "15.88", "4.89", "3.25"]]})
    assert out["2330"]["per"] == 15.88 and out["2330"]["dividend_yield"] == 4.89 and out["2330"]["pbr"] == 3.25
    assert out["2330"]["close_price"] is None and out["2330"]["dividend_year"] is None


def test_constituent_keeps_report_period_and_dividend_year():
    """I025: BWIBBU 的「財報年/季」「股利年度」要進回應，才分得出 PBR 換季跳動與錯值。"""
    from app.valuation_source import _parse_bwibbu_payload, build_constituent_row

    payload = {
        "stat": "OK",
        "fields": ["證券代號", "證券名稱", "收盤價", "殖利率(%)", "股利年度", "本益比", "股價淨值比", "財報年/季"],
        "data": [["2882", "國泰金", "69.30", "3.61", "114", "10.50", "1.66", "115/2"]],
    }
    row = _parse_bwibbu_payload(payload)["2882"]
    c, reason = build_constituent_row("2882", row, {"paid_in_capital": 146_000_000_000, "short_name": "國泰金"})
    assert reason is None
    assert c["financial_report_period"] == "115/2" and c["dividend_year"] == "114"


# --- I033: historical market cap weights use the shares of that day, not today's paid-in capital ---

def test_market_summary_uses_shares_on_date_and_keeps_delisted():
    payload = {
        "A": {"close_price": 100.0, "per": 10.0, "pbr": 2.0, "dividend_yield": 5.0},
        "X": {"close_price": 20.0, "per": 5.0, "pbr": 1.0, "dividend_yield": 0.0},   # later delisted
    }
    basic = {"A": {"paid_in_capital": 2000, "short_name": "A"}}                      # today: 200 shares
    agg = aggregate_market_summary(payload, basic, shares_on_date={"A": 100.0, "X": 50.0})
    assert agg["excluded_no_shares"] == 0 and agg["constituent_count"] == 2
    assert agg["total_market_cap"] == 100 * 100 + 20 * 50                            # 100 shares that day, not 200
    assert agg["shares_from_date"] == 2 and agg["shares_from_current_basic"] == 0
    assert agg["not_in_current_list"] == 1


def test_market_summary_falls_back_to_current_basic_and_counts_it():
    payload = {"A": {"close_price": 100.0, "per": 10.0, "pbr": 2.0, "dividend_yield": 5.0}}
    agg = aggregate_market_summary(payload, {"A": {"paid_in_capital": 1000}}, shares_on_date={})
    assert agg["shares_from_current_basic"] == 1 and agg["total_market_cap"] == 100 * 100


@pytest.mark.asyncio
async def test_market_summary_qfiis_failure_is_upstream_error(monkeypatch):
    import app.foreign_ownership_source as fo

    async def bwibbu(d):
        return {"A": {"close_price": 100.0, "per": 10.0, "pbr": 2.0, "dividend_yield": 5.0}}

    async def basic():
        return {"A": {"paid_in_capital": 1000}}

    async def qfiis_down(d):
        raise RuntimeError("TWSE blocked")

    monkeypatch.setattr(vs, "_fetch_twse_bwibbu_day", bwibbu)
    monkeypatch.setattr(vs, "load_basic_table", basic)
    monkeypatch.setattr(fo, "_fetch_day", qfiis_down)
    r = await vs.get_market_valuation_summary(date(2017, 5, 5))
    assert r["found"] is False and r["reason"] == "upstream_error"


@pytest.mark.asyncio
async def test_market_summary_empty_qfiis_day_is_upstream_error(monkeypatch):
    import app.foreign_ownership_source as fo

    async def bwibbu(d):
        return {"A": {"close_price": 100.0, "per": 10.0, "pbr": 2.0, "dividend_yield": 5.0}}

    async def basic():
        return {"A": {"paid_in_capital": 1000}}

    async def empty_qfiis(d):
        return {}

    monkeypatch.setattr(vs, "_fetch_twse_bwibbu_day", bwibbu)
    monkeypatch.setattr(vs, "load_basic_table", basic)
    monkeypatch.setattr(fo, "_fetch_day", empty_qfiis)
    r = await vs.get_market_valuation_summary(date(2017, 5, 5))
    assert r["found"] is False and r["reason"] == "upstream_error"
    assert r["summary"] is None


@pytest.mark.asyncio
async def test_market_summary_clears_empty_qfiis_cache_for_retry(monkeypatch, tmp_path):
    import httpx
    import app.foreign_ownership_source as fo

    report_date = date(2026, 8, 28)
    monkeypatch.setattr(fo, "CACHE_ROOT", tmp_path)
    fo._cache_write(report_date, {})

    async def bwibbu(d):
        return {"2330": {"close_price": 100.0, "per": 10.0, "pbr": 2.0, "dividend_yield": 5.0}}

    async def basic():
        return {"2330": {"paid_in_capital": 1000}}

    requested = []
    csv_content = (
        '"證券代號","證券名稱","國際證券編碼","發行股數","外資及陸資尚可投資股數",'
        '"外資及陸資持有股數","外資及陸資尚可投資比率","外資及陸資持股比率",'
        '"外資及陸資法令投資上限比率","陸資法令投資上限比率","與前日異動原因","最近一次異動日期"\n'
        '"2330","台積電","TW0002330008","1000","500","500","50%","50%","100%","30%","",""\n'
    ).encode("big5")

    async def fake_get(self, url, **kwargs):
        requested.append(url)
        return httpx.Response(200, request=httpx.Request("GET", url), content=csv_content)

    monkeypatch.setattr(vs, "_fetch_twse_bwibbu_day", bwibbu)
    monkeypatch.setattr(vs, "load_basic_table", basic)
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    first = await vs.get_market_valuation_summary(report_date)
    assert first["found"] is False and first["reason"] == "upstream_error"
    assert not fo._cache_path(report_date).exists()

    second = await vs.get_market_valuation_summary(report_date)
    assert second["found"] is True
    assert len(requested) == 1


# =============================================================================
# I050：單股估值的股數取當天發行股數，不用 paid_in_capital / 10（面額不是 10 元的股票）
# =============================================================================

class TestCompanyValuationIssuedShares:
    D = date(2026, 12, 4)
    PAYLOAD = {"2327": {"stk_code": "2327", "stock_name": "國巨*", "close_price": 384.0,
                        "per": 20.0, "pbr": 3.0, "dividend_yield": 2.0}}
    BASIC = {"2327": {"market": "上市", "paid_in_capital": 5_157_821_155, "short_name": "國巨*"}}

    def _patch(self, monkeypatch, day_file, payload=None, basic=None, market="上市"):
        payload = payload or self.PAYLOAD
        basic = basic or self.BASIC
        calls = []

        async def fake_latest(d, *args, market="上市", **kwargs):
            return d, dict(payload)

        async def fake_basic():
            return dict(basic)

        async def fake_day(d):
            calls.append(d)
            return day_file

        monkeypatch.setattr(vs, "_fetch_latest_trading_day", fake_latest)
        monkeypatch.setattr(vs, "load_basic_table", fake_basic)
        monkeypatch.setattr(fo, "_fetch_tpex_day" if market == "上櫃" else "_fetch_day", fake_day)
        return calls

    def test_non_ten_par_uses_issued_shares(self, monkeypatch):
        # 國巨* 面額 2.5 元：實收資本額 / 10 = 515,782,115.5 股，MI_QFIIS 2,063,128,462 股（Q113）
        self._patch(monkeypatch, {"2327": {"issued_shares": 2_063_128_462.0}})
        out = asyncio.run(vs.get_company_valuation("2327", self.D))
        c = out["constituent"]
        assert c["estimated_shares"] == pytest.approx(2_063_128_462)
        assert c["market_cap"] == pytest.approx(384.0 * 2_063_128_462)
        assert "issued shares on data_date" in out["calculation_method"]

    def test_otc_uses_tpex_issued_shares(self, monkeypatch):
        # 世紀* 面額 0.5 元（Q115）：上櫃走 TPEx qfii
        payload = {"5314": {"stk_code": "5314", "stock_name": "世紀*", "close_price": 20.4,
                            "per": 30.0, "pbr": 2.0, "dividend_yield": 1.0}}
        basic = {"5314": {"market": "上櫃", "paid_in_capital": 601_730_000, "short_name": "世紀*"}}
        calls = self._patch(monkeypatch, {"5314": {"issued_shares": 1_203_460_000.0}},
                            payload=payload, basic=basic, market="上櫃")
        out = asyncio.run(vs.get_company_valuation("5314", self.D))
        assert calls == [self.D]
        assert out["constituent"]["estimated_shares"] == pytest.approx(1_203_460_000)

    def test_missing_from_day_file_falls_back_to_par_convention(self, monkeypatch):
        self._patch(monkeypatch, {"2330": {"issued_shares": 1.0}})
        out = asyncio.run(vs.get_company_valuation("2327", self.D))
        assert out["constituent"]["estimated_shares"] == pytest.approx(515_782_115.5)
        assert "paid_in_capital / 10" in out["calculation_method"]

    def test_before_share_source_start_does_not_call_day_file(self, monkeypatch):
        calls = self._patch(monkeypatch, {})
        out = asyncio.run(vs.get_company_valuation("2327", date(2003, 6, 2)))
        assert calls == []
        assert "paid_in_capital / 10" in out["calculation_method"]

    def test_share_source_failure_propagates(self, monkeypatch):
        from app.sources import UpstreamFetchError
        self._patch(monkeypatch, {})          # 交易日日檔整份為空 = 上游失敗，不退回 / 10
        with pytest.raises(UpstreamFetchError):
            asyncio.run(vs.get_company_valuation("2327", self.D))


# I055：TPEx peQryDate 2025-01-02 起多第 8 欄「財報年/季」
def test_tpex_pe_payload_reads_report_period_and_normalizes_format():
    payload = {"tables": [{"data": [
        ["6488", "環球晶          ", "32.55", "7.70000000", 114, "1.33", "2.09", "115Q3"],
        ["5314", "世紀*           ", "23.18", "31.61882035", 114, "154.99", "13.51", " 115q3 "],
        ["9998", "虧損上櫃        ", "N/A", "0.00000000", 114, "0.00", "1.10", ""],
        ["6415", "矽力*-KY        ", "32.37", "2.50", 114, "0.76", "3.15", "115/3"],
    ]}]}
    rows = vs._parse_tpex_pe_payload(payload)
    assert rows["6488"]["financial_report_period"] == "115/3"
    assert rows["5314"]["financial_report_period"] == "115/3"
    assert rows["9998"]["financial_report_period"] is None
    assert rows["6415"]["financial_report_period"] == "115/3"      # 認不得 Q 的格式原樣保留（已是 TWSE 格式）
    assert rows["6488"]["per"] == 32.55 and rows["6488"]["dividend_yield"] == 1.33


def test_tpex_pe_payload_before_2025_has_seven_columns():
    rows = vs._parse_tpex_pe_payload(TPEX_PE)
    assert rows["6488"]["financial_report_period"] is None


def test_tpex_cache_key_is_versioned_so_old_parsed_rows_are_not_reused():
    assert vs._TPEX_CACHE != "tpex"
