"""Opt-in live contract checks for every upstream family used by app/main.py.

Run with::

    RUN_UPSTREAM_CONTRACT_TESTS=1 pytest -m upstream_contract -q

The default test run skips these network checks so ordinary CI is not coupled
to upstream rate limits or temporary outages.

mopsov.twse.com.tw disallows automated access, so nothing here may call it: its contract
tests are in tests/mopsov_local and only run by hand (tests/pipeline/test_on_demand_seeds.py checks).
"""
from __future__ import annotations

import csv
import io
import os

import httpx
import pytest

from app.foreign_ownership_source import MI_QFIIS_URL
from app.institutional_source import TPEX_DAILY_TRADE_URL, TWSE_T86_URL
from app.ohlcv_source import (
    TPEX_DAILY_QUOTES_URL,
    TPEX_TRADING_STOCK_URL,
    TWSE_MI_INDEX_URL,
    TWSE_STOCK_DAY_URL,
)
from app.sources import (
    FINMIND_URL,
    GCIS_BUSINESS_URL,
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
# What the service uses: the OpenAPI (latest day) and FinMind (other days). CI group `taifex`.

def _taifex_openapi(dataset: str) -> list[dict]:
    import asyncio

    from app import taifex_openapi
    from app.errors import UpstreamBlockedError
    from tests.upstream_block import skip_not_verified

    try:
        return asyncio.run(taifex_openapi._download(dataset))
    except UpstreamBlockedError as exc:
        skip_not_verified(str(exc))


@pytest.mark.parametrize("dataset", ["futures", "options", "pcr", "inst_futures", "inst_options"])
def test_taifex_openapi_contract(dataset):
    """Layout, one day only (`pcr`: a list), complete, and readable by the adapter's parser."""
    from app import taifex_openapi, taifex_source

    rows = _taifex_openapi(dataset)
    day = taifex_openapi.check(dataset, rows, taifex_source.taipei_today())
    if day is None:
        pytest.skip(f"{dataset}: only the night session of the next trading day is out")
    parsed = taifex_source.PARSERS[dataset](taifex_openapi.to_taifex_rows(dataset, rows))
    assert parsed[day.isoformat()]
    if dataset == "pcr":
        assert len(parsed) >= 10
        for summary in parsed.values():
            ratio = summary["put_open_interest"] / summary["call_open_interest"] * 100
            assert abs(ratio - summary["put_call_oi_ratio_pct"]) < 0.01, summary


def test_taifex_finmind_quotes_give_the_published_put_call_ratio():
    """The expiry rule and FinMind's quotes together: a monthly settlement day (2024-12-18, official values)."""
    import asyncio
    from datetime import date

    from app import taifex_finmind, taifex_source

    day = date(2024, 12, 18)
    futures = taifex_source.parse_futures(asyncio.run(taifex_finmind.fetch("futures", date(2024, 12, 1), date(2024, 12, 31))))
    assert len(futures) == 22
    quotes = taifex_source.parse_options(asyncio.run(taifex_finmind.fetch("options", day, day)))[day.isoformat()]
    summary = taifex_source.summarize_options(quotes, day, set(futures))
    assert summary["expiring"] == ["202412"]
    assert (summary["put_open_interest"], summary["call_open_interest"]) == (51755, 66304)


def test_taiwan_vix_estimate_is_near_the_published_index():
    """The estimate on real quotes: TAIFEX's own index closed at 13.06 on 2024-01-23 (as quoted by a futures broker)."""
    import asyncio
    from datetime import date

    from app import taifex_finmind, taifex_source, taiwan_vix_estimate

    day = date(2024, 1, 23)
    options = taifex_source.parse_txo_settlements(asyncio.run(taifex_finmind.fetch("options", day, day)))[day.isoformat()]
    futures = taifex_source.parse_tx_closes(asyncio.run(taifex_finmind.fetch("futures", day, day)))[day.isoformat()]
    prices = {m: {float(k): dict(zip(("call", "put"), pair)) for k, pair in strikes.items()} for m, strikes in options.items()}
    result = taiwan_vix_estimate.estimate(day, prices, futures)
    assert abs(result["vix_estimate"] - 13.06) < 0.5, result


def test_taifex_finmind_institutional_contract():
    import asyncio
    from datetime import date

    from app import taifex_finmind, taifex_source

    day = date(2024, 12, 2)
    futures = taifex_source.parse_inst_futures(asyncio.run(taifex_finmind.fetch("inst_futures", day, day)))["2024-12-02"]
    options = taifex_source.parse_inst_options(asyncio.run(taifex_finmind.fetch("inst_options", day, day)))["2024-12-02"]
    assert {r["identity_en"]: r["net_open_interest"] for r in futures}["foreign"] == -37509   # official
    assert len(futures) == 3 and len(options) == 6


# The CSV download of www.taifex.com.tw, off by default (`TAIFEX_DOWNLOAD=1`). CI group `taifex-download`.
# The adapter's own POST (retries on Cloudflare 520 / 5xx) and decoder are used, so a layout change
# fails here with the dataset, the missing columns and the actual header in the message.
# Only Cloudflare's challenge page skips, as NOT VERIFIED (tests/upstream_block.py); anything else fails.

_taifex_blocked = None  # the first block of this run: later tests skip without asking the site again


def _taifex(dataset: str, start, end):
    import asyncio

    from app import taifex_source
    from app.errors import UpstreamBlockedError
    from tests.upstream_block import skip_not_verified

    global _taifex_blocked
    if _taifex_blocked is None:
        try:
            content = asyncio.run(taifex_source._post(dataset, start, end))
        except UpstreamBlockedError as exc:
            _taifex_blocked = str(exc)
    if _taifex_blocked is not None:
        skip_not_verified(_taifex_blocked)
    return taifex_source.decode_csv(content, dataset)


def test_taifex_download_quotes_and_put_call_contracts():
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


def test_taifex_download_institutional_contracts_inside_three_year_window():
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


def test_taifex_download_institutional_rejects_dates_before_window():
    from datetime import timedelta

    import pytest as _pytest

    from app import taifex_source

    old = taifex_source.institutional_floor() - timedelta(days=40)
    with _pytest.raises(taifex_source.Rejected):
        _taifex("inst_futures", old, old + timedelta(days=6))


def test_taifex_download_put_call_matches_openapi():
    """Two separate interfaces: the latest OpenAPI Put/Call row must equal pcRatioDown for the same day."""
    from app import taifex_openapi, taifex_source

    latest = _taifex_openapi("pcr")[0]
    day = taifex_openapi.row_day(latest)
    download = taifex_source.parse_pcr(_taifex("pcr", day, day))[day.isoformat()]
    assert download["put_open_interest"] == int(latest["PutOI"])
    assert download["call_open_interest"] == int(latest["CallOI"])
    assert download["put_call_oi_ratio_pct"] == float(latest["PutCallOIRatio%"])


def test_taifex_download_put_call_open_interest_excludes_contracts_settled_that_day():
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


# ---- 重大訊息 OpenAPI -----------------------------------------------------------------------------
# The TWSE / TPEx OpenAPI (latest day only) publish the same filings as the MOPS page the adapter reads. The
# row-by-row comparison with that page is in tests/mopsov_local, because it needs mopsov.

@pytest.mark.parametrize("url, code_field, subject_field", [
    ("https://openapi.twse.com.tw/v1/opendata/t187ap04_L", "公司代號", "主旨 "),
    ("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O", "SecuritiesCompanyCode", "主旨"),
])
def test_material_info_openapi_contract(url, code_field, subject_field):
    from datetime import datetime

    response = httpx.get(url, timeout=45.0, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    rows = response.json()
    assert isinstance(rows, list) and rows, f"{url}: no rows"
    required = {code_field, subject_field, "發言日期", "發言時間", "符合條款", "事實發生日", "說明"}
    assert required <= set(rows[0]), f"{url}: missing {required - set(rows[0])}; got {sorted(rows[0])}"
    datetime.strptime(str(int(max(r["發言日期"] for r in rows)) + 19110000), "%Y%m%d")


# ---- 登記工廠名錄（app/factory_registry_source.py）------------------------------------------------

def test_factory_registry_zip_contract():
    """One ZIP, one CSV, the columns the adapter needs, about 100,000 factories. Default headers, one request."""
    import csv
    import io

    from app import factory_registry_source as source

    response = httpx.get(source.ZIP_URL, timeout=45.0, follow_redirects=True)
    response.raise_for_status()
    filename, content = source.unzip_csv(response.content)
    assert source.data_month(filename), f"{source.ZIP_URL}: file name changed: {filename}"
    header, *rows = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""))
    assert set(source.COLUMNS) <= set(header), f"{source.ZIP_URL}: missing {set(source.COLUMNS) - set(header)}; got {header}"
    assert len(rows) >= source.MIN_ROWS, f"{source.ZIP_URL}: only {len(rows)} rows"
    assert {len(r) for r in rows} == {len(header)}
    tax_id = header.index("統一編號")
    assert any(r[tax_id] == "22099131" for r in rows), "no factory of 2330 (tax id 22099131)"


# ---- 美國公債殖利率與 WTI（app/us_macro_source.py）-------------------------------------------------

@pytest.mark.parametrize("key", ["h15", "eia"])
def test_us_macro_file_contract(key):
    """The whole-history file parses, passes the adapter's checks and is not stale. Default headers, one request."""
    from datetime import timedelta

    from app import us_macro_source

    url = {"h15": us_macro_source.H15_URL, "eia": us_macro_source.EIA_URL}[key]
    response = httpx.get(url, timeout=45.0, follow_redirects=True)
    response.raise_for_status()
    values, today = us_macro_source.SOURCES[key].parse(response.content), us_macro_source.taipei_today()
    us_macro_source.check_values(values, today)
    for series_id, days in values.items():
        valued = [d for d, v in days.items() if v is not None]
        assert len(valued) > 9000, f"{url}: {series_id} has only {len(valued)} values"
        assert max(valued) >= today - timedelta(days=14), f"{url}: {series_id} stops on {max(valued)}"


# ---- SEC EDGAR（app/sec_edgar_source.py，需要 SEC_USER_AGENT；公司的聯絡資訊只由 app/sec_client.py 送出）--------

def _sec_json(url):
    import asyncio

    from app import sec_client
    from tests.upstream_block import skip_without_sec_contact

    skip_without_sec_contact()
    return asyncio.run(sec_client.fetch_json(url))


def test_sec_submissions_contract():
    """The filing list parses, and acceptance times are UTC: EDGAR takes filings from 06:00 to 22:00 US Eastern."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app import sec_edgar_source as sec

    body = _sec_json(sec.SUBMISSIONS_URL + "CIK0000320193.json")
    filings, profile = sec.parse_filings([body["filings"]["recent"]]), sec.parse_profile(body)
    assert profile["name"] == "Apple Inc." and {"ticker": "AAPL", "exchange": "Nasdaq"} in profile["tickers"]
    assert {"10-K", "10-Q", "8-K"} <= {f["form"] for f in filings} and any("2.02" in f["items"] for f in filings)
    hours = [datetime.fromisoformat(f["accepted_at"]).astimezone(ZoneInfo("America/New_York")).hour for f in filings]
    assert min(hours) >= 6 and max(hours) < 22


def test_sec_companyfacts_contract():
    """Known values of Apple's fiscal 2023 (10-K of 2023-11-03, income statement)."""
    from app import sec_edgar_source as sec

    facts = sec.parse_facts(_sec_json(sec.FACTS_URL + "CIK0000320193.json"))
    year = {(c, r[2]) for c in facts for rows in facts[c].values() for r in rows if r[:2] == ["2022-09-25", "2023-09-30"]}
    assert ("us-gaap:NetIncomeLoss", 96995000000) in year and ("us-gaap:EarningsPerShareDiluted", 6.13) in year
    assert ("us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax", 383285000000) in year


def test_sec_filing_document_contract():
    """The document link built from the filing list opens, and its text has the revenue that companyfacts gives."""
    import asyncio

    from app import sec_client, sec_edgar_source as sec
    from tests.upstream_block import skip_without_sec_contact

    skip_without_sec_contact()
    url = f"{sec.ARCHIVES_URL}/320193/000032019323000106/aapl-20230930.htm"
    assert url == sec.filing_url(320193, {"accession_number": "0000320193-23-000106", "primary_document": "aapl-20230930.htm"})
    assert b"383,285" in asyncio.run(sec_client.fetch(url))


def test_sec_ticker_list_contract():
    from app import sec_edgar_source as sec

    table = _sec_json(sec.TICKERS_URL)
    assert table["fields"] == ["cik", "name", "ticker", "exchange"] and len(table["data"]) > 5000
    listed = {row[0] for row in table["data"]}
    gone = [r.ticker for r in sec.scope().values() if r.note != "predecessor" and r.cik not in listed]
    assert len(gone) <= 10, f"no longer listed, update {sec.SCOPE_FILE.name}: {gone}"
