"""Tests for `app.mops_annual_statements` (I041, I046).

The column headers follow the two MOPS templates; every company, code and number is made up:
  * 0011: its t51sb02 EPS (7.90) is the diluted EPS; the income statement's basic EPS is 8.25.
  * 0013: financial template (no 營業收入, no 流動資產), so current ratio and net margin stay None.
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional

import httpx
import pytest

import app.mops_annual_statements as mas
from app import mopsov_client


def _html(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{h}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<html><table class="hasBorder"><tr>{head}</tr>{body}</table></html>'


INCOME_GENERAL_HEAD = [
    "公司 代號", "公司名稱", "營業收入", "營業成本", "營業毛利（毛損）淨額", "營業費用", "營業利益（損失）",
    "營業外收入及支出", "稅前淨利（淨損）", "所得稅費用（利益）", "繼續營業單位本期淨利（淨損）", "停業單位損益",
    "本期淨利（淨損）", "其他綜合損益（淨額）", "本期綜合損益總額", "淨利（淨損）歸屬於母公司業主",
    "淨利（淨損）歸屬於非控制權益", "綜合損益總額歸屬於母公司業主", "基本每股盈餘（元）",
]
INCOME_0011 = ["0011", "虛構科技", "512,345,678", "412,345,678", "100,000,000", "60,000,000", "40,000,000",
               "2,000,000", "42,000,000", "8,000,000", "34,000,000", "--", "34,000,000", "-2,500,000", "31,500,000",
               "33,000,000", "1,000,000", "30,600,000", "8.25"]
INCOME_FIN_HEAD = [
    "公司 代號", "公司名稱", "利息淨收益", "利息以外淨收益", "淨收益", "營業費用", "繼續營業單位稅前損益",
    "所得稅（費用）利益", "繼續營業單位本期淨利（淨損）", "停業單位損益", "本期稅後淨利（淨損）",
    "本期其他綜合損益（稅後淨額）", "本期綜合損益總額", "淨利（淨損）歸屬於母公司業主", "淨利（淨損）歸屬於非控制權益",
    "基本每股盈餘（元）",
]
INCOME_0013 = ["0013", "虛構金", "200,000,000", "70,000,000", "270,000,000", "90,000,000", "95,000,000",
               "5,000,000", "90,000,000", "0", "90,000,000", "-10,000,000", "80,000,000", "89,500,000",
               "500,000", "5.55"]

BALANCE_GENERAL_HEAD = [
    "公司 代號", "公司名稱", "流動資產", "非流動資產", "資產總計", "流動負債", "非流動負債", "負債總計", "股本",
    "資本公積", "保留盈餘", "其他權益", "庫藏股票", "歸屬於母公司業主之權益合計", "非控制權益", "權益總計", "每股參考淨值",
]
BALANCE_0011 = ["0011", "虛構科技", "300,000,000", "503,000,000", "803,000,000", "241,000,000", "202,000,000",
                "443,000,000", "41,000,000", "150,000,000", "130,000,000", "22,000,000", "-2,000,000", "341,000,000",
                "19,000,000", "360,000,000", "83.17"]
BALANCE_0011_PREV = ["0011", "虛構科技", "270,000,000", "452,500,000", "722,500,000", "230,000,000", "170,000,000",
                     "400,000,000", "41,000,000", "145,000,000", "110,000,000", "11,000,000", "-2,000,000",
                     "305,000,000", "17,500,000", "322,500,000", "74.39"]
BALANCE_FIN_HEAD = [
    "公司 代號", "公司名稱", "現金及約當現金", "", "資產總額", "存款及匯款", "負債總額", "股本", "資本公積",
    "保留盈餘", "歸屬於母公司業主之權益", "非控制權益", "權益總額", "每股參考淨值",
]
BALANCE_0013 = ["0013", "虛構金", "300,000,000", "--", "12,000,000,000", "4,000,000,000", "11,150,000,000",
                "161,000,000", "200,000,000", "484,000,000", "845,000,000", "5,000,000", "850,000,000", "52.48"]
BALANCE_0013_PREV = ["0013", "虛構金", "280,000,000", "--", "11,500,000,000", "3,600,000,000", "10,690,000,000",
                     "161,000,000", "200,000,000", "445,000,000", "806,000,000", "4,000,000", "810,000,000", "50.06"]


class TestParsers:
    def test_income_general_template(self):
        rows = mas.parse_income_summary_html(_html(INCOME_GENERAL_HEAD, [INCOME_0011]))
        r = rows["0011"]
        assert r["revenue"] == 512_345_678
        assert r["pretax_income"] == 42_000_000
        assert r["net_income"] == 34_000_000  # 本期淨利, not 繼續營業單位本期淨利 or 綜合損益
        assert r["parent_net_income"] == 33_000_000
        assert r["eps_basic"] == 8.25

    def test_income_financial_template_has_no_operating_revenue(self):
        r = mas.parse_income_summary_html(_html(INCOME_FIN_HEAD, [INCOME_0013]))["0013"]
        assert r["revenue"] is None
        assert r["net_income"] == 90_000_000  # 本期稅後淨利
        assert r["pretax_income"] == 95_000_000
        assert r["eps_basic"] == 5.55

    def test_balance_templates(self):
        g = mas.parse_balance_summary_html(_html(BALANCE_GENERAL_HEAD, [BALANCE_0011]))["0011"]
        assert (g["total_assets"], g["total_liabilities"], g["total_equity"]) == (803_000_000, 443_000_000, 360_000_000)
        assert (g["current_assets"], g["current_liabilities"], g["share_capital"]) == (300_000_000, 241_000_000, 41_000_000)
        f = mas.parse_balance_summary_html(_html(BALANCE_FIN_HEAD, [BALANCE_0013]))["0013"]
        assert f["current_assets"] is None and f["current_liabilities"] is None
        assert f["total_equity"] == 850_000_000

    def test_skips_header_and_non_numeric_codes(self):
        html = _html(BALANCE_GENERAL_HEAD, [["合計"] + BALANCE_0011[1:], BALANCE_0011])
        assert list(mas.parse_balance_summary_html(html)) == ["0011"]


def _parsed(kind: str, head: list[str], row: list[str]) -> dict:
    parse = mas.parse_income_summary_html if kind == "income" else mas.parse_balance_summary_html
    return parse(_html(head, [row]))[row[0]]


class TestComputeAudited:
    def test_general_company_matches_filed_ratios_except_eps(self):
        """Reproduces I041: every recomputed ratio equals t51sb02 except EPS (filed 7.90 = diluted)."""
        values = mas.compute_audited(
            _parsed("income", INCOME_GENERAL_HEAD, INCOME_0011),
            _parsed("balance", BALANCE_GENERAL_HEAD, BALANCE_0011),
            _parsed("balance", BALANCE_GENERAL_HEAD, BALANCE_0011_PREV),
        )
        filed = {"debt_ratio": 55.17, "current_ratio": 124.48, "roe": 9.96,
                 "pretax_profit_to_capital_ratio": 102.44, "net_profit_margin": 6.64, "eps": 7.90}
        assert values == {**filed, "eps": 8.25}
        assert [f for f in mas.AUDITED_FIELDS if mas.differs(f, filed[f], values[f])] == ["eps"]

    def test_financial_template_leaves_inapplicable_ratios_none(self):
        values = mas.compute_audited(
            _parsed("income", INCOME_FIN_HEAD, INCOME_0013),
            _parsed("balance", BALANCE_FIN_HEAD, BALANCE_0013),
            _parsed("balance", BALANCE_FIN_HEAD, BALANCE_0013_PREV),
        )
        assert values["current_ratio"] is None
        assert values["net_profit_margin"] is None
        assert values["debt_ratio"] == 92.92
        assert values["roe"] == 10.84
        assert values["eps"] == 5.55

    def test_roe_needs_prior_year_equity(self):
        values = mas.compute_audited(
            _parsed("income", INCOME_GENERAL_HEAD, INCOME_0011),
            _parsed("balance", BALANCE_GENERAL_HEAD, BALANCE_0011),
            None,
        )
        assert values["roe"] is None
        assert values["debt_ratio"] == 55.17


class TestDiffers:
    @pytest.mark.parametrize(
        "field, filed, audited, expected",
        [
            ("eps", 7.90, 8.25, True),       # diluted EPS filed as EPS
            ("eps", 4.30, 4.30, False),
            ("eps", 3.19, 3.20, True),       # a 0.01 EPS difference is a real difference
            ("debt_ratio", 0.52, 52.08, True),  # 100x too small
            ("debt_ratio", 55.17, 55.18, False),  # rounding
            ("roe", 9.92, 9.96, False),    # within 1% of the audited value
            ("roe", 9.76, 9.96, True),
            ("net_profit_margin", 5.25, -5.25, True),  # sign flipped
            ("roe", None, 9.96, False),
            ("roe", 9.96, None, False),
        ],
    )
    def test_tolerance(self, field, filed, audited, expected):
        assert mas.differs(field, filed, audited) is expected


class TestGetAudited:
    @pytest.fixture(autouse=True)
    def _fake_fetch(self, monkeypatch):
        self.tables: dict[tuple[str, int], Optional[dict]] = {}

        async def fake(kind: str, market: str, year_tw: int) -> Optional[dict]:
            return self.tables.get((kind, year_tw), {})

        monkeypatch.setattr(mas, "fetch_summary", fake)

    def _load_0011(self):
        self.tables[("income", 114)] = {"0011": _parsed("income", INCOME_GENERAL_HEAD, INCOME_0011)}
        self.tables[("balance", 114)] = {"0011": _parsed("balance", BALANCE_GENERAL_HEAD, BALANCE_0011)}
        self.tables[("balance", 113)] = {"0011": _parsed("balance", BALANCE_GENERAL_HEAD, BALANCE_0011_PREV)}

    def test_ok_with_traceable_inputs(self):
        self._load_0011()
        result = asyncio.run(mas.get_audited("0011", "sii", 114))
        assert result["status"] == "ok"
        assert result["values"]["eps"] == 8.25
        assert result["inputs"]["net_income"] == 34_000_000
        assert result["inputs"]["total_equity_prev_year_end"] == 322_500_000

    def test_not_filed_when_company_absent(self):
        self._load_0011()
        result = asyncio.run(mas.get_audited("9999", "sii", 114))
        assert result == {"status": "not_filed", "values": None, "inputs": None}

    @pytest.mark.parametrize("missing", [("income", 114), ("balance", 114), ("balance", 113)])
    def test_any_failed_download_is_upstream_error(self, missing):
        self._load_0011()
        self.tables[missing] = None
        result = asyncio.run(mas.get_audited("0011", "sii", 114))
        assert result["status"] == "upstream_error"


class _FakeResponse:
    def __init__(self, text: str):
        self.text = text
        self.encoding = "utf-8"
        self.request = None

    def raise_for_status(self) -> None:
        return None


class _FakeClient:
    text = ""
    calls = 0

    def __init__(self, *args: Any, **kwargs: Any):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc: Any):
        return False

    async def post(self, url: str, data: dict) -> _FakeResponse:
        type(self).calls += 1
        return _FakeResponse(type(self).text)


class TestFetchSummary:
    @pytest.fixture(autouse=True)
    def _setup(self, monkeypatch, tmp_path):
        monkeypatch.setattr(mas, "CACHE_ROOT", tmp_path)
        monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)
        monkeypatch.setattr(mas, "_record_source_error", lambda err: None)
        _FakeClient.calls = 0

    def test_parses_and_caches(self):
        _FakeClient.text = _html(INCOME_GENERAL_HEAD, [INCOME_0011])
        first = asyncio.run(mas.fetch_summary("income", "sii", 114))
        second = asyncio.run(mas.fetch_summary("income", "sii", 114))
        assert first["0011"]["eps_basic"] == 8.25
        assert second == first
        assert _FakeClient.calls == 1

    def test_rate_limit_page_is_a_failure_and_not_cached(self):
        _FakeClient.text = "<html>查詢過於頻繁，請稍後再試</html>"
        with pytest.raises(mopsov_client.MopsovBlocked):
            asyncio.run(mas.fetch_summary("balance", "otc", 114))
        assert not mas._cache_path("balance", "otc", 114).exists()

    @pytest.mark.parametrize("text", [
        "<html>系統忙碌中</html>",                                  # answered, but neither rows nor "no data"
        _html(INCOME_GENERAL_HEAD, [INCOME_0011])[: -len("</html>")],   # cut off: later companies would look unfiled
    ], ids=["unrecognised", "truncated"])
    def test_unrecognised_or_truncated_page_is_a_failure_and_not_cached(self, text):
        _FakeClient.text = text
        assert asyncio.run(mas.fetch_summary("income", "sii", 114)) is None
        assert not mas._cache_path("income", "sii", 114).exists()

    def test_answered_page_without_rows_is_cached_empty(self):
        _FakeClient.text = "<html>查無資料</html>"
        assert asyncio.run(mas.fetch_summary("balance", "otc", 115)) == {}
        assert mas._cache_path("balance", "otc", 115).exists()
