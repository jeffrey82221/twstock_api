"""FastAPI 入口。

本檔同時負責產出 Swagger / OpenAPI 文件 — 每個 endpoint 都標註：
1. 上游資料源網站正式名稱
2. 上游 API URL 與呼叫方式（input / output）
3. 上游回應如何被處理成本 endpoint 的輸出
"""
from __future__ import annotations

import asyncio
import logging
import re

from datetime import date, datetime, timedelta

from typing import Literal

from fastapi import FastAPI, HTTPException, Path as ApiPath, Query

logger = logging.getLogger("twstock_api.main")
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from . import comtrade_source, factory_registry_source, finmind_news_source, finnhub_news_source, foreign_ownership_source, icchain, institutional_source, mops_financial_analysis, mops_material_info_source, mops_quarterly_financials, ohlcv_source, openfun_announcements_source, openfun_company_source, sec_annual_filings, sec_edgar_source, sec_filing_text, sec_text_search, taifex_source, taiwan_vix_estimate, twse_sbl_source, us_history_source, us_listed_source, us_macro_source, us_price_source, us_trade_source, us_valuation, valuation_source
from .request_deadline import run_with_deadline, shared
from .errors import UpstreamQuotaError
from .sources import UpstreamFetchError
from .schemas import (
    SecAnnualUpdateBusinessResponse,
    SecAnnualUpdateListResponse,
    SecAnnualUpdateSubsidiariesResponse,
    SecBusinessResponse,
    SecSubsidiariesResponse,
    BusinessItemsResponse,
    ChainResponse,
    ChainsListResponse,
    CompanyBasicResponse,
    CompanyResponse,
    CompanyValueChainResponse,
    DividendHistoryResponse,
    DividendResponse,
    FinancialsResponse,
    HealthResponse,
    InstitutionalNetBuySellResponse,
    MarketDerivativesSummaryResponse,
    TaiwanVixEstimateResponse,
    MarketMaterialInfoResponse,
    CompanyFactoriesResponse,
    FactorySnapshotsResponse,
    ListedFactoriesResponse,
    ComtradeChangeListResponse,
    ComtradeChangesResponse,
    ComtradeTradeResponse,
    UsMacroChangeListResponse,
    UsMacroChangesResponse,
    UsMacroSeriesResponse,
    UsTradeChangeListResponse,
    UsTradeChangesResponse,
    UsTradeSeriesResponse,
    Sp500Response,
    Sp500UpdateResponse,
    UsHistoryPricesResponse,
    UsHistoryUpdateListResponse,
    UsListedCheckResponse,
    UsListedChecksResponse,
    UsListedResponse,
    UsListedTickerResponse,
    UsHistoryUpdatePricesResponse,
    UsStockPricesResponse,
    UsStockUpdateListResponse,
    UsStockUpdatePricesResponse,
    UsStockUpdateValuationResponse,
    UsValuationResponse,
    FinnhubNewsResponse,
    FinnhubUpdateListResponse,
    FinnhubUpdateResponse,
    SecFilingsResponse,
    SecFinancialsResponse,
    SecSearchResponse,
    SecTextUpdateAgreementsResponse,
    SecTextUpdateListResponse,
    SecTextUpdateMentionsResponse,
    SecTextUpdateScansResponse,
    SecTwAliasResponse,
    SecTwMentionsResponse,
    SecUpdateFilingsResponse,
    SecUpdateFinancialsResponse,
    SecIndexCompaniesResponse,
    SecUpdateListResponse,
    SecUpdateProfileResponse,
    CompanyMaterialInfoResponse,
    CompanyRegistrationResponse,
    CompanyRegistrationVersionsResponse,
    OpenFunCompanyMaterialInfoResponse,
    OpenFunMarketMaterialInfoResponse,
    MarketValuationSummaryResponse,
    CompanyValuationResponse,
    FinancialAnalysisResponse,
    FinMindNewsResponse,
    MopsQuarterlyFinancialsResponse,
    ForeignOwnershipResponse,
    SblHistoryResponse,
    OhlcvResponse,
    ProductRevenueFilersResponse,
    ProductRevenueResponse,
    RevenueResponse,
    SearchResponse,
)
from .service import (
    query,
    query_basic,
    query_business_items,
    query_dividend,
    query_dividend_history,
    query_dividend_history_yfinance,
    query_dividend_yfinance,
    query_revenue_twse,
    query_financials,
    query_financials_yfinance,
    query_product_revenue,
    query_product_revenue_filers,
    query_revenue,
    query_value_chain,
    search_companies,
)

# ---- OpenAPI 描述 ----
API_DESCRIPTION = """
**TWStock Query** — 整合多個免費公開資料源，提供任一台股上市/上櫃公司的基本資料、
財報衍生 KPI（EPS、營收、淨利、營業利潤率、營收成長率、股利）與產業價值鏈定位。

## 上游資料源

| 來源 | 正式名稱 | URL |
| --- | --- | --- |
| **TWSE** | 證券交易所 OpenAPI — 上市公司基本資料 t187ap03_L | <https://openapi.twse.com.tw/v1/opendata/t187ap03_L> |
| **TPEx** | 櫃買中心 OpenAPI — 上櫃公司基本資料 mopsfin_t187ap03_O | <https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O> |
| **FinMind** | FinMind v4 開放金融資料庫 | <https://api.finmindtrade.com/api/v4/data> |
| **GCIS** | 經濟部商工登記公示資料 — 公司登記基本資料 | <https://data.gcis.nat.gov.tw/od/data/api/236EE382-4942-41A9-BD03-CA0709025E7C> |
| **TPEx IC** | 櫃買中心 產業價值鏈資訊平台 | <https://ic.tpex.org.tw/> |

## 共通設計
- `as_of` 可指定任一日期回推 TTM/年化值（不傳則用今天）。
- 所有上游皆免費、無需 token。
- 各上游皆在記憶體有 TTL 快取（基本資料 24h、FinMind 1h、商工 24h、產業價值鏈 7 天）。
- 每個 endpoint 回應的 Pydantic 欄位 `description` 都記載對應上游欄位與處理邏輯，請直接在
  「Schema」分頁展開欄位細節。
"""

app = FastAPI(
    title="台灣上市櫃公司查詢 API",
    description=API_DESCRIPTION,
    version="1.1.0",
    contact={
        "name": "TWStock Query",
        "url": "https://ic.tpex.org.tw/",
    },
    openapi_tags=[
        {"name": "Company (aggregated)", "description": "聚合 endpoint：一次拿齊六項資訊"},
        {"name": "Company (per-source)", "description": "按資料源拆分的 6 個獨立 endpoint"},
        {"name": "Market Data", "description": "日 OHLCV 行情（TWSE + TPEx 融合，智能切換 per-day / per-stock-per-month 策略）"},
        {"name": "Search", "description": "公司搜尋"},
        {"name": "Value Chain", "description": "產業價值鏈（櫃買中心 ic.tpex.org.tw）"},
        {"name": "System", "description": "健康檢查"},
    ],
)


@app.exception_handler(UpstreamFetchError)
async def upstream_fetch_error_handler(request, exc: UpstreamFetchError):
    return JSONResponse(status_code=503, content={"detail": f"upstream unavailable: {exc}"})


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@app.on_event("startup")
async def _on_startup() -> None:
    # 啟動時依磁碟快取快速還原；若無快取則背景抓取。
    await icchain.ensure_loaded(background=True)


# =====================================================================
# System
# =====================================================================
@app.get(
    "/api/health",
    response_model=HealthResponse,
    tags=["System"],
    summary="服務健康檢查 + 產業價值鏈載入狀態",
    description=(
        "回傳本服務是否可用，以及 `ic.tpex.org.tw` 47 條產業鏈背景載入進度。\n\n"
        "**處理流程**：\n"
        "1. 不呼叫任何外部 API，只回讀程序內部狀態。\n"
        "2. `icchain.status()` 來自 `app/icchain.py` 的全域 dict（記錄 loaded / loading / chains / companies / age_seconds）。"
    ),
)
async def health():
    return {"ok": True, "icchain": icchain.status()}


# =====================================================================
# Value Chain
# =====================================================================
@app.get(
    "/api/chains",
    response_model=ChainsListResponse,
    tags=["Value Chain"],
    summary="列出全部 47 條產業鏈",
    description=(
        "**資料源**：櫃買中心 · 產業價值鏈資訊平台 <https://ic.tpex.org.tw/>。\n\n"
        "**上游 API**：無 JSON API。本清單來自 `app/icchain.py::IC_CHAINS` 常數（依研究報告整理自首頁下拉選單）。\n\n"
        "**處理流程**：\n"
        "1. 直接回傳 `IC_CHAINS` 內的 `(ic_code, ic_name)` 列表。\n"
        "2. 同時附帶 `icchain.status()` 讓前端判斷下一步可否呼叫 `/api/chain/{ic_code}`。"
    ),
)
async def api_list_chains():
    return {"chains": icchain.list_chains(), "status": icchain.status()}


def _is_depositary_receipt(b: dict) -> bool:
    """臺灣存託憑證（TDR，簡稱以「-DR」結尾，多數統編為 00000000）不是本國公司，排除在 company_list 母體外。"""
    return (b.get("short_name") or "").strip().endswith("-DR") or (b.get("tax_id") or "").strip("0 ") == ""


# 兩個市場的公司數下限：低於此數代表上游只回了一部分（或其中一個市場失敗），不可當成完整母體。
_LISTED_MIN_COUNT = {"上市": 500, "上櫃": 300}


@app.get(
    "/api/companies/listed",
    tags=["Company"],
    summary="全部上市、上櫃公司代號（company_list 的官方母體）",
    description=(
        "**資料源**：TWSE OpenAPI `t187ap03_L`（上市公司基本資料）＋ TPEx OpenAPI `mopsfin_t187ap03_O`"
        "（上櫃公司基本資料），與 `/api/company/{stock_id}/basic` 共用 `load_basic_table()`。\n\n"
        "**用途**：`db/poc/listed_company_list.sql`（DAG 根節點 seed）讀它，讓 `company_list` 不再只有"
        "產業價值鏈平台收錄的公司（verify_questions I028：上市 100、上櫃 31 家原本進不了管線）。\n\n"
        "排除臺灣存託憑證（簡稱 `-DR`、統編 00000000），它們不是本國公司。\n\n"
        "**錯誤**：任一市場的公司數低於下限（上市 500、上櫃 300），或 35 秒內讀不完時回 503，不回部分清單。"
    ),
)
async def api_list_listed_companies():
    # The limit is below Postgres's 45 s http.timeout_msec, so a stuck upstream is named instead of only timing out.
    from .delisted_source import TOTAL_BUDGET_S, loading_source
    from .sources import load_basic_table

    basic = await run_with_deadline(shared(load_basic_table, "listed-company list", loading_source), TOTAL_BUDGET_S)
    rows = sorted(
        ({"stk_code": code, "company_name": (b.get("short_name") or b.get("company_name") or "").strip(),
          "market": b.get("market")} for code, b in basic.items() if not _is_depositary_receipt(b)),
        key=lambda r: r["stk_code"],
    )
    counts = {m: sum(1 for r in rows if r["market"] == m) for m in _LISTED_MIN_COUNT}
    short = {m: n for m, n in counts.items() if n < _LISTED_MIN_COUNT[m]}
    if short:
        raise HTTPException(status_code=503, detail=f"上市櫃公司清單不完整：{short}")
    return {"count": len(rows), "counts": counts, "companies": rows}


@app.get(
    "/api/companies/delisted",
    tags=["Company"],
    summary="已下市（終止上市／終止上櫃）且不在現行清單的公司（I034 存活者偏差）",
    description=(
        "**資料源**：TWSE OpenAPI `suspendListingCsvAndHtml`（終止上市，2001 起）＋ TPEx "
        "`POST /www/zh-tw/company/deListed`（終止上櫃，1992 起；`date=ALL` 並帶 `paging-size`）。\n\n"
        "**合併**：只列不在現行上市櫃清單（`/api/companies/listed`）的代號；先上櫃、轉上市、再終止上市的公司，"
        "`market_history` 依終止日列出每段市場別，`market`／`delisting_date` 是最後一段。排除臺灣存託憑證（`-DR`）。\n\n"
        "**用途**：`db/poc/delisted_company_list.sql`（DAG 根節點 seed）讀它；各月取樣 seed 以 "
        "「取樣日 < 終止日」產生已下市公司的列，個股 adapter 在現行清單查不到時也查這份名單。\n\n"
        "**限制**：上游沒有上市日與產業別（`listing_date` 為空）。\n\n"
        "**錯誤**：任一市場筆數低於下限（上市 200、上櫃 300）時回 503，不回部分清單。"
    ),
)
async def api_list_delisted_companies():
    # 筆數下限（delisted_source.MIN_COUNTS）在載入層檢查，不完整的名單不會被快取；這裡再擋一次是防線。
    from .delisted_source import (
        SOURCE, TOTAL_BUDGET_S, load_delisted_table, loading_source, market_counts, short_markets,
    )

    try:
        table = await run_with_deadline(
            shared(load_delisted_table, "delisted-company list", loading_source), TOTAL_BUDGET_S)
    except UpstreamFetchError as exc:
        logger.error("[delisted] upstream failure :: %s", exc)
        raise HTTPException(status_code=503, detail=f"delisted-company list unavailable: {exc}")
    rows = sorted(
        ({"stk_code": code, "company_name": r["company_name"], "market": r["market"],
          "delisting_date": r["delisting_date"], "reason": r["reason"], "market_history": r["market_history"]}
         for code, r in table.items() if not r["company_name"].endswith("-DR")),
        key=lambda r: r["stk_code"],
    )
    counts = market_counts(table)
    short = short_markets(table)
    if short:
        raise HTTPException(status_code=503, detail=f"已下市公司清單不完整：{short}")
    return {"count": len(rows), "counts": counts, "companies": rows, "source": SOURCE}


@app.get(
    "/api/chain/{ic_code}",
    response_model=ChainResponse,
    tags=["Value Chain"],
    summary="取得某條產業鏈的完整上中下游樹",
    description=(
        "**資料源**：櫃買中心 · 產業價值鏈資訊平台。\n\n"
        "**上游 API**：`GET https://ic.tpex.org.tw/introduce.php?ic={IC_CODE}`（server-rendered HTML，無 JSON）。\n"
        "- Input：路徑參數 `ic_code`（例如 `D000` 半導體、`A300` 電動車、`5300` 人工智慧）。\n"
        "- Output：HTML 頁面（~290 KB），用 BeautifulSoup(lxml) 解析。\n\n"
        "**處理流程**：\n"
        "1. 首次任一查詢觸發 `ensure_loaded(background=True)`：以 `asyncio.Semaphore(6)` 並行下載 47 條鏈頁面（~8 秒）。\n"
        "2. 對每頁解析 `main_ic_panel` 內每個 `<div class=\"chain\">`：\n"
        "   - 從 `chain-title-panel` 文字判定段位（上游/中游/下游）；\n"
        "   - 列出該段位的 `ic_link_{top_code}` 節點（下層分類）；\n"
        "   - 對每個下層分類，讀 `sc-ind-pnl_{top_code}` 內的 `sc_link_{sub_code}` 與 `sc_company_{sub_code}` 表格；\n"
        "   - 若該下層分類沒 sub-chain，退回 `companyList_{top_code}` 直接列出公司；\n"
        "   - HTML 內若有 `<b>外國</b>` 標題段，整段略過，只保留 `<b>本國</b>`。\n"
        "3. 結果寫入 `data/icchain.json`（~1-2 MB，TTL 7 天）；下次重啟由磁碟快取直接還原。\n"
        "4. 收到本 endpoint 請求時，從記憶體 `chain_tree[ic_code]` 序列化回傳。\n\n"
        "**錯誤**：載入未完成回 503；查無代碼回 404。"
    ),
    responses={
        404: {"description": "查無此產業鏈代碼"},
        503: {"description": "47 條鏈背景載入中，請稍後重試"},
    },
)
async def api_chain(ic_code: str):
    await icchain.ensure_loaded(background=True)
    if not icchain.is_loaded():
        raise HTTPException(status_code=503, detail="產業價值鏈資料載入中，請稍後重試")

    # 快取回應：已有序列化的 JSON bytes 就直接回，跳過 pydantic
    # validation 與 FastAPI json encode。cache invalidate 由
    # icchain._fetch_all / _load_from_disk 兩個寫入點負責，這裡需要
    # 校正 uppercase，避免大小寫不同顯入 miss/hit 不一致。
    key = ic_code.upper()
    cached = icchain.get_chain_response_bytes(key)
    if cached is not None:
        return Response(content=cached, media_type="application/json")

    chain = icchain.get_chain(ic_code)
    if not chain:
        raise HTTPException(status_code=404, detail=f"查無產業鏈 {ic_code}")

    # 守門：若這條鏈回來的完全沒公司（上次 fetch 對它憑空、但其他鏈
    # 還健康，以致 index-level 毒 cache 防線沒觸發），就在背景冒一次強
    # 制重抓，下次同一個 ic_code 的查詢就能拿到公司。這里不阻塞本
    # 次回應，避免將單一 endpoint 的延遲拉到全量抓取的時間。
    company_count = icchain._chain_company_count(chain)
    if company_count == 0 and not icchain.is_loading():
        logger.warning(
            "[api_chain] ic_code=%s has 0 companies in cached tree; "
            "triggering background force refresh", ic_code,
        )
        asyncio.create_task(icchain.ensure_loaded(background=False, force=True))
        # 公司零的回應不 cache：下次 refetch 回來公司已填好，也會作廢
        # 整區 cache。這邊直接回 dict。
        return chain

    # 以 pydantic model validate + 序列化一次，存進 cache。沒進 cache 前
    # 先 validate，若 malformed 新規 data 會在這裡就 500 而不是把壞 bytes
    # 給下次 request。
    payload = ChainResponse.model_validate(chain).model_dump_json().encode("utf-8")
    icchain.set_chain_response_bytes(key, payload)
    return Response(content=payload, media_type="application/json")


@app.post(
    "/api/chain/refresh",
    tags=["Value Chain"],
    summary="強制重抓 47 條產業鏈（恢復毒 cache 用）",
    description=(
        "忽略記憶體與磁碟 `data/icchain.json` cache，重新向櫃買網站抓 47 條鏈頁面。\n\n"
        "使用時機：\n"
        "1. `/api/chain/{ic_code}` 回 200 但 `segments` 內 companies 全部空（毒 cache 症狀）。\n"
        "2. `/api/status` 看到 `icchain.health_ratio` 過低。\n"
        "3. 手動強制刷新這一现已過 TTL 的資料。\n\n"
        "行為：阻塞直到重抓完成（約 8 秒），這樣呼叫者一回就知道重抓結果（項目數、 "
        "公司數、毒 cache 防線判定結果）。"
    ),
)
async def api_chain_refresh():
    await icchain.ensure_loaded(background=False, force=True)
    return {"ok": True, "status": icchain.status()}


# =====================================================================
# Company
# =====================================================================
@app.get(
    "/api/search",
    response_model=SearchResponse,
    tags=["Search"],
    summary="模糊搜尋公司（代號 / 中文名 / 簡稱 / 英文簡稱）",
    description=(
        "**資料源**：\n"
        "- 證券交易所 (TWSE) OpenAPI · 上市公司基本資料 t187ap03_L\n"
        "- 櫃買中心 (TPEx) OpenAPI · 上櫃公司基本資料 mopsfin_t187ap03_O\n\n"
        "**上游 API**：\n"
        "- `GET https://openapi.twse.com.tw/v1/opendata/t187ap03_L`（無參數，回 JSON Array）\n"
        "- `GET https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O`（無參數，回 JSON Array）\n\n"
        "**處理流程**：\n"
        "1. 程序啟動或快取（24h TTL）過期時，序列呼叫上述兩個端點（避免併發被擋）。\n"
        "2. 把 TWSE 的中文 key 與 TPEx 的英文 key 統一映射成內部標準 dict（`stock_id` → 公司資料），合併存於記憶體。\n"
        "3. 對輸入 `q` 在 `stock_id` / `公司全名` / `簡稱` / `英文簡稱` 做大小寫不敏感子字串比對。\n"
        "4. 取最多 `limit` 筆，附上 `industry_name`（由 `industry_code` 透過 `app/industry.py` 對照表轉中文）。"
    ),
)
async def api_search(
    q: str = Query(..., description="關鍵字：股票代號 / 公司全名 / 簡稱 / 英文簡稱"),
    limit: int = Query(20, description="最多回傳幾筆，預設 20", ge=1, le=200),
):
    return {"results": await search_companies(q, limit=limit)}


@app.get(
    "/api/company/{stock_id}",
    response_model=CompanyResponse,
    tags=["Company (aggregated)"],
    summary="一次查詢一家公司的六項資訊（聚合 endpoint）",
    description=(
        "本 endpoint 為「聚合 endpoint」，內部平行呼叫以下 6 個獨立 endpoint 後組合回傳：\n"
        "| 資料區塊 | 獨立 endpoint |\n"
        "| --- | --- |\n"
        "| `basic.*`（除 business_items） | `GET /api/company/{stock_id}/basic` |\n"
        "| `basic.business_items` | `GET /api/company/{stock_id}/business-items` |\n"
        "| `eps` / `net_income` / `operating_margin_pct` | `GET /api/company/{stock_id}/financials` |\n"
        "| `revenue` | `GET /api/company/{stock_id}/revenue` |\n"
        "| `dividend` | `GET /api/company/{stock_id}/dividend` |\n"
        "| `value_chain` | `GET /api/company/{stock_id}/value-chain` |\n\n"
        "需要微服務式各自拉資料、或快取粒度更細的使用者請改用上表列出的 6 個 endpoint。以下是各區塊與上游資料源的對應說明：\n\n"
        "整合 5 個免費公開資料源，回傳一份綜合資料。各區塊上游與處理規則：\n\n"
        "### 1. `basic.*` — 公司基本資料\n"
        "- 來源：**TWSE OpenAPI t187ap03_L** 與 **TPEx OpenAPI mopsfin_t187ap03_O**。\n"
        "- 呼叫：兩個都是 `GET`、無參數、無需 token，回傳整份上市/上櫃公司清單。\n"
        "- 處理：合併兩份清單，把 TWSE 中文 key（`公司代號`、`公司名稱`、`實收資本額`、`總經理` …）與\n"
        "  TPEx 英文 key（`SecuritiesCompanyCode`、`CompanyName`、`Paidin.Capital.NTDollars` …）映射為內部統一欄位；\n"
        "  日期欄位若為 7 位民國年（`1150508`）轉成 `YYYY-MM-DD`。\n\n"
        "### 2. `basic.business_items` — 主要營業項目\n"
        "- 來源：**經濟部商工登記公示資料 · 公司登記基本資料**（資料集 `236EE382-...025E7C`）。\n"
        "- 呼叫：`GET https://data.gcis.nat.gov.tw/od/data/api/236EE382-4942-41A9-BD03-CA0709025E7C"
        "?$format=json&$filter=Business_Accounting_NO eq {TAX_ID}`（OData filter，`$` 須 URL-encode 為 `%24`）。\n"
        "- 處理：取回傳 `[0].Cmp_Business` 陣列；`Business_Item` 為空字串者視為敘述條目（最具識別度），\n"
        "  其餘為行業分類代碼；`Business_Item_Desc` 為描述文字，會去除前綴序號（「１．」「2.」等）。\n\n"
        "### 3. `eps` / `net_income` / `operating_margin_pct` — 季財報衍生\n"
        "- 來源：**FinMind v4** dataset `TaiwanStockFinancialStatements`。\n"
        "- 呼叫：`GET https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockFinancialStatements"
        "&data_id={stock_id}&start_date={as_of-5y}&end_date={as_of}`，回 `{msg, data: [{date, type, value}]}`。\n"
        "- 處理：把 `data` rows 轉成 `{date: {type: value}}` map；對 `EPS` / `IncomeAfterTaxes` / `OperatingIncome` / `Revenue`\n"
        "  分別取「`date ≤ as_of` 的最近 4 季 value 加總」即為各自的 TTM；不足 4 季回 null。\n"
        "  `operating_margin_pct = OperatingIncome(TTM) / Revenue(TTM) × 100`。\n\n"
        "### 4. `revenue` — 月營收 + YoY\n"
        "- 來源：**FinMind v4** dataset `TaiwanStockMonthRevenue`。\n"
        "- 呼叫：與上同，僅 dataset 不同，回傳每月 `{date, revenue_year, revenue_month, revenue}`。\n"
        "- 處理：\n"
        "  - `latest_month_*`：取 `date ≤ as_of` 排序後最新一筆。\n"
        "  - `latest_month_yoy_pct`：找 `revenue_year-1` 同月，公式 `(本月-去年同月)/去年同月 × 100`。\n"
        "  - `ttm_value`：最近 12 個月加總；不足 12 筆回 null。\n"
        "  - `ttm_yoy_pct`：最近 12 月加總 vs. 再往前 12 月加總。\n\n"
        "### 5. `dividend` — 股利\n"
        "- 來源：**FinMind v4** dataset `TaiwanStockDividend`。\n"
        "- 處理：取「除息日 ≤ as_of」最後一次股利；現金 = `CashEarningsDistribution + CashStatutorySurplus`，\n"
        "  股票 = `StockEarningsDistribution + StockStatutorySurplus`。\n\n"
        "### 6. `value_chain` — 產業價值鏈定位\n"
        "- 來源：**櫃買中心 · 產業價值鏈資訊平台** <https://ic.tpex.org.tw/introduce.php?ic={IC_CODE}>。\n"
        "- 呼叫：47 條鏈頁面（server-rendered HTML），首次查詢觸發背景全量收集，落盤 `data/icchain.json`（TTL 7 天）。\n"
        "- 處理：以 BeautifulSoup(lxml) 解析 `main_ic_panel` / `sc-ind-pnl_*` / `sc_company_*` 結構；\n"
        "  以 `stk_code` 反查 `company_index`（嚴謹，不做模糊比對），輸出 `memberships`；\n"
        "  並從 `chain_tree[ic_code]` 列出同鏈所有上/中/下游公司於 `neighbors_by_chain`。"
    ),
    responses={404: {"description": "查無此股票代號的上市櫃基本資料（可能為興櫃或已下市）"}},
)
async def api_company(
    stock_id: str,
    as_of: str | None = Query(
        None,
        description=(
            "查詢基準日 `YYYY-MM-DD`；省略則用今天。回傳的 TTM/月營收皆以此日往前回推。"
            "例如查詢台積電 2330，傳 `as_of=2024-12-31` 會回到 2024 年底為止的 KPI。"
        ),
    ),
):
    result = await query(stock_id, as_of)
    if not result.get("found"):
        raise HTTPException(status_code=404, detail=result.get("error", "查無資料"))
    return result


# =====================================================================
# 6 個拆分後的獨立 endpoint
# =====================================================================
_AS_OF_DESC = (
    "查詢基準日 `YYYY-MM-DD`；省略則用今天。回傳的 TTM/月營收皆以此日往前回推。"
)


@app.get(
    "/api/company/{stock_id}/basic",
    response_model=CompanyBasicResponse,
    tags=["Company (per-source)"],
    summary="公司基本資料（TWSE / TPEx OpenAPI）",
    description=(
        "**資料來源網站正式名稱**：證券交易所 (TWSE) OpenAPI、櫃買中心 (TPEx) OpenAPI。\n\n"
        "**資料源 API URL 與呼叫方法**：\n"
        "- `GET https://openapi.twse.com.tw/v1/opendata/t187ap03_L`（上市）\n"
        "- `GET https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O`（上櫃）\n"
        "- Input：無參數、無 token。\n"
        "- Output：JSON Array，每筆是一家公司的資料 dict。\n\n"
        "**處理邏輯**：\n"
        "1. 並行拉上述兩個端點並合併（24h TTL 快取）為 `stock_id -> 公司資料` dict。\n"
        "2. 本 endpoint 隨 stock_id 查表。\n"
        "3. 中/英文 key 統一到內部標準欄位；民國年日期轉 `YYYY-MM-DD`；`industry_code` 透過 `app/industry.py` 轉中文。\n\n"
        "查無公司時：200 + `found=false` + `error`。"
    ),
)
async def api_company_basic(stock_id: str):
    return await query_basic(stock_id)


@app.get(
    "/api/company/{stock_id}/business-items",
    response_model=BusinessItemsResponse,
    tags=["Company (per-source)"],
    summary="主要營業項目 / 所營事業（經濟部商工登記 GCIS）",
    description=(
        "**資料來源網站正式名稱**：經濟部商工登記公示資料 (GCIS) · 公司登記基本資料（資料集 `236EE382-...025E7C`）。\n\n"
        "**資料源 API URL 與呼叫方法**：\n"
        "- `GET https://data.gcis.nat.gov.tw/od/data/api/236EE382-4942-41A9-BD03-CA0709025E7C"
        "?$format=json&$filter=Business_Accounting_NO eq {TAX_ID}`\n"
        "- Input：OData filter 帶公司統一編號（`$` 需 URL-encode 為 `%24`）。\n"
        "- Output：JSON Array，內含 `Cmp_Business` 陣列。\n\n"
        "**處理邏輯**：\n"
        "1. 先從 TWSE/TPEx 基本資料中讀出 `tax_id`。\n"
        "2. 以 `tax_id` 並帶 OData filter 呼叫商工 API（24h 快取）。\n"
        "3. `Cmp_Business` 中 `Business_Item=''` 列為「敗述條目」，其他列為「行業分類」。\n"
        "4. 去除「１．」「2.」等前綴序號後輸出。"
    ),
)
async def api_company_business_items(stock_id: str):
    return await query_business_items(stock_id)


@app.get(
    "/api/company/{stock_id}/financials",
    response_model=FinancialsResponse,
    tags=["Company (per-source)"],
    summary="EPS / 淨利 / 營業利潤率（FinMind 季財報）",
    description=(
        "**資料來源網站正式名稱**：FinMind v4（免費 300 req/hr，無需 token）。\n\n"
        "**資料源 API URL 與呼叫方法**：\n"
        "- `GET https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockFinancialStatements"
        "&data_id={stock_id}&start_date={as_of-5y}&end_date={as_of}`\n"
        "- Output：`{msg:'success', data:[{date, type, value}]}`。\n\n"
        "**處理邏輯**：\n"
        "1. 拉近 5 年資料（1h 快取）。\n"
        "2. 轉為 `{date: {type: value}}` map。\n"
        "3. `EPS` / `IncomeAfterTaxes` / `OperatingIncome` / `Revenue` 各別取 `date ≤ as_of` 最近 4 季 value 加總為 TTM；不足 4 季回 null。\n"
        "4. `operating_margin_pct = OperatingIncome(TTM) / Revenue(TTM) × 100`。"
    ),
)
async def api_company_financials(
    stock_id: str,
    as_of: str | None = Query(None, description=_AS_OF_DESC),
):
    return await query_financials(stock_id, as_of)


@app.get(
    "/api/company/{stock_id}/news/finmind",
    response_model=FinMindNewsResponse,
    tags=["Company (per-source)"],
    summary="個股新聞（FinMind TaiwanStockNews）",
    description=(
        "**資料來源**：FinMind TaiwanStockNews。\n\n"
        "**官方 API**：`GET https://api.finmindtrade.com/api/v4/data`，參數為 "
        "`dataset=TaiwanStockNews`, `data_id={stock_id}`, `start_date=YYYY-MM-DD`。"
        "此 dataset 一次只能查單日，不能使用 `end_date`。\n\n"
        f"**最早 as_of**：`{finmind_news_source.MIN_DATE.isoformat()}`（FinMind 從這個月起才有完整的新聞；更早的日子連台積電都幾乎是空的，所以不提供，回 HTTP 400）。\n\n"
        "**日期行為**：新聞是事件／文字資料，不做數值 interpolation；只查詢 `as_of` 當日。"
        "若當日沒有新聞，回傳 HTTP 404，不會改回傳其他日期；成功回應的 `data_date` 等於 `as_of`。\n\n"
        "**限制**：FinMind 免費方案卡片記載每小時 600 次；每個股票／日期快取 6 小時。"
        "可選用 `FINMIND_TOKEN` 環境變數傳送 Bearer token。"
    ),
)
async def api_company_finmind_news(
    stock_id: str,
    as_of: date = Query(default_factory=date.today, description="查詢單日新聞；沒有新聞時回 HTTP 404。"),
):
    if as_of < finmind_news_source.MIN_DATE:
        raise HTTPException(status_code=400, detail=f"as_of must be >= {finmind_news_source.MIN_DATE.isoformat()}")
    if as_of > date.today():
        raise HTTPException(status_code=400, detail="as_of must be <= today")
    result = await finmind_news_source.get_news(stock_id, as_of)
    if not result["found"]:
        raise HTTPException(status_code=404, detail=f"no FinMind news for stock_id={stock_id!r} on {as_of.isoformat()}")
    return result


_FACTORY_NOTES = (
    "**上游**：經濟部產業發展署「登記工廠名錄」（[data.gov.tw/dataset/6569](https://data.gov.tw/dataset/6569)，"
    "政府資料開放授權條款第 1 版），免費、免 API key。以統一編號對應上市櫃公司。\n\n"
    "**PIT**：名錄只有現況，上游直接覆蓋舊檔。本服務每次取得新版本就存一份快照，`available_date` 是取得日（台北時間）；"
    "內容相同的版本不重複存。核准日期不是市場得知的時間。\n\n"
    "**限制**：不含海外工廠；子公司、分公司以自己的統編登記，不算在母公司；沒有產能或產值；主要產品是分類名稱。"
    "不提供工廠負責人姓名。"
)


@app.get(
    "/api/company/{stock_id}/factories",
    response_model=CompanyFactoriesResponse,
    tags=["Company (per-source)"],
    summary="個股在台灣的登記工廠（經濟部登記工廠名錄）",
    description=(
        "取得指定公司在台灣登記的工廠：登記編號、名稱、地址、狀態、產業類別、主要產品、設立與登記核准日期。\n\n"
        + _FACTORY_NOTES + "\n\n"
        "**`as_of`**：使用 `available_date <= as_of` 的最新一份快照。`as_of` 是今天時，先檢查上游有沒有新版本（每天最多一次）；"
        "過去的日期只讀已存的快照。早於第一份快照時回 HTTP 404，不用後來的名錄回填。\n\n"
        "**狀態碼**：查得到公司但沒有工廠 → 200、`found=false`、`reason=no_registered_factory`；"
        "沒有可用的快照，或公司不在該快照當天的上市櫃清單 → 404；`as_of` 晚於今天 → 400；上游下載失敗或檔案不完整 → 503。"
    ),
)
async def api_company_factories(
    stock_id: str,
    as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`），預設今天（台北時間）。"),
):
    today = factory_registry_source.taipei_today()
    day = as_of or today
    if day > today:
        raise HTTPException(status_code=400, detail="as_of must be <= today (Asia/Taipei)")
    try:
        return await factory_registry_source.get_company_factories(stock_id.strip(), day)
    except factory_registry_source.NoSnapshot as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get(
    "/api/factory-registry/snapshots",
    response_model=FactorySnapshotsResponse,
    tags=["Market Data"],
    summary="登記工廠名錄：已保存的快照清單（並檢查有沒有新版本）",
    description=(
        "列出已保存的快照。**呼叫時會檢查上游**（每天最多一次），有新版本就存成一份新快照；"
        "`db/poc/factory_registry_snapshot_list.sql` 讀它。上游失敗回 503，已保存的快照不受影響。\n\n" + _FACTORY_NOTES
    ),
)
async def api_factory_registry_snapshots():
    return await factory_registry_source.list_snapshots()


@app.get(
    "/api/factory-registry/listed-factories",
    response_model=ListedFactoriesResponse,
    tags=["Market Data"],
    summary="登記工廠名錄：一份快照的全部上市櫃公司與工廠",
    description=(
        "`companies` 是快照當天的全部上市櫃公司（含工廠數 0 的），`factories` 是對到的工廠。只讀已保存的快照，不打上游；"
        "該日沒有快照回 HTTP 404。\n\n" + _FACTORY_NOTES
    ),
)
async def api_factory_registry_listed_factories(
    available_date: date = Query(..., description="快照取得日，值取自 `/api/factory-registry/snapshots`。"),
):
    try:
        return factory_registry_source.get_snapshot(available_date)
    except factory_registry_source.NoSnapshot as exc:
        raise HTTPException(status_code=404, detail=str(exc))


_US_TRADE_NOTES = (
    "**上游**：[美國普查局國際貿易 API](https://www.census.gov/data/developers/data-sets/international-trade.html)，"
    "資料從 2010-01 開始，需要金鑰 `CENSUS_API_KEY`（環境變數或 `envs/.env`）。" + us_trade_source.NOTICE + "\n\n"
    "**金額**：美元。進口是一般進口（`GEN_VAL_MO`，海關價格，不含國際運費與保險），另附消費進口（`CON_VAL_MO`）；"
    "出口是總出口（`ALL_VAL_MO`，含再出口）。進口依**原產地**歸國，在墨西哥或東南亞組裝的伺服器不算台灣。\n\n"
    "**PIT**：`available_date` 是 FT-900 報告上印的公布日，台灣時間當天 20:30 或 21:30，已收盤，下一個交易日才用得到。"
    "上游每年 6 月修正最多前五年的資料，而且只提供現值：第一次取得前已修正過的月份標 `is_revised_history=true`，"
    "不接受事後修正的回測改用 `vintage_date`。之後的修正會保留每個版本。"
)
_UsTradeFlow = Literal["imports", "exports"]


@app.get(
    "/api/us-trade/hs4/{hs4}",
    response_model=UsTradeSeriesResponse,
    tags=["Market Data"],
    summary="美國自台灣進口／對台灣出口：HS4 品項每月金額與台灣占比",
    description=(
        "取得 `as_of` 當天已公布的最新月份；給 `start` 或 `end` 時，另外在 `items` 回傳區間內每個月當時已知的版本。"
        "常用品項：`8542` 積體電路、`8471` 電腦與伺服器、`8473` 電腦零件、`8517` 網通。\n\n" + _US_TRADE_NOTES + "\n\n"
        f"**最早 `as_of`**：`{us_trade_source.earliest_as_of().isoformat()}`（2010 年 1 月資料的公布日）；更早回 HTTP 400。\n\n"
        "**狀態碼**：`as_of` 太早或晚於今天、`start > end` → 400；沒有這個 HS4 → 404；格式錯誤 → 422；"
        "沒有金鑰或上游失敗，而且本機沒有已保存的資料 → 503。已有資料時回 200，錯誤在 `source_errors`。"
    ),
)
async def api_us_trade_hs4(
    hs4: str = ApiPath(..., pattern=r"^\d{4}$", description="HS 4 位碼，例如 `8542`。"),
    flow: _UsTradeFlow = Query("imports", description="`imports` 美國進口、`exports` 美國出口。"),
    as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`，台北時間），預設今天。"),
    start: date | None = Query(None, description="區間起日（資料月份的 1 日，含）。"),
    end: date | None = Query(None, description="區間迄日（資料月份的 1 日，含）。"),
):
    today, earliest = us_trade_source.taipei_today(), us_trade_source.earliest_as_of()
    day = as_of or today
    if not earliest <= day <= today:
        raise HTTPException(status_code=400, detail=(
            f"as_of must be between {earliest.isoformat()} (first month public) and today (Asia/Taipei)"))
    if start and end and start > end:
        raise HTTPException(status_code=400, detail="start must be <= end")
    try:
        return await us_trade_source.get_series(flow, hs4, day, start, end)
    except us_trade_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get(
    "/api/us-trade/changes",
    response_model=UsTradeChangeListResponse,
    tags=["Market Data"],
    summary="美國 HS4 貿易：已保存的異動清單（並檢查有沒有新月份）",
    description=(
        "每個方向、月份與取得日的列數。**呼叫時會檢查上游**（每天一次小請求）；有新月份時重讀最近六年，在背景進行，"
        "還沒讀完的數量在 `years_to_load`。`db/poc/us_trade_change_list.sql` 讀它。"
        "沒有金鑰或上游失敗時，已有資料回 200（原因在 `source_errors`），沒有資料回 503。\n\n" + _US_TRADE_NOTES
    ),
)
async def api_us_trade_change_list():
    return await us_trade_source.list_changes()


@app.get(
    "/api/us-trade/changes/{flow}",
    response_model=UsTradeChangesResponse,
    tags=["Market Data"],
    summary="美國 HS4 貿易：一個月在一個取得日的新值與修正",
    description="只讀已保存的異動，不打上游，也不需要金鑰；沒有這份異動回 HTTP 404。\n\n" + _US_TRADE_NOTES,
)
def api_us_trade_changes(
    flow: _UsTradeFlow,
    data_month: date = Query(..., description="資料月份（該月 1 日），值取自 `/api/us-trade/changes`。"),
    obtained_date: date = Query(..., description="取得日，值取自 `/api/us-trade/changes`。"),
):
    try:
        return us_trade_source.get_changes(flow, data_month, obtained_date)
    except us_trade_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


_COMTRADE_NOTES = (
    "**來源**：[UN Comtrade](https://comtradeplus.un.org/)（Source: UN Comtrade）。條款只允許內部使用，"
    "**未經聯合國許可不得以任何形式對外散布這些資料**，所以這個服務不可公開。\n\n"
    "**只讀本機資料**：這裡不會呼叫聯合國的 API，也不會用掉額度。資料由 `tools/comtrade_fetch.py` 手動下載，"
    "`last_checked` 是最近一次完整檢查的日期；還沒下載過回 503。\n\n"
    "**台灣**是代碼 490「Other Asia, nes」（可輸入 `TWN`），原則上可能含其他未列名的亞洲地區。台灣只申報**年**資料；"
    "月資料要看夥伴國的申報（例如美國、墨西哥自台灣進口）。\n\n"
    "**`status`**：`reported` 上游有這一筆；`not_listed` 該國已申報，但沒有這個夥伴與品項的紀錄（沒有貿易，或沒有分列），"
    "金額是 null、不是 0；`code_not_in_edition` 該國當時的 HS 版本沒有這個代碼；`not_reported` 查詢日當天看不到該國這一期的資料。\n\n"
    "**PIT**：上游每一期只留一個版本。`available_date` 是這個版本官方釋出日的次日；`available_basis`：`official_release` "
    "第一次釋出的版本；`official_revision` 之後又重新釋出過，**先前的數值看不到**（`first_available_date` 是第一次釋出的次日）；"
    "`obtained` 本系統取得日。**舊月份多半很晚才可用**：聯合國在 2020–2023 年（以 2022 年最多）大量重新釋出舊的月資料，2010–2019 年的月資料集有 67% 可得日在 2022 年以後，嚴格依可得日回測時在那之前看不到。\n\n"
    "**加總**：進口多為 CIF、出口為 FOB。`X` 已含 `RX`；六位碼已含在四位碼裡；`WLD` 是全世界合計；不要相加。"
    "月資料加總不一定等於年資料。"
)
_ComtradeFrequency = Literal["A", "M"]
_ComtradeCommodity = Literal[tuple(comtrade_source.COMMODITIES)]


def _comtrade_period(frequency: str, value: str | None, name: str) -> str | None:
    if value is not None and not re.fullmatch(r"(19|20)\d\d" + ("" if frequency == "A" else r"(0[1-9]|1[0-2])"), value):
        raise HTTPException(status_code=400, detail=f"{name} must be {'YYYY' if frequency == 'A' else 'YYYYMM'}")
    return value


@app.get(
    "/api/comtrade/trade",
    response_model=ComtradeTradeResponse,
    tags=["Market Data"],
    summary="UN Comtrade：兩國之間一個 HS 品項的進口或出口金額（美元）",
    description=(
        "回傳 `as_of` 當天已公開的版本；區間內每一期都有一列，缺報與沒有紀錄的期間也列出並標明原因。\n\n" + _COMTRADE_NOTES + "\n\n"
        "**有收錄的組合**：所有國家自台灣（與全世界）的進口；美國自所有國家的進口；"
        + "、".join(comtrade_source.HUBS.values()) + "對美國與全世界的出口、再出口；台灣對所有國家的出口（年）。其他組合回 400。\n\n"
        "**品項**：" + "；".join(f"`{code}` {name}" for code, (name, _) in comtrade_source.COMMODITIES.items()) + "。\n\n"
        "**最早**：年資料 1997、月資料 201001；`as_of` 最早 "
        + "、".join(f"{'年' if f == 'A' else '月'}資料 `{d.isoformat()}`" for f, d in comtrade_source.EARLIEST_AS_OF.items())
        + "，更早回 400。該國當天沒有任何已公開的資料回 404。"
    ),
)
def api_comtrade_trade(
    reporter: str = Query(..., description="申報國：UN 代碼（`842`）或 ISO 三碼（`USA`）；台灣用 `TWN` 或 `490`。"),
    partner: str = Query("TWN", description="夥伴國，寫法同上；全世界用 `WLD` 或 `0`。"),
    commodity: _ComtradeCommodity = Query("8542", description="HS 品項。"),
    flow: Literal["M", "X", "RX"] = Query("M", description="`M` 進口、`X` 出口（含再出口）、`RX` 再出口。"),
    frequency: _ComtradeFrequency = Query("M", description="`M` 月、`A` 年。"),
    as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`，台北時間），預設今天。"),
    start: str | None = Query(None, description="起始期間 `YYYYMM` 或 `YYYY`，預設最近兩年（年資料十年）。"),
    end: str | None = Query(None, description="結束期間，預設查詢日已公開的最新一期。"),
):
    today = comtrade_source.taipei_today()
    day, earliest = as_of or today, comtrade_source.EARLIEST_AS_OF[frequency]
    if not earliest <= day <= today:
        raise HTTPException(status_code=400, detail=f"as_of must be between {earliest.isoformat()} and today (Asia/Taipei)")
    start, end = _comtrade_period(frequency, start, "start"), _comtrade_period(frequency, end, "end")
    if start and start < comtrade_source.FIRST_PERIOD[frequency]:
        raise HTTPException(status_code=400, detail=f"start must be >= {comtrade_source.FIRST_PERIOD[frequency]}")
    if start and end and start > end:
        raise HTTPException(status_code=400, detail="start must be <= end")
    try:
        return comtrade_source.get_trade(frequency, reporter, partner, commodity, flow, day, start, end)
    except comtrade_source.NotCollected as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except comtrade_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get(
    "/api/comtrade/changes",
    response_model=ComtradeChangeListResponse,
    tags=["Market Data"],
    summary="UN Comtrade：本機已保存的異動清單",
    description="每個（頻率、期間、取得日）一列；`db/poc/comtrade_change_list.sql` 讀它。\n\n" + _COMTRADE_NOTES,
)
def api_comtrade_change_list():
    return comtrade_source.list_changes()


@app.get(
    "/api/comtrade/changes/{frequency}/{period}",
    response_model=ComtradeChangesResponse,
    response_model_exclude_none=True,
    tags=["Market Data"],
    summary="UN Comtrade：一個期間在一個取得日的新值與修訂",
    description=(
        "`datasets` 是各國這一期的申報狀態，`items` 是新的、修訂的或撤下的數值；值為 null 的欄位不列出。沒有異動回 404。\n\n"
        + _COMTRADE_NOTES
    ),
)
def api_comtrade_changes(
    frequency: _ComtradeFrequency,
    period: str,
    obtained_date: date = Query(..., description="取得日，值取自 `/api/comtrade/changes`。"),
):
    try:
        return comtrade_source.get_changes(frequency, _comtrade_period(frequency, period, "period"), obtained_date)
    except comtrade_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


_US_MACRO_NOTES = (
    "**序列**：`US2Y`、`US10Y`、`US30Y` 美國公債固定期限殖利率（年利率 %，對應 FRED 的 DGS2、DGS10、DGS30）；"
    "`WTI` Cushing 原油現貨價（美元／桶，對應 DCOILWTICO），**可以是負值**（2020-04-20）。\n\n"
    "**上游**（公有領域，免 API key，每天最多各讀一次）：[聯準會理事會 H.15](https://www.federalreserve.gov/releases/h15/)、"
    "[美國能源資訊署 EIA](https://www.eia.gov/petroleum/prices/)。FRED 的條款禁止存入資料庫，所以不使用 FRED。\n\n"
    "**PIT**：日期是美國日期，`available_date` 是台灣可以取得該值的日期。`available_basis`：`obtained` 本系統當天實際取得；"
    "`release_schedule` 依發布時程推算（殖利率：美國次一營業日 16:15 發布；WTI：每週三發布，含假日順延）；"
    "`assumed` 時程沒有存檔佐證的年代，用同一規則或週報規則推定（殖利率 1997-10-15 以前、WTI 2005-11-09 以前）。"
    "上游只有現值：第一次取得以前的修訂看不到，之後的修訂會保留每個版本。\n\n"
    "**限制**：2002-02-19 至 2006-02-08 財政部沒有公布 30 年期，H.15 是用 20 年期推估的值，`is_estimated=true`。"
    "WTI 在 1994–2006 與 2011 年有部分交易日上游沒有值。"
)
_UsMacroSeriesId = Literal["US2Y", "US10Y", "US30Y", "WTI"]


@app.get(
    "/api/us-macro/series/{series_id}",
    response_model=UsMacroSeriesResponse,
    tags=["Market Data"],
    summary="美國公債殖利率（2／10／30 年）與 WTI 原油現貨價",
    description=(
        "取得 `as_of` 當天已公開的最新一筆值；給 `start` 或 `end` 時，另外在 `items` 回傳區間內每一天當時已知的版本。\n\n"
        + _US_MACRO_NOTES + "\n\n"
        "**`as_of`**：只看 `available_date <= as_of` 的版本。假日或尚未公布時取最近一筆，`data_date` 是實際資料日；"
        "上游沒有值的日子不列入，不補 0。\n\n**最早 `as_of`**："
        + "、".join(f"`{s}` {us_macro_source.earliest_as_of(s).isoformat()}" for s in us_macro_source.SERIES)
        + "；更早回 HTTP 400。\n\n"
        "**狀態碼**：`as_of` 太早或晚於今天、`start > end` → 400；未知序列 → 422；上游失敗或檔案不完整 → 503。"
    ),
)
async def api_us_macro_series(
    series_id: _UsMacroSeriesId,
    as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`，台北時間），預設今天。"),
    start: date | None = Query(None, description="區間起日（資料日，含）。"),
    end: date | None = Query(None, description="區間迄日（資料日，含）。"),
):
    today = us_macro_source.taipei_today()
    day = as_of or today
    earliest = us_macro_source.earliest_as_of(series_id)
    if not earliest <= day <= today:
        raise HTTPException(status_code=400, detail=(
            f"as_of must be between {earliest.isoformat()} (first value of {series_id} public) and today (Asia/Taipei)"))
    if start and end and start > end:
        raise HTTPException(status_code=400, detail="start must be <= end")
    try:
        return await us_macro_source.get_series(series_id, day, start, end)
    except us_macro_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get(
    "/api/us-macro/changes",
    response_model=UsMacroChangeListResponse,
    tags=["Market Data"],
    summary="美國殖利率與 WTI：已保存的異動清單（並檢查有沒有新值）",
    description=(
        "每個序列在每個取得日的異動筆數。**呼叫時會檢查上游**（每天最多一次），有新值或修訂就多一份異動；"
        "`db/poc/us_macro_change_list.sql` 讀它。只有一個上游失敗時回 200，失敗原因在 `source_errors`；兩個都失敗回 503。\n\n"
        + _US_MACRO_NOTES
    ),
)
async def api_us_macro_change_list():
    return await us_macro_source.list_changes()


@app.get(
    "/api/us-macro/changes/{series_id}",
    response_model=UsMacroChangesResponse,
    tags=["Market Data"],
    summary="美國殖利率與 WTI：一個序列在一個取得日的新值與修訂",
    description=(
        "只讀已保存的異動，不打上游；該日沒有異動回 HTTP 404。`value=null` 表示上游列出這一天但沒有值（多半是假日）。\n\n"
        + _US_MACRO_NOTES
    ),
)
async def api_us_macro_changes(
    series_id: _UsMacroSeriesId,
    obtained_date: date = Query(..., description="取得日，值取自 `/api/us-macro/changes`。"),
):
    try:
        return us_macro_source.get_changes(series_id, obtained_date)
    except us_macro_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


_SEC_NOTES = (
    "**上游**：美國證券交易委員會 [EDGAR](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)"
    "（公開申報內容可自由取用，免 API key）。需要設定 `SEC_USER_AGENT`（聯絡資訊），沒有設定回 503。"
    "每秒最多 5 次請求（官方上限 10 次）；被拒絕（403／429）後停止所有請求，直到人工確認。\n\n"
    "**PIT**：`available_at` 是公眾可以讀到申報的台北時間，由 SEC 收件時間推得；美股盤後申報通常是台灣隔天清晨。"
    "`available_date <= as_of` 才會回傳。公司基本資料**只有現值**，只從 `profile_obtained_date` 起有效，不能當歷史值用。"
)
_SecCompanyId = ApiPath(..., description="美股代號（`NVDA`）或 CIK（`1045810`）；已下市公司請用 CIK。")
_SEC_EARLIEST = date(1993, 1, 1)


def _sec_day(as_of: date | None) -> date:
    today = sec_edgar_source.taipei_today()
    day = as_of or today
    if not _SEC_EARLIEST <= day <= today:
        raise HTTPException(status_code=400, detail=f"as_of must be between {_SEC_EARLIEST} and today (Asia/Taipei)")
    return day


@app.get(
    "/api/sec/companies/{company}/filings",
    response_model=SecFilingsResponse,
    tags=["SEC EDGAR"],
    summary="美國公司的 SEC 申報清單",
    description=(
        "`as_of` 當天已公開的年報、季報、重大事件報告（8-K）、外國公司報告（20-F、6-K）與延遲申報通知，由新到舊。"
        "`count < total` 表示被 `limit` 截斷。\n\n" + _SEC_NOTES + "\n\n"
        "**最早**：電子申報自 1993 年起，各公司不同。**狀態碼**：查無公司 → 404；日期超出範圍 → 400；上游失敗 → 503。"
    ),
)
async def api_sec_filings(
    company: str = _SecCompanyId,
    as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`，台北時間），預設今天。"),
    form: list[str] | None = Query(None, description="只看這些表格，可重複；例：`form=10-K&form=10-K/A`。"),
    item: str | None = Query(None, pattern=r"^\d{1,2}(\.\d{2})?$", description="只看含這個 Item 代碼的 8-K，例：`1.01`。"),
    limit: int = Query(50, ge=1, le=1000, description="最多回傳幾份。"),
):
    try:
        return await sec_edgar_source.get_filings(company, _sec_day(as_of), form, item, limit)
    except sec_edgar_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get(
    "/api/sec/companies/{company}/financials",
    response_model=SecFinancialsResponse,
    tags=["SEC EDGAR"],
    summary="美國公司的財報數字（XBRL，含當時版本）",
    description=(
        "每個科目與期間在 `as_of` 當天已公開的最新版本；之後的重編不會出現在較早的 `as_of`。\n\n"
        "**科目**：" + "、".join(f"`{m}`" for m in sec_edgar_source.METRICS) + "。各公司使用的 XBRL 科目不同，"
        "`concept` 是實際採用的科目；對不到就沒有這一列，不推測。\n\n"
        "**兩種淨利不可混用**：`net_income` 是歸屬母公司股東的淨利，算 EPS、本益比、股東權益報酬率用這個；"
        "`net_income_including_nci` 是合併淨利，含子公司少數股權的份。有些公司只申報其中一種，另一種就沒有列，"
        "不互相填補；缺一種不代表兩者相等。\n\n"
        "**期間**：以 `period_start`／`period_end` 判斷，適用非曆年與 52／53 週會計年度。沒有直接申報的單季"
        "（多半是第四季與現金流量）由累計數相減，標 `is_derived=true`；EPS 與股數不推算。"
        "股票分割後，舊期間的 EPS 會在之後的申報出現新版本。\n\n" + _SEC_NOTES + "\n\n"
        "**最早**：XBRL 自 2009 年起分批實施，較早的期間只有比較數字。20-F 公司只有年度數字，單位可能是當地貨幣。"
        "**狀態碼**：查無公司或沒有資料 → 404；日期超出範圍 → 400；未知科目 → 422；上游失敗 → 503。"
    ),
)
async def api_sec_financials(
    company: str = _SecCompanyId,
    as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`，台北時間），預設今天。"),
    metric: list[Literal[tuple(sec_edgar_source.METRICS)]] | None = Query(None, description="只看這些科目，可重複。"),
    period_type: list[Literal["quarter", "ytd_6m", "ytd_9m", "annual", "trailing_12m", "instant", "other"]] | None = Query(
        None, description="只看這些期間類型，可重複。"),
    start: date | None = Query(None, description="只看這天以後結束的期間。"),
):
    try:
        return await sec_edgar_source.get_financials(company, _sec_day(as_of), metric, period_type, start)
    except sec_edgar_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get(
    "/api/sec/updates",
    response_model=SecUpdateListResponse,
    tags=["SEC EDGAR"],
    summary="SEC：公司清單裡已下載的更新",
    description=(
        "哪家公司在哪一天取得了新內容；`db/poc/sec_update_list.sql` 讀它。**只讀本機，不打上游**："
        "先執行 `python tools/sec_update.py download`。\n\n" + _SEC_NOTES
    ),
)
def api_sec_updates():
    return sec_edgar_source.list_updates()


@app.get("/api/sec/index-companies", response_model=SecIndexCompaniesResponse, tags=["SEC EDGAR"],
         summary="SEC：S&P 500 成分股對應的申報公司",
         description="2019 年起每檔成分股（含已下市、改名、改組）在哪段期間對應哪個 CIK，以及依據；`db/poc/sp500_company.sql` 讀它。"
                     "代號會被別的公司再次使用，所以要連日期一起對。**只讀本機，不打上游。**\n\n" + _SEC_NOTES)
def api_sec_index_companies(version: str | None = Query(None, description="只接受目前的版本，其他版本回 404；省略就是目前的版本。")):
    try:
        return sec_edgar_source.list_index_companies(version)
    except sec_edgar_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


def _sec_update(cik: int, obtained_date: date, kind: str) -> dict:
    try:
        return sec_edgar_source.get_update(cik, obtained_date, kind)
    except sec_edgar_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


_SEC_UPDATE_NOTE = "只讀本機已下載的內容，不打上游；該日沒有更新回 404。值取自 `/api/sec/updates`。\n\n" + _SEC_NOTES


@app.get("/api/sec/updates/{cik}/profile", response_model=SecUpdateProfileResponse, tags=["SEC EDGAR"],
         summary="SEC：一次更新的公司基本資料", description=_SEC_UPDATE_NOTE)
def api_sec_update_profile(cik: int, obtained_date: date = Query(..., description="取得日。")):
    return _sec_update(cik, obtained_date, "profile")


@app.get("/api/sec/updates/{cik}/filings", response_model=SecUpdateFilingsResponse, tags=["SEC EDGAR"],
         summary="SEC：一次更新的申報", description=_SEC_UPDATE_NOTE)
def api_sec_update_filings(cik: int, obtained_date: date = Query(..., description="取得日。")):
    return _sec_update(cik, obtained_date, "filings")


@app.get("/api/sec/updates/{cik}/financials", response_model=SecUpdateFinancialsResponse, tags=["SEC EDGAR"],
         summary="SEC：一次更新的財報數字", description=_SEC_UPDATE_NOTE)
def api_sec_update_financials(cik: int, obtained_date: date = Query(..., description="取得日。")):
    return _sec_update(cik, obtained_date, "financials")


@app.get(
    "/api/sec/search",
    response_model=SecSearchResponse,
    tags=["SEC EDGAR"],
    summary="SEC 申報全文搜尋（2001 年起，全部申報公司）",
    description=(
        "在申報文件與附件裡找字詞，例如訂單、長期合約、供應吃緊的線索。片語要加雙引號：`q=\"design win\"`；"
        "可用 `OR`、`-排除字`、`字首*`。不分大小寫、不看標點，也不做詞形變化。\n\n"
        "**找到不等於成立**：結果只是線索，要回到 `url` 的原文判讀。\n\n"
        "**截斷**：`is_truncated=true` 表示還有文件沒有回傳；超過 10,000 份時上游不再計數（`total_is_lower_bound=true`），請縮短日期。"
        "**失敗**：上游偶爾回 HTTP 500 或只搜尋了部分索引，重試後仍失敗回 503，**不會**回 0 筆。\n\n"
        "**可得時間**：上游只有申報日，取當天美東 22:00（台北隔天上午），比申報清單的收件時間保守。\n\n" + _SEC_NOTES + "\n\n"
        "**狀態碼**：日期超出範圍或上游不接受查詢字串 → 400；查無公司 → 404；上游失敗 → 503。"
    ),
)
async def api_sec_search(
    q: str = Query(..., min_length=2, max_length=500, description="查詢字串；片語加雙引號。"),
    start: date | None = Query(None, description="申報日起（美東），預設 `end` 往前一年。最早 2001-01-01。"),
    end: date | None = Query(None, description="申報日迄（美東），預設 `as_of` 的前一天。"),
    as_of: date | None = Query(None, description="查詢日（台北），預設今天；只回當天已公開的申報。"),
    form: list[str] | None = Query(None, description="只看這些表格（含修正版），可重複；例：`form=10-K&form=8-K`。"),
    company: str | None = Query(None, description="只看這家公司：美股代號或 CIK。"),
    limit: int = Query(20, ge=1, le=500, description="最多回傳幾份。每 100 份一次上游請求。"),
):
    day = _sec_day(as_of)
    last = min(end or day, day - timedelta(days=1))          # filed on day X is public on X + 1 in Taipei (22:00 Eastern)
    first = start or max(last - timedelta(days=365), sec_text_search.MIN_DATE)
    if not sec_text_search.MIN_DATE <= first <= last:
        raise HTTPException(status_code=400, detail=f"start must be from {sec_text_search.MIN_DATE} to {last} (the last day public on as_of)")
    try:
        cik = await sec_edgar_source.resolve(company) if company else None
        found = await sec_text_search.search(q, first, last, form or [], cik, limit)
    except sec_edgar_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except sec_text_search.BadQuery as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"q": q, "start": first, "end": last, "as_of": day, **found, "source": sec_edgar_source.SOURCE}


@app.get(
    "/api/sec/tw-aliases",
    response_model=SecTwAliasResponse,
    tags=["SEC EDGAR"],
    summary="SEC：搜尋台灣公司用的英文名稱與來源",
    description=(
        "法定英文名來自[經濟部國際貿易署出進口廠商登記資料](https://data.gov.tw/dataset/79641)（政府資料開放授權條款第 1 版），"
        "以統一編號對應，不做名稱相似度比對；KY 公司、控股公司、簡稱與舊名由 `app/tw_company_aliases.csv` 補充，每筆附出處。"
        "**只讀本機**，先執行 `python tools/sec_update.py aliases`；還沒下載回 404。名稱是現值。"
    ),
)
def api_sec_tw_aliases(stock_id: str | None = Query(None, pattern=r"^[0-9A-Z]{4,6}$", description="只看這檔台股。")):
    return _sec_text(lambda: sec_filing_text.list_aliases(stock_id))


@app.get(
    "/api/sec/tw-mentions",
    response_model=SecTwMentionsResponse,
    tags=["SEC EDGAR"],
    summary="美國公司申報裡提到台灣公司的句子",
    description=(
        "清單內美國公司 2001 年起的 10-K、20-F、40-F、8-K（含附件與修正版）提到台灣上市櫃公司的句子，附文件連結、段落位置與證據句。"
        "**只讀本機已搜尋的內容，不打上游。**\n\n"
        "**提到不等於供應關係**：`relation` 是台灣公司對申報公司的角色，只有句型規則明確成立時才有值，否則為 null（未分類）；"
        "不使用 AI。附件裡的合約（EX-1、2、3、4、10）一律不分類，因為合約裡的「the Company」不一定是申報公司。\n\n"
        "**沒有結果的意思**：這家台灣公司沒有被提到，或不在 `/api/sec/tw-aliases` 裡（沒有搜尋）。10-Q 與 6-K 不在搜尋範圍。\n\n"
        + _SEC_NOTES + "\n\n**狀態碼**：公司不在清單或還沒搜尋 → 404；日期超出範圍 → 400。"
    ),
)
async def api_sec_tw_mentions(
    stock_id: str | None = Query(None, pattern=r"^[0-9A-Z]{4,6}$", description="台股代號，例：`2382`。"),
    company: str | None = Query(None, description="只看這家美國公司：代號或 CIK。"),
    relation: list[Literal["supplier", "customer", "competitor", "joint_venture", "unclassified"]] | None = Query(
        None, description="只看這些關係，可重複；`unclassified` 是未分類。"),
    as_of: date | None = Query(None, description="查詢日（台北），預設今天。"),
    start: date | None = Query(None, description="只看這天起公開的申報（台北日期）。"),
    limit: int = Query(100, ge=1, le=2000, description="最多回傳幾句。"),
):
    day = _sec_day(as_of)
    try:
        cik = await sec_edgar_source.resolve(company) if company else None
        return await asyncio.to_thread(sec_filing_text.get_mentions, day, stock_id, cik, relation, start, limit)
    except sec_edgar_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


def _sec_text(read):
    try:
        return read()
    except sec_edgar_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get(
    "/api/sec/text-updates",
    response_model=SecTextUpdateListResponse,
    tags=["SEC EDGAR"],
    summary="SEC：公司清單裡已讀出的申報內容",
    description=(
        "哪家公司在哪一天讀出了新內容；`db/poc/sec_text_update_list.sql` 讀它。**只讀本機，不打上游**："
        "先執行 `python tools/sec_update.py aliases`、`mentions`、`agreements`。\n\n" + _SEC_NOTES
    ),
)
def api_sec_text_updates():
    return sec_filing_text.list_updates()


_SEC_TEXT_NOTE = "只讀本機已讀出的內容，不打上游；該日沒有內容回 404。值取自 `/api/sec/text-updates`。\n\n" + _SEC_NOTES


@app.get("/api/sec/text-updates/{cik}/mentions", response_model=SecTextUpdateMentionsResponse, tags=["SEC EDGAR"],
         summary="SEC：一次更新找到的台灣公司提及", description=_SEC_TEXT_NOTE)
def api_sec_text_update_mentions(cik: int, obtained_date: date = Query(..., description="取得日。")):
    return _sec_text(lambda: sec_filing_text.get_update(cik, obtained_date, "mentions"))


@app.get("/api/sec/text-updates/{cik}/agreements", response_model=SecTextUpdateAgreementsResponse, tags=["SEC EDGAR"],
         summary="SEC：一次更新讀出的 8-K 重大契約（Item 1.01）", description=_SEC_TEXT_NOTE)
def api_sec_text_update_agreements(cik: int, obtained_date: date = Query(..., description="取得日。")):
    return _sec_text(lambda: sec_filing_text.get_update(cik, obtained_date, "agreements"))


@app.get("/api/sec/text-updates/{cik}/scans", response_model=SecTextUpdateScansResponse, tags=["SEC EDGAR"],
         summary="SEC：一次更新搜尋過的申報（含沒有提到的）", description=_SEC_TEXT_NOTE)
def api_sec_text_update_scans(cik: int, obtained_date: date = Query(..., description="取得日。")):
    return _sec_text(lambda: sec_filing_text.get_update(cik, obtained_date, "scans"))


_SEC_ANNUAL_NOTES = (
    "`as_of` 當天已公開的最新一份 10-K（不含修正申報）；之後的 10-K/A 列在 `amendments`，不會蓋掉原本的版本。"
    "只有 `app/sec_companies.csv` 的公司，而且要先執行 `python tools/sec_update.py annual`；改交 20-F 的外國公司沒有資料。"
    "**先看 `status`**：不是 `extracted`（或 `combined`）時沒有內容，原因寫在欄位說明，不可當成「沒有」。\n\n" + _SEC_NOTES
)
_SecAccession = Query(None, pattern=r"^\d{10}-\d{2}-\d{6}$", description="指定某一份申報（可以是修正申報）。")


async def _sec_annual(company: str, as_of: date | None, part: str, accession: str | None) -> dict:
    day = _sec_day(as_of)
    try:
        cik = await sec_edgar_source.resolve(company)
        return await asyncio.to_thread(sec_annual_filings.get_report, cik, day, part, accession)
    except sec_edgar_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/sec/companies/{company}/business", response_model=SecBusinessResponse, tags=["SEC EDGAR"],
         summary="美國公司 10-K 的 Item 1 業務說明", description=_SEC_ANNUAL_NOTES)
async def api_sec_business(
    company: str = _SecCompanyId,
    as_of: date | None = Query(None, description="查詢日（台北），預設今天。"),
    accession_number: str | None = _SecAccession,
):
    return await _sec_annual(company, as_of, "business", accession_number)


@app.get("/api/sec/companies/{company}/subsidiaries", response_model=SecSubsidiariesResponse, tags=["SEC EDGAR"],
         summary="美國公司 10-K 的 Exhibit 21 子公司名單",
         description="名稱與註冊地照原文；`country=Taiwan` 是台灣據點。依規定可以只列重要子公司，**名單沒有列出不代表不存在**。\n\n" + _SEC_ANNUAL_NOTES)
async def api_sec_subsidiaries(
    company: str = _SecCompanyId,
    as_of: date | None = Query(None, description="查詢日（台北），預設今天。"),
    country: str | None = Query(None, description="只看這個國家或地區，例：`Taiwan`。`count` 仍是整份名單的列數。"),
    accession_number: str | None = _SecAccession,
):
    answer = await _sec_annual(company, as_of, "subsidiaries", accession_number)
    if country:
        items = [i for i in answer["report"]["items"] if (i["country"] or "").lower() == country.lower()]
        answer = {**answer, "report": {**answer["report"], "items": items}}
    return answer


@app.get("/api/sec/annual-updates", response_model=SecAnnualUpdateListResponse, tags=["SEC EDGAR"],
         summary="SEC：公司清單裡已讀出的年報內容",
         description="`db/poc/sec_annual_update_list.sql` 讀它。**只讀本機，不打上游**：先執行 `python tools/sec_update.py annual`。\n\n" + _SEC_NOTES)
def api_sec_annual_updates():
    return sec_annual_filings.list_updates()


_SEC_ANNUAL_UPDATE_NOTE = "只讀本機已讀出的內容，不打上游；該日沒有內容回 404。值取自 `/api/sec/annual-updates`。\n\n" + _SEC_NOTES


@app.get("/api/sec/annual-updates/{cik}/business", response_model=SecAnnualUpdateBusinessResponse, tags=["SEC EDGAR"],
         summary="SEC：一次更新讀出的 Item 1 業務說明", description=_SEC_ANNUAL_UPDATE_NOTE)
def api_sec_annual_update_business(cik: int, obtained_date: date = Query(..., description="取得日。")):
    return _sec_text(lambda: sec_annual_filings.get_update(cik, obtained_date, "business"))


@app.get("/api/sec/annual-updates/{cik}/subsidiaries", response_model=SecAnnualUpdateSubsidiariesResponse, tags=["SEC EDGAR"],
         summary="SEC：一次更新讀出的 Exhibit 21 子公司名單", description=_SEC_ANNUAL_UPDATE_NOTE)
def api_sec_annual_update_subsidiaries(cik: int, obtained_date: date = Query(..., description="取得日。")):
    return _sec_text(lambda: sec_annual_filings.get_update(cik, obtained_date, "subsidiaries"))


_FINNHUB_NOTES = (
    "**上游**：[Finnhub](https://finnhub.io/docs/api/company-news) `company-news`。**只讀本機已下載的資料，不打上游**，"
    "也不需要金鑰；下載用 `python tools/finnhub_update.py download`。\n\n"
    "**使用限制**：[條款](https://finnhub.io/terms-of-service)限個人使用，資料與由資料衍生的結果都不得提供給他人；"
    "訂閱結束時必須全部刪除（`python tools/finnhub_update.py purge`）。\n\n"
    "**PIT**：用 `available_at`（台北時間）。上游的 `datetime` 對 CNBC、Benzinga、SeekingAlpha 早了 4–5 小時，已在 `published_at` 修正；"
    "原值留在 `finnhub_datetime`。`is_backfilled=true` 看不到取得日以前被刪除或改寫的版本。\n\n"
    "**不完整**：上游一次最多給 250 則且只留最新的，單日超過時標 `is_cut_off`／`is_capped`。歷史只有約 1 年，超過的缺口補不回來。\n\n"
)


@app.get(
    "/api/us-news/finnhub/companies/{symbol}",
    response_model=FinnhubNewsResponse,
    tags=["US News"],
    summary="美股個股新聞（Finnhub）",
    description=(
        "一家公司在 `as_of` 當天（台北時間）可得的新聞，由新到舊。新聞是事件資料，不內插。\n\n" + _FINNHUB_NOTES
        + "**最早 as_of**：第一次下載日往前約 1 年。**狀態碼**：不在公司清單、或當天沒有新聞 → 404；日期晚於今天 → 400；當天還沒下載 → 503。"
    ),
)
def api_finnhub_news(
    symbol: str = ApiPath(..., description="美股代號，例：`NVDA`、`TSM`。清單在 `app/finnhub_companies.csv`。"),
    as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`，台北時間），預設今天。"),
    mention: Literal["headline", "any"] | None = Query(
        None, description="`headline` 只看標題提到公司的；`any` 標題或摘要提到的；預設全部。"),
):
    today = finnhub_news_source.taipei_today()
    day = as_of or today
    if day > today:
        raise HTTPException(status_code=400, detail="as_of must be <= today (Asia/Taipei)")
    symbol = symbol.strip().upper()
    if symbol not in finnhub_news_source.scope():
        raise HTTPException(status_code=404, detail=f"{symbol!r} is not in the company list")
    try:
        return finnhub_news_source.get_news(symbol, day, mention)
    except finnhub_news_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except finnhub_news_source.NotDownloaded as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.get(
    "/api/us-news/finnhub/updates",
    response_model=FinnhubUpdateListResponse,
    tags=["US News"],
    summary="Finnhub：本機已下載的更新",
    description="哪家公司的哪個月在哪一天下載過；`db/poc/finnhub_news_update_list.sql` 讀它。\n\n" + _FINNHUB_NOTES,
)
def api_finnhub_updates():
    return finnhub_news_source.list_updates()


@app.get(
    "/api/us-news/finnhub/updates/{symbol}",
    response_model=FinnhubUpdateResponse,
    tags=["US News"],
    summary="Finnhub：一次更新的內容",
    description="一家公司一個月份在一個取得日的新新聞、新版本與下載狀況。值取自 `/api/us-news/finnhub/updates`；沒有這次更新回 404。\n\n" + _FINNHUB_NOTES,
)
def api_finnhub_update(
    symbol: str,
    news_month: date = Query(..., description="新聞月份的第一天。"),
    obtained_date: date = Query(..., description="取得日。"),
):
    try:
        return finnhub_news_source.get_update(symbol, news_month, obtained_date)
    except finnhub_news_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except finnhub_news_source.NotDownloaded as exc:
        raise HTTPException(status_code=503, detail=str(exc))


_US_STOCK_NOTES = (
    "**上游**：Yahoo Finance（經 `yfinance`）。**只讀本機已下載的資料，不打上游**；下載用 `python tools/us_price_update.py download`。\n\n"
    "**使用限制**：Yahoo 的 robots.txt 禁止自動擷取。只供本機自己的研究，不得對外提供資料或公開這個服務。\n\n"
    "**三種價格不可混用**：\n"
    "1. `open`…`close`：當天**實際成交價**，也是當天唯一看得到的價格。\n"
    "2. 分割調整價：`close × split_factor`。\n"
    "3. 含息還原價：`close × total_return_factor`。\n"
    "`return_status` 不是 `ok` 的日子（分拆價值不明、上游股利可疑），期間含有它的報酬不可用，沒有估計。分拆的跌幅只有第 3 種會還原。\n"
    "兩個因子從第一個交易日的 1 開始累乘，只含當天以前的事件，所以歷史列不會因為之後的分割或配息改變。\n\n"
    "**PIT**：美股收盤是台灣隔天凌晨，`available_date` 是交易日的隔天。\n\n"
)
_UsSymbol = ApiPath(..., description="美股代號，例：`NVDA`、`SPY`。清單是 `app/sec_companies.csv` 的公司加 14 檔 ETF。")


def _us_stock(symbol: str, read, as_of: date | None = None):
    symbol = symbol.strip().upper().replace(".", "-")
    if as_of is not None and not us_price_source.EARLIEST < as_of <= us_price_source.taipei_today():
        raise HTTPException(status_code=400, detail=f"as_of must be after {us_price_source.EARLIEST} and not after today (Asia/Taipei)")
    if symbol not in us_price_source.symbols():
        raise HTTPException(status_code=404, detail=f"{symbol!r} is not in the list")
    try:
        return read(symbol)
    except us_price_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except us_price_source.NotDownloaded as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.get(
    "/api/us-stock/companies/{symbol}/prices",
    response_model=UsStockPricesResponse,
    tags=["US Stocks"],
    summary="美股日線：實際成交價、分割、股利與還原價",
    description=(
        "`as_of` 當天（台北時間）可得的最近 `days` 個交易日，由新到舊；假日回到前一個交易日，實際日期在 `data_date`。\n\n"
        "`split_adjusted_close`、`total_return_close` 以 `data_date` 為基準，只用到 `as_of` 已知的事件：換一個 `as_of`，同一天的還原價可以不同。\n\n"
        + _US_STOCK_NOTES +
        "**最早**：1962-01-02，各代號不同，見 `coverage`。**狀態碼**：不在清單、或 `as_of` 早於第一個交易日 → 404；"
        "日期超出範圍 → 400；還沒下載 → 503。"
    ),
)
def api_us_stock_prices(
    symbol: str = _UsSymbol,
    as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`，台北時間），預設今天。"),
    days: int = Query(30, ge=1, le=20000, description="最多回傳幾個交易日。"),
):
    day = as_of or us_price_source.taipei_today()
    return _us_stock(symbol, lambda s: us_price_source.get_prices(s, day, days), day)


@app.get(
    "/api/us-stock/companies/{symbol}/valuation",
    response_model=UsValuationResponse,
    tags=["US Stocks"],
    summary="美股每日估值：市值、本益比、股價淨值比、股價營收比",
    description=(
        "`as_of` 當天可得的最後一個交易日。由當天實際收盤價和當時已公開的 SEC 財報計算，不用之後重編的數字。\n\n"
        "**財報**：只用 `available_date` 不晚於交易日的版本；美國盤後公布的財報從下一個交易日起使用。\n\n"
        "**市值**：實際收盤價 × 流通股數，並依申報日之後的分割換算；分拆不改變股數。股數取最近一期申報封面的數字（分股別列出的，例：META、NKE，"
        "加總各股別），沒有就用資產負債表的，再沒有才用基本平均股數，來源寫在 `shares_source`。每種股別都用這個代號的股價。\n\n"
        "**本益比**：股價 ÷ 近四季稀釋 EPS，以股價 × 稀釋平均股數 ÷ 歸屬母公司淨利計算，所以不等於市值 ÷ 淨利，但不必把不同股數基準的單季 EPS 相加。\n\n"
        "**外國公司**（TSM、ASML 等交 20-F、40-F 的）：沒有完整的季報，一律用最近一份年報（`report_frequency=annual`），財報最舊可能超過一年。"
        "股數依 ADR 換股比率換成上市單位；財報不是美元時，用當天已公布的聯準會 H.10 匯率換算（`fx_rate`）。\n\n"
        "**留空**：算不出來就是 `null`，原因在 `*_status`：\n"
        + "\n".join(f"- `{k}`：{v}" for k, v in us_valuation.STATUSES.items()) + "\n\n" + _US_STOCK_NOTES +
        "**最早**：公司第一份 XBRL 財報（2009 年起）。**狀態碼**：ETF、不在清單、或 `as_of` 早於第一份財報 → 404；日期超出範圍 → 400；還沒下載 → 503。"
    ),
)
def api_us_stock_valuation(
    symbol: str = _UsSymbol,
    as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`，台北時間），預設今天。"),
):
    day = as_of or us_price_source.taipei_today()
    return _us_stock(symbol, lambda s: us_valuation.get_valuation(s, day), day)


@app.get(
    "/api/us-stock/updates",
    response_model=UsStockUpdateListResponse,
    tags=["US Stocks"],
    summary="美股：本機已下載的更新",
    description="哪個代號在哪一天取得了新內容；`db/poc/us_stock_update_list.sql` 讀它。\n\n" + _US_STOCK_NOTES,
)
def api_us_stock_updates():
    return us_price_source.list_updates()


_US_STOCK_UPDATE_NOTE = "值取自 `/api/us-stock/updates`；該日沒有更新回 404。\n\n" + _US_STOCK_NOTES


@app.get("/api/us-stock/updates/{symbol}/prices", response_model=UsStockUpdatePricesResponse, tags=["US Stocks"],
         summary="美股：一次更新的股價", description=_US_STOCK_UPDATE_NOTE)
def api_us_stock_update_prices(symbol: str = _UsSymbol, obtained_date: date = Query(..., description="取得日。")):
    return _us_stock(symbol, lambda s: us_price_source.get_update(s, obtained_date))


@app.get("/api/us-stock/updates/{symbol}/valuation", response_model=UsStockUpdateValuationResponse, tags=["US Stocks"],
         summary="美股：一次更新的估值與財報依據", description="ETF 沒有估值，兩個清單都是空的。" + _US_STOCK_UPDATE_NOTE)
def api_us_stock_update_valuation(symbol: str = _UsSymbol, obtained_date: date = Query(..., description="取得日。")):
    return _us_stock(symbol, lambda s: us_valuation.get_update(s, obtained_date))


_US_HISTORY_NOTES = (
    "**上游**：股價、分割、股利來自 DoltHub `post-no-preference/stocks`（CC BY-SA 4.0；日線取自 Hugging Face 上的副本 `siddharthmb/stocks-ohlcv`），"
    "成分股來自 GitHub `fja05680/sp500`（MIT）。**只讀本機已下載的檔案，不打上游**；更新用 `python tools/us_history_update.py`。\n\n"
    "**範圍**：2018 年以後曾是 S&P 500 成分股的公司，加 `us-stock` 的代號，**含已下市的**；2018-01-02 到 2026-01-28。\n\n"
    "**代號不是公司**：FB 後來是 META，COHR 前後是兩家公司。請用 `security_id` 串接歷史。\n\n"
    "**已知缺漏**：8 個交易日整天沒有資料、4 天的收盤價是前一天的（`price_check = stale_close`）、約 2% 的股利沒有列出或有錯（`dividend_basis` 說明哪些修正過、哪些沒有核對；找得出來的缺漏標 `dividend_gap`）。"
    "破產公司停牌後的損失不在價格裡。\n\n"
)


def _us_history(read, as_of: date | None = None):
    if as_of is not None and as_of > us_history_source.taipei_today():
        raise HTTPException(status_code=400, detail="as_of must not be after today (Asia/Taipei)")
    try:
        return read()
    except us_history_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except us_history_source.NotBuilt as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.get("/api/us-history/securities/{symbol}/prices", response_model=UsHistoryPricesResponse, tags=["US History"],
         summary="美股日線（含下市公司）", description=(
             "`as_of` 當天（台北時間）可得的最近 `days` 個交易日，由新到舊。`symbol` 是 `as_of` 當天的代號，也可以給 `security_id`；"
             "當天沒有人使用時，回傳最後一家用過它的公司。\n\n" + _US_HISTORY_NOTES +
             "**狀態碼**：沒有這個代號，或當時還沒有價格 → 404；日期在未來 → 400；還沒建立 → 503。"))
def api_us_history_prices(
    symbol: str = ApiPath(..., description="代號或 `security_id`，例：`TWTR`、`FB-20180102`。"),
    as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`，台北時間），預設今天。"),
    days: int = Query(30, ge=1, le=20000, description="最多回傳幾個交易日。"),
):
    day = as_of or us_history_source.taipei_today()
    return _us_history(lambda: us_history_source.get_prices(symbol.strip().upper(), day, days), day)


@app.get("/api/us-history/sp500", response_model=Sp500Response, tags=["US History"],
         summary="S&P 500：某一天的成分股與股價", description=(
             "`as_of` 當天的成分股（1996-01-02 起），附當天可得的最後一筆股價（2018 年起）。沒有存活者偏差：已下市的公司也在內。\n\n" + _US_HISTORY_NOTES +
             "**狀態碼**：早於 1996-01-02 → 404；日期在未來 → 400；還沒建立 → 503。"))
def api_us_history_sp500(as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`，台北時間），預設今天。")):
    day = as_of or us_history_source.taipei_today()
    return _us_history(lambda: us_history_source.get_sp500(day), day)


@app.get("/api/us-history/updates", response_model=UsHistoryUpdateListResponse, tags=["US History"],
         summary="美股歷史：本機已建立的更新", description="`db/poc/us_history_update_list.sql`、`sp500_update_list.sql` 讀它。\n\n" + _US_HISTORY_NOTES)
def api_us_history_updates():
    return us_history_source.list_updates()


@app.get("/api/us-history/updates/{security_id}/prices", response_model=UsHistoryUpdatePricesResponse, tags=["US History"],
         summary="美股歷史：一次更新的股價", description="值取自 `/api/us-history/updates`；該日沒有更新回 404。\n\n" + _US_HISTORY_NOTES)
def api_us_history_update_prices(security_id: str = ApiPath(..., description="證券，例：`FB-20180102`。"), obtained_date: date = Query(..., description="取得日。")):
    return _us_history(lambda: us_history_source.get_update(security_id, obtained_date))


@app.get("/api/us-history/sp500/updates/{obtained_date}", response_model=Sp500UpdateResponse, tags=["US History"],
         summary="S&P 500：一次更新的成分股期間與異動", description="值取自 `/api/us-history/updates` 的 `sp500_updates`；該日沒有更新回 404。\n\n" + _US_HISTORY_NOTES)
def api_us_history_sp500_update(obtained_date: date = ApiPath(..., description="取得日。")):
    return _us_history(lambda: us_history_source.get_sp500_update(obtained_date))


_US_LISTED_NOTES = (
    "**上游**：SEC 的 `company_tickers_exchange.json`，代號、CIK、公司名稱、交易所。每天保存一份；**只讀本機已保存的快照，不打 SEC**，"
    "更新用 `python tools/us_listed_update.py download`。\n\n"
    "**時點**：`available_date` 是本系統取得清單的日期（台北）。早於第一份快照 → 404，不用後來的清單回填。\n\n"
    "**限制**：SEC 不保證完整；沒有 ETF、測試代號、財務狀態、每手股數；`security_kind` 由代號推論，`null` 是看不出來，不代表普通股。"
    "從清單消失不等於已確認下市。代號會換公司用，請用 `cik` 串接。\n\n"
)


def _us_listed(read, as_of: date | None = None):
    if as_of is not None and as_of > us_listed_source.taipei_today():
        raise HTTPException(status_code=400, detail="as_of must not be after today (Asia/Taipei)")
    try:
        return read()
    except us_listed_source.NoData as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/us-listed/securities", response_model=UsListedResponse, tags=["US Listed"],
         summary="美股全上市證券清單", description="`as_of` 當天可得的整份清單。\n\n" + _US_LISTED_NOTES)
def api_us_listed(
    as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`，台北時間），預設今天。"),
    exchange: str | None = Query(None, description="只列這個交易所，例：`NYSE`、`Nasdaq`；`none` 是 SEC 沒有填交易所的。"),
):
    day = as_of or us_listed_source.taipei_today()
    return _us_listed(lambda: us_listed_source.get_list(day, exchange), day)


@app.get("/api/us-listed/securities/{ticker}", response_model=UsListedTickerResponse, tags=["US Listed"],
         summary="美股代號對照 CIK", description=(
             "`as_of` 當天這個代號對應的公司，和快照看到的異動。`BRK.B`、`BRK/B`、`BRK-B` 相同。查不到時回 200、`found=false` 與 `reason`。\n\n" + _US_LISTED_NOTES))
def api_us_listed_ticker(
    ticker: str = ApiPath(..., description="代號，例：`AAPL`、`BRK.B`。"),
    as_of: date | None = Query(None, description="查詢日（`YYYY-MM-DD`，台北時間），預設今天。"),
):
    day = as_of or us_listed_source.taipei_today()
    return _us_listed(lambda: us_listed_source.get_ticker(ticker, day), day)


@app.get("/api/us-listed/checks", response_model=UsListedChecksResponse, tags=["US Listed"],
         summary="美股清單：每天的快照紀錄", description="`db/poc/us_listed_check_list.sql` 讀它。\n\n" + _US_LISTED_NOTES)
def api_us_listed_checks():
    return us_listed_source.list_checks()


@app.get("/api/us-listed/checks/{obtained_date}", response_model=UsListedCheckResponse, tags=["US Listed"],
         summary="美股清單：一天的統計與異動", description="值取自 `/api/us-listed/checks`；第一天列出整份清單（`first`）。\n\n" + _US_LISTED_NOTES)
def api_us_listed_check(obtained_date: date = ApiPath(..., description="取得日。")):
    return _us_listed(lambda: us_listed_source.get_check(obtained_date))


_MATERIAL_INFO_NOTES = (
    "**上游**：公開資訊觀測站（MOPS）「當日重大訊息」`POST https://mopsov.twse.com.tw/mops/web/ajax_t05st02`"
    "（`step=1&step00=0&firstin=1&off=1&TYPEK=all&year=<民國年>&month=<MM>&day=<DD>`），免費、免 API key、UTF-8 HTML。"
    "一次回傳全市場一天的全文；頁面含前一日 17:30 以後的訊息，本服務只取發言日期等於查詢日的公告，不重複也不遺漏。\n\n"
    f"**最早日期**：`{mops_material_info_source.MIN_DATE.isoformat()}`；更早回 HTTP 400。\n\n"
    "**PIT**：市場得知的時間是 `announced_at`（發言日期＋發言時間）。`event_date`（事實發生日）只是事件日，不能當公開日。"
    "`session=after_close` 的公告在收盤後才發布，最早只能用下一個交易日成交。更正／補充公告是獨立的一則，原公告保留。"
    "公司名稱與市場別是 MOPS 現在的值。\n\n"
    "**日期行為**：事件資料不補值、不回溯。查詢日是今天（台北時間）時 `is_complete=false`，之後還可能有新公告。\n\n"
    "**快取**：已結束的日子存在磁碟，讀過就不重抓；今天快取 10 分鐘。所有 mopsov 請求共用 ≥ 3 秒的間隔（`app/mopsov_client.py`）。"
)


def _check_material_info_date(name: str, day: date) -> None:
    if day < mops_material_info_source.MIN_DATE:
        raise HTTPException(status_code=400, detail=f"{name} must be >= {mops_material_info_source.MIN_DATE.isoformat()}")
    if day > mops_material_info_source.taipei_today():
        raise HTTPException(status_code=400, detail=f"{name} must be <= today (Asia/Taipei)")


@app.get(
    "/api/company/{stock_id}/material-information",
    response_model=CompanyMaterialInfoResponse,
    tags=["Company (per-source)"],
    summary="個股重大訊息（MOPS 公開資訊觀測站，含發言時間與全文）",
    description=(
        "取得指定公司在 `as_of` 當日發布的重大訊息。\n\n" + _MATERIAL_INFO_NOTES + "\n\n"
        "**狀態碼**：該公司當日沒有公告回 HTTP 404；上游失敗（逾時、封鎖頁、頁面不完整或格式改變）回 HTTP 502，兩者不混用。"
    ),
)
async def api_company_material_information(
    stock_id: str,
    as_of: date | None = Query(None, description="發言日期（`YYYY-MM-DD`），預設今天（台北時間）；當日沒有公告回 HTTP 404。"),
):
    day = as_of or mops_material_info_source.taipei_today()
    _check_material_info_date("as_of", day)
    try:
        result = await mops_material_info_source.get_company_day(stock_id, day)
    except UpstreamFetchError as exc:
        raise HTTPException(status_code=502, detail=f"MOPS upstream error: {exc}")
    if not result["found"]:
        raise HTTPException(status_code=404, detail=(
            f"no MOPS material information for stock_id={stock_id!r} on {day.isoformat()}"))
    return result


@app.get(
    "/api/market-material-information",
    response_model=MarketMaterialInfoResponse,
    tags=["Market Data"],
    summary="全市場單日重大訊息（MOPS 公開資訊觀測站）",
    description=(
        "取得全市場（上市、上櫃、興櫃、公開發行）在 `date` 當日發布的重大訊息；`db/poc` 以這個 endpoint 逐日入庫，"
        "一天只打上游一次。\n\n" + _MATERIAL_INFO_NOTES + "\n\n"
        "**狀態碼**：上游明確回「查無」（例如部分假日）時回 HTTP 200、`found=false`、`items=[]`，"
        "讓資料庫分得出「當天沒有公告」（空陣列）和「上游失敗」（HTTP 502 → NULL）。"
    ),
)
async def api_market_material_information(
    day: date = Query(..., alias="date", description=(
        f"發言日期（`YYYY-MM-DD`）；最早 {mops_material_info_source.MIN_DATE.isoformat()}。")),
):
    _check_material_info_date("date", day)
    try:
        return await mops_material_info_source.get_market_day(day)
    except UpstreamFetchError as exc:
        raise HTTPException(status_code=502, detail=f"MOPS upstream error: {exc}")


_OPENFUN_NOTES = (
    "**來源**：歐噴有限公司 OpenFun「公告快易查」歷史庫（CC-BY-4.0，<https://data.openfun.tw>），原始來源是公開資訊觀測站（MOPS）。"
    "與官方版（`/api/market-material-information`）分開提供；兩邊都有時以官方版為準。只收重大訊息，其他公告類別只有連結、沒有全文，不納入。\n\n"
    "**需要 Token**：環境變數或 `envs/.env` 的 `OPENFUN_TOKEN`。沒有 Token、被限流或上游失敗時回 HTTP 503，不影響其他端點。"
    "免費期到 2027-02-28。\n\n"
    f"**範圍**：{openfun_announcements_source.SCOPE_NOTE}。最早日期 `{openfun_announcements_source.MIN_DATE.isoformat()}`；更早回 HTTP 400。\n\n"
    "**缺漏要看標記**：`coverage_status`、`coverage_gaps`（漏抓的時段）、`late_night_incomplete`（23:50 之後）、`has_detail`（沒有全文）。"
    "這些情況都不能當成「沒有公告」。\n\n"
    "**PIT**：與官方版相同，以 `announced_at` 為準；`session=after_close` 的公告最早用下一個交易日成交；更正／補充公告是獨立的一則。\n\n"
)


def _check_openfun_date(name: str, day: date) -> None:
    earliest = openfun_announcements_source.MIN_DATE
    if day < earliest or day > mops_material_info_source.taipei_today():
        raise HTTPException(status_code=400, detail=f"{name} must be between {earliest.isoformat()} and today (Asia/Taipei)")


@app.get(
    "/api/company/{stock_id}/material-information/openfun",
    response_model=OpenFunCompanyMaterialInfoResponse,
    tags=["Company (per-source)"],
    summary="個股重大訊息（歐噴 OpenFun 歷史庫，2013 年起）",
    description=(
        "取得指定公司在 `as_of` 當日發布的重大訊息。\n\n" + _OPENFUN_NOTES
        + "**狀態碼**：當日沒有該公司的公告回 HTTP 404；當日有缺漏時，404 的訊息會註明。"
    ),
)
async def api_company_material_information_openfun(
    stock_id: str,
    as_of: date = Query(..., description="發言日期（`YYYY-MM-DD`）。"),
):
    _check_openfun_date("as_of", as_of)
    result = await openfun_announcements_source.get_company_day(stock_id, as_of)
    if not result["found"]:
        gap = "" if result["coverage_status"] == "no_gap_found" else (
            f"; coverage_status={result['coverage_status']}, so an announcement may be missing")
        raise HTTPException(status_code=404, detail=(
            f"OpenFun has no material information for stock_id={stock_id!r} on {as_of.isoformat()}{gap}"))
    return result


@app.get(
    "/api/market-material-information/openfun",
    response_model=OpenFunMarketMaterialInfoResponse,
    tags=["Market Data"],
    summary="上市櫃單日重大訊息（歐噴 OpenFun 歷史庫，2013 年起）",
    description=(
        "取得上市櫃公司在 `date` 當日發布的重大訊息；`db/poc` 以這個 endpoint 逐日入庫。\n\n" + _OPENFUN_NOTES
        + "**狀態碼**：當日沒有公告回 HTTP 200、`found=false`、`items=[]`。"
    ),
)
async def api_market_material_information_openfun(
    day: date = Query(..., alias="date", description=(
        f"發言日期（`YYYY-MM-DD`）；最早 {openfun_announcements_source.MIN_DATE.isoformat()}。")),
):
    _check_openfun_date("date", day)
    return await openfun_announcements_source.get_market_day(day)


_REGISTRATION_NOTES = (
    "**來源**：歐噴有限公司 OpenFun「台灣公司資料」（CC-BY-4.0，<https://data.openfun.tw>），原始來源是經濟部公司登記。"
    "經濟部只提供現況，歐噴從 2013-01 起記錄每次變更。\n\n"
    "**PIT**：用 `available_date`（歐噴偵測到變更的日期），不要用 `approval_date`（主管機關核准日，外界當天還不知道）。\n\n"
    "**沒有姓名**：代表人、董監事、經理人的姓名在解析時就捨棄，只標示是否換人。\n\n"
    "**需要 Token**：環境變數或 `envs/.env` 的 `OPENFUN_TOKEN`。沒有 Token、被限流或上游失敗時回 HTTP 503，不影響其他端點。\n\n"
)


@app.get(
    "/api/company/{stock_id}/registration",
    response_model=CompanyRegistrationResponse,
    tags=["Company (per-source)"],
    summary="個股在某日已知的公司登記（歐噴 OpenFun，2013 年起）",
    description=(
        "取得 `as_of` 當天已經看得到的最新公司登記：名稱、資本額、地址、登記現況、所營事業代碼、董監事席次。\n\n" + _REGISTRATION_NOTES
        + "**狀態碼**：不在現行上市櫃名單（含已下市）、台灣沒有登記（多數 -KY 公司、存託憑證）、或當天還沒有已知版本回 HTTP 404；"
        f"早於 {openfun_company_source.MIN_DATE.isoformat()} 或晚於今天回 HTTP 400。"
    ),
)
async def api_company_registration(
    stock_id: str,
    as_of: date = Query(..., description="查詢日（`YYYY-MM-DD`）。"),
):
    earliest = openfun_company_source.MIN_DATE
    if as_of < earliest or as_of > mops_material_info_source.taipei_today():
        raise HTTPException(status_code=400, detail=f"as_of must be between {earliest.isoformat()} and today (Asia/Taipei)")
    try:
        result = await openfun_company_source.get_as_of(stock_id.strip().upper(), as_of)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    if not result["found"]:
        raise HTTPException(status_code=404, detail=(
            f"No Taiwan company registration known for stock_id={stock_id!r} on {as_of.isoformat()} "
            "(foreign companies and depositary receipts have none)"))
    return result


@app.get(
    "/api/company/{stock_id}/registration/versions",
    response_model=CompanyRegistrationVersionsResponse,
    tags=["Company (per-source)"],
    summary="個股公司登記的所有歷史版本（歐噴 OpenFun，2013 年起）",
    description=(
        "取得一家上市櫃公司 2013 年以來公司登記的每個版本，由舊到新；`db/poc` 以這個 endpoint 入庫。\n\n" + _REGISTRATION_NOTES
        + "**狀態碼**：台灣沒有登記（多數 -KY 公司、存託憑證）回 HTTP 200、`found=false`；不在現行上市櫃名單（含已下市）回 404。"
    ),
)
async def api_company_registration_versions(stock_id: str):
    try:
        return await openfun_company_source.get_history(stock_id.strip().upper())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@app.get(
    "/api/company/{stock_id}/financials/yfinance",
    response_model=FinancialsResponse,
    tags=["Company (per-source)"],
    summary="EPS / 淨利 / 營業利潤率（yfinance 季財報、與 FinMind 版 spec 一致）",
    description=(
        "**資料來源網站正式名稱**：yfinance Python Library（Yahoo Finance 非官方 wrapper）。\n\n"
        "**資料源 API 用法**：\n"
        "- `yfinance.Ticker(\"{stock_id}.TW\")` 上市、`{stock_id}.TWO` 上櫃。\n"
        "- `ticker.quarterly_financials` 取得 income statement DataFrame（columns=財報日、"
        "index=欄位名）。\n"
        "- 欄位對應：`Basic EPS` → EPS、`Net Income` → 稅後淨利、"
        "`Operating Income` → 營業淨利、`Total Revenue` → 營收（Yahoo 2026-12 起改名 `Operating Revenue`，舊名不存在時取新名，I059）。\n"
        "- EPS 第二來源（I039）：Yahoo 2026-12 起對台股拿掉 `Basic EPS` 列；某季沒有 Basic EPS 時改取 "
        "`ticker.earnings_history` 的 `epsActual`（最近 4 季，含 Q4）。**epsActual 不一定等於公司公布的 EPS**"
        "（2026-12-05 對 MOPS 42 季：21 季相同、12 季差 0.01、3 季差 30% 以上），需要公告值請用 MOPS／FinMind。\n\n"
        "**處理邏輯**（與原 endpoint 輸出欄位 100% 一致）：\n"
        "1. yfinance 台股 `quarterly_financials` 回傳的已是「單季值」（sandbox 驗證與 FinMind 單季誤差 < 1%），不需差分還原。\n"
        "2. 送 NaN / 缺值跳過後，轉為與 FinMind 同結構的 `{date, type, value}` rows。\n"
        "3. `EPS / IncomeAfterTaxes / OperatingIncome / Revenue` 從 `as_of` 當天應已公告的最新一季（`expected_quarter`，依法定公告期限）"
        "往回取連續 4 季加總為 TTM；錨點季不在 Yahoo、或中間缺季時回 null，不拿較舊的 4 季冒充（I016）。\n"
        "   EPS TTM 算不出來時 `found=false`，`reason` 為 `not_covered_by_yahoo`／`expected_quarter_not_on_yahoo_yet`／`outside_yahoo_window`。\n"
        "4. `operating_margin_pct = OperatingIncome(TTM) / Revenue(TTM) × 100`。\n\n"
        "**優點**：請求限制遠高於 FinMind（經驗值每小時可達數千次）、免費、無需 token。\n"
        "**缺點**：台股財報細目不如 FinMind 詳盡，偶有個別季欄位 NaN、標籤對應可能不精準；"
        "本 endpoint 遇 NaN / 缺值會跳過，靠「不足 4 季回 null」的保護避免錯誤結果。"
    ),
)
async def api_company_financials_yfinance(
    stock_id: str,
    as_of: str | None = Query(None, description=_AS_OF_DESC),
):
    return await query_financials_yfinance(stock_id, as_of)


@app.get(
    "/api/company/{stock_id}/revenue",
    response_model=RevenueResponse,
    tags=["Company (per-source)"],
    summary="月營收 + YoY + TTM（FinMind）",
    description=(
        "**資料來源網站正式名稱**：FinMind v4。\n\n"
        "**資料源 API URL 與呼叫方法**：\n"
        "- `GET https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockMonthRevenue"
        "&data_id={stock_id}&start_date={as_of-5y}&end_date={as_of}`\n"
        "- Output：`data:[{date, revenue_year, revenue_month, revenue}]`。\n\n"
        "**處理邏輯**：\n"
        "1. Point-in-time：取「公告期限（次月 10 日）≤ as_of」的月份中最新一筆 → `latest_month_*`；"
        "`data_date` 為該月月底、`available_date` 為公告期限（見 `app/pit.py`）。\n"
        "2. 找去年同月計算 `latest_month_yoy_pct = (本月 - 去年同月) / 去年同月 × 100`。\n"
        "3. 最近 12 個月加總 → `ttm_value`；再往前 12 個月加總 → 用來算 `ttm_yoy_pct`。\n"
        "4. 月份不足長度時個別欄位回 null。"
    ),
)
async def api_company_revenue(
    stock_id: str,
    as_of: str | None = Query(None, description=_AS_OF_DESC),
):
    return await query_revenue(stock_id, as_of)


@app.get(
    "/api/company/{stock_id}/revenue/twse",
    response_model=RevenueResponse,
    tags=["Company (per-source)"],
    summary="月營收 + YoY + TTM（證交所體系：TWSE/TPEx t187ap05 + MOPS t21sc03）",
    description=(
        "**資料來源網站正式名稱**：\n"
        "- 「最新一個月」：TWSE OpenAPI / TPEx OpenAPI（公開資料平台 t187ap05）\n"
        "- 「歷史月營收」：公開資訊觀測站 MOPS（採用 IFRSs 後每月營業收入彙總表 t21sc03）\n\n"
        "**資料源 API URL 與使用方法**：\n"
        "- t187ap05 上市：`GET https://openapi.twse.com.tw/v1/opendata/t187ap05_L`（JSON）\n"
        "- t187ap05 上櫃：`GET https://mopsfin.twse.com.tw/opendata/t187ap05_O.csv`（CSV）\n"
        "- t21sc03 歷史：`GET https://mopsov.twse.com.tw/nas/t21/{sii|otc}/t21sc03_{民國YYY}_{M}_0.html`\n"
        "  ·民國YYY = 西元年 - 1911；M = 1~12；市場代碼 sii (上市) / otc (上櫃)\n"
        "  ·取得完整表格（8 欄以上、81 欄以下）並以 `公司代號 == stock_id` 過濾。\n\n"
        "**處理邏輯**（與 FinMind 版 endpoint 輸出欄位 100% 一致）：\n"
        "1. 依 basic 表 `market` 決定走 `_L`或`_O`；拿不到 basic 時兩個都試。\n"
        "2. **最新月**：一次取全市場後以 `公司代號` 過濾 → `latest_month_value`、`latest_month_yoy_pct`。\n"
        "3. **歷史**：以最新月為起點往回推 26 個月，讀 MOPS t21sc03 HTML 頁並以 `公司代號` 過濾。頁面存在磁碟；"
        "所有 mopsov 請求共用 ≥ 3 秒的間隔，缺的頁數在時限內抓不完時不送請求、直接回 HTTP 503，訊息附上 `tools/mopsov_prefetch.py` 的下載指令。"
        "任何一頁失敗也回 503，不回傳缺月的結果。\n"
        "4. 所有「當月營收」單位為仟元，×1000 換算為元後寫入。\n"
        "5. `latest_month_yoy_pct` 取 t187ap05 「去年同月增減(%)」；若為空則由 MOPS 歷史 fallback。\n"
        "6. `ttm_value` = 最新 12 個月營收加總；`ttm_yoy_pct` = (last12 總 - prev12 總) / prev12 總 × 100。\n"
        "7. 欄位值為空 / `-` / 無法轉為數字時，對應欄位回 `null`。\n\n"
        "**as_of 行為（point-in-time）**：只採用 as_of 當天已到法定公告期限（次月 10 日）的月份，"
        "例如 `as_of=2026-11-01` 的最新月是 2026/09（10 月營收 11/10 才到期限）。"
        "`data_date` 為該月月底、`available_date` 為公告期限（見 `app/pit.py`）。\n\n"
        "**優點**：完全使用證交所 / 櫃買中心 + 公開資訊觀測站「官方」公開資料，免 token、免限流；\n"
        "資料沿革與《證交法》規定之「月營收公告（次月 10 日前）」同步。\n"
        "**缺點**：MOPS 頁面為 HTML（big5 編碼）需解析，首次查詢要先下載 26 個月的頁面（全市場共用）；之後同市場其他公司都讀磁碟。"
    ),
)
async def api_company_revenue_twse(
    stock_id: str,
    as_of: str | None = Query(None, description=_AS_OF_DESC),
):
    result = await query_revenue_twse(stock_id, as_of)
    reason = result.get("reason")
    if reason in _UPSTREAM_REASON_STATUS:
        # 504：不被 DB http_cache 快取，下次重試（見 _UPSTREAM_REASON_STATUS 說明）。
        raise HTTPException(
            status_code=_UPSTREAM_REASON_STATUS[reason],
            detail=f"TWSE/MOPS revenue upstream {reason} for stock_id={stock_id!r}",
        )
    return result


@app.get(
    "/api/company/{stock_id}/dividend",
    response_model=DividendResponse,
    tags=["Company (per-source)"],
    summary="股利資訊（FinMind Dividend）",
    description=(
        "**資料來源網站正式名稱**：FinMind v4。\n\n"
        "**資料源 API URL 與呼叫方法**：\n"
        "- `GET https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockDividend"
        "&data_id={stock_id}&start_date={as_of-5y}&end_date={as_of+31d}`\n"
        "- Output：`data:[{year, date, CashEarningsDistribution, CashStatutorySurplus, "
        "StockEarningsDistribution, StockStatutorySurplus, CashExDividendTradingDate, "
        "StockExDividendTradingDate, ...}]`。\n"
        "- FinMind 以 `date`（除權息基準日，約除息日後 5 天）過濾，所以窗口要超過 as_of，"
        "否則除息日當天查不到該次事件（I012）；超過 as_of 的事件由下方步驟 1 排除。\n\n"
        "**處理邏輯**：\n"
        "1. 依 `CashExDividendTradingDate` / `StockExDividendTradingDate` / `date` 依序選「除息日 ≤ as_of」最後一次。\n"
        "2. 現金股利 = `CashEarningsDistribution + CashStatutorySurplus`；\n"
        "   股票股利 = `StockEarningsDistribution + StockStatutorySurplus`。\n"
        "3. 無合適股利時 `dividend=null`。"
    ),
)
async def api_company_dividend(
    stock_id: str,
    as_of: str | None = Query(None, description=_AS_OF_DESC),
):
    return await query_dividend(stock_id, as_of)


@app.get(
    "/api/company/{stock_id}/dividend/yfinance",
    response_model=DividendResponse,
    tags=["Company (per-source)"],
    summary="股利資訊（yfinance Ticker.dividends、與 FinMind 版 spec 一致）",
    description=(
        "**資料來源網站正式名稱**：yfinance Python Library（Yahoo Finance 非官方 wrapper）。\n\n"
        "**資料源 API 用法**：\n"
        "- `yfinance.Ticker(\"{stock_id}.TW\")` 上市、`{stock_id}.TWO` 上櫃。\n"
        "- `ticker.dividends` 取得歷年配息 Series（index=除息日 Timestamp、value=每股現金股利）。\n"
        "- 以 `ticker.actions` 替代亦可，但本 endpoint 只專注現金配息欄位。\n\n"
        "**處理邏輯**（與原 endpoint 輸出欄位 100% 一致）：\n"
        "1. 依 basic 表 `market` 決定 `.TW` / `.TWO` 後綴。\n"
        "2. 將 yfinance Series 轉為與 FinMind `TaiwanStockDividend` 同欄位的 rows："
        "   `CashEarningsDistribution`=每股現金股利、`CashExDividendTradingDate`=除息日；"
        "   yfinance 不提供股票股利 / 公告日 / 現金股利發放日，對應欄位為 `null` 或 0。\n"
        "3. 依 `CashExDividendTradingDate` 選「除息日 ≤ as_of」最後一次（共用原 `_pick_dividend`）。\n"
        "4. 無合適股利時 `dividend=null`。\n\n"
        "**優點**：yfinance 速度快，適合取單一股票的長期歷史資料；請求限制遠寬於 FinMind（經驗值每小時可達數千次）、免費、無需 token。\n"
        "**缺點**：歷史深度與資料完整性依 Yahoo Finance 支援程度而不同；股票股利 / 公告日 / 發放日不提供。"
    ),
)
async def api_company_dividend_yfinance(
    stock_id: str,
    as_of: str | None = Query(None, description=_AS_OF_DESC),
):
    return await query_dividend_yfinance(stock_id, as_of)


@app.get(
    "/api/company/{stock_id}/dividend/history",
    response_model=DividendHistoryResponse,
    tags=["Company (per-source)"],
    summary="股利完整歷史事件（v0.0.10、供 PoC SQL 層事件母體使用）",
    description=(
        "**資料來源網站正式名稱**：FinMind v4 開放金融資料庫。\n\n"
        "**目的**：不同於 `/dividend?as_of=X` 只回 as_of 前最後一筆，本 endpoint 回該公司歷史所有"
        "配息事件，供 PoC SQL 層 `dividend_event_list` 以「除息日」作為事件母體。\n\n"
        "**處理邏輯**：\n"
        "1. FinMind `TaiwanStockDividend`，取「往前 20 年 → 今天 + 31 天」的全量 rows（FinMind 以除權息基準日過濾，基準日約在除息日後 5 個營業日；只到今天會漏掉剛除息的事件，I047），再只留除息日 ≤ 今天的事件（預告的不收）。\n"
        "2. 以「具備 `CashExDividendTradingDate`」為必要條件（下游 _list 需以除息日為 as_of）。\n"
        "3. `events` 以 `cash_ex_dividend_date` DESC 排序；金額欄位缺失以 0 補齊（與 `_pick_dividend` 完全相容）。\n\n"
        "**使用情境**：PoC SQL `raw_dividend_history` 將本 endpoint 回包全量 array 写入 raw，"
        "`dividend_event_list.sql` 再攤平出 (stk_code, cash_ex_dividend_date) 供下游對 `/dividend?as_of=<除息日>` 呼叫。"
    ),
)
async def api_company_dividend_history(stock_id: str):
    return await query_dividend_history(stock_id)


@app.get(
    "/api/company/{stock_id}/dividend/history/yfinance",
    response_model=DividendHistoryResponse,
    tags=["Company (per-source)"],
    summary="股利完整歷史事件（yfinance Ticker.dividends 版，與 FinMind 版 spec 完全一致）",
    description=(
        "**資料來源網站正式名稱**：yfinance Python Library（Yahoo Finance non-official wrapper）。\n\n"
        "與 `/dividend/history` 同 spec，只換 upstream 為 yfinance `Ticker.dividends`。"
        "同樣供 PoC SQL 層 `dividend_event_list_yfinance` 以除息日為事件母體使用。\n\n"
        "**邊位限制**：yfinance 不提供股票股利 / 公告日 / 現金股利發放日，對應欄位為 `null` 或 0。"
    ),
)
async def api_company_dividend_history_yfinance(stock_id: str):
    return await query_dividend_history_yfinance(stock_id)


@app.get(
    "/api/product-revenue/filers",
    response_model=ProductRevenueFilersResponse,
    tags=["Company (per-source)"],
    summary="MOPS 該月該市場「各項產品業務營收」申報公司清單（v0.0.10、供 PoC SQL 事件母體使用）",
    description=(
        "**資料來源網站正式名稱**：MOPS 公開資訊觀測站（公開資訊觀測站 mops.twse.com.tw）。\n\n"
        "**資料源 API URL 與呼叫方法**：\n"
        "- `POST https://mops.twse.com.tw/mops/api/redirectToOld`，`apiName=ajax_t05st08_all`；`YM=民國年月 5碼`、`TYPEK=sii|otc`。\n"
        "- Output：該月該市場所有申報公司的 HTML 清單頁；以 regex 提取 `co_id.value='...'` 取得公司代碼。\n\n"
        "**目的**：MOPS 「各項產品業務營收」IFRS 後改自願申報，非所有公司每月都有申報。本 endpoint 直接"
        "列出「真正有申報的 (co_id, ym)」，供 PoC SQL 層 `product_revenue_filer_list` 作為事件母體。\n\n"
        "**參數**：`ym` = 民國年月 5碼（例 `11312` = 民國 113 年 12 月）；`market` = `sii`（上市）/ `otc`（上櫃）。"
    ),
)
async def api_product_revenue_filers(
    ym: str = Query(..., description="民國年月 5碼字串，例 `11312`。"),
    market: str = Query(..., description="市場別：`sii`（上市）/ `otc`（上櫃）。"),
):
    return await query_product_revenue_filers(ym, market)


@app.get(
    "/api/company/{stock_id}/value-chain",
    response_model=CompanyValueChainResponse,
    tags=["Company (per-source)"],
    summary="產業價值鏈定位 + 上下游鄰居（櫃買中心）",
    description=(
        "**資料來源網站正式名稱**：櫃買中心 · 產業價值鏈資訊平台 <https://ic.tpex.org.tw/>。\n\n"
        "**資料源 API URL 與呼叫方法**：\n"
        "- `GET https://ic.tpex.org.tw/introduce.php?ic={IC_CODE}`（server-rendered HTML、無 JSON API）。\n"
        "- Output：HTML 頁面，以 BeautifulSoup(lxml) 解析。\n\n"
        "**處理邏輯**：\n"
        "1. 首次查詢觸發 `ensure_loaded(background=True)`：以 semaphore=6 並行下載 47 條鏈頁面（~8 秒）。\n"
        "2. 解析 `main_ic_panel` / `sc-ind-pnl_{top}` / `sc_company_{sub}` 結構；有 `<b>本國</b>`、跳過 `<b>外國</b>`。\n"
        "3. 結果落盤至 `data/icchain.json`（TTL 7 天）。\n"
        "4. 本 endpoint：以 `stk_code` 反查 `company_index` 取出 `memberships`；再由 `chain_tree[ic_code]` 走訪出 `neighbors_by_chain`。\n\n"
        "**載入未完成時**：200 + `status='loading'` + `memberships=[]`。"
    ),
)
async def api_company_value_chain(stock_id: str):
    return await query_value_chain(stock_id)


@app.get(
    "/api/company/{stock_id}/product-revenue",
    response_model=ProductRevenueResponse,
    tags=["Company (per-source)"],
    summary="主要產品比重 / 各項產品業務營收統計表（MOPS）",
    description=(
        "**資料來源網站正式名稱**：公開資訊觀測站 (MOPS) · 各項產品業務營收統計表（內部代號 t05st08） "
        "<https://mops.twse.com.tw/mops/web/t05st08>。\n\n"
        "**資料源 API URL 與呼叫方法**（三步驟 HTTP 流程）：\n"
        "1. `POST https://mops.twse.com.tw/mops/api/redirectToOld`，JSON body：\n"
        "   `{\"apiName\":\"ajax_t05st08\",\"parameters\":{\"co_id\":<STOCK_ID>,\"isnew\":\"true\",\"encodeURIComponent\":1,\"step\":1,\"firstin\":1,\"off\":1}}` \n"
        "   → 回傳 `{result: {url: \"https://mopsov.twse.com.tw/mops/web/ajax_t05st08?parameters=<加密參數>\"}}`。\n"
        "2. `GET` 上一步 mopsov URL → 回傳 server-rendered HTML，內含 `autoForm`（隱藏欄位 year/month/TYPEK/yearmonth 等）。\n"
        "3. `POST https://mopsov.twse.com.tw/mops/web/ajax_t05st08`，`application/x-www-form-urlencoded`，"
        "帶入 step 2 拆出的所有欄位 → 回傳含 `<table class='hasBorder'>` 的最終 HTML 表。\n\n"
        "**反爬蟲注意事項**：必須帶 `User-Agent`、`Accept-Language: zh-TW`、`Origin`、`Referer` 才能避開 WAF（缺一即遇到 7641438215888200112 阻擋）。"
        "無需 cookie / CSRF / Authorization。\n\n"
        "**處理邏輯**：\n"
        "1. `httpx.AsyncClient(follow_redirects=True)` 依序執行三步驟。\n"
        "2. `_parse_mops_autoform()`：用 BeautifulSoup 抓 `<form name='autoForm'>` 內所有 `<input name=... value=...>`。\n"
        "3. `_parse_mops_table()`：解析 `<TABLE class='hasBorder'>`，逐列擷取 序號 `(1)~(10)` / `其他` / `減：銷貨退回及折讓` / `合計業務營收淨額`，"
        "金額一律由仟元 × 1000 轉為元。\n"
        "4. 百分比 = `amount / (total_revenue + sales_return)) × 100`，於後端計算（MOPS 原表並不一定提供 %）。\n"
        "5. 命中後寫入 `cachetools.TTLCache(maxsize=2048, ttl=6h)`（月報性質，6 小時快取足夠）。\n\n"
        "**回應特性**：\n"
        "- 年/月以民國年字串表示（例 `year='113'` = 民國 113 年 = 西元 2024）。\n"
        "- 採用 IFRSs 後採自願申報之公司若無申報，回傳 `found=false` + `notes='採用IFRSs後採自願申報，該公司無申報'`。\n"
        "- 上游連線/解析失敗時回傳 `found=false` 並於 `error` 欄位記錄錯誤型別與訊息（不丟 5xx）；被封鎖或超過時限則回 HTTP 503。\n\n"
        "**日期參數 `as_of`**：\n"
        "- 省略時：走「單一公司」流程（`ajax_t05st08`）— MOPS 只回該公司最後一次申報期間（如 2330→民國 109/12）。\n"
        "- 提供時：「兩階段加速回溯」流程。\n"
        "  1. 先用 `ajax_t05st08`（單一公司）拿該公司的 `last_filed_ym`（最後一次申報期），stock_id 為 key 快取 24h。\n"
        "  2. 若 `as_of ≥ last_filed_ym`→直接從 `last_filed_ym` 出發，首輪命中（最多只走 6 個月）。\n"
        "  3. 若 `as_of < last_filed_ym`→從 `as_of` 所在月份往回走，上限 240 個月（足以涵蓋 MOPS 本表所有歷史）。\n"
        "  4. 若 `last_filed_ym` 為 `None`（該公司未曾申報）→短路直接回 `found=false`。\n"
        "- 兩階段快取：`stock_id → last_filed_ym` (24h)、`(YM, TYPEK) → 申報名單` (6h、跨使用者共用)、`(YM, stock_id) → 明細` (6h)。"
    ),
)
async def api_company_product_revenue(
    stock_id: str,
    as_of: str | None = Query(
        None,
        description=(
            "查詢基準日 `YYYY-MM-DD`；省略則回「最後一次申報」。"
            "提供時會限定在該日期之前（含當月）可找到的「最晚申報月份」。"
            "在 IFRSs 后停止申報之公司（如 2330=民國 109/12，2454=108/12），若 `as_of` 早於這個月份则會查不到。"
        ),
    ),
):
    return await query_product_revenue(stock_id, as_of)


# =====================================================================
# Market Data
# =====================================================================
@app.get(
    "/api/ohlcv",
    response_model=OhlcvResponse,
    tags=["Market Data"],
    summary="日 K 歷史行情（上市 + 上櫃整合，智能切換上游）",
    description=(
        "取得指定股票、指定日期範圍的日 K OHLCV。上市 / 上櫃自動別從 `company_basic_info` 判別，"
        "已把成交股數、成交金額單位對齊到「股 / 元」。\n\n"
        "**智能切換** (門檻 `range_days ≤ 7`)：\n"
        "* ≤ 7 天 → `per_day_market`：逐日呼叫全市場 endpoint（MI_INDEX / dailyQuotes），"
        "backend 磁碟 cache `/tmp/ohlcv_cache/{market}/{YYYYMMDD}.json.gz`，同一日多股查詢共享下載。\n"
        "* > 7 天 → `per_stock_month`：逐月呼叫單股單月 endpoint（STOCK_DAY / tradingStock），"
        "一次 payload 涵蓋約 20 個交易日、成本約 1/20。\n\n"
        "**上游 endpoint**：\n"
        "* 上市 per-day：<https://www.twse.com.tw/exchangeReport/MI_INDEX>（Big5 / ms950 CSV）\n"
        "* 上市 per-month：<https://www.twse.com.tw/exchangeReport/STOCK_DAY> `?response=json&date=YYYYMMDD&stockNo=XXXX`\n"
        "* 上櫃 per-day：<https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes> `?date=YYYY/MM/DD&type=EW&response=json`\n"
        "* 上櫃 per-month：<https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock> `?code=XXXX&date=YYYY/MM/DD&response=json`\n\n"
        "**單位正規化**：TPEx tradingStock（per-month）回「張 / 仟元」，backend 自動 ×1000 對齊到「股 / 元」；"
        "TPEx dailyQuotes（per-day）本來就是「股 / 元」。\n"
        "**上櫃成交量口徑（I044）**：per-day（dailyQuotes）的成交股數、金額、筆數**含鉅額交易**；"
        "per-month（tradingStock）**不含鉅額交易**、且捨入到千股／千元。同一上櫃股同一天兩條路徑的成交量會不同"
        "（差額 = 當天鉅額交易），價格欄位相同。上市兩條路徑（MI_INDEX、STOCK_DAY）口徑相同。\n"
        "**範圍限制**：1 天 ≤ `to_date - from_date` ≤ 366 天，超過回 400。\n"
        "**上游失敗**：上游失敗（封鎖頁、限流、非預期回應）回 HTTP 502，不回空陣列。\n"
        f"**時限**：整個請求限時 {ohlcv_source.TOTAL_BUDGET_S:.0f} 秒，超過回 HTTP 504；`detail` 寫明在等哪個上游與日期。"
        "已開始的下載會繼續並寫入 cache，稍後再呼叫可沿用（範圍很長時可能要重試幾次）。"
    ),
)
async def ohlcv(
    stk_code: str = Query(
        ...,
        min_length=1,
        max_length=10,
        description="股票代號（例 `2330`）。必須能在 `company_basic_info` 中找到，否則 `found=false`。",
    ),
    from_date: str = Query(
        ...,
        alias="from",
        description="起始日（含，`YYYY-MM-DD` 西元）。",
    ),
    to_date: str = Query(
        ...,
        alias="to",
        description="結束日（含，`YYYY-MM-DD` 西元）。",
    ),
):
    try:
        d_from = datetime.strptime(from_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="`from` must be YYYY-MM-DD")
    try:
        d_to = datetime.strptime(to_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="`to` must be YYYY-MM-DD")
    if d_to < d_from:
        raise HTTPException(status_code=400, detail="`to` must be ≥ `from`")
    if (d_to - d_from).days + 1 > ohlcv_source.MAX_RANGE_DAYS:
        raise HTTPException(
            status_code=400,
            detail=f"date range too large (max {ohlcv_source.MAX_RANGE_DAYS} days)",
        )
    result = await ohlcv_source.get_ohlcv(stk_code.strip(), d_from, d_to)
    if result.get("reason") in _UPSTREAM_REASON_STATUS:
        # 502／504：上游失敗或逾時不可回 200 + rows=[]（會被當成該月無交易而凍結在 pop）
        raise HTTPException(status_code=_UPSTREAM_REASON_STATUS[result["reason"]],
                            detail=f"OHLCV upstream {result['reason']} for stk_code={stk_code!r}" + _error_suffix(result))
    return result


@app.get(
    "/api/institutional-net-buy-sell",
    response_model=InstitutionalNetBuySellResponse,
    tags=["Market Data"],
    summary="三大法人買賣超日報（單股 x 單日；上市 + 上櫃整合）",
    description=(
        "取得指定股票、指定交易日的『三大法人買賣超』明細。上市 / 上櫃自動別從 `company_basic_info` 判別，"
        "欄位單位皆為「股」，`total_institutional_net_buy_sell` 為上游 payload 直接提供的合計欄位（非本 backend 自行加總）。\n\n"
            "**上游 endpoint**：\n"
        "* 上市：<https://www.twse.com.tw/rwd/zh/fund/T86> `?date=YYYYMMDD&selectType=ALL&response=json`\n"
        "  （對應頁面 <https://www.twse.com.tw/zh/trading/foreign/t86.html>）\n"
        "* 上櫃：<https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade> `?date=YYYY/MM/DD&type=Daily&sect=EW&response=json`\n\n"
        "**同一日多支股票查詢** 共享 backend 磁碟 cache `/tmp/institutional_cache/{market}/{YYYYMMDD}.json.gz`。\n"
        "**資料起始日**：民國 101/5/2 = 2012-05-02，早於此日期回 400。\n"
        "**非交易日回溯**：查詢日為週末或假日（全市場 payload 為空）時，往前找最多 10 個日曆天內最近的交易日；"
        "`row.trade_date` 與 `data_date` 為實際交易日，頂層 `trade_date` 維持查詢日。\n"
        "**上游失敗**：限流 / 封鎖頁 / 非預期回應立即停止回溯並回 HTTP 502（不被 DB http_cache 快取、不寫磁碟 cache）；"
        "只有上游明確回「當日無資料」才當作非交易日。\n"
        "**收盤前查詢當日**：上游回空 payload，會回溯到前一個交易日。"
    ),
)
async def institutional_net_buy_sell(
    stk_code: str = Query(
        ...,
        min_length=1,
        max_length=10,
        description="股票代號（例 `2330`）。必須能在 `company_basic_info` 中找到，否則 `found=false`。",
    ),
    date_str: str = Query(
        ...,
        alias="date",
        description="交易日（`YYYY-MM-DD` 西元）。資料起始日為 2012-05-02。",
    ),
):
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="`date` must be YYYY-MM-DD")
    if d < institutional_source.INSTITUTIONAL_MIN_DATE:
        raise HTTPException(
            status_code=400,
            detail=(
                f"`date` must be >= {institutional_source.INSTITUTIONAL_MIN_DATE.isoformat()} "
                "(TWSE T86 資料起始日 民國 101/5/2)"
            ),
        )
    if d > date.today():
        raise HTTPException(status_code=400, detail="`date` must be <= today")
    try:
        result = await institutional_source.get_institutional_net_buy_sell(stk_code.strip(), d)
    except UpstreamFetchError as exc:
        raise HTTPException(status_code=502, detail=f"institutional upstream error: {exc}")
    if result.get("reason") in _UPSTREAM_REASON_STATUS:
        # 502：不被 DB http_cache 快取，下次重試；不可回 200 + row=null 被當成「當日無資料」凍結（I010）。
        raise HTTPException(
            status_code=_UPSTREAM_REASON_STATUS[result["reason"]],
            detail=(f"institutional upstream {result['reason']} for stk_code={stk_code!r} date={d.isoformat()}: "
                    f"{result.get('error') or 'no detail'}")[:600],
        )
    return result


@app.get(
    "/api/company/{stock_id}/sbl-history",
    response_model=SblHistoryResponse,
    tags=["Market Data"],
    summary="個股借券歷史還券明細（TWSE SBL t13sa870）",
    description=(
        "以股票代號查詢臺灣證券交易所 SBL 借券歷史還券明細。\n\n"
        "**上游 endpoint**：`GET https://www.twse.com.tw/SBL/t13sa870?response=json&startDate=YYYYMMDD&endDate=YYYYMMDD&stockNo={stock_id}&dateType=B`。"
        "日期語意是完成還券日期；本服務將民國日期轉為西元日期。\n\n"
        "**回傳內容**：借券成交日、股票代號／名稱、交易方式、成交數量（交易單位／張）、成交費率、"
        "完成還券日收盤價、完成還券日與借券天數。\n\n"
        f"**最早日期**：實測股票 2330 的最早可得完成還券資料為 `{twse_sbl_source.SBL_MIN_DATE.isoformat()}`；"
        "早於此日期回 HTTP 400，不同股票實際第一筆事件可能較晚。\n\n"
        "**as_of 行為**：以 `as_of` 為完成還券日期上限，往前最多 `max_lookback_days` 天（預設 31，即一個 31 日視窗）"
        "尋找最近有資料的日期；視窗內沒有還券事件時回 404。需要更長回溯時可調大 `max_lookback_days`"
        "（每多 31 天多打一次上游）。"
        "上游失敗（含 TWSE WAF 封鎖頁）回 502，不被 DB http_cache 快取。\n\n"
        "官方免費、無 API key；服務依股票／日期視窗 gzip 快取，避免重複請求。"
    ),
)
async def sbl_history(
    stock_id: str,
    as_of: date = Query(default_factory=date.today, description="完成還券日期的查詢上限；省略則使用今天。"),
    max_lookback_days: int = Query(
        twse_sbl_source.MAX_LOOKBACK_DAYS, ge=1, le=7000,
        description="從 as_of 往前最多回溯幾天（預設 31）。",
    ),
):
    if as_of < twse_sbl_source.SBL_MIN_DATE:
        raise HTTPException(status_code=400, detail=(
            f"`as_of` must be >= {twse_sbl_source.SBL_MIN_DATE.isoformat()} "
            "(TWSE SBL t13sa870 實測最早可得資料)"
        ))
    if as_of > date.today():
        raise HTTPException(status_code=400, detail="`as_of` must be <= today")
    try:
        result = await twse_sbl_source.get_sbl_history(stock_id, as_of, max_lookback_days)
    except UpstreamFetchError as exc:
        # 502 而非 404：db/setting.sql 會快取 4xx，上游暫時失敗（TWSE 封鎖頁）不能變成「無資料」。
        raise HTTPException(status_code=502, detail=f"TWSE SBL upstream error: {exc}")
    if not result.get("found"):
        raise HTTPException(status_code=404, detail=(
            f"no SBL history for stock_id={stock_id!r} at or before {as_of.isoformat()}"
        ))
    return result


@app.get(
    "/api/company/{stock_id}/foreign-ownership",
    response_model=ForeignOwnershipResponse,
    tags=["Company (per-source)"],
    summary="外資及陸資持股歷史（上市 TWSE MI_QFIIS／上櫃 TPEx qfii）",
    description=(
        "取得指定股票在基準日或之前最近可得交易日的外資及陸資持股股數與比率。\n\n"
        "**資料來源網站正式名稱**：臺灣證券交易所（TWSE）外資及陸資投資持股統計。\n\n"
        "**上游 endpoint**：`GET https://www.twse.com.tw/fund/MI_QFIIS?response=csv&date=YYYYMMDD&selectType=ALLBUT0999`。"
        "回應是 Big5 編碼 CSV；本服務尋找 `證券代號` 表頭，略過頁首說明與頁尾文字，再以 `csv.reader` 解析。\n\n"
        "**查詢參數**：`as_of` 為西元日期 `YYYY-MM-DD`。TWSE MI_QFIIS 實際可取得的最早日期為 **2004-02-11**；"
        "早於此日期回 HTTP 400。若 as_of 當日沒有資料（非交易日），服務會逐日往前查找，最多 `max_lookback_days` 天（預設 31）；"
        "若遇到有資料的交易日但沒有該股（尚未掛牌或已下市），直接回 `found=false`，不再往前。\n\n"
        "**欄位轉換**：股數欄位去除千分位逗號後轉為股；比例欄位保留百分點（例如 `2.54` 代表 2.54%）；"
        "民國日期轉為 `YYYY-MM-DD`；回應的 `data_date` / `row.trade_date` 是實際資料日，可能早於使用者輸入的 `as_of`。\n\n"
        "**上櫃股**：改用 TPEx 櫃檯買賣股票僑外資及陸資持股比例 "
        "`GET https://www.tpex.org.tw/www/zh-tw/insti/qfii?date=YYYY/MM/DD&response=json`（JSON；"
        f"實測最早有資料日 `{foreign_ownership_source.TPEX_MIN_DATE.isoformat()}`），欄位對齊為相同 row 格式；"
        "TPEx 不提供陸資上限與異動日期，`china_investment_limit_ratio_pct` / `last_change_date` 為 null，"
        "`change_reason` 取「備註」。快取於 `/tmp/foreign_ownership_cache/tpex/`。\n\n"
        "**成本與限流**：官方免費且不需 API key。資料只能逐日下載；fallback 過程的連續 cache miss 間隔 3 秒，"
        "並以 `/tmp/foreign_ownership_cache/{YYYYMMDD}.json.gz` 快取整日全市場 CSV，因此重複查詢不會重打上游。"
        "上游失敗（含 TWSE WAF 307 封鎖頁）立即停止回溯並回 502，不被 DB http_cache 快取。"
    ),
)
async def company_foreign_ownership(
    stock_id: str,
    as_of: str = Query(..., description="查詢日期，`YYYY-MM-DD`。"),
    max_lookback_days: int = Query(
        foreign_ownership_source.MAX_LOOKBACK_DAYS, ge=0, le=7000,
        description="as_of 當日無資料時最多往前回溯幾天（預設 31）。",
    ),
):
    try:
        query_date = datetime.strptime(as_of, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="`as_of` must be YYYY-MM-DD")
    if not stock_id.strip():
        raise HTTPException(status_code=400, detail="stock_id must not be empty")
    if query_date < foreign_ownership_source.MIN_DATE:
        raise HTTPException(status_code=400, detail=f"`as_of` must be >= {foreign_ownership_source.MIN_DATE.isoformat()}")
    if query_date > date.today():
        raise HTTPException(status_code=400, detail="`as_of` must be <= today")
    try:
        market = await foreign_ownership_source.market_of(stock_id.strip(), query_date)
        source = foreign_ownership_source.source_name(market)
        row = await foreign_ownership_source.get_foreign_ownership(
            stock_id.strip(), query_date, max_lookback_days, market=market)
    except UpstreamFetchError as exc:
        # 502：不被 DB http_cache 快取，下次重試（見 _UPSTREAM_REASON_STATUS 說明）。
        raise HTTPException(status_code=502, detail=f"foreign-ownership upstream error: {exc}")
    return {
        "found": row is not None,
        "stock_id": stock_id.strip(),
        "as_of": query_date.isoformat(),
        "data_date": row.get("trade_date") if row else None,
        "row": row,
        "source": source,
    }


# Upstream-backed endpoints (MOPS, TWSE BWIBBU_d): a transient upstream failure must not look like a
# permanent "no data" 404, because db/setting.sql caches 4xx responses in
# job_control.http_cache but retries 5xx on the next call.
_UPSTREAM_REASON_STATUS = {"upstream_timeout": 504, "upstream_error": 502}


def _error_suffix(result: dict) -> str:
    """上游失敗時附在 detail 後面的上游名稱與原因；沒有就是空字串。"""
    return f": {result['error']}"[:600] if result.get("error") else ""


@app.get(
    "/api/market-valuation-summary",
    response_model=MarketValuationSummaryResponse,
    tags=["Market Data"],
    summary="全市場本益比 / 殖利率 / 股價淨值比彙總（單日；市值加權估算）",
    description=(
        "取得指定交易日 TWSE 上市股票全市場的 **市值加權** PER / PBR / 殖利率。\n\n"
        "**上游 endpoint**：<https://www.twse.com.tw/exchangeReport/BWIBBU_d> "
        "`?date=YYYYMMDD&selectType=ALL&response=json`\n"
        "對應頁面：<https://www.twse.com.tw/zh/trading/historical/bwibbu-day.html>\n\n"
        "**計算方法**：payload 只提供比率型欄位 + 收盤價，本 endpoint 依下列方式反推每股層級指標並在市值加權後加總：\n"
        "* `每股淨值 BVPS = close / PBR`（PBR > 0 才成立）\n"
        "* `每股純益 EPS  = close / PER`（PER > 0 才成立）\n"
        "* `每股股利 DPS  = close × yield% / 100`\n"
        "* `估流通股數` = data_date 當天 TWSE MI_QFIIS 的發行股數（I033；含庫藏股）；當天沒有該股才退回 `paid_in_capital / 10`（`shares_from_current_basic` 計數）\n"
        "* `估市值 = close × estimated_shares`\n\n"
        "**排除規則**：收盤價或 `paid_in_capital` 缺 → 完全排除；PER / PBR / yield 個別缺值時只影響對應指標的加總。\n\n"
        "**資料起始日**：2005-09-02（民國 94/9/2）。早於此日期回 400。\n"
        "**非交易日 / 當日尚未收盤**：自動回溯最近交易日（最多 14 天），`data_date` 標示實際交易日，"
        "`date` 仍為查詢日；回溯範圍內都無資料回 HTTP 404（`reason=\"no_market_data\"`）。\n"
        "**上游失敗**：回 HTTP 502（`reason=\"upstream_error\"`；不被 DB http_cache 快取，下次會重試）。\n"
        "**磁碟 cache**：`/tmp/valuation_cache/twse/{YYYYMMDD}.json.gz`（gzip JSON）。"
    ),
)
async def market_valuation_summary(
    date_str: str = Query(
        ...,
        alias="date",
        description="查詢日（`YYYY-MM-DD` 西元）。資料起始日 2005-09-02。",
    ),
    sample_size: int = Query(
        5,
        ge=0,
        le=50,
        description="回傳成分股樣本筆數（供交叉驗證計算）。0 表示不回樣本。",
    ),
):
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="`date` must be YYYY-MM-DD")
    if d < valuation_source.VALUATION_MIN_DATE:
        raise HTTPException(
            status_code=400,
            detail=(
                f"`date` must be >= {valuation_source.VALUATION_MIN_DATE.isoformat()} "
                "(TWSE BWIBBU_d 資料起始日 民國 94/9/2)"
            ),
        )
    if d > date.today():
        raise HTTPException(status_code=400, detail="`date` must be <= today")
    result = await valuation_source.get_market_valuation_summary(d, sample_size=sample_size)
    if not result.get("found"):
        reason = result.get("reason") or "no_market_data"
        raise HTTPException(
            status_code=_UPSTREAM_REASON_STATUS.get(reason, 404),
            detail=(
                f"no market valuation data on or before {d.isoformat()} "
                f"(reason={reason})" + _error_suffix(result)
            ),
        )
    return result


@app.get(
    "/api/market-derivatives-summary",
    response_model=MarketDerivativesSummaryResponse,
    tags=["Market Data"],
    summary="臺股期貨 / 臺指選擇權每日市場摘要（TAIFEX：TX 行情、TXO Put/Call 比、三大法人未平倉）",
    description=(
        "取得指定交易日的臺股期貨（TX）近月行情與全市場未平倉、臺指選擇權（TXO）買賣權成交量／未平倉量與 Put/Call 比、"
        "三大法人臺股期貨與臺指選擇權交易及未平倉。市場層級資料（無 stock_id），查詢方式與 `/api/market-valuation-summary` 相同。\n\n"
        "**上游**（都免費、免 API key；每張表實際用到哪一個，寫在回應的 `sources`）：\n"
        "1. `taifex_openapi`：期交所 OpenAPI `https://openapi.taifex.com.tw/v1/`（`DailyMarketReportFut`、`DailyMarketReportOpt`、"
        "`PutCallRatio`、三大法人 `…DetailsOfFuturesContractsBytheDate`、`…DetailsOfCallsAndPutsBytheDate`）；只有最新一日"
        "（Put/Call 比約 19 個交易日），取得後永久保存\n"
        "2. `finmind`：其他日期，FinMind `TaiwanFuturesDaily`、`TaiwanOptionDaily`、`TaiwanFuturesInstitutionalInvestors`、"
        "`TaiwanOptionInstitutionalInvestors`\n"
        "3. `taifex_download`：期交所網站 CSV 下載，預設關閉（`TAIFEX_DOWNLOAD=1` 開啟）；遇到 Cloudflare 驗證頁後 6 小時內不再發請求\n\n"
        "**Put/Call 比**：`put_volume`～`put_call_oi_ratio_pct` 是期交所**公布值**，取不到就是 null（`missing` 含 `pcr`）；"
        "`quotes_*`、`pcr_volume`、`pcr_oi` 是本服務由逐履約價行情**計算**，兩者不互相替代。\n\n"
        f"**最早日期**：`{taifex_source.FUTURES_MIN_DATE.isoformat()}`（TX 第一個交易日）；早於此日回 HTTP 400。"
        f"TXO 與 Put/Call 比自 `{taifex_source.OPTIONS_MIN_DATE.isoformat()}` 起，之前 `options` 為 null。"
        f"三大法人自 `{taifex_source.INSTITUTIONAL_MIN_DATE.isoformat()}` 起（FinMind 的第一天，固定不移動；期交所網站本身只提供交易日前三年），"
        "更早的日期 `institutional=null`、`institutional_status=outside_window`。\n\n"
        "**as_of 行為**：數值型資料，查詢日為週末、休市日或當日尚未收盤時，往前回溯最多 `max_lookback_days` 天（預設 14，"
        "春節休市最長不到兩週），`date` 保留查詢日、`data_date` 為實際交易日；回溯範圍內都沒有交易日回 404。"
        "**PIT**：TAIFEX 於一般時段收盤（13:45）後公布行情、約 15:00 公布三大法人；盤後時段（前一交易日 15:00 至當日 05:00）"
        "依 TAIFEX 慣例歸入當日。因此 `data_date` 的資料在當日收盤後才可得；當日（台北時間）行情或 Put/Call 比還沒出來時跳過當日、"
        "不寫快取。過去的日子若所有來源都還沒有資料，且不能確定是休市，回 502 而不是 404。上游失敗回 502、"
        "FinMind 額度用完回 503，都不被 DB http_cache 快取，之後可重試。\n\n"
        "**快取**：OpenAPI 內容永久存於 `~/.local/share/twstock_api/taifex`；FinMind 已定案的月份存於 `/tmp/taifex_cache/`，"
        "近期的在記憶體快取 30 分鐘。整個請求限時 40 秒。"
    ),
)
async def market_derivatives_summary(
    date_str: str = Query(..., alias="date", description=f"查詢日（`YYYY-MM-DD`）；最早 {taifex_source.FUTURES_MIN_DATE.isoformat()}。"),
    max_lookback_days: int = Query(
        taifex_source.MAX_LOOKBACK_DAYS, ge=0, le=31,
        description="查詢日不是交易日時最多往前回溯幾天（預設 14）。",
    ),
):
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="`date` must be YYYY-MM-DD")
    if d < taifex_source.FUTURES_MIN_DATE:
        raise HTTPException(status_code=400, detail=(
            f"`date` must be >= {taifex_source.FUTURES_MIN_DATE.isoformat()} (TAIFEX 臺股期貨 TX 第一個交易日)"))
    if d > taifex_source.taipei_today():
        raise HTTPException(status_code=400, detail="`date` must be <= today (Asia/Taipei)")
    try:
        result = await run_with_deadline(
            taifex_source.get_market_derivatives_summary(d, max_lookback_days), taifex_source.TOTAL_BUDGET_S)
    except UpstreamQuotaError as exc:
        raise HTTPException(status_code=503, detail=f"TAIFEX data: {exc}", headers={"Retry-After": "900"})
    except UpstreamFetchError as exc:
        # 502：db/setting.sql 會快取 4xx；上游暫時失敗不能變成「無資料」。
        raise HTTPException(status_code=502, detail=f"TAIFEX upstream error: {exc}")
    if not result.get("found"):
        raise HTTPException(status_code=404, detail=(
            f"no TAIFEX trading day on or before {d.isoformat()} within {max_lookback_days} days"))
    return result


@app.get(
    "/api/taiwan-vix-estimate",
    response_model=TaiwanVixEstimateResponse,
    tags=["Market Data"],
    summary="臺指 VIX 試算值（非期交所官方 TAIWAN VIX）",
    description=(
        "**這是本服務用免費的每日行情算出的試算值，不是期交所公布的臺指選擇權波動率指數（TAIWAN VIX）**，兩者會有差距。\n\n"
        "**算法**：Cboe VIX 公式，臺指選擇權 TXO 近月與次近月（不含週契約）的每日結算價；到期前兩個交易日換月，"
        "中間遇春節長假則延到節後第一個交易日；兩個月份內插到 30 天，兩個都在 30 天同一側時只用最接近的那個；"
        "遠期價格取同月臺股期貨收盤價，沒有成交或與買賣權平價差超過 1% 時用平價推算。\n\n"
        "**與官方的差別**：官方用 13:45 的買賣報價中價、每 15 秒計算並平滑、利率取 TAIBOR；這裡用結算價、一天一個值、固定利率。\n\n"
        "**計算依據**：`near`、`next` 列出兩個月份、最後結算日、剩餘天數、使用的履約價數、遠期價格與來源。"
        "算不出來時 HTTP 200、`vix_estimate=null`、原因在 `reason`，不補 0、不沿用前一天。\n\n"
        f"**最早日期**：`{taiwan_vix_estimate.MIN_DATE.isoformat()}`（TXO 上市）；更早回 400。非交易日往前回溯最多 "
        "`max_lookback_days` 天，回溯範圍內沒有交易日回 404。\n\n"
        "**PIT**：結算價收盤後才公布，所以 `available_date` 是交易日的次一日曆日；查今天（台北時間）不會回今天的值，只回前一交易日。"
        "來源還沒有資料或失敗回 502，FinMind 額度用完回 503，都可重試。"
    ),
)
async def taiwan_vix_estimate_endpoint(
    date_str: str = Query(..., alias="date", description=f"查詢日（`YYYY-MM-DD`）；最早 {taiwan_vix_estimate.MIN_DATE.isoformat()}。"),
    max_lookback_days: int = Query(
        taifex_source.MAX_LOOKBACK_DAYS, ge=0, le=31,
        description="查詢日不是交易日（或是今天）時最多往前回溯幾天（預設 14）。",
    ),
):
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="`date` must be YYYY-MM-DD")
    if d < taiwan_vix_estimate.MIN_DATE:
        raise HTTPException(status_code=400, detail=(
            f"`date` must be >= {taiwan_vix_estimate.MIN_DATE.isoformat()} (TAIFEX 臺指選擇權 TXO 第一個交易日)"))
    if d > taifex_source.taipei_today():
        raise HTTPException(status_code=400, detail="`date` must be <= today (Asia/Taipei)")
    try:
        result = await run_with_deadline(
            taiwan_vix_estimate.get_estimate(d, max_lookback_days), taifex_source.TOTAL_BUDGET_S)
    except UpstreamQuotaError as exc:
        raise HTTPException(status_code=503, detail=f"TAIFEX data: {exc}", headers={"Retry-After": "900"})
    except UpstreamFetchError as exc:
        raise HTTPException(status_code=502, detail=f"TAIFEX upstream error: {exc}")
    if not result.get("found"):
        raise HTTPException(status_code=404, detail=(
            f"no finished TAIFEX trading day on or before {d.isoformat()} within {max_lookback_days} days"))
    return result


@app.get(
    "/api/company-valuation",
    response_model=CompanyValuationResponse,
    tags=["Market Data"],
    summary="單一上市 / 上櫃公司於指定交易日的估值展開（反推 EPS / BVPS / DPS + 估股數 / 市值）",
    description=(
        "取得單一上市或上櫃公司於指定交易日的單股層級估值明細。\n\n"
        "**上游 endpoint**：\n"
        "* 上市：與 `/api/market-valuation-summary` 共用 TWSE `BWIBBU_d`，"
        "同一天 by-company + by-market 只會打上游一次（磁碟 cache 共用）。\n"
        "* 上櫃：TPEx `https://www.tpex.org.tw/www/zh-tw/afterTrading/peQryDate?date=YYYY/MM/DD&response=json`"
        "（本益比 / 每股股利 / 殖利率 / 股價淨值比），收盤價取同日 TPEx `dailyQuotes`；"
        f"資料起始日 `{valuation_source.TPEX_VALUATION_MIN_DATE.isoformat()}`，更早的日期回 404（`no_market_data`）。"
        "磁碟 cache `/tmp/valuation_cache/tpex/`。\n\n"
        "**回傳欄位**：close / PER / PBR / yield%（上游原始）、"
        "反推後的 EPS / BVPS / DPS、估股數（data_date 當天的發行股數：上市 TWSE MI_QFIIS、上櫃 TPEx qfii，I050；當天日檔沒有該股或早於上市 2004-02-11／上櫃 2007-05-02 才退回 `paid_in_capital / 10`，`calculation_method` 寫明）、估市值（`close × shares`）。\n\n"
        "**反推公式**（與 `/api/market-valuation-summary` 完全一致）：\n"
        "* `每股淨值 BVPS = close / PBR`\n"
        "* `每股純益 EPS  = close / PER`\n"
        "* `每股股利 DPS  = close × yield% / 100`\n\n"
        "**比率能不能用（I087）**：公司股數大幅變動後，官方的每股盈餘、每股淨值、每股股利不會同一天換成新股數，"
        "比率可能差好幾倍。`per_basis_status`、`pbr_basis_status`、`dividend_yield_basis_status` 分別標示，"
        "`ok` 以外都要先查證；`shares_status = suspect` 時估股數與市值不可用。官方原值不改。\n\n"
        "**錯誤 / 空值對應**：\n"
        "* 非交易日 / 當日尚未收盤 → 自動回溯最近交易日（最多 14 天），`data_date` 標示實際交易日\n"
        "* 回溯範圍內都無資料 → HTTP 404，`reason=\"no_market_data\"`\n"
        "* 上游失敗 → HTTP 502，`reason=\"upstream_error\"`（不被 DB http_cache 快取，下次會重試）\n"
        "* `stock_id` 不在當日 payload → HTTP 404，`reason=\"stock_id_not_listed\"`\n"
        "* 缺 close / paid_in_capital → HTTP 404，`reason ∈ {\"no_price\", \"no_shares\"}`\n\n"
        "**資料起始日**：2005-09-02。早於此日期回 400。"
    ),
)
async def company_valuation(
    stock_id: str = Query(
        ...,
        min_length=1,
        max_length=10,
        description="股票代號，例：`2330`。",
    ),
    date_str: str = Query(
        ...,
        alias="date",
        description="查詢日（`YYYY-MM-DD` 西元）。資料起始日 2005-09-02。",
    ),
):
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="`date` must be YYYY-MM-DD")
    if d < valuation_source.VALUATION_MIN_DATE:
        raise HTTPException(
            status_code=400,
            detail=(
                f"`date` must be >= {valuation_source.VALUATION_MIN_DATE.isoformat()} "
                "(TWSE BWIBBU_d 資料起始日 民國 94/9/2)"
            ),
        )
    if d > date.today():
        raise HTTPException(status_code=400, detail="`date` must be <= today")
    try:
        result = await valuation_source.get_company_valuation(stock_id, d)
    except UpstreamFetchError as exc:
        raise HTTPException(status_code=502, detail=f"valuation upstream error: {exc}")
    if not result.get("found"):
        reason = result.get("reason") or "not_found"
        raise HTTPException(
            status_code=_UPSTREAM_REASON_STATUS.get(reason, 404),
            detail=(
                f"no valuation data for stock_id={stock_id!r} on or before {d.isoformat()} "
                f"(reason={reason})" + _error_suffix(result)
            ),
        )
    return result


@app.get(
    "/api/v1/fundamentals/financial-analysis",
    response_model=FinancialAnalysisResponse,
    tags=["Fundamentals"],
    summary="個股年報財務分析（MOPS 財務分析彙整表 t51sb02）",
    description=(
        "從公開資訊觀測站「財務分析資料」彙整表（`t51sb02`）抓取單一上市 / 上櫃公司"
        "的年度財務比率。\n\n"
        "**上游 endpoint**：`POST https://mopsov.twse.com.tw/mops/web/t51sb02`"
        " （2025-02-23 後舊 MOPS REST endpoint 保留於 `mopsov` 網域）"
        " (application/x-www-form-urlencoded, `year=民國年`, `TYPEK ∈ {sii, otc}`)。\n\n"
        "**回傳欄位**：debt_ratio / current_ratio / quick_ratio / interest_coverage /"
        " ar_turnover / avg_collection_days / inventory_turnover / avg_sales_days /"
        " fixed_asset_turnover / total_asset_turnover / roa / roe / net_profit_margin /"
        " eps / cash_flow_ratio / ... 共 19 個財務比率欄位（欄位順序依 `t51sb02` HTML table）。\n\n"
        "**市場自動判別**：先試 `sii`（上市），找不到再試 `otc`（上櫃）；"
        "客戶端不需區分上市 / 上櫃。\n\n"
        "**磁碟 cache**：`~/.cache/twstock_api/mopsov/t51sb02/{market}_{year_tw}.json.gz`；"
        "以整批市場為 cache 粒度，同一年重複查不同 `stock_id` 只會打上游一次。\n\n"
        "**錯誤 / 空值對應**：\n"
        "* `year < 2012` → HTTP 400（IFRSs 導入首年）\n"
        "* `year > 當年度` → HTTP 400\n"
        "* 整批 payload 為空（該年度尚未申報）→ HTTP 404，`reason=\"no_market_data\"`；下載失敗、封鎖或超過時限 → HTTP 503\n"
        "* sii + otc 都找不到該代號 → HTTP 404，`reason=\"stock_id_not_listed\"`\n"
        "* 查核財報（t163sb04／t163sb05）下載失敗 → HTTP 502，`reason=\"upstream_error\"`\n\n"
        "**自填值與查核值（I041、I046）**：t51sb02 的比率是公司自行申報、未經查核的值，原樣回傳。"
        "debt_ratio / current_ratio / roe / pretax_profit_to_capital_ratio / net_profit_margin / eps"
        " 另用會計師查核過的年報彙總表（`ajax_t163sb04` 綜合損益表、`ajax_t163sb05` 資產負債表，Q4）"
        "依證券發行人財務報告編製準則重算，回傳在 `<欄位>_audited`；兩者差超過捨入時列在"
        " `audited_mismatch_fields`。**決策請用 `_audited` 欄**。查核財報下載失敗時回 502（之後重試）。\n\n"
        "**與其他 endpoint 差異**：本 endpoint 的 EPS / ROA / ROE 為年度值，"
        "不是 `/api/company-valuation` 的即時反推值（那個是從收盤價 / PER / PBR 反推）。\n\n"
        "**資料更新頻率**：年報申報後（約隔年 4 月）更新一次。\n\n"
        "**限制**：t51sb02 僅提供年報彙整；季報 EPS / ROE / ROA 需另外從"
        " `ajax_t164sb04` / `t163sb06` 推導（本 PR 不含）。"
    ),
)
async def financial_analysis(
    stock_id: str = Query(
        ...,
        min_length=1,
        max_length=10,
        description="股票代號，例：`2330`。",
    ),
    year: int = Query(
        ...,
        description="西元年（例 `2023`）。內部會轉為民國年送 MOPS。",
    ),
):
    if year < mops_financial_analysis.FA_MIN_YEAR:
        raise HTTPException(
            status_code=400,
            detail=(
                f"`year` must be >= {mops_financial_analysis.FA_MIN_YEAR} "
                "(MOPS 財務分析彙整表 IFRSs 導入首年 = 民國 101 / 西元 2012)"
            ),
        )
    if year > date.today().year:
        raise HTTPException(status_code=400, detail="`year` must be <= current year")
    result = await mops_financial_analysis.get_annual_financial_analysis(stock_id, year)
    if not result.get("found"):
        reason = result.get("reason") or "not_found"
        raise HTTPException(
            status_code=_UPSTREAM_REASON_STATUS.get(reason, 404),
            detail=(
                f"no financial analysis data for stock_id={stock_id!r} "
                f"year={year} (reason={reason})"
            ),
        )
    return result


@app.get(
    "/api/company/{stock_id}/quarterly-financials",
    response_model=MopsQuarterlyFinancialsResponse,
    tags=["Fundamentals"],
    summary="個股季度財務分析（MOPS IFRS t163sb06 + t163sb04）",
    description=(
        "以股票代號查詢 MOPS 官方 IFRS 季度財務資料。卡片原先記載的 `ajax_t05st21` "
        "目前會提示改用 IFRS 報表；本 endpoint 實際使用其官方替代流程："
        "`POST https://mopsov.twse.com.tw/mops/web/ajax_t163sb06`（營益分析彙總）與 "
        "`POST https://mopsov.twse.com.tw/mops/web/ajax_t163sb04`（綜合損益表），"
        "表單為 `TYPEK=sii|otc`, `year=民國年`, `season=1..4`，回傳 HTML 全市場表後過濾股票代號。\n\n"
        "**回傳欄位**：營業收入（百萬元）、毛利率、營業利益率、稅前純益率、稅後純益率（t163sb06），"
        "以及基本每股盈餘 EPS（t163sb04）。比率單位為 `%`，收入單位為百萬元，EPS 單位為新台幣元。\n\n"
        "**單季 vs 累計**：MOPS 這兩張彙總表是**年初至今累計**（Q2 = 1–6 月、Q4 = 全年）。`data` 為**單季**值："
        "Q2–Q4 以本季累計減前一季累計換算（比率先還原成金額再相減）；原始累計值放在 `data_ytd`。"
        "金融業不在營益分析表（t163sb06），只回 `eps`，營收與比率為 null。\n\n"
        f"**最早資料**：實測 2330 最早可得季度為 `{mops_quarterly_financials.QUARTERLY_MIN_PERIOD.isoformat()}` "
        f"（民國 102 年第 1 季），其公告期限為 `{mops_quarterly_financials.QUARTERLY_MIN_DATE.isoformat()}`；"
        "`as_of` 早於此日回 HTTP 400。\n\n"
        "**as_of 行為（point-in-time）**：`as_of` 代表「當天已公開的資訊」，省略時為今天。服務選取"
        "**公告期限不晚於 as_of** 的最近一季（期限：Q1 5/15、Q2 8/14（金融業 8/31）、Q3 11/14、Q4 隔年 3/31，"
        "見 `app/pit.py`），以 `data_date` 回傳季末日、`available_date` 回傳公告期限。"
        "例如 `as_of=2024-05-10` 回 2023 Q4（Q1 尚未到期限），回測不會看到當時還沒公告的財報。\n\n"
        "**快取與限流**：同一市場／年度／季度的兩份全市場 HTML 會分別 gzip 快取在磁碟；"
        "MOPS 為免費官方來源，無需 token，但 endpoint 沒有穩定公開 rate-limit 保證，服務只在 cache miss 時請求，所有 mopsov 請求共用 ≥ 3 秒的間隔。"
    ),
)
async def quarterly_financials(
    stock_id: str,
    as_of: date = Query(default_factory=date.today, description="查詢基準日；選取公告期限不晚於此日的最近一季（point-in-time）。"),
):
    if as_of < mops_quarterly_financials.QUARTERLY_MIN_DATE:
        raise HTTPException(status_code=400, detail=(
            f"`as_of` must be >= {mops_quarterly_financials.QUARTERLY_MIN_DATE.isoformat()} "
            "(MOPS t163sb06 最早季度 2013 Q1 的公告期限)"
        ))
    if as_of > date.today():
        raise HTTPException(status_code=400, detail="`as_of` must be <= today")
    result = await mops_quarterly_financials.get_quarterly_financials(stock_id, as_of)
    if not result.get("found"):
        reason = result.get("reason") or "not_found"
        raise HTTPException(status_code=_UPSTREAM_REASON_STATUS.get(reason, 404), detail=(
            f"no quarterly financial data for stock_id={stock_id!r} "
            f"at or before {as_of.isoformat()} (reason={reason})"
        ))
    return result


# =====================================================================
# Static frontend
# =====================================================================
# 靜態前端：直接把 static/ 挂在根路徑，讓 ./style.css ./app.js 可直接讀取
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def root():
        return FileResponse(str(STATIC_DIR / "index.html"))

    @app.get("/style.css", include_in_schema=False)
    async def _style():
        return FileResponse(str(STATIC_DIR / "style.css"))

    @app.get("/app.js", include_in_schema=False)
    async def _appjs():
        return FileResponse(str(STATIC_DIR / "app.js"))
