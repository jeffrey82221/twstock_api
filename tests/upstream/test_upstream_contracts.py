"""Opt-in live contract checks for every upstream family used by app/main.py.

Run with::

    RUN_UPSTREAM_CONTRACT_TESTS=1 pytest -m upstream_contract -q

The default test run skips these network checks so ordinary CI is not coupled
to upstream rate limits or temporary outages.
"""
from __future__ import annotations

import csv
import io
import os

import httpx
import pytest

from app.foreign_ownership_source import MI_QFIIS_URL
from app.institutional_source import TPEX_DAILY_TRADE_URL, TWSE_T86_URL
from app.mops_financial_analysis import MOPS_T51SB02_URL
from app.mops_tls import MOPS_SSL_CONTEXT
from app.ohlcv_source import (
    TPEX_DAILY_QUOTES_URL,
    TPEX_TRADING_STOCK_URL,
    TWSE_MI_INDEX_URL,
    TWSE_STOCK_DAY_URL,
)
from app.sources import (
    FINMIND_URL,
    GCIS_BUSINESS_URL,
    MOPS_HISTORY_BASE,
    MOPS_T05ST08_URL,
    TPEX_BASIC_URL,
    TPEX_REVENUE_O_CSV_URL,
    TWSE_BASIC_URL,
    TWSE_REVENUE_L_URL,
)
from app.valuation_source import TWSE_BWIBBU_URL

pytestmark = pytest.mark.upstream_contract

LIVE = os.getenv("RUN_UPSTREAM_CONTRACT_TESTS") == "1"
pytestmark = [
    pytest.mark.upstream_contract,
    pytest.mark.skipif(not LIVE, reason="set RUN_UPSTREAM_CONTRACT_TESTS=1"),
]


def _get(url: str, **params) -> httpx.Response:
    response = httpx.get(url, params=params, timeout=45.0, follow_redirects=True, verify=False)
    response.raise_for_status()
    return response


def _json(response: httpx.Response) -> dict | list:
    payload = response.json()
    assert isinstance(payload, (dict, list)), "upstream stopped returning JSON"
    return payload


def test_twse_and_tpex_basic_contracts():
    twse = _json(_get(TWSE_BASIC_URL))
    tpex = _json(_get(TPEX_BASIC_URL))
    assert isinstance(twse, list) and twse
    assert isinstance(tpex, list) and tpex
    assert {"公司代號", "公司名稱"}.issubset(twse[0])
    assert {"SecuritiesCompanyCode", "CompanyName"}.issubset(tpex[0])


@pytest.mark.parametrize(
    ("dataset", "required_keys"),
    [
        ("TaiwanStockFinancialStatements", {"date", "stock_id", "type", "value"}),
        ("TaiwanStockMonthRevenue", {"date", "stock_id", "revenue"}),
        ("TaiwanStockDividend", {"stock_id"}),
    ],
)
def test_finmind_dataset_contracts(dataset: str, required_keys: set[str]):
    payload = _json(
        _get(
            FINMIND_URL,
            dataset=dataset,
            data_id="2330",
            start_date="2024-01-01",
            end_date="2024-12-31",
        )
    )
    assert payload.get("status") == 200
    rows = payload.get("data")
    assert isinstance(rows, list) and rows
    assert required_keys.issubset(rows[0])


def test_gcis_business_contract():
    payload = _json(
        _get(
            GCIS_BUSINESS_URL,
            **{"$format": "json", "$filter": "Business_Accounting_NO eq 22099131"},
        )
    )
    assert isinstance(payload, list) and payload
    assert {"Business_Accounting_NO", "Company_Name", "Cmp_Business"}.issubset(payload[0])
    assert isinstance(payload[0]["Cmp_Business"], list)


def test_twse_revenue_contract():
    payload = _json(_get(TWSE_REVENUE_L_URL))
    assert isinstance(payload, list) and payload
    assert all(
        {"公司代號", "資料年月", "營業收入-當月營收"}.issubset(row)
        for row in payload[:5]
    )


def test_tpex_revenue_contract():
    response = _get(TPEX_REVENUE_O_CSV_URL)
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows and any("公司代號" in cell for cell in rows[0])


def test_twse_ohlcv_contracts():
    stock_day = _json(_get(TWSE_STOCK_DAY_URL, response="json", date="20240101", stockNo="2330"))
    market_index = _get(TWSE_MI_INDEX_URL, response="csv", date="20240105", type="ALLBUT0999")
    assert stock_day.get("stat") in {"OK", "很抱歉，沒有符合條件的資料"}
    assert isinstance(stock_day.get("fields"), list)
    assert market_index.content


def test_tpex_ohlcv_contracts():
    trading = _json(_get(TPEX_TRADING_STOCK_URL, code="6488", date="2024/01/01", id="", response="json"))
    quotes = _json(_get(TPEX_DAILY_QUOTES_URL, date="2024/01/05", id="", response="json", type="EW"))
    assert isinstance(trading, dict) and isinstance(quotes, dict)
    assert "tables" in trading or "aaData" in trading or "stat" in trading
    assert "tables" in quotes or "aaData" in quotes or "stat" in quotes


def test_institutional_contracts():
    twse = _json(_get(TWSE_T86_URL, date="20240105", selectType="ALL", response="json"))
    tpex = _json(_get(TPEX_DAILY_TRADE_URL, date="2024/01/05", type="Daily", sect="EW", response="json"))
    assert isinstance(twse, dict) and "stat" in twse
    assert isinstance(tpex, dict) and ("tables" in tpex or "stat" in tpex)


def test_foreign_ownership_contract():
    response = _get(MI_QFIIS_URL, response="csv", date="20240105", selectType="ALLBUT0999")
    rows = list(csv.reader(io.StringIO(response.content.decode("big5", errors="replace"))))
    assert rows and any("證券代號" in cell for cell in rows[0] + (rows[1] if len(rows) > 1 else []))


def test_valuation_contract():
    payload = _json(_get(TWSE_BWIBBU_URL, response="json", date="20240105", selectType="ALL"))
    assert payload.get("stat") == "OK"
    assert len(payload.get("fields", [])) >= 5
    assert payload.get("data")


def test_mops_contracts():
    financial = httpx.post(
        MOPS_T51SB02_URL,
        data={"TYPEK": "sii", "year": "113", "season": "1"},
        timeout=45.0,
        follow_redirects=True,
        verify=MOPS_SSL_CONTEXT,
    )
    product = httpx.post(
        MOPS_T05ST08_URL,
        data={"encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "TYPEK": "sii", "co_id": "2330"},
        timeout=45.0,
        follow_redirects=True,
        verify=MOPS_SSL_CONTEXT,
    )
    assert financial.status_code == 200 and len(financial.content) > 1000
    assert product.status_code == 200 and len(product.content) > 1000


def test_mops_mopsov_tls_and_revenue_page():
    """I030: mopsov only offers RSA-key-exchange AES-GCM since 2026-11-30; the shared context must
    still reach it with certificate verification on, and a published t21sc03 page must pass the
    I023 completeness check."""
    from app.sources import _mops_revenue_page_complete

    response = httpx.get(
        f"{MOPS_HISTORY_BASE}/sii/t21sc03_114_1_0.html",
        timeout=45.0, follow_redirects=True, verify=MOPS_SSL_CONTEXT,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    assert response.status_code == 200
    assert _mops_revenue_page_complete(response.content.decode("big5", errors="replace"))


def test_ic_chain_contract():
    response = _get("https://ic.tpex.org.tw/introduce.php", ic="6000")
    text = response.text
    assert response.status_code == 200
    assert "main_ic_panel" in text or "產業" in text


def test_yfinance_contract():
    yfinance = pytest.importorskip("yfinance")
    ticker = yfinance.Ticker("2330.TW")
    frame = ticker.quarterly_financials
    assert frame is not None
    assert not frame.empty
    assert any(str(index) in {"Basic EPS", "Net Income", "Operating Income", "Total Revenue"} for index in frame.index)
    # I059：營收列 2026-12 起叫「Operating Revenue」；兩個名字都沒有時 yfinance 營收 TTM 整欄 NULL
    assert {"Total Revenue", "Operating Revenue"} & {str(index) for index in frame.index}

# ---- TAIFEX 臺股期貨 / 臺指選擇權（app/taifex_source.py）------------------------------------
# The adapter's own POST (retries on Cloudflare 520 / 5xx) and decoder are used, so a layout change
# fails here with the dataset, the missing columns and the actual header in the message.

def _taifex(dataset: str, start, end):
    import asyncio

    from app import taifex_source

    content = asyncio.run(taifex_source._post(dataset, start, end))
    return taifex_source.decode_csv(content, dataset)


def test_taifex_quotes_and_put_call_contracts():
    from datetime import date

    from app import taifex_source

    day = date(2024, 12, 2)
    futures = taifex_source.parse_futures(_taifex("futures", day, day))
    assert futures["2024-12-02"]["settlement_price"] == 22822  # official 期貨每日交易行情
    pcr = taifex_source.parse_pcr(_taifex("pcr", day, day))
    assert pcr["2024-12-02"]["put_call_oi_ratio_pct"] == 106.64
    quotes = taifex_source.parse_options(_taifex("options", day, day))["2024-12-02"]
    options = taifex_source.summarize_options(quotes, day, set(futures))
    # two TAIFEX tables, summed independently, must agree exactly
    assert (options["put_open_interest"], options["call_open_interest"]) == (174156, 163310)
    assert (options["put_volume"], options["call_volume"]) == (369290, 304499)


def test_taifex_institutional_contracts_inside_three_year_window():
    from datetime import timedelta

    from app import taifex_source

    end = taifex_source.taipei_today() - timedelta(days=30)
    start = end - timedelta(days=6)                      # one full week → at least one trading day
    fut = taifex_source.parse_inst_futures(_taifex("inst_futures", start, end))
    opt = taifex_source.parse_inst_options(_taifex("inst_options", start, end))
    assert fut and opt, f"no 三大法人 rows for {start}..{end}"
    day = sorted(fut)[-1]
    assert {r["identity_en"] for r in fut[day]} == {"dealer", "investment_trust", "foreign"}
    assert len(opt[day]) == 6


def test_taifex_institutional_rejects_dates_before_window():
    from datetime import timedelta

    import pytest as _pytest

    from app import taifex_source

    old = taifex_source.institutional_floor() - timedelta(days=40)
    with _pytest.raises(taifex_source.Rejected):
        _taifex("inst_futures", old, old + timedelta(days=6))


def test_taifex_openapi_put_call_matches_download():
    """openapi.taifex.com.tw is a separate interface (no date parameter, ~30 days); its latest
    Put/Call row must equal pcRatioDown for the same day."""
    from datetime import datetime

    from app import taifex_source

    rows = httpx.get("https://openapi.taifex.com.tw/v1/PutCallRatio", timeout=45.0,
                     headers={"User-Agent": taifex_source.USER_AGENT}).json()
    assert isinstance(rows, list) and rows
    assert {"Date", "PutVolume", "CallVolume", "PutOI", "CallOI", "PutCallOIRatio%"}.issubset(rows[0])
    latest = rows[0]
    day = datetime.strptime(latest["Date"], "%Y%m%d").date()
    download = taifex_source.parse_pcr(_taifex("pcr", day, day))[day.isoformat()]
    assert download["put_open_interest"] == int(latest["PutOI"])
    assert download["call_open_interest"] == int(latest["CallOI"])
    assert download["put_call_oi_ratio_pct"] == float(latest["PutCallOIRatio%"])


def test_taifex_put_call_open_interest_excludes_contracts_settled_that_day():
    """2024-12-18 is the 202412 monthly final settlement day: pcRatioDown reports put 51755 / call 66304,
    the quote totals without 202412 (whose pre-settlement open interest the quote table still lists)."""
    from datetime import date

    from app import taifex_source

    day = date(2024, 12, 18)
    calendar = set(taifex_source.parse_futures(_taifex("futures", date(2024, 12, 1), date(2024, 12, 31))))
    quotes = taifex_source.parse_options(_taifex("options", day, day))[day.isoformat()]
    summary = taifex_source.summarize_options(quotes, day, calendar)
    pcr = taifex_source.parse_pcr(_taifex("pcr", day, day))[day.isoformat()]
    assert summary["expiring"] == ["202412"]
    assert (summary["put_open_interest"], summary["call_open_interest"]) == (pcr["put_open_interest"], pcr["call_open_interest"])


# ---- MOPS 重大訊息（app/mops_material_info_source.py）------------------------------------------
# t05st02 (one day, whole market) is what the adapter reads. t05st01 (one company, by period) and the TWSE / TPEx
# OpenAPI (latest day only) are separate official outlets of the same filings and are used here as cross-checks.

def _material_info_day(day):
    import asyncio

    from app import mops_material_info_source as source

    return source.parse_day(asyncio.run(source._post_day(day)), day)


def test_material_info_day_page_matches_company_list():
    """2330 on 2024-11-12: the day page and the company list (t05st01) name the same announcements."""
    import re
    from datetime import date

    rows = _material_info_day(date(2024, 11, 12))
    assert len(rows) >= 700, f"t05st02 2024-11-12: only {len(rows)} rows (778 on 2026-12-24)"
    day_page = {(r["spoke_time"].replace(":", ""), r["seq_no"]) for r in rows if r["stock_id"] == "2330"}
    url = "https://mopsov.twse.com.tw/mops/web/ajax_t05st01"
    response = httpx.post(url, timeout=45.0, verify=MOPS_SSL_CONTEXT, headers={"User-Agent": "Mozilla/5.0"}, data={
        "encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "queryName": "co_id", "inpuType": "co_id",
        "TYPEK": "all", "co_id": "2330", "year": "113", "month": "11", "b_date": "", "e_date": ""})
    response.raise_for_status()
    listed = re.findall(
        r"seq_no\.value='(\d+)';[^\n]*?spoke_time\.value='(\d+)';[^\n]*?spoke_date\.value='20241112'", response.text)
    assert listed, f"{url}: no 2024-11-12 rows; {response.text[:200]!r}"
    assert day_page == {(clock.zfill(6), int(seq)) for seq, clock in listed}


def test_material_info_empty_day_is_recognised():
    from datetime import date

    assert _material_info_day(date(1990, 10, 15)) == []


@pytest.mark.parametrize("url, code_field, subject_field, market", [
    ("https://openapi.twse.com.tw/v1/opendata/t187ap04_L", "公司代號", "主旨 ", "sii"),
    ("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O", "SecuritiesCompanyCode", "主旨", "otc"),
])
def test_material_info_openapi_matches_day_page(url, code_field, subject_field, market):
    """OpenAPI has no date parameter: every row of its latest day must be on the MOPS page of that day."""
    from datetime import datetime

    response = httpx.get(url, timeout=45.0, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    rows = response.json()
    assert isinstance(rows, list) and rows, f"{url}: no rows"
    required = {code_field, subject_field, "發言日期", "發言時間", "符合條款", "事實發生日", "說明"}
    assert required <= set(rows[0]), f"{url}: missing {required - set(rows[0])}; got {sorted(rows[0])}"
    latest = max(r["發言日期"] for r in rows)
    day = datetime.strptime(str(int(latest) + 19110000), "%Y%m%d").date()
    page = {(r["stock_id"], r["spoke_time"].replace(":", "")) for r in _material_info_day(day) if r["market"] == market}
    api = {(r[code_field], r["發言時間"].zfill(6)) for r in rows if r["發言日期"] == latest}
    assert api <= page, f"{url} {day}: not on the MOPS day page: {sorted(api - page)[:5]}"
