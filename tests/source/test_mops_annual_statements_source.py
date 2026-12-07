"""Tests for `app.mops_annual_statements` (I041, I046).

Fixtures are real MOPS rows for fiscal 2025 (民國 114), downloaded 2026-12-07:
  * 3711 日月光投控: t51sb02 EPS 8.89 is the diluted EPS; the income statement's basic EPS is 9.37.
  * 6870 騰雲: every t51sb02 ratio was entered 100x too small (debt ratio 0.47 vs 47.39).
  * 2882 國泰金: financial template (no 營業收入, no 流動資產), so current ratio and net margin stay None.
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional

import pytest

import app.mops_annual_statements as mas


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
INCOME_3711 = ["3711", "日月光投控", "645,387,710", "531,194,836", "114,192,874", "63,437,341", "50,755,533",
               "545,296", "51,300,829", "9,460,293", "41,840,536", "--", "41,840,536", "-3,038,448", "38,802,088",
               "40,658,196", "1,182,340", "37,909,410", "9.37"]
INCOME_6870 = ["6870", "騰雲", "804,345", "239,793", "564,552", "372,169", "192,372", "4,204", "196,576", "26,601",
               "169,975", "--", "169,975", "-11,594", "158,381", "165,418", "4,557", "153,798", "7.08"]
INCOME_FIN_HEAD = [
    "公司 代號", "公司名稱", "利息淨收益", "利息以外淨收益", "淨收益", "營業費用", "繼續營業單位稅前損益",
    "所得稅（費用）利益", "繼續營業單位本期淨利（淨損）", "停業單位損益", "本期稅後淨利（淨損）",
    "本期其他綜合損益（稅後淨額）", "本期綜合損益總額", "淨利（淨損）歸屬於母公司業主", "淨利（淨損）歸屬於非控制權益",
    "基本每股盈餘（元）",
]
INCOME_2882 = ["2882", "國泰金", "267,370,658", "83,034,257", "350,404,915", "114,178,957", "112,972,036",
               "5,338,904", "107,633,132", "0", "107,633,132", "-14,388,788", "93,244,344", "107,141,920",
               "491,212", "7.06"]

BALANCE_GENERAL_HEAD = [
    "公司 代號", "公司名稱", "流動資產", "非流動資產", "資產總計", "流動負債", "非流動負債", "負債總計", "股本",
    "資本公積", "保留盈餘", "其他權益", "庫藏股票", "歸屬於母公司業主之權益合計", "非控制權益", "權益總計", "每股參考淨值",
]
BALANCE_3711 = ["3711", "日月光投控", "313,795,092", "575,538,262", "889,333,354", "244,348,583", "271,617,138",
                "515,965,721", "44,479,768", "156,457,170", "140,171,237", "7,750,840", "-1,959,107", "346,899,908",
                "26,467,725", "373,367,633", "79.29"]
BALANCE_3711_PREV = ["3711", "日月光投控", "275,285,086", "465,412,721", "740,697,807", "230,939,518", "163,971,694",
                     "394,911,212", "44,152,505", "148,872,716", "123,946,687", "8,510,211", "-1,959,107",
                     "323,523,012", "22,263,583", "345,786,595", "74.50"]
BALANCE_FIN_HEAD = [
    "公司 代號", "公司名稱", "現金及約當現金", "", "資產總額", "存款及匯款", "負債總額", "股本", "資本公積",
    "保留盈餘", "歸屬於母公司業主之權益", "非控制權益", "權益總額", "每股參考淨值",
]
BALANCE_2882 = ["2882", "國泰金", "361,911,485", "--", "14,341,618,353", "4,331,649,468", "13,407,230,263",
                "162,025,102", "203,119,254", "637,808,716", "928,286,508", "6,101,582", "934,388,090", "57.29"]
BALANCE_2882_PREV = ["2882", "國泰金", "331,924,124", "--", "13,767,150,337", "3,783,367,486", "12,860,623,632",
                     "162,025,102", "203,143,822", "581,517,297", "888,691,521", "17,835,184", "906,526,705", "54.85"]


class TestParsers:
    def test_income_general_template(self):
        rows = mas.parse_income_summary_html(_html(INCOME_GENERAL_HEAD, [INCOME_3711]))
        r = rows["3711"]
        assert r["revenue"] == 645_387_710
        assert r["pretax_income"] == 51_300_829
        assert r["net_income"] == 41_840_536  # 本期淨利, not 繼續營業單位本期淨利 or 綜合損益
        assert r["parent_net_income"] == 40_658_196
        assert r["eps_basic"] == 9.37

    def test_income_financial_template_has_no_operating_revenue(self):
        r = mas.parse_income_summary_html(_html(INCOME_FIN_HEAD, [INCOME_2882]))["2882"]
        assert r["revenue"] is None
        assert r["net_income"] == 107_633_132  # 本期稅後淨利
        assert r["pretax_income"] == 112_972_036
        assert r["eps_basic"] == 7.06

    def test_balance_templates(self):
        g = mas.parse_balance_summary_html(_html(BALANCE_GENERAL_HEAD, [BALANCE_3711]))["3711"]
        assert (g["total_assets"], g["total_liabilities"], g["total_equity"]) == (889_333_354, 515_965_721, 373_367_633)
        assert (g["current_assets"], g["current_liabilities"], g["share_capital"]) == (313_795_092, 244_348_583, 44_479_768)
        f = mas.parse_balance_summary_html(_html(BALANCE_FIN_HEAD, [BALANCE_2882]))["2882"]
        assert f["current_assets"] is None and f["current_liabilities"] is None
        assert f["total_equity"] == 934_388_090

    def test_skips_header_and_non_numeric_codes(self):
        html = _html(BALANCE_GENERAL_HEAD, [["合計"] + BALANCE_3711[1:], BALANCE_3711])
        assert list(mas.parse_balance_summary_html(html)) == ["3711"]


def _parsed(kind: str, head: list[str], row: list[str]) -> dict:
    parse = mas.parse_income_summary_html if kind == "income" else mas.parse_balance_summary_html
    return parse(_html(head, [row]))[row[0]]


class TestComputeAudited:
    def test_3711_matches_filed_ratios_except_eps(self):
        """Reproduces I041: every recomputed ratio equals t51sb02 except EPS (filed 8.89 = diluted)."""
        values = mas.compute_audited(
            _parsed("income", INCOME_GENERAL_HEAD, INCOME_3711),
            _parsed("balance", BALANCE_GENERAL_HEAD, BALANCE_3711),
            _parsed("balance", BALANCE_GENERAL_HEAD, BALANCE_3711_PREV),
        )
        filed = {"debt_ratio": 58.02, "current_ratio": 128.42, "roe": 11.64,
                 "pretax_profit_to_capital_ratio": 115.34, "net_profit_margin": 6.48, "eps": 8.89}
        assert values == {**filed, "eps": 9.37}
        assert [f for f in mas.AUDITED_FIELDS if mas.differs(f, filed[f], values[f])] == ["eps"]

    def test_financial_template_leaves_inapplicable_ratios_none(self):
        values = mas.compute_audited(
            _parsed("income", INCOME_FIN_HEAD, INCOME_2882),
            _parsed("balance", BALANCE_FIN_HEAD, BALANCE_2882),
            _parsed("balance", BALANCE_FIN_HEAD, BALANCE_2882_PREV),
        )
        assert values["current_ratio"] is None
        assert values["net_profit_margin"] is None
        assert values["debt_ratio"] == 93.48  # t51sb02 filed 93.48
        assert values["roe"] == 11.69
        assert values["eps"] == 7.06

    def test_roe_needs_prior_year_equity(self):
        values = mas.compute_audited(
            _parsed("income", INCOME_GENERAL_HEAD, INCOME_3711),
            _parsed("balance", BALANCE_GENERAL_HEAD, BALANCE_3711),
            None,
        )
        assert values["roe"] is None
        assert values["debt_ratio"] == 58.02


class TestDiffers:
    @pytest.mark.parametrize(
        "field, filed, audited, expected",
        [
            ("eps", 8.89, 9.37, True),       # 3711: diluted EPS filed as EPS
            ("eps", 4.30, 4.30, False),
            ("eps", 3.19, 3.20, True),       # a 0.01 EPS difference is a real difference
            ("debt_ratio", 0.47, 47.39, True),  # 6870: 100x too small
            ("debt_ratio", 58.02, 58.03, False),  # rounding
            ("roe", 11.60, 11.64, False),    # within 1% of the audited value
            ("roe", 11.40, 11.64, True),
            ("net_profit_margin", 4.32, -4.32, True),  # 1599: sign flipped
            ("roe", None, 11.64, False),
            ("roe", 11.64, None, False),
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

    def _load_3711(self):
        self.tables[("income", 114)] = {"3711": _parsed("income", INCOME_GENERAL_HEAD, INCOME_3711)}
        self.tables[("balance", 114)] = {"3711": _parsed("balance", BALANCE_GENERAL_HEAD, BALANCE_3711)}
        self.tables[("balance", 113)] = {"3711": _parsed("balance", BALANCE_GENERAL_HEAD, BALANCE_3711_PREV)}

    def test_ok_with_traceable_inputs(self):
        self._load_3711()
        result = asyncio.run(mas.get_audited("3711", "sii", 114))
        assert result["status"] == "ok"
        assert result["values"]["eps"] == 9.37
        assert result["inputs"]["net_income"] == 41_840_536
        assert result["inputs"]["total_equity_prev_year_end"] == 345_786_595

    def test_not_filed_when_company_absent(self):
        self._load_3711()
        result = asyncio.run(mas.get_audited("9999", "sii", 114))
        assert result == {"status": "not_filed", "values": None, "inputs": None}

    @pytest.mark.parametrize("missing", [("income", 114), ("balance", 114), ("balance", 113)])
    def test_any_failed_download_is_upstream_error(self, missing):
        self._load_3711()
        self.tables[missing] = None
        result = asyncio.run(mas.get_audited("3711", "sii", 114))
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
        monkeypatch.setattr(mas.httpx, "AsyncClient", _FakeClient)
        monkeypatch.setattr(mas, "_record_source_error", lambda err: None)
        _FakeClient.calls = 0

    def test_parses_and_caches(self):
        _FakeClient.text = _html(INCOME_GENERAL_HEAD, [INCOME_3711])
        first = asyncio.run(mas.fetch_summary("income", "sii", 114))
        second = asyncio.run(mas.fetch_summary("income", "sii", 114))
        assert first["3711"]["eps_basic"] == 9.37
        assert second == first
        assert _FakeClient.calls == 1

    def test_rate_limit_page_is_a_failure_and_not_cached(self):
        _FakeClient.text = "<html>查詢過於頻繁，請稍後再試</html>"
        assert asyncio.run(mas.fetch_summary("balance", "otc", 114)) is None
        assert not mas._cache_path("balance", "otc", 114).exists()

    def test_answered_page_without_rows_is_cached_empty(self):
        _FakeClient.text = "<html>查無資料</html>"
        assert asyncio.run(mas.fetch_summary("balance", "otc", 115)) == {}
        assert mas._cache_path("balance", "otc", 115).exists()
