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
from tests import live_retry

pytestmark = pytest.mark.upstream_contract

LIVE = os.getenv("RUN_UPSTREAM_CONTRACT_TESTS") == "1"
pytestmark = [
    pytest.mark.upstream_contract,
    pytest.mark.skipif(not LIVE, reason="set RUN_UPSTREAM_CONTRACT_TESTS=1"),
]


def _get(url: str, **params) -> httpx.Response:
    return live_retry.get(url, params=params, timeout=45.0, follow_redirects=True, verify=False)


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
    futures = taifex_source.parse_futures(live_retry.call(lambda: asyncio.run(taifex_finmind.fetch("futures", date(2024, 12, 1), date(2024, 12, 31)))))
    assert len(futures) == 22
    quotes = taifex_source.parse_options(live_retry.call(lambda: asyncio.run(taifex_finmind.fetch("options", day, day))))[day.isoformat()]
    summary = taifex_source.summarize_options(quotes, day, set(futures))
    assert summary["expiring"] == ["202412"]
    assert (summary["put_open_interest"], summary["call_open_interest"]) == (51755, 66304)


def test_taiwan_vix_estimate_is_near_the_published_index():
    """The estimate on real quotes: TAIFEX's own index closed at 13.06 on 2024-01-23 (as quoted by a futures broker)."""
    import asyncio
    from datetime import date

    from app import taifex_finmind, taifex_source, taiwan_vix_estimate

    day = date(2024, 1, 23)
    options = taifex_source.parse_txo_settlements(live_retry.call(lambda: asyncio.run(taifex_finmind.fetch("options", day, day))))[day.isoformat()]
    futures = taifex_source.parse_tx_closes(live_retry.call(lambda: asyncio.run(taifex_finmind.fetch("futures", day, day))))[day.isoformat()]
    prices = {m: {float(k): dict(zip(("call", "put"), pair)) for k, pair in strikes.items()} for m, strikes in options.items()}
    result = taiwan_vix_estimate.estimate(day, prices, futures)
    assert abs(result["vix_estimate"] - 13.06) < 0.5, result


def test_taifex_finmind_institutional_contract():
    import asyncio
    from datetime import date

    from app import taifex_finmind, taifex_source

    day = date(2024, 12, 2)
    futures = taifex_source.parse_inst_futures(live_retry.call(lambda: asyncio.run(taifex_finmind.fetch("inst_futures", day, day))))["2024-12-02"]
    options = taifex_source.parse_inst_options(live_retry.call(lambda: asyncio.run(taifex_finmind.fetch("inst_options", day, day))))["2024-12-02"]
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

    response = live_retry.get(url, timeout=45.0, headers={"User-Agent": "Mozilla/5.0"})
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
    from app.errors import is_cloudflare_block_page
    from tests.upstream_block import skip_not_verified

    try:
        response = live_retry.get(source.ZIP_URL, timeout=45.0, follow_redirects=True)
    except httpx.HTTPStatusError as exc:
        if is_cloudflare_block_page(exc.response):
            skip_not_verified(str(exc), "block")
        raise
    filename, content = source.unzip_csv(response.content)
    assert source.data_month(filename), f"{source.ZIP_URL}: file name changed: {filename}"
    header, *rows = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""))
    assert set(source.COLUMNS) <= set(header), f"{source.ZIP_URL}: missing {set(source.COLUMNS) - set(header)}; got {header}"
    assert len(rows) >= source.MIN_ROWS, f"{source.ZIP_URL}: only {len(rows)} rows"
    assert {len(r) for r in rows} == {len(header)}
    tax_id = header.index("統一編號")
    assert any(r[tax_id] == "22099131" for r in rows), "no factory of 2330 (tax id 22099131)"


# ---- 美國公債殖利率與 WTI（app/us_macro_source.py）-------------------------------------------------

def test_us_macro_h10_exchange_rates():
    """The three currencies parse and are not stale."""
    from datetime import date, timedelta

    from app import us_fx_source

    response = live_retry.get(us_fx_source.H10_URL, timeout=45.0)
    found = us_fx_source.parse(response.content)
    for currency, days in found.items():
        assert len(days) > 6000, currency
        assert date.fromisoformat(max(days)) >= date.today() - timedelta(days=us_fx_source.MAX_AGE_DAYS), currency
    newest = {currency: days[max(days)] for currency, days in found.items()}
    assert 20 < newest["TWD"] < 45 and 5 < newest["CNY"] < 9 and 0.6 < newest["EUR"] < 1.2      # units for one dollar


@pytest.mark.parametrize("key", ["h15", "eia"])
def test_us_macro_file_contract(key):
    """The whole-history file parses, passes the adapter's checks and is not stale. Default headers, one request."""
    from datetime import timedelta

    from app import us_macro_source

    url = {"h15": us_macro_source.H15_URL, "eia": us_macro_source.EIA_URL}[key]
    response = live_retry.get(url, timeout=45.0, follow_redirects=True)
    values, today = us_macro_source.SOURCES[key].parse(response.content), us_macro_source.taipei_today()
    us_macro_source.check_values(values, today)
    for series_id, days in values.items():
        valued = [d for d, v in days.items() if v is not None]
        assert len(valued) > 9000, f"{url}: {series_id} has only {len(valued)} values"
        assert max(valued) >= today - timedelta(days=14), f"{url}: {series_id} stops on {max(valued)}"


# ---- 美國 HS4 貿易（app/us_trade_source.py，需要 CENSUS_API_KEY）-------------------------------------

@pytest.mark.parametrize("flow", ["imports", "exports"])
def test_us_trade_year_contract(flow):
    """One complete year: the adapter's checks pass (HS4 rows add up to the total) and the main items are there.
    Two requests; the newest months are read by tests/live_sql."""
    import asyncio

    from app import us_trade_source
    from tests.upstream_block import skip_without_census_key

    skip_without_census_key()
    assert us_trade_source.API_URL == "https://api.census.gov/data/timeseries/intltrade"
    year = us_trade_source.taipei_today().year - 1
    rows = asyncio.run(us_trade_source._fetch_year(flow, year))
    values = {(month, country, hs4): value for month, country, hs4, value, _, _ in rows}
    for hs4 in ("8542", "8471", "8473", "8517"):
        assert values[f"{year}-06", us_trade_source.ALL_COUNTRIES, hs4] > values[f"{year}-06", us_trade_source.TAIWAN, hs4] > 0


# ---- UN Comtrade（app/comtrade_source.py，需要 COMTRADE_API_KEY；輸出不含資料，見 tests/comtrade_live.py）----------

def test_comtrade_contract(tmp_path, monkeypatch, record_property):
    """Five requests: the release list and one closed year of three countries in all slices. The area names need no key."""
    from app import comtrade_source
    from tests import comtrade_live as live

    assert comtrade_source.API_URL.startswith("https://comtradeapi.un.org/data/v1/get")
    assert comtrade_source.AVAILABILITY_URL.startswith("https://comtradeapi.un.org/data/v1/getDa")
    assert comtrade_source.AREAS_URL == "https://comtradeapi.un.org/files/v1/app/reference/partnerAreas.json"
    countries = frozenset({comtrade_source.TAIWAN, comtrade_source.USA, live.MEXICO})
    used = live.fetch_small(tmp_path, monkeypatch, countries, live.MAX_REQUESTS["contract"])
    values = live.check_values(tmp_path)
    with live.private():
        body = comtrade_source.get_trade("A", "TWN", "USA", "8542", "X", comtrade_source.taipei_today(), live.YEAR, live.YEAR)
        large = body["items"][0]["status"] == "reported" and body["items"][0]["value_usd"] > 1e9
    live.check(large, "Taiwan's exports of 8542 to the US are missing or far too small")
    record_property("live", f"UN Comtrade contract: {used} requests, {values} values checked, all relations hold")


# ---- 歐噴 OpenFun 公告歷史庫（需要 OPENFUN_TOKEN；連同公司登記共 5 次請求，失敗訊息只有筆數，見 tests/openfun_live.py）--------

def test_openfun_day_contract():
    """One request: the token may read the archive, and a known day has the known rows and fields."""
    from app import openfun_announcements_source as openfun
    from tests import openfun_live as live

    live.report(live.day_problems(live.call(lambda: openfun._fetch_day(live.DAY))))


def test_openfun_paging_contract(monkeypatch):
    """Two requests: `search_after` continues after a full page without losing or repeating a row."""
    from app import openfun_announcements_source as openfun
    from tests import openfun_live as live

    monkeypatch.setattr(openfun, "PAGE_SIZE", 3)
    live.report(live.day_problems(live.call(lambda: openfun._fetch_day(live.DAY))))


def test_openfun_window_limit_contract():
    """One request: asking for more rows than the limit is refused, not cut short."""
    from app import openfun_announcements_source as openfun, openfun_client
    from app.errors import UpstreamFetchError
    from tests import openfun_live as live

    assert openfun.PAGE_SIZE <= live.WINDOW_LIMIT
    body = {"size": live.WINDOW_LIMIT + 1, "_source": False, "query": openfun._query(live.DAY, None)["query"]}

    async def refused():
        try:
            await openfun_client.request_json("POST", openfun.SEARCH_URL, json=body)
        except UpstreamFetchError as exc:
            if live.error_label(exc) != "UpstreamFetchError (400)":
                raise
            return True
        return False

    live.report([] if live.call(refused) else [f"{live.WINDOW_LIMIT + 1} rows were accepted, the limit has changed"])


def test_openfun_company_history_contract():
    """One request: the change log of a known company still yields the known versions, without a break."""
    from app import openfun_company_source as company
    from tests import openfun_live as live

    live.report(live.company_problems(live.call(lambda: company._fetch(live.TAX_ID))))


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
    import json

    from app import sec_edgar_source as sec, us_listed_source

    table = _sec_json(sec.TICKERS_URL)
    assert table["fields"] == ["cik", "name", "ticker", "exchange"]
    rows, left_out = us_listed_source.parse(json.dumps(table).encode())
    us_listed_source.check_complete(rows, left_out)
    listed = {row[0] for row in table["data"]}
    gone = [r.ticker for r in sec.scope().values() if r.note != "predecessor" and r.cik not in listed]
    assert len(gone) <= 10, f"no longer listed, update {sec.SCOPE_FILE.name}: {gone}"


def test_sec_full_text_search_contract():
    """Every page arrives, and the sentence that NVIDIA's 10-K of fiscal 2024 has about TSMC is found and classified."""
    import asyncio
    from datetime import date

    from app import sec_aliases, sec_client, sec_filing_text as text, sec_text_search
    from tests.upstream_block import skip_without_sec_contact

    skip_without_sec_contact()
    rows = asyncio.run(sec_text_search.search_all('"TSMC" OR "Taiwan Semiconductor Manufacturing"', date(2023, 1, 1),
                                                  date(2024, 12, 31), ["10-K"], [1045810]))
    annual = {r["document"]: r for r in rows if r["document_type"] == "10-K"}
    assert "nvda-20240128.htm" in annual and all(r["form"] == "10-K" for r in annual.values())
    row = annual["nvda-20240128.htm"]
    found = text.read_document(asyncio.run(sec_client.fetch(row["url"])), text.Matcher(sec_aliases.build([])), "10-K",
                               row["filing_date"])
    assert ("2330", "supplier") in {(m["stock_id"], m["relation"]) for m in found}


def test_sec_agreement_contract():
    """The Item code of the filing list leads to the section with the agreement."""
    import asyncio

    from app import sec_edgar_source as sec, sec_filing_text as text

    body = _sec_json(sec.SUBMISSIONS_URL + "CIK0001045810.json")
    filing = next(f for f in sec.parse_filings([body["filings"]["recent"]]) if f["form"] == "8-K" and "1.01" in f["items"])
    answer = asyncio.run(text.fetch_agreement({**filing, "url": sec.filing_url(1045810, filing)}))
    assert answer["status"] in ("extracted", "shared_section", "refers_elsewhere") and answer["excerpt"]


def test_sec_name_registry_contract():
    """The first lines of the registry of importers and exporters (100 MB, so not all of it): columns and a row."""
    import httpx

    from app import sec_aliases

    head = b""
    with httpx.stream("GET", sec_aliases.REGISTRY_URL, timeout=60, follow_redirects=True) as resp:
        assert resp.status_code == 200
        for part in resp.iter_bytes(65536):
            head += part
            if len(head) > 200_000:
                break
    lines = head.decode("utf-8-sig", errors="ignore").splitlines()[:-1]
    assert len(sec_aliases.parse_registry(lines, {}) or []) == 0          # raises when a column is missing
    assert len(lines) > 500


# ---- Finnhub（app/finnhub_news_source.py，需要 FINNHUB_API_KEY；輸出不含新聞，見 tests/finnhub_live.py）----------
def test_finnhub_company_news_contract(tmp_path, monkeypatch, record_property):
    """One quiet week is stored whole, and a busy week is cut at the known cap (2 requests)."""
    import asyncio
    from datetime import datetime, time, timedelta, timezone

    from app import finnhub_client, finnhub_news_source as src
    from tests import finnhub_live as live

    assert finnhub_client.API_URL == "https://finnhub.io/api/v1"
    expected = live.fetch_small(tmp_path, monkeypatch)
    end = src._now().date() - timedelta(days=4)
    items, full = live.call(lambda: asyncio.run(src.fetch_window(live.BUSY, end - timedelta(days=6), end)))
    live.check(full, f"{len(items)} articles in a busy week: the cap is no longer {src.CAP}, windows would be cut unnoticed")
    live.check(max(i["published_stamp"] for i in items) >= datetime.combine(end, time(), timezone.utc).timestamp(), "a cut answer no longer keeps the newest articles")
    record_property("live", f"Finnhub: {expected['finnhub_news_day'][0]} days stored, the cap holds")
