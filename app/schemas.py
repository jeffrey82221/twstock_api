"""Pydantic 回應模型 — 每個欄位的 description 詳述背後資料源、API URL、呼叫方式與處理邏輯。

設計原則：
- 每個欄位 description 至少包含三段資訊：
    1. 來源網站正式名稱
    2. 上游 API URL / 呼叫方法（GET / POST、必要參數）
    3. 上游 API 回應如何被轉換成本欄位（key 對照、單位、TTM 計算規則 ...）
- 所有模型統一 Config(extra="allow")，避免上游 schema 變動造成 500。
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from .sec_edgar_source import MISSING_REASONS
from .us_history_source import DIVIDEND_BASES as US_HISTORY_DIVIDEND_BASES, END_STATUSES as US_HISTORY_END_STATUSES
from .us_valuation import STATUSES as US_VALUATION_STATUSES


# =====================================================================
# 共用欄位（資料源說明片段，方便重用）
# =====================================================================

_TWSE_BASIC_DESC = (
    "資料源：**證券交易所 (TWSE) OpenAPI · 上市公司基本資料**。\n"
    "API：`GET https://openapi.twse.com.tw/v1/opendata/t187ap03_L`（無需 token、無參數，每日刷新）。\n"
    "回傳 JSON Array，每筆是一家上市公司的中文欄位 dict。"
)
_TPEX_BASIC_DESC = (
    "資料源：**櫃買中心 (TPEx) OpenAPI · 上櫃公司基本資料**。\n"
    "API：`GET https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O`（無需 token、無參數，每日刷新）。\n"
    "回傳 JSON Array，欄位為英文 key（SecuritiesCompanyCode、CompanyName ...）。"
)
_FINMIND_DESC = (
    "資料源：**FinMind v4**（免費 300 req/hr，無需 token）。\n"
    "API：`GET https://api.finmindtrade.com/api/v4/data?dataset={DATASET}&data_id={STOCK_ID}&start_date={START}&end_date={END}`。\n"
    "回傳格式 `{'msg': 'success', 'data': [...]}`，本服務取 `data` 陣列做後處理。"
)
_GCIS_DESC = (
    "資料源：**經濟部商工登記公示資料 (GCIS) · 公司登記基本資料**（資料集 ID `236EE382-4942-41A9-BD03-CA0709025E7C`）。\n"
    "API：`GET https://data.gcis.nat.gov.tw/od/data/api/236EE382-4942-41A9-BD03-CA0709025E7C?$format=json&$filter=Business_Accounting_NO eq {TAX_ID}`。\n"
    "（OData 過濾語法，`$` 需 URL-encode 成 `%24`。）回傳 JSON Array，內含 `Cmp_Business` 子陣列即所營事業條目。"
)
_TPEX_ICCHAIN_DESC = (
    "資料源：**櫃買中心 · 產業價值鏈資訊平台**（`https://ic.tpex.org.tw/`）。\n"
    "API：`GET https://ic.tpex.org.tw/introduce.php?ic={IC_CODE}`（無 JSON API，僅 server-rendered HTML）。\n"
    "本服務首次查詢時 lazy 背景全量收集 47 條產業鏈頁面（semaphore=6 併發，~8 秒），\n"
    "以 BeautifulSoup(lxml) 解析 `main_ic_panel` / `sc-ind-pnl_*` / `sc_company_*` 結構，\n"
    "落盤至 `data/icchain.json`，TTL 7 天。公司比對採純 `stk_code` 反查（嚴謹，不做模糊比對）。"
)


# =====================================================================
# /api/health
# =====================================================================
class IcChainStatus(BaseModel):
    """產業價值鏈快取載入狀態。"""
    model_config = ConfigDict(extra="allow")

    loaded: bool = Field(..., description="是否已完成 47 條產業鏈的解析、可供查詢")
    loading: bool = Field(..., description="是否正在背景載入中")
    chain_count: int = Field(..., description="已成功解析的產業鏈數量（成功時為 47）")
    indexed_companies: int = Field(..., description="company_index 收錄的上市櫃公司家數（約 1850 家）")
    fetched_at: Optional[float] = Field(None, description="上次成功載入的 unix timestamp（秒）；None 代表本程序尚未載入過")
    errors: list[Any] = Field(default_factory=list, description="最近幾筆載入錯誤訊息（最多 5 筆）")


class HealthResponse(BaseModel):
    """`GET /api/health` 回應。"""
    model_config = ConfigDict(extra="allow")

    ok: bool = Field(..., description="服務基本可用性旗標")
    icchain: IcChainStatus = Field(..., description="產業價值鏈背景任務狀態")


# =====================================================================
# /api/search
# =====================================================================
class SearchHit(BaseModel):
    """搜尋結果單筆。"""
    model_config = ConfigDict(extra="allow")

    stock_id: str = Field(
        ...,
        description=(
            "股票代號。\n"
            + _TWSE_BASIC_DESC
            + "\n→ 取自上市資料 `公司代號` 欄位。\n\n"
            + _TPEX_BASIC_DESC
            + "\n→ 取自上櫃資料 `SecuritiesCompanyCode` 欄位。"
        ),
    )
    company_name: Optional[str] = Field(
        None,
        description=(
            "公司全名。"
            + _TWSE_BASIC_DESC + "（`公司名稱`）；"
            + _TPEX_BASIC_DESC + "（`CompanyName`）。"
        ),
    )
    short_name: Optional[str] = Field(None, description="公司簡稱（TWSE `公司簡稱` / TPEx `CompanyAbbreviation`）。")
    market: Optional[str] = Field(None, description="`上市` 或 `上櫃`（由命中表決定）。")
    industry_name: Optional[str] = Field(
        None,
        description=(
            "產業別中文名。TWSE/TPEx 基本資料只回傳數字代碼（`產業別` / `SecuritiesIndustryCode`），\n"
            "本服務以 `app/industry.py` 內建的代碼表轉成中文（例如 `24` → `半導體業`）。"
        ),
    )


class SearchResponse(BaseModel):
    """`GET /api/search` 回應。"""
    model_config = ConfigDict(extra="allow")

    results: list[SearchHit] = Field(
        ...,
        description=(
            "符合關鍵字的公司列表。\n\n"
            "**資料源處理流程**：\n"
            "1. 程序啟動或快取過期時，並行呼叫 " + _TWSE_BASIC_DESC + "\n"
            "2. 並行呼叫 " + _TPEX_BASIC_DESC + "\n"
            "3. 合併兩份清單為 `stock_id -> 公司資料` dict，存入 24h TTL 記憶體快取。\n"
            "4. 收到搜尋請求時，對代號 / 公司全名 / 簡稱 / 英文簡稱做大小寫不敏感子字串比對，至多回 `limit` 筆。"
        ),
    )


# =====================================================================
# /api/company/{stock_id}
# =====================================================================
class BusinessItems(BaseModel):
    """主要營業項目（所營事業）。"""
    model_config = ConfigDict(extra="allow")

    narrative: list[str] = Field(
        ...,
        description=(
            "公司自行撰寫的敘述條目（最具識別度，例如台積電「依客戶之訂單製造與銷售積體電路…」）。\n"
            + _GCIS_DESC + "\n"
            "→ 取自 `Cmp_Business` 陣列中 `Business_Item` 為空字串的元素的 `Business_Item_Desc` 欄位，\n"
            "去除前綴序號（「１．」「2.」等）後輸出。"
        ),
    )
    categories: list[dict] = Field(
        ...,
        description=(
            "標準行業分類（中華民國行業標準分類代碼）。\n"
            + _GCIS_DESC + "\n"
            "→ 取自 `Cmp_Business` 陣列中 `Business_Item` 為純行業代碼的元素，"
            "輸出 `{code, desc}`，desc 對應 `Business_Item_Desc`。"
        ),
    )


class CompanyBasic(BaseModel):
    """公司基本資料區塊。"""
    model_config = ConfigDict(extra="allow")

    market: Optional[str] = Field(None, description="上市 / 上櫃。決定走 TWSE 或 TPEx 來源。")
    company_name: Optional[str] = Field(None, description=_TWSE_BASIC_DESC + "（`公司名稱`） / " + _TPEX_BASIC_DESC + "（`CompanyName`）。")
    short_name: Optional[str] = Field(None, description="`公司簡稱` / `CompanyAbbreviation`。")
    english_name: Optional[str] = Field(None, description="`英文簡稱` / `Symbol`。")
    tax_id: Optional[str] = Field(
        None,
        description=(
            "營利事業統一編號（8 碼）。`營利事業統一編號` / `UnifiedBusinessNo.`。"
            "本服務再以此值帶入經濟部商工 API，查詢所營事業。"
        ),
    )
    paid_in_capital: Optional[int] = Field(
        None,
        description="實收資本額（新台幣元）。`實收資本額` / `Paidin.Capital.NTDollars`，字串去逗號後轉 int。",
    )
    industry_code: Optional[str] = Field(None, description="TWSE/TPEx 產業別代碼（數字字串）。")
    industry_name: Optional[str] = Field(
        None,
        description="產業別代碼經 `app/industry.py` 內建表轉換成中文名（例如 `24` → `半導體業`）。",
    )
    business_items: BusinessItems = Field(..., description="主要營業項目（拆成敘述條目 + 行業分類）。")
    general_manager: Optional[str] = Field(None, description="總經理姓名。`總經理` / `GeneralManager`。")
    chairman: Optional[str] = Field(None, description="董事長姓名。`董事長` / `Chairman`。")
    incorporation_date: Optional[str] = Field(
        None,
        description=(
            "公司成立日期。`成立日期` / `DateOfIncorporation`。\n"
            "原始格式可能為 7 位民國日期（如 `1150508`）或 8 位西元（`19870221`），本服務統一轉成 `YYYY-MM-DD`。"
        ),
    )
    listing_date: Optional[str] = Field(None, description="上市/上櫃日期，格式化規則同 `incorporation_date`。")
    website: Optional[str] = Field(None, description="公司網址。`網址` / `WebAddress`。")
    address: Optional[str] = Field(None, description="公司住址。`住址` / `Address`。")


class EpsSection(BaseModel):
    """EPS 區塊。"""
    model_config = ConfigDict(extra="allow")

    ttm: Optional[float] = Field(
        None,
        description=(
            "TTM (trailing twelve months) EPS。\n"
            + _FINMIND_DESC + "\n"
            "→ dataset=`TaiwanStockFinancialStatements`，篩選 `type='EPS'`，"
            "取 `date ≤ as_of` 的最近 4 季 `value` 加總，捨入到 2 位小數（單季 EPS 的來源位數）。不足 4 季回 null。"
        ),
    )
    ttm_quarters: list[str] = Field(
        ...,
        description="計算 TTM 時實際使用的 4 個季財報日期（最新→最舊），格式 `YYYY-MM-DD`。",
    )
    latest_quarter_value: Optional[float] = Field(None, description="最近一季的單季 EPS（FinMind 同一資料集）。")
    latest_quarter_date: Optional[str] = Field(None, description="最近一季的財報日期。")


class RevenueSection(BaseModel):
    """營收區塊。"""
    model_config = ConfigDict(extra="allow")

    latest_month_label: Optional[str] = Field(
        None,
        description=(
            "最近一個月營收的年/月標籤（例如 `2026/04`）。\n"
            + _FINMIND_DESC + "\n"
            "→ dataset=`TaiwanStockMonthRevenue`；以 `date ≤ as_of` 排序取最新，"
            "由回傳的 `revenue_year` + `revenue_month` 拼成 `YYYY/MM`。"
        ),
    )
    latest_month_value: Optional[int] = Field(None, description="最近一個月的 `revenue` 欄位（新台幣元）。")
    latest_month_yoy_pct: Optional[float] = Field(
        None,
        description="該月年增率（%）。從同 dataset 中找去年同月，公式 `(本月-去年同月)/去年同月 × 100`。",
    )
    ttm_value: Optional[int] = Field(
        None,
        description="最近 12 個完整月份營收加總（TTM 月營收）。資料來源同上；月份不足 12 筆回 null。",
    )
    ttm_yoy_pct: Optional[float] = Field(
        None,
        description="TTM 營收年增率（%）：最近 12 個月加總 vs. 再往前 12 個月加總。需要 24 筆月營收。",
    )
    ttm_from_financial_statements: Optional[float] = Field(
        None,
        description=(
            "從季財報 `Revenue` 欄位加總而成的 TTM（用以計算營業利潤率）。"
            "資料源同 EPS：FinMind `TaiwanStockFinancialStatements`，`type='Revenue'`。"
        ),
    )


class NetIncomeSection(BaseModel):
    """淨利區塊。"""
    model_config = ConfigDict(extra="allow")

    ttm: Optional[float] = Field(
        None,
        description=(
            "TTM 稅後淨利。" + _FINMIND_DESC + "\n"
            "→ dataset=`TaiwanStockFinancialStatements`，`type='IncomeAfterTaxes'`，最近 4 季加總。"
        ),
    )
    ttm_quarters: list[str] = Field(..., description="加總時實際使用的 4 季日期。")
    latest_quarter_value: Optional[float] = Field(None, description="最近一季單季稅後淨利。")
    latest_quarter_date: Optional[str] = Field(None, description="最近一季財報日期。")


class DividendSection(BaseModel):
    """股利資訊。"""
    model_config = ConfigDict(extra="allow")

    year: Optional[Any] = Field(None, description="股利所屬年度（FinMind 原始欄位 `year`）。")
    reference_date: Optional[str] = Field(None, description="本服務挑選使用的「除息日 ≤ as_of」基準日。")
    cash_dividend: Optional[float] = Field(
        None,
        description=(
            "每股現金股利（元）。" + _FINMIND_DESC + "\n"
            "→ dataset=`TaiwanStockDividend`，本欄為 `CashEarningsDistribution + CashStatutorySurplus`。"
        ),
    )
    stock_dividend: Optional[float] = Field(
        None,
        description="每股股票股利（元）。同上 dataset，`StockEarningsDistribution + StockStatutorySurplus`。",
    )
    cash_ex_dividend_date: Optional[str] = Field(None, description="現金股利除息交易日（`CashExDividendTradingDate`）。")
    cash_payment_date: Optional[str] = Field(None, description="現金股利發放日（`CashDividendPaymentDate`）。")
    stock_ex_dividend_date: Optional[str] = Field(None, description="股票股利除權交易日（`StockExDividendTradingDate`）。")
    announcement_date: Optional[str] = Field(None, description="股利公告日（`AnnouncementDate`）。")


# ---- value_chain ----
class ChainMembership(BaseModel):
    """某公司在某條產業鏈中的定位。"""
    model_config = ConfigDict(extra="allow")

    ic_code: str = Field(..., description="產業鏈代碼，例如 `D000`（半導體）。")
    ic_name: str = Field(..., description="產業鏈中文名，例如 `半導體`。")
    segment: str = Field(..., description="上中下游：`上游` / `中游` / `下游`（值取自 HTML 的 `chain-title-panel` 文字）。")
    top_code: str = Field(..., description="上中下游下層分類的代碼（HTML 元素 `ic_link_{top_code}`）。")
    top_name: str = Field(..., description="上中下游下層分類的名稱，例如 `IC/晶圓製造`。")
    sub_code: str = Field(..., description="子分類代碼（HTML `sc_link_{sub_code}`）。")
    sub_name: str = Field(..., description="子分類名稱，例如 `晶圓製造`。")


class ChainNeighborCompany(BaseModel):
    model_config = ConfigDict(extra="allow")

    stk_code: str = Field(..., description="股票代號。")
    name: str = Field(..., description="公司名稱（HTML 表格的中文名欄位）。")
    top_name: str = Field(..., description="該公司所屬的上/中/下游下層分類名稱。")
    sub_name: str = Field(..., description="該公司所屬的子分類名稱。")
    is_self: bool = Field(..., description="是否為當次查詢的公司本身（用於前端高亮）。")


class ChainNeighbors(BaseModel):
    model_config = ConfigDict(extra="allow")

    ic_name: str = Field(..., description="產業鏈中文名。")
    upstream: list[ChainNeighborCompany] = Field(..., description="上游公司清單（同鏈、segment=上游 的去重結果）。")
    midstream: list[ChainNeighborCompany] = Field(..., description="中游公司清單。")
    downstream: list[ChainNeighborCompany] = Field(..., description="下游公司清單。")


class ValueChainSection(BaseModel):
    """產業價值鏈定位區塊。"""
    model_config = ConfigDict(extra="allow")

    status: str = Field(
        ...,
        description=(
            "載入狀態：`ready` / `loading` / `unavailable`。\n"
            + _TPEX_ICCHAIN_DESC + "\n"
            "→ 首次查詢觸發背景任務後，當下回 `loading`；快取就緒後改 `ready`。"
        ),
    )
    memberships: list[ChainMembership] = Field(
        ...,
        description=(
            "本公司出現在哪些產業鏈、上中下游、子分類。\n"
            + _TPEX_ICCHAIN_DESC + "\n"
            "→ 從 `company_index[stk_code]` 直接取出。同一公司可橫跨多條產業鏈 / 多個子分類。"
        ),
    )
    neighbors_by_chain: dict[str, ChainNeighbors] = Field(
        ...,
        description=(
            "依產業鏈代碼分組，列出該鏈所有上/中/下游公司。\n"
            "→ 從 `chain_tree[ic_code]` 走訪 segments → 上中下游下層分類 → 子鏈 → 公司表，"
            "並按 `stk_code` 去重後輸出。"
        ),
    )


class CompanyResponse(BaseModel):
    """`GET /api/company/{stock_id}` 完整回應。"""
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否成功找到公司基本資料。")
    stock_id: str = Field(..., description="查詢使用的股票代號。")
    as_of: str = Field(..., description="實際使用的查詢基準日（`YYYY-MM-DD`）。")
    basic: CompanyBasic = Field(..., description="公司基本資料區塊，來源為 TWSE/TPEx 基本資料 + 經濟部商工所營事業。")
    eps: EpsSection = Field(..., description="EPS 區塊，來源 FinMind `TaiwanStockFinancialStatements`。")
    revenue: RevenueSection = Field(..., description="營收區塊，來源 FinMind `TaiwanStockMonthRevenue` + `FinancialStatements`。")
    net_income: NetIncomeSection = Field(..., description="淨利區塊，來源 FinMind `TaiwanStockFinancialStatements`。")
    operating_margin_pct: Optional[float] = Field(
        None,
        description=(
            "營業利潤率（%，推導值、未捨入）。公式 `OperatingIncome(TTM) / Revenue(TTM) × 100`，"
            "兩個 TTM 皆從 FinMind `TaiwanStockFinancialStatements` 取近 4 季加總。"
        ),
    )
    dividend: Optional[DividendSection] = Field(None, description="股利區塊（FinMind `TaiwanStockDividend`）。")
    sources: list[str] = Field(..., description="本次回應實際使用過的上游資料源名稱清單。")
    value_chain: ValueChainSection = Field(..., description="產業價值鏈定位 + 上下游鄰居公司。")


# =====================================================================
# /api/chains 與 /api/chain/{ic_code}
# =====================================================================
class ChainListItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    ic_code: str = Field(..., description="產業鏈代碼，例如 `D000`。")
    ic_name: str = Field(..., description="產業鏈中文名，例如 `半導體`。")


class ChainsListResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    chains: list[ChainListItem] = Field(
        ...,
        description=(
            "47 條產業鏈代碼與名稱列表。\n"
            + _TPEX_ICCHAIN_DESC + "\n"
            "→ 本清單由 `app/icchain.py::IC_CHAINS` 常數定義（依研究報告整理自 `ic.tpex.org.tw` 上的下拉選單）。"
        ),
    )
    status: IcChainStatus = Field(..., description="目前快取載入狀態。")


class SubChainCompany(BaseModel):
    model_config = ConfigDict(extra="allow")

    stk_code: str = Field(..., description="股票代號（取自 HTML `sc_company_{sub_code}` 表格內第一欄）。")
    name: str = Field(..., description="公司名稱（同表格第二欄）。")


class SubChain(BaseModel):
    model_config = ConfigDict(extra="allow")

    sub_code: str = Field(..., description="子鏈代碼（HTML `sc_link_{sub_code}`）。")
    sub_name: str = Field(..., description="子鏈名稱。")
    companies: list[SubChainCompany] = Field(
        ...,
        description="該子鏈內的本國公司清單。HTML 內 `<b>外國</b>` 區段會被略過，只保留 `<b>本國</b>` 區段。",
    )


class TopChain(BaseModel):
    model_config = ConfigDict(extra="allow")

    top_code: str = Field(..., description="上中下游下層分類代碼（HTML `ic_link_{top_code}`）。")
    top_name: str = Field(..., description="上中下游下層分類名稱，例如 `IC/晶圓製造`。")
    sub_chains: list[SubChain] = Field(
        ...,
        description=(
            "該下層分類底下的子鏈陣列。若該分類沒有 sub-chain 結構，"
            "退回直接讀 `companyList_{top_code}`，並輸出單一 sub_chain（sub_code/sub_name 與 top 同名）。"
        ),
    )


class ChainResponse(BaseModel):
    """`GET /api/chain/{ic_code}` 回應。"""
    model_config = ConfigDict(extra="allow")

    ic_code: str = Field(..., description="產業鏈代碼。")
    ic_name: str = Field(..., description="產業鏈中文名。")
    segments: dict[str, list[TopChain]] = Field(
        ...,
        description=(
            "鍵為 `上游` / `中游` / `下游`，值為該段位下層分類列表。\n"
            + _TPEX_ICCHAIN_DESC + "\n"
            "→ 解析 `main_ic_panel` 內每個 `<div class=\"chain\">` 的 `chain-title-panel` 文字決定段位，"
            "再列出該段位下的 `ic_link_{top_code}` 節點。"
        ),
    )


# =====================================================================
# 6 個拆分後的獨立 endpoints
# =====================================================================
class CompanyBasicResponse(BaseModel):
    """`GET /api/company/{stock_id}/basic` 回應。"""
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否找到這家公司的上市/上櫃基本資料。")
    stock_id: str = Field(..., description="查詢使用的股票代號。")
    market: Optional[str] = Field(None, description="`上市` / `上櫃`。")
    company_name: Optional[str] = Field(None, description=_TWSE_BASIC_DESC + "。`公司名稱` / " + _TPEX_BASIC_DESC + " `CompanyName`。")
    short_name: Optional[str] = Field(None, description="公司簡稱。`公司簡稱` / `CompanyAbbreviation`。")
    english_name: Optional[str] = Field(None, description="英文簡稱。`英文簡稱` / `Symbol`。")
    tax_id: Optional[str] = Field(None, description="營利事業統一編號（8 碼）。`營利事業統一編號` / `UnifiedBusinessNo.`。")
    paid_in_capital: Optional[int] = Field(None, description="實收資本額（新台幣元）。`實收資本額` / `Paidin.Capital.NTDollars`，字串去逗號轉 int。")
    industry_code: Optional[str] = Field(None, description="TWSE/TPEx 產業別代碼。")
    industry_name: Optional[str] = Field(None, description="產業別中文名（代碼經 `app/industry.py` 對照表轉換）。")
    general_manager: Optional[str] = Field(None, description="總經理。")
    chairman: Optional[str] = Field(None, description="董事長。")
    incorporation_date: Optional[str] = Field(None, description="公司成立日（民國年或西元統一轉 `YYYY-MM-DD`）。")
    listing_date: Optional[str] = Field(None, description="上市/上櫃日期。")
    website: Optional[str] = Field(None, description="公司網址。")
    address: Optional[str] = Field(None, description="公司住址。")
    source: Optional[str] = Field(None, description="本筆資料來源註記。")
    error: Optional[str] = Field(None, description="查無資料時的說明（作為 200 + found=false 返回者的補充）。")


class BusinessItemsResponse(BaseModel):
    """`GET /api/company/{stock_id}/business-items` 回應。"""
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否找到公司。")
    stock_id: str = Field(..., description="查詢股票代號。")
    tax_id: Optional[str] = Field(None, description="營利事業統一編號（由 TWSE/TPEx 基本資料讀出，再用來查商工 API）。")
    narrative: list[str] = Field(
        default_factory=list,
        description=(
            "公司自行撰寫的敗述條目。\n" + _GCIS_DESC + "\n"
            "→ `Cmp_Business` 陣列中 `Business_Item` 為空字串的元素的 `Business_Item_Desc`，去除前綴序號。"
        ),
    )
    categories: list[dict] = Field(
        default_factory=list,
        description=(
            "中華民國行業標準分類代碼。\n" + _GCIS_DESC + "\n"
            "→ `Cmp_Business` 陣列中 `Business_Item` 為純行業代碼的元素，輸出 `{code, desc}`。"
        ),
    )
    source: Optional[str] = Field(None, description="本筆資料來源註記。")
    error: Optional[str] = Field(None, description="查無資料時的說明。")


class FinancialsResponse(BaseModel):
    """`GET /api/company/{stock_id}/financials` 回應。"""
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否有資料。")
    stock_id: str = Field(..., description="查詢股票代號。")
    as_of: str = Field(..., description="查詢基準日。")
    eps: EpsSection = Field(..., description="EPS 區塊（FinMind `TaiwanStockFinancialStatements` `type='EPS'`，最近 4 季加總）。")
    net_income: NetIncomeSection = Field(..., description="稅後淨利區塊（`type='IncomeAfterTaxes'`）。")
    operating_margin_pct: Optional[float] = Field(
        None,
        description="營業利潤率 %（推導值、未捨入）。`OperatingIncome(TTM) / Revenue(TTM) × 100`，兩端都來自 FinMind `TaiwanStockFinancialStatements`。",
    )
    revenue_ttm_from_financial_statements: Optional[float] = Field(
        None,
        description="從季財報 `Revenue` 加總出來的 TTM 營收（與 `revenue.ttm_value` 來源不同；外顯出來供比對、用於算營業利潤率）。",
    )
    source: Optional[str] = Field(None, description="本筆資料來源註記。")


class FinMindNewsItem(BaseModel):
    """FinMind `TaiwanStockNews` 的單筆新聞。"""

    date: datetime = Field(..., description="新聞發布時間。")
    stock_id: str = Field(..., description="股票代號。")
    title: str = Field(..., description="新聞標題。")
    source: str = Field(..., description="新聞來源媒體。")
    link: str = Field(..., description="原始新聞連結。")


class FinMindNewsResponse(BaseModel):
    """`GET /api/company/{stock_id}/news/finmind` 回應。"""

    found: bool = Field(..., description="指定日期是否找到新聞。")
    stock_id: str = Field(..., description="查詢股票代號。")
    as_of: date = Field(..., description="查詢基準日。")
    data_date: date | None = Field(None, description="實際回傳新聞日期；無資料時為 null。")
    items: list[FinMindNewsItem] = Field(..., description="該日期的新聞列表。")
    source: str = Field(..., description="資料來源。")


class FinnhubNewsItem(BaseModel):
    """Finnhub `/company-news` 的一則新聞（一家公司的一個版本）。"""

    symbol: str = Field(..., description="查詢的美股代號。同一則新聞可以掛在多家公司。")
    article_id: int = Field(..., description="Finnhub 新聞編號；掛在多家公司時編號相同。")
    change_type: Literal["first", "revised"] = Field(..., description="`first` 第一次取得；`revised` 之後內容或時間有變的版本。")
    headline: str = Field(..., description="標題。")
    summary: str | None = Field(None, description="摘要；沒有時為 null。")
    medium: str = Field(..., description="媒體（上游的 `source`）。")
    url: str = Field(..., description="Finnhub 的轉址連結，會導向原文。")
    mention: Literal["headline", "summary", "none"] | None = Field(
        None, description="公司名稱出現在標題、只在摘要，或都沒有（`none`，多半是同產業或大盤新聞）。公司已移出清單時為 null。")
    finnhub_datetime: datetime = Field(..., description="上游 `datetime` 原值，當成 UTC 讀。部分媒體不是 UTC，不要拿來判斷可得時間。")
    published_at: datetime = Field(..., description="修正時區後的發布時間（台北時間）。")
    clock_basis: str = Field(..., description=(
        "上游時間的讀法：`utc`；`us_eastern` 美東牆鐘時間（CNBC）；`utc_minus_4` 固定 UTC-4（Benzinga）；"
        "`us_eastern_estimated` 推估為美東時間（SeekingAlpha）；`unverified` 未驗證的媒體，一律延後 5 小時。"))
    available_at: datetime = Field(..., description="可得時間（台北時間）：第一版用發布時間，改寫的版本用本系統取得時間。")
    available_date: date = Field(..., description="`available_at` 的日期。")
    available_basis: Literal["published", "obtained"] = Field(..., description="`available_at` 的依據。")
    is_backfilled: bool = Field(..., description="發布後超過 3 天才取得：看不到取得日以前被刪除或改寫的版本。")
    news_day: date = Field(..., description="Finnhub 時鐘的日期（查詢用），不是台灣日期。")
    obtained_date: date = Field(..., description="本系統取得日（台北時間）。")


class FinnhubNewsDay(BaseModel):
    """一家公司在一個上游日期的下載狀況。"""

    symbol: str = Field(..., description="美股代號。")
    news_day: date = Field(..., description="Finnhub 時鐘的日期。")
    article_count: int = Field(..., description="取得的則數。")
    is_capped: bool = Field(..., description="單日達到上游單次 250 則的上限，較早的新聞拿不到。")
    complete_from: datetime | None = Field(None, description="`is_capped` 時，從這個時間（Finnhub 時鐘）以後才完整。")
    is_settled: bool = Field(..., description="該日結束滿 2 天後才下載；false 表示晚收錄的新聞可能還沒進來。")
    not_returned_count: int = Field(..., description="以前取得、這次重查卻不見的則數（舊資料保留）。")
    obtained_date: date = Field(..., description="本系統取得日（台北時間）。")


class FinnhubNewsResponse(BaseModel):
    """`GET /api/us-news/finnhub/companies/{symbol}` 回應。"""

    symbol: str = Field(..., description="美股代號。")
    as_of: date = Field(..., description="查詢日（台北時間）。")
    data_date: date = Field(..., description="等於 `as_of`；新聞不內插。")
    total: int = Field(..., description="當天全部則數。")
    count: int = Field(..., description="套用 `mention` 篩選後的則數。")
    is_cut_off: bool = Field(..., description="當天有新聞因上游上限而拿不到。")
    is_settled: bool = Field(..., description="false 表示下載得太早，晚收錄的新聞可能還沒進來。")
    items: list[FinnhubNewsItem] = Field(..., description="新聞，由新到舊。")
    source: str = Field(..., description="資料來源與使用限制。")


class FinnhubUpdate(BaseModel):
    symbol: str = Field(..., description="美股代號。")
    news_month: date = Field(..., description="新聞月份（Finnhub 時鐘）的第一天。")
    obtained_date: date = Field(..., description="取得日（台北時間）。")


class FinnhubUpdateListResponse(BaseModel):
    """`GET /api/us-news/finnhub/updates` 回應。"""

    count: int = Field(..., description="筆數。")
    updates: list[FinnhubUpdate] = Field(..., description="哪家公司的哪個月在哪一天下載過。")
    companies_in_scope: int = Field(..., description="公司清單的家數。")
    not_downloaded: list[str] = Field(..., description="清單裡還沒下載的公司。")


class FinnhubUpdateResponse(BaseModel):
    """`GET /api/us-news/finnhub/updates/{symbol}` 回應。"""

    symbol: str = Field(..., description="美股代號。")
    news_month: date = Field(..., description="新聞月份的第一天。")
    obtained_date: date = Field(..., description="取得日。")
    count: int = Field(..., description="新聞則數。")
    items: list[FinnhubNewsItem] = Field(..., description="這次取得的新新聞與新版本。")
    days: list[FinnhubNewsDay] = Field(..., description="這次下載的每個日期。")
    source: str = Field(..., description="資料來源與使用限制。")


class FactoryCategory(BaseModel):
    """工廠名錄的產業類別或主要產品（分類名稱，不是料號或品名）。"""

    code: str | None = Field(None, description="分類代碼。")
    name: str | None = Field(None, description="分類名稱；少數舊資料只有代碼。")


class FactoryItem(BaseModel):
    """登記工廠名錄的一間工廠。"""

    stock_id: str = Field(..., description="股票代號（以統一編號對應）。")
    factory_id: str = Field(..., description="工廠登記編號。")
    factory_name: str = Field(..., description="工廠名稱。")
    tax_id: str = Field(..., description="統一編號。")
    address: str | None = Field(None, description="工廠地址。")
    township: str | None = Field(None, description="工廠市鎮鄉村里。")
    organization_type: str | None = Field(None, description="工廠組織型態。")
    status: str | None = Field(None, description="工廠登記狀態。名錄只列現存工廠，歇業或註銷的會從下一版消失。")
    industries: list[FactoryCategory] = Field(..., description="產業類別。")
    products: list[FactoryCategory] = Field(..., description="主要產品：**分類名稱**，沒有產能或產值。")
    establishment_approval_date: date | None = Field(None, description=(
        "工廠設立核准日期；多數工廠沒有。**不是市場得知的時間**。無法解析、晚於取得日或民國 1 年的填充值為 null。"))
    registration_approval_date: date | None = Field(None, description="工廠登記核准日期；限制同上。")


class SnapshotFactoryItem(FactoryItem):
    """一份快照裡的一間工廠。"""

    data_month: str | None = Field(None, description="名錄檔名標示的資料月份（同一份快照都相同）。")


class CompanyFactoriesResponse(BaseModel):
    """`GET /api/company/{stock_id}/factories` 回應。"""

    found: bool = Field(..., description="快照中是否有這家公司的工廠。")
    reason: str | None = Field(None, description=(
        "`found=false` 的原因：`no_registered_factory` 名錄裡沒有這個統編的工廠；`no_tax_id` 公司沒有可比對的統編（例：TDR）。"))
    stock_id: str = Field(..., description="查詢股票代號。")
    company_name: str = Field(..., description="公司名稱（快照當天）。")
    tax_id: str | None = Field(None, description="統一編號（快照當天）。")
    as_of: date = Field(..., description="查詢日。")
    available_date: date = Field(..., description="使用的快照的取得日（台北時間），`<= as_of`。")
    data_month: str | None = Field(None, description="名錄檔名標示的資料月份（`YYYY-MM`）。")
    source_sha256: str = Field(..., description="名錄 CSV 的 SHA-256，用來辨識版本。")
    count: int = Field(..., description="工廠數。")
    items: list[FactoryItem] = Field(..., description="工廠，依登記編號排序。")
    source: str = Field(..., description="資料來源與授權。")


class FactorySnapshotInfo(BaseModel):
    """一份名錄快照的摘要。"""

    available_date: date = Field(..., description="取得日（台北時間）。")
    data_month: str | None = Field(None, description="名錄檔名標示的資料月份。")
    source_sha256: str = Field(..., description="名錄 CSV 的 SHA-256。")
    registry_rows: int = Field(..., description="原始名錄的工廠總數（全國）。")
    company_count: int = Field(..., description="取得日的上市櫃公司數。")
    factory_count: int = Field(..., description="對到上市櫃公司的工廠數。")


class FactorySnapshotsResponse(BaseModel):
    """`GET /api/factory-registry/snapshots` 回應。"""

    last_checked: date = Field(..., description="最近一次成功檢查上游的日期（台北時間）。")
    snapshots: list[FactorySnapshotInfo] = Field(..., description="已保存的快照，由舊到新。")
    source: str = Field(..., description="資料來源與授權。")


class FactoryRegistryCompany(BaseModel):
    """快照當天的一家上市櫃公司。"""

    stock_id: str = Field(..., description="股票代號。")
    company_name: str = Field(..., description="公司名稱。")
    market: str | None = Field(None, description="上市／上櫃。")
    tax_id: str | None = Field(None, description="統一編號；沒有可比對的統編為 null。")
    factory_count: int | None = Field(None, description="工廠數；0 表示名錄裡沒有，null 表示沒有統編、無法判斷。")


class ListedFactoriesResponse(BaseModel):
    """`GET /api/factory-registry/listed-factories` 回應：一份快照的全部上市櫃公司與工廠。"""

    available_date: date = Field(..., description="快照取得日。")
    data_month: str | None = Field(None, description="名錄檔名標示的資料月份。")
    source_sha256: str = Field(..., description="名錄 CSV 的 SHA-256。")
    company_count: int = Field(..., description="上市櫃公司數（含沒有工廠的）。")
    factory_count: int = Field(..., description="工廠數。")
    companies: list[FactoryRegistryCompany] = Field(..., description="快照當天的上市櫃公司。")
    factories: list[SnapshotFactoryItem] = Field(..., description="對到上市櫃公司的工廠。")
    source: str = Field(..., description="資料來源與授權。")


class _UsTradeInfo(BaseModel):
    flow: Literal["imports", "exports"] = Field(..., description="美國的進口或出口。")
    value_basis: str = Field(..., description=(
        "金額定義：`general_imports_customs_value` 一般進口、海關價格（不含國際運費與保險）；`total_exports_fas_value` 總出口（含再出口）、船邊交貨價。"))
    source: str = Field(..., description="資料來源。")
    source_url: str = Field(..., description="上游 API 位置（不含金鑰）。")
    notice: str = Field(..., description="Census Bureau API 條款要求顯示的聲明。")


class _UsTradePit(BaseModel):
    available_date: date = Field(..., description="這個版本在台灣可得的日期（美東 8:30 公布，台灣同日 20:30 或 21:30，已收盤）。")
    available_basis: Literal["official_release", "obtained"] = Field(..., description=(
        "`official_release` FT-900 報告上印的公布日；`obtained` 本系統取得日（之後的修正，或公布日不在清單內）。"))
    vintage_date: date = Field(..., description="這個值所屬的公布版本日期。嚴格的回測用它取代 `available_date`。")
    is_revised_history: bool = Field(..., description="true：第一次取得時已經過年度修正，值不一定是當年首次公布的值。")


class UsTradeMonth(_UsTradePit):
    """一個月的台灣與全部國家合計。金額單位都是美元。"""

    data_month: date = Field(..., description="資料月份（該月 1 日）。")
    taiwan_value_usd: int | None = Field(None, description="美國對台灣的進口或出口額；null 表示上游沒有這一列（當年到該月都沒有貿易）。")
    all_countries_value_usd: int = Field(..., description="全部國家合計（上游的 `CTY_CODE=-`，不是各區域相加）。")
    taiwan_share_pct: float | None = Field(None, description="台灣占比（%）。")
    taiwan_consumption_value_usd: int | None = Field(None, description="消費進口額（台灣）；出口為 null。")
    all_countries_consumption_value_usd: int | None = Field(None, description="消費進口額（全部國家）；出口為 null。")
    hs4_name: str = Field(..., description="美國普查局的品項短名（英文）。")


class UsTradeSeriesResponse(_UsTradeInfo, UsTradeMonth):
    """`GET /api/us-trade/hs4/{hs4}` 回應：最新一個月在最上層，區間在 `items`。"""

    hs4: str = Field(..., description="HS 4 位碼。")
    as_of: date = Field(..., description="查詢日。")
    last_checked: date | None = Field(None, description="最近一次成功檢查上游的日期。")
    source_errors: list[str] = Field(..., description="檢查新月份時的錯誤；有錯時回傳的是已保存的資料。")
    count: int = Field(..., description="`items` 筆數。")
    items: list[UsTradeMonth] = Field(..., description="區間內的月份，由舊到新；沒有給 `start`／`end` 時為空。")


class UsTradeChangeCount(BaseModel):
    flow: str = Field(..., description="`imports` 或 `exports`。")
    data_month: date = Field(..., description="資料月份（該月 1 日）。")
    obtained_date: date = Field(..., description="取得日（台北時間）。")
    count: int = Field(..., description="新值與修正的列數。")


class UsTradeChangeListResponse(BaseModel):
    """`GET /api/us-trade/changes` 回應。"""

    changes: list[UsTradeChangeCount] = Field(..., description="已保存的異動。")
    last_checked: date | None = Field(None, description="最近一次成功檢查上游的日期。")
    newest_month: str | None = Field(None, description="上游最新的資料月份（`YYYY-MM`）。")
    years_to_load: int = Field(..., description="還沒讀完的「方向 × 年」數；0 表示已是最新。")
    source_errors: list[str] = Field(..., description="這次檢查的錯誤。")
    notice: str = Field(..., description="Census Bureau API 條款要求顯示的聲明。")


class UsTradeChangeItem(_UsTradePit):
    """一個月、一個夥伴、一個 HS4 的一個版本。"""

    data_month: date = Field(..., description="資料月份（該月 1 日）。")
    country_code: str = Field(..., description="`5830` 台灣；`-` 全部國家合計。")
    country_name: str = Field(..., description="上游的國家名稱。")
    hs4: str = Field(..., description="HS 4 位碼。")
    hs4_name: str = Field(..., description="品項短名（英文）。")
    value_usd: int | None = Field(None, description="一般進口額或總出口額（美元）；null 表示上游的修正把這一列拿掉。")
    consumption_value_usd: int | None = Field(None, description="消費進口額（美元）；出口為 null。")
    obtained_date: date = Field(..., description="本系統取得日。")


class UsTradeChangesResponse(_UsTradeInfo):
    """`GET /api/us-trade/changes/{flow}` 回應。"""

    data_month: date = Field(..., description="資料月份。")
    obtained_date: date = Field(..., description="取得日。")
    count: int = Field(..., description="筆數。")
    items: list[UsTradeChangeItem] = Field(..., description="台灣與全部國家合計的各 HS4。")


_ComtradeStatus = Literal["reported", "not_listed", "code_not_in_edition", "not_reported"]


class _ComtradeValue(BaseModel):
    status: _ComtradeStatus = Field(..., description=(
        "`reported` 有紀錄；`not_listed` 該國已申報但沒有這一筆；`code_not_in_edition` 該國的 HS 版本沒有這個代碼；"
        "`not_reported` 該國這一期尚未公開。後三者金額都是 null，不是 0。"))
    value_usd: float | None = Field(None, description="金額（美元，當期價格）：進口優先用 CIF，出口用 FOB。")
    cif_usd: float | None = Field(None, description="CIF 金額（含運保費）；該國沒有提供時為 null。")
    fob_usd: float | None = Field(None, description="FOB 金額；該國沒有提供時為 null。")
    is_reported: bool | None = Field(None, description="true＝該國直接申報的明細；false＝由明細加總。")
    is_aggregate: bool | None = Field(None, description="true＝聯合國由明細加總的列（四位碼、全世界、TOTAL）。")
    hs_edition: str | None = Field(None, description="該國申報用的 HS 版本：H0＝1992 … H6＝2022。")
    available_date: date | None = Field(None, description="台灣可以取得這個版本的日期（官方釋出日的次日）。")
    available_basis: Literal["official_release", "official_revision", "obtained"] | None = Field(
        None, description="`official_revision`＝重新釋出過，先前的數值看不到。")


class ComtradePeriodValue(_ComtradeValue):
    """一個期間的值；沒有值的期間也有一列。"""

    period: str = Field(..., description="資料期間 `YYYY` 或 `YYYYMM`。")
    period_end: date = Field(..., description="期間最後一天。")
    first_available_date: date | None = Field(None, description="該國這一期第一次釋出的次日。")
    obtained_date: date | None = Field(None, description="本系統取得這個版本的日期。")


class ComtradeTradeResponse(BaseModel):
    """`GET /api/comtrade/trade` 回應。"""

    source: str = Field(..., description="引用寫法。")
    as_of: date = Field(..., description="查詢日。")
    frequency: str = Field(..., description="`A` 年、`M` 月。")
    reporter_code: int = Field(..., description="申報國 UN 代碼。")
    reporter_name: str | None = Field(None, description="申報國名稱；台灣是 `Other Asia, nes`。")
    partner_code: int = Field(..., description="夥伴國 UN 代碼；0＝全世界。")
    partner_name: str | None = Field(None, description="夥伴國名稱。")
    flow: str = Field(..., description="`M` 進口、`X` 出口、`RX` 再出口。")
    commodity: str = Field(..., description="HS 代碼。")
    commodity_name: str = Field(..., description="品項名稱。")
    unit: str = Field(..., description="單位。")
    data_period: str | None = Field(None, description="查詢日已公開、有金額的最新一期。")
    value_usd: float | None = Field(None, description="最新一期的金額。")
    available_date: date | None = Field(None, description="最新一期的可得日，`<= as_of`。")
    last_checked: date | None = Field(None, description="最近一次完整檢查上游的日期；之後釋出的資料不在這裡。")
    count: int = Field(..., description="`items` 筆數。")
    items: list[ComtradePeriodValue] = Field(..., description="區間內的每一期，由舊到新。")


class ComtradeChange(BaseModel):
    """一個期間在一個取得日有異動。"""

    frequency: str = Field(..., description="`A` 年、`M` 月。")
    period: str = Field(..., description="資料期間。")
    obtained_date: date = Field(..., description="取得日（台北時間）。")


class ComtradeChangeListResponse(BaseModel):
    """`GET /api/comtrade/changes` 回應。"""

    source: str = Field(..., description="引用寫法。")
    changes: list[ComtradeChange] = Field(..., description="已保存的異動，由舊到新。")
    last_checked: dict[str, date | None] = Field(..., description="年、月資料最近一次完整檢查上游的日期。")


class ComtradeDataset(BaseModel):
    """一個國家一期資料的申報狀態。"""

    period: str = Field(..., description="資料期間。")
    period_end: date = Field(..., description="期間最後一天。")
    reporter_code: int = Field(..., description="申報國 UN 代碼。")
    reporter_name: str | None = Field(None, description="申報國名稱。")
    status: Literal["released", "not_reported", "no_data_returned"] = Field(..., description=(
        "`released` 已釋出；`not_reported` 取得日當天沒有這一期；`no_data_returned` 清單說已釋出，但資料 API 沒有回傳。"))
    hs_edition: str | None = Field(None, description="HS 版本。")
    first_released_date: date | None = Field(None, description="官方第一次釋出日。")
    last_released_date: date | None = Field(None, description="官方最近一次釋出日。")
    first_available_date: date | None = Field(None, description="第一次釋出的次日。")
    available_date: date = Field(..., description="這個版本的可得日。")
    available_basis: str | None = Field(None, description="可得日的依據。")
    obtained_date: date = Field(..., description="取得日。")


class ComtradeChangeItem(_ComtradeValue):
    """新的、修訂的或撤下的一個數值。"""

    reporter_code: int = Field(..., description="申報國 UN 代碼。")
    partner_code: int = Field(..., description="夥伴國 UN 代碼；0＝全世界。")
    partner_name: str | None = Field(None, description="夥伴國名稱。")
    flow: str = Field(..., description="`M`、`X`、`RX`。")
    commodity: str = Field(..., description="HS 代碼。")


class ComtradeChangesResponse(BaseModel):
    """`GET /api/comtrade/changes/{frequency}/{period}` 回應。"""

    source: str = Field(..., description="引用寫法。")
    frequency: str = Field(..., description="`A` 年、`M` 月。")
    period: str = Field(..., description="資料期間。")
    obtained_date: date = Field(..., description="取得日。")
    datasets: list[ComtradeDataset] = Field(..., description="各國的申報狀態。")
    items: list[ComtradeChangeItem] = Field(..., description="數值。")


class UsMacroVersion(BaseModel):
    """某一天的值的一個版本。"""

    observation_date: date = Field(..., description="資料日（美國日期）。")
    value: float | None = Field(None, description="數值；null 表示上游列出這一天但沒有值。WTI 可以是負值。")
    available_date: date = Field(..., description="台灣可以取得這個版本的日期。")
    available_basis: Literal["obtained", "release_schedule", "assumed"] = Field(..., description=(
        "`available_date` 的依據：`obtained` 實際取得；`release_schedule` 依發布時程推算；`assumed` 時程沒有存檔佐證，推定。"))
    is_estimated: bool = Field(..., description="是否為 H.15 的推估值（30 年期 2002-02-19 至 2006-02-08）。")
    obtained_date: date = Field(..., description="本系統取得這個版本的日期（台北時間）。")


class UsMacroChangeItem(UsMacroVersion):
    """異動清單裡的一筆，另附序列的固定欄位。"""

    source_series_id: str = Field(..., description="上游的序列代碼。")
    unit: str = Field(..., description="單位。")


class _UsMacroSeriesInfo(BaseModel):
    series_id: str = Field(..., description="序列：`US2Y`、`US10Y`、`US30Y`、`WTI`。")
    series_name: str = Field(..., description="序列名稱。")
    source_series_id: str = Field(..., description="上游的序列代碼（H.15 `RIFLGFCY10_N.B`、EIA `RWTC` 等）。")
    unit: str = Field(..., description="單位：`percent_per_year` 或 `usd_per_barrel`。")
    source: str = Field(..., description="資料來源。")


class UsMacroSeriesResponse(_UsMacroSeriesInfo):
    """`GET /api/us-macro/series/{series_id}` 回應。"""

    as_of: date = Field(..., description="查詢日。")
    data_date: date = Field(..., description="最新一筆的資料日（美國日期）。")
    value: float = Field(..., description="最新一筆的值。")
    available_date: date = Field(..., description="最新一筆在台灣可以取得的日期，`<= as_of`。")
    available_basis: str = Field(..., description="`available_date` 的依據，見 `items`。")
    is_estimated: bool = Field(..., description="最新一筆是否為推估值。")
    count: int = Field(..., description="`items` 筆數。")
    items: list[UsMacroVersion] = Field(..., description="區間內有值的日子，由舊到新；沒有給 `start`／`end` 時為空。")


class UsMacroChangeCount(BaseModel):
    """一個序列在一個取得日的異動筆數。"""

    series_id: str = Field(..., description="序列。")
    obtained_date: date = Field(..., description="取得日（台北時間）。")
    count: int = Field(..., description="新值與修訂的筆數（含沒有值的日子）。")


class UsMacroChangeListResponse(BaseModel):
    """`GET /api/us-macro/changes` 回應。"""

    changes: list[UsMacroChangeCount] = Field(..., description="已保存的異動，依序列、由舊到新。")
    last_checked: dict[str, date | None] = Field(..., description="各上游（`h15`、`eia`）最近一次成功檢查的日期。")
    source_errors: list[str] = Field(..., description="這次檢查失敗的上游。")


class UsMacroChangesResponse(_UsMacroSeriesInfo):
    """`GET /api/us-macro/changes/{series_id}` 回應。"""

    obtained_date: date = Field(..., description="取得日。")
    count: int = Field(..., description="筆數。")
    items: list[UsMacroChangeItem] = Field(..., description="新值與修訂，由舊到新。")


class SecTicker(BaseModel):
    ticker: str = Field(..., description="股票代號。")
    exchange: str | None = Field(None, description="交易所。")


class SecFormerName(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(..., description="舊名。")
    from_: str | None = Field(None, alias="from", description="起日。")
    to: str | None = Field(None, description="迄日。")


class SecProfile(BaseModel):
    """SEC 申報公司的基本資料。**只有現值**，不可套用到取得日以前。"""

    name: str = Field(..., description="公司名稱。")
    tickers: list[SecTicker] = Field(..., description="代號與交易所；可能有多檔。")
    sic: str | None = Field(None, description="SIC 產業代碼。")
    sic_description: str | None = Field(None, description="SIC 產業名稱。")
    fiscal_year_end: str | None = Field(None, description="會計年度結束日 `MMDD`；52／53 週制的公司是概略日期。")
    state_of_incorporation: str | None = Field(None, description="註冊地代碼（SEC 的州／國別代碼）。")
    filer_category: str | None = Field(None, description="申報人類別。")
    former_names: list[SecFormerName] = Field(..., description="曾用名稱。")


class SecCompany(SecProfile):
    cik: int = Field(..., description="SEC 公司代碼（CIK）。")
    profile_obtained_date: date = Field(..., description="本系統取得這份基本資料的日期（台北時間）；只從這天起有效。")
    scope_group: str | None = Field(None, description="在本專案公司清單裡的分組；不在清單裡為 null。")
    source: str = Field(..., description="資料來源。")


class SecFiling(BaseModel):
    """一份申報。"""

    accession_number: str = Field(..., description="申報編號。")
    form: str = Field(..., description="表格：`10-K`、`10-Q`、`8-K`、`20-F`、`6-K` 等；`/A` 是修正。")
    filing_date: date = Field(..., description="SEC 申報日（美東日期）。")
    report_date: date | None = Field(None, description="報告期間結束日或事件日。")
    accepted_at: datetime | None = Field(None, description="SEC 收件時間（UTC）。")
    items: list[str] = Field(..., description="8-K 的 Item 代碼，例如 `1.01`；其他表格為空。")
    available_at: datetime = Field(..., description="公眾可以讀到的時間（台北時間，不帶時區）。")
    available_date: date = Field(..., description="`available_at` 的日期。")
    available_basis: Literal["acceptance", "dissemination", "filing_date"] = Field(..., description=(
        "`acceptance` 收件即公開；`dissemination` 收件後次一營業日美東 06:00 才發布；`filing_date` 沒有收件時間，取申報日美東 22:00。"))
    url: str = Field(..., description="主文件連結。")


class SecUpdateFiling(SecFiling):
    obtained_date: date = Field(..., description="本系統取得日。")


class SecFilingsResponse(BaseModel):
    """`GET /api/sec/companies/{company}/filings` 回應。"""

    company: SecCompany
    as_of: date = Field(..., description="查詢日（台北）。")
    total: int = Field(..., description="符合條件的份數。")
    count: int = Field(..., description="這次回傳的份數；小於 `total` 表示被 `limit` 截斷。")
    items: list[SecFiling] = Field(..., description="申報，由新到舊。")


class SecFinancialItem(BaseModel):
    """一個財務數字的一個版本。"""

    metric: str = Field(..., description=(
        "科目（本專案的統一名稱）。`net_income` 歸屬母公司股東；`net_income_including_nci` 含少數股權，兩者口徑不同。"))
    period_type: Literal["quarter", "ytd_6m", "ytd_9m", "annual", "trailing_12m", "instant", "other"] = Field(..., description=(
        "`quarter` 單季、`ytd_6m`／`ytd_9m` 累計、`annual` 會計年度、`trailing_12m` 滾動 12 個月（AMZN 的 10-Q 每季都給，不是會計年度）、`instant` 時點（資產負債表）、`other` 其他長度（例如過渡期）。"))
    period_start: date | None = Field(None, description="期間起日；時點數字為 null。")
    period_end: date = Field(..., description="期間迄日。")
    calendar_period: str | None = Field(None, description="期間中點所在的曆季 `2026Q3` 或曆年 `2026`，供跨公司比較。")
    fiscal_year_start: date | None = Field(None, description="所屬會計年度的第一天，至少在期末的一季以前；當時無法判斷為 null。改過會計年度的公司（BBY 2012）可能標錯。")
    fiscal_quarter: int | None = Field(None, description="會計季 1–4；只有單季與時點有值。")
    value: float = Field(..., description="數值，未換算。")
    unit: str = Field(..., description="單位：`USD`、`USD/shares`、`shares` 或其他幣別。")
    concept: str = Field(..., description="實際採用的 XBRL 科目。")
    alternatives: dict[str, float] | None = Field(None, description="同一份申報裡，數值不同的其他同義科目。")
    is_derived: bool = Field(..., description="true 表示由累計數相減推算，不是公司直接申報的單季數字。")
    derivation: str | None = Field(None, description="推算方式，例如 `FY - 9M`。")
    derived_from_accession: str | None = Field(None, description="被減的累計數所在的申報編號。")
    scale_suspect: bool = Field(..., description="與同期間前一版（股數則是與淨利 ÷ EPS）相差約一千倍以上，申報的單位可能填錯；或正負號可能相反（營收、成本、資本支出為負，虧損但 EPS 為正，和前一版互為相反數）。數值照申報原樣。")
    change_type: Literal["first", "revised", "concept_changed", "derivation_changed"] = Field(..., description=(
        "`first` 首次出現；`revised` 同科目的值改變（重編、股票分割、進位）；`concept_changed` 換了科目；"
        "`derivation_changed` 推算值與申報值互換。"))
    previous_value: float | None = Field(None, description="前一個版本的值。")
    accession_number: str = Field(..., description="這個版本所在的申報編號。")
    form: str = Field(..., description="表格。")
    filing_date: date = Field(..., description="SEC 申報日。")
    available_at: datetime = Field(..., description="公眾可以讀到的時間（台北時間，不帶時區）。")
    available_date: date = Field(..., description="`available_at` 的日期。")
    available_basis: str = Field(..., description="見申報清單的同名欄位。")


class SecUpdateFinancial(SecFinancialItem):
    obtained_date: date = Field(..., description="本系統取得日。")


class SecFinancialsResponse(BaseModel):
    """`GET /api/sec/companies/{company}/financials` 回應。"""

    company: SecCompany
    as_of: date = Field(..., description="查詢日（台北）。")
    count: int = Field(..., description="筆數。")
    items: list[SecFinancialItem] = Field(..., description="每個科目與期間在 `as_of` 當天已公開的最新版本，由新到舊。")


class SecUpdate(BaseModel):
    cik: int = Field(..., description="SEC 公司代碼。")
    obtained_date: date = Field(..., description="取得日（台北時間）。")


class SecUpdateListResponse(BaseModel):
    """`GET /api/sec/updates` 回應。"""

    count: int = Field(..., description="筆數。")
    updates: list[SecUpdate] = Field(..., description="哪家公司在哪一天取得了新內容。")
    companies_in_scope: int = Field(..., description="公司清單的家數。")
    not_downloaded: list[str] = Field(..., description="清單裡還沒下載的公司。")


class SecUpdateProfile(SecProfile):
    scope_ticker: str | None = Field(None, description="公司清單裡的代號。")
    scope_group: str | None = Field(None, description="公司清單裡的分組。")


class _SecUpdatePart(BaseModel):
    cik: int = Field(..., description="SEC 公司代碼。")
    obtained_date: date = Field(..., description="取得日。")
    count: int = Field(..., description="筆數。")
    source: str = Field(..., description="資料來源。")


class SecUpdateProfileResponse(_SecUpdatePart):
    items: list[SecUpdateProfile] = Field(..., description="基本資料有變時 1 筆，否則為空。")


class SecUpdateFilingsResponse(_SecUpdatePart):
    items: list[SecUpdateFiling] = Field(..., description="這次新取得的申報。")


class SecMissingItem(BaseModel):
    """一家公司連續幾份定期報告沒有某個科目。"""

    metric: str = Field(..., description="缺的科目。")
    reason: str = Field(..., description="原因：" + "；".join(f"`{k}` {v}" for k, v in MISSING_REASONS.items()) + "。")
    alternative: str | None = Field(None, description="同一份報告裡意義相近、但口徑不同的科目；不可直接當成缺的那個。")
    first_filing_date: date = Field(..., description="第一份的申報日。")
    last_filing_date: date = Field(..., description="最後一份的申報日。")
    first_accession_number: str = Field(..., description="第一份的申報編號。")
    last_accession_number: str = Field(..., description="最後一份的申報編號。")
    report_count: int = Field(..., description="連續幾份。")


class SecUpdateFinancialsResponse(_SecUpdatePart):
    items: list[SecUpdateFinancial] = Field(..., description="這次新取得的申報帶來的數字：首次出現或與前一版不同。")
    missing: list[SecMissingItem] = Field(..., description="到這天為止，哪些定期報告缺哪個科目、為什麼。")


class SecIndexCompany(BaseModel):
    """S&P 500 成分股的一個代號在一段期間對應的 SEC 申報公司。"""

    symbol: str = Field(..., description="指數成分股的代號（當時的）。")
    cik: int | None = Field(None, description="SEC 公司代碼；財報不在 SEC 的是 null（`basis = not_at_sec`）。")
    company: str = Field(..., description="成分股名單裡的公司名稱。")
    valid_from: date | None = Field(None, description="從哪天起對應；null 是 2019 年以前，沒有查證起日。")
    valid_to: date | None = Field(None, description="到哪天為止（不含）；null 是至今。")
    basis: str = Field(..., description="怎麼確認的：`ticker_and_name` SEC 現行代號與名稱、`name` 名稱或曾用名稱、`delisting_notice` 下市申報（Form 25）、"
                                        "`predecessor` 改組前的公司、`not_at_sec` 不向 SEC 申報。")
    evidence: str = Field(..., description="依據：SEC 的公司名稱，或申報的表格與編號。")
    first_filing_date: date | None = Field(None, description="本機有數字的第一份定期報告的申報日。")
    last_filing_date: date | None = Field(None, description="本機有數字的最新一份定期報告的申報日。")


class SecIndexCompaniesResponse(BaseModel):
    """`GET /api/sec/index-companies` 回應。"""

    version: str = Field(..., description="對照表的版本；內容改了就不同，`last_filing_date` 等下載狀況不影響。")
    count: int = Field(..., description="筆數。")
    items: list[SecIndexCompany] = Field(..., description="對照表。")
    source: str = Field(..., description="資料來源。")


class SecSearchHit(BaseModel):
    """全文搜尋找到的一份文件（主文件或附件）。"""

    accession_number: str = Field(..., description="申報編號。")
    document: str = Field(..., description="檔名。")
    document_type: str = Field(..., description="文件類型：`10-K`、`EX-10.1`、`EX-99.1` 等。")
    form: str = Field(..., description="所屬申報的表格。")
    filing_date: date = Field(..., description="SEC 申報日（美東日期）。")
    period_ending: date | None = Field(None, description="報告期間結束日。")
    ciks: list[int] = Field(..., description="申報公司的 CIK；聯合申報會有多家。")
    companies: list[str] = Field(..., description="申報公司名稱（上游現在的名稱）。")
    items: list[str] = Field(..., description="8-K 的 Item 代碼；其他表格為空。")
    available_at: datetime = Field(..., description="公眾可以讀到的時間（台北，不帶時區）。上游沒有收件時間，取申報日美東 22:00，只會晚不會早。")
    available_date: date = Field(..., description="`available_at` 的日期。")
    available_basis: Literal["filing_date"] = Field(..., description="固定為 `filing_date`。")
    url: str = Field(..., description="文件連結。")


class SecSearchResponse(BaseModel):
    """`GET /api/sec/search` 回應。"""

    q: str = Field(..., description="查詢字串。")
    start: date = Field(..., description="申報日起（美東）。")
    end: date = Field(..., description="申報日迄（美東）；`as_of` 當天還讀不到的申報日不查。")
    as_of: date = Field(..., description="查詢日（台北）。")
    total: int = Field(..., description="符合的文件數。0 代表上游完整搜尋過而沒有結果；搜尋失敗回 503，不會是 0。")
    total_is_lower_bound: bool = Field(..., description="true：超過 10,000 份，上游只算到這裡，實際更多。")
    count: int = Field(..., description="這次回傳的份數。")
    is_truncated: bool = Field(..., description="true：還有符合的文件沒有回傳。")
    items: list[SecSearchHit] = Field(..., description="依上游的相關度排序，不是時間。")
    source: str = Field(..., description="資料來源。")


class SecTwAlias(BaseModel):
    stock_id: str = Field(..., description="台股代號。")
    company_name: str | None = Field(None, description="公司名稱；已下市公司可能沒有。")
    alias: str = Field(..., description="搜尋用的英文名稱；`kind=legal` 時不含公司型態字尾。")
    kind: Literal["legal", "short", "former"] = Field(..., description=(
        "`legal` 法定英文名，後面要接 Inc.／Co., Ltd. 等字尾才算；`short` 簡稱或品牌，人工看過命中內容才收；`former` 舊名或已下市公司。"))
    source: str = Field(..., description="名稱來源：`trade_registry` 是經濟部國際貿易署出進口廠商登記資料（以統一編號對應），其他為人工補充的出處。")
    note: str | None = Field(None, description="備註。")
    valid_from: date | None = Field(None, description=(
        "這個名稱從哪個申報日起指這家公司（含）。只有曾經先後指兩家公司的名稱才有值，例如 `Powerchip`；兩段之間的空檔不歸給任何公司。"))
    valid_to: date | None = Field(None, description="到哪個申報日為止（含）；null 是沒有期限。")


class SecTwAliasResponse(BaseModel):
    """`GET /api/sec/tw-aliases` 回應。"""

    obtained_date: date = Field(..., description="名稱取得日；名稱是現值。")
    count: int = Field(..., description="筆數。")
    items: list[SecTwAlias] = Field(..., description="名稱。沒有列出的公司等於沒有被搜尋。")


class _SecFilingRef(BaseModel):
    cik: int = Field(..., description="申報公司的 CIK。")
    accession_number: str = Field(..., description="申報編號。")
    form: str = Field(..., description="表格。")
    filing_date: date = Field(..., description="SEC 申報日（美東日期）。")
    available_at: datetime = Field(..., description="公眾可以讀到的時間（台北，不帶時區）。")
    available_date: date = Field(..., description="`available_at` 的日期。")
    available_basis: Literal["acceptance", "dissemination", "filing_date"] = Field(..., description="同申報清單。")
    obtained_date: date = Field(..., description="本系統讀出這筆內容的日子。")


class SecTwMention(_SecFilingRef):
    """一份申報文件裡提到一家台灣公司的一個句子。**提到不等於供應關係。**"""

    items: list[str] = Field(..., description="8-K 的 Item 代碼；其他表格為空。")
    document: str = Field(..., description="檔名。")
    document_type: str = Field(..., description="文件類型：主文件或附件編號。")
    url: str = Field(..., description="文件連結。")
    stock_id: str = Field(..., description="被提到的台股代號。")
    company_name: str | None = Field(None, description="公司名稱（現在的）。")
    relation: Literal["supplier", "customer", "competitor", "joint_venture"] | None = Field(None, description=(
        "台灣公司對申報公司的角色，只有句型規則明確成立時才有值；null 是未分類。"))
    relation_rule: str | None = Field(None, description="成立的規則名稱（`app/sec_relations.py` 的 `RULES`）。")
    evidence_number: int = Field(..., description="同一份文件、同一家公司的第幾句。")
    evidence: str = Field(..., description="證據句，最多約 400 字元；`…` 表示截斷。")
    alias: str = Field(..., description="命中的名稱。")
    alias_kind: Literal["legal", "short", "former"] = Field(..., description="名稱種類。")
    matched_text: str = Field(..., description="文件上的寫法。")
    section: str | None = Field(None, description="所在段落的 Item 編號，例如 `1A`；文件沒有這種標題時為 null。")
    paragraph_number: int = Field(..., description="第幾段（由 1 起算）。")
    paragraph_count: int = Field(..., description="文件總段數。")
    mention_count: int = Field(..., description="這份文件提到這家公司的次數。")
    sentence_count: int = Field(..., description="提到這家公司的不同句子數；大於回傳的句數表示有句子沒保留。")


class SecTwMentionOfFiler(SecTwMention):
    ticker: str = Field(..., description="申報公司的美股代號（公司清單上的）。")


class SecTwMentionsResponse(BaseModel):
    """`GET /api/sec/tw-mentions` 回應。"""

    as_of: date = Field(..., description="查詢日（台北）。")
    total: int = Field(..., description="符合條件的句數。")
    count: int = Field(..., description="這次回傳的句數；小於 `total` 表示被 `limit` 截斷。")
    items: list[SecTwMentionOfFiler] = Field(..., description="由新到舊。")
    source: str = Field(..., description="資料來源。")


class SecAgreement(_SecFilingRef):
    """一份帶 Item 1.01（簽訂重大契約）代碼的 8-K。"""

    items: list[str] = Field(..., description="這份 8-K 的全部 Item 代碼。")
    url: str = Field(..., description="8-K 主文件連結；合約全文通常在附件或下一份季報。")
    status: Literal["extracted", "shared_section", "refers_elsewhere", "not_found", "no_document", "download_failed"] = Field(..., description=(
        "`extracted` 取得段落；`shared_section` 1.01 和其他 Item 的標題並列、共用一段內文；`refers_elsewhere` 段落只寫「見其他 Item」；`not_found` 切不出段落；`no_document`、`download_failed` 沒讀到。"
        "後三者不代表沒有合約。"))
    excerpt: str | None = Field(None, description="段落開頭，最多約 1,200 字元。")
    section_length: int = Field(..., description="整段的字元數。")
    agreement_type: Literal["supply", "license", "merger", "financing", "compensation", "lease"] | None = Field(None, description=(
        "段落裡最先出現的合約名稱屬於哪一類；null 是未分類。只用來篩選。"))
    agreement_term: str | None = Field(None, description="據以分類的合約名稱原文。")


class SecFilingScan(_SecFilingRef):
    """一份搜尋過台灣公司名稱的申報。"""

    candidate_documents: int = Field(..., description="全文搜尋指出可能提到的文件數（主文件與附件）。")
    unread_documents: int = Field(..., description="其中讀不到的份數；大於 0 時，0 家不可當成沒有提到。")
    companies_named: int = Field(..., description="提到幾家台灣公司。")


class SecTextUpdateListResponse(BaseModel):
    """`GET /api/sec/text-updates` 回應。"""

    count: int = Field(..., description="筆數。")
    updates: list[SecUpdate] = Field(..., description="哪家公司在哪一天讀出了新內容。")
    companies_in_scope: int = Field(..., description="公司清單的家數。")
    not_searched: list[str] = Field(..., description="清單裡還沒搜尋台灣公司名稱的公司。")


class SecTextUpdateMentionsResponse(_SecUpdatePart):
    items: list[SecTwMention] = Field(..., description="這次新找到的句子。")


class SecTextUpdateAgreementsResponse(_SecUpdatePart):
    items: list[SecAgreement] = Field(..., description="這次讀出的 Item 1.01。")


class SecTextUpdateScansResponse(_SecUpdatePart):
    items: list[SecFilingScan] = Field(..., description="這次完成搜尋的申報，沒有提到任何台灣公司的也在內。")


class _SecAnnualPart(BaseModel):
    cik: int = Field(..., description="SEC 公司代碼。")
    accession_number: str = Field(..., description="申報編號。")
    form: str = Field(..., description="表格：`10-K`、`10-K405`、`10-KT`；`/A` 是修正申報，不取代原本的版本。")
    filing_date: date = Field(..., description="申報日（美東）。")
    report_date: date | None = Field(None, description="會計年度結束日。")
    available_at: datetime = Field(..., description="公眾可讀到的台北時間。")
    available_date: date = Field(..., description="可得日（台北）。")
    available_basis: str = Field(..., description="可得時間的依據，同申報清單。")
    obtained_date: date = Field(..., description="本系統讀出的日子。")
    url: str | None = Field(None, description="所在文件的連結；沒有文件時為 null。")


class SecBusiness(_SecAnnualPart):
    """一份 10-K 的 Item 1 業務說明。"""

    status: str = Field(..., description=(
        "`extracted` 切出 Item 1；`combined` Item 1 和 2 合寫；其餘沒有內文：`refers_elsewhere` 只寫見他處；"
        "`index_only` 只有目錄或對照索引；`not_found` 找不到標題（多半是只修正部分內容的 10-K/A）；`no_document`、`download_failed` 沒讀到文件。"))
    text: str | None = Field(None, description="Item 1 全文，一段一行，去掉頁碼與目錄連結。")
    text_length: int = Field(..., description="字元數。")
    heading: str | None = Field(None, description="起點標題。")
    next_heading: str | None = Field(None, description="終點標題。")


class SecSubsidiary(BaseModel):
    """Exhibit 21 的一列。"""

    number: int = Field(..., description="在清單裡的順序。")
    name: str = Field(..., description="公司名稱，照原文。")
    place_text: str | None = Field(None, description="註冊地原文。")
    place: str | None = Field(None, description="註冊地（美國為州名）；認不出為 null。")
    country: str | None = Field(None, description="國家或地區，例：`Taiwan`。`Georgia` 可能是州也可能是國家，為 null。")
    document: str | None = Field(None, description="附件檔名；2001 年以前包在整份申報裡，為 null。")


class SecSubsidiaryList(_SecAnnualPart):
    """一份 10-K 的 Exhibit 21 子公司名單。"""

    status: str = Field(..., description=(
        "`extracted` 有名單；`partly_read` 只讀出一部分（其餘名稱擠在一段沒有換行的文字裡）；`names_omitted` 附件只說明省略了名稱；`no_exhibit` 這份申報沒有附 Exhibit 21，**不代表沒有子公司**；`no_subsidiaries` 附件寫明沒有子公司；"
        "`no_names` 讀了附件但認不出名單；`no_document`、`download_failed` 沒讀到。"))
    count: int = Field(..., description="列數。")
    without_place: int = Field(..., description="認不出註冊地的列數。")
    partial_list: bool = Field(..., description="附件寫明只列重要子公司或省略部分公司。false 只代表沒有寫明。")
    items: list[SecSubsidiary] = Field(..., description="名單。")


class SecAmendment(BaseModel):
    accession_number: str = Field(..., description="申報編號。")
    form: str = Field(..., description="表格。")
    filing_date: date = Field(..., description="申報日。")
    available_date: date = Field(..., description="可得日。")
    status: str = Field(..., description="這份修正申報裡同一部分的狀態。")


class _SecAnnualReport(BaseModel):
    as_of: date = Field(..., description="查詢日。")
    amendments: list[SecAmendment] = Field(..., description="之後到查詢日已公開的修正申報；內容用 `accession_number` 另外查。")
    source: str = Field(..., description="資料來源。")


class SecBusinessResponse(_SecAnnualReport):
    """`GET /api/sec/companies/{company}/business` 回應。"""

    report: SecBusiness


class SecSubsidiariesResponse(_SecAnnualReport):
    """`GET /api/sec/companies/{company}/subsidiaries` 回應。"""

    report: SecSubsidiaryList


class SecAnnualUpdateListResponse(BaseModel):
    """`GET /api/sec/annual-updates` 回應。"""

    count: int = Field(..., description="筆數。")
    updates: list[SecUpdate] = Field(..., description="哪家公司在哪一天讀出了年報內容。")
    companies_in_scope: int = Field(..., description="公司清單的家數。")
    not_read: list[str] = Field(..., description="還沒讀的公司。")
    no_10k: list[str] = Field(..., description="沒有 10-K 的公司（多半改交 20-F），不適用。")


class SecAnnualUpdateBusinessResponse(_SecUpdatePart):
    items: list[SecBusiness] = Field(..., description="這次讀出的 Item 1，每份申報一筆，沒切出來的也在內。")


class SecAnnualUpdateSubsidiariesResponse(_SecUpdatePart):
    items: list[SecSubsidiaryList] = Field(..., description="這次讀出的 Exhibit 21，每份申報一筆，沒有附件的也在內。")


class MaterialInfoItem(BaseModel):
    """MOPS 重大訊息的單則公告。"""

    stock_id: str = Field(..., description="公司代號。")
    company_name: str = Field(..., description="公司簡稱。**MOPS 現在的名稱**，不是公告當時的名稱。")
    market: str | None = Field(None, description=(
        "市場別：`sii` 上市、`otc` 上櫃、`rotc` 興櫃、`pub` 公開發行。**MOPS 現在的歸類**：已下市公司顯示 `pub`，"
        "用它篩歷史會有存活者偏差。"))
    market_name: str | None = Field(None, description="市場別中文。")
    spoke_date: date = Field(..., description="發言日期（公開日）。")
    spoke_time: str | None = Field(None, description="發言時間 `HH:MM:SS`（台北時間）。")
    announced_at: datetime | None = Field(None, description="發言日期＋發言時間（+08:00）：市場得知的時間。")
    session: str | None = Field(None, description=(
        "發言時間相對於現行一般交易時段（09:00–13:30）：`before_open`／`trading_hours`／`after_close`。"
        "只看時鐘，不判斷假日，也不處理早年不同的交易時段。"))
    seq_no: int | None = Field(None, description="同一公司當日的發言序號。")
    subject: str = Field(..., description="主旨（原文，可能含換行）。")
    correction_type: str | None = Field(None, description=(
        "主旨含「更正」或「補充」時標示；由文字判斷，MOPS 沒有這個欄位。更正公告是另一則，原公告保留。"))
    clause: int | None = Field(None, description="符合條款（第幾款）；款次的定義隨法規修訂而變，跨年份不可直接比較。")
    event_date: date | None = Field(None, description="事實發生日；可能早於或晚於發言日期，**不是公開日**。未填為 null。")
    description: str = Field(..., description="說明全文（原文）。")


class CompanyMaterialInfoResponse(BaseModel):
    """`GET /api/company/{stock_id}/material-information` 回應。"""

    found: bool = Field(..., description="該公司當日是否有重大訊息。")
    stock_id: str = Field(..., description="查詢股票代號。")
    as_of: date = Field(..., description="查詢日（發言日期）。")
    data_date: date | None = Field(None, description="資料日；成功時等於 `as_of`。")
    is_complete: bool = Field(..., description="當日是否已結束；今天為 false，之後還可能有新公告。")
    count: int = Field(..., description="公告則數。")
    items: list[MaterialInfoItem] = Field(..., description="當日公告，依發言時間排序。")
    source: str = Field(..., description="資料來源。")


class MarketMaterialInfoResponse(BaseModel):
    """`GET /api/market-material-information` 回應。"""

    found: bool = Field(..., description="當日是否有任何公司發布重大訊息；false 表示上游明確回「查無」。")
    date: str = Field(..., description="查詢日（發言日期，`YYYY-MM-DD`）。")
    data_date: str | None = Field(None, description="資料日；當日沒有公告時為 null。")
    is_complete: bool = Field(..., description="當日是否已結束；今天為 false。")
    count: int = Field(..., description="公告則數。")
    items: list[MaterialInfoItem] = Field(..., description="全市場當日公告，依發言時間排序。")
    source: str = Field(..., description="資料來源。")


class OpenFunCoverageGap(BaseModel):
    """歐噴缺漏的時段（台北時間）。"""

    model_config = ConfigDict(populate_by_name=True)
    start: str = Field(..., alias="from", description="起（`HH:MM`）。")
    to: str = Field(..., description="迄（`HH:MM`）。")


class OpenFunMaterialInfoItem(BaseModel):
    """歐噴公告歷史庫的單則重大訊息。"""

    stock_id: str = Field(..., description="公司代號。")
    company_name: str = Field(..., description="公司簡稱（歐噴收錄時的名稱）。")
    openfun_market: str | None = Field(None, description="歐噴的市場別原值；2026-07-27 起多為 null，不可用來篩選。")
    listing_basis: str = Field(..., description=(
        "判定公告當天已上市櫃的依據：`official_list` 官方名單與上市櫃／終止日期；`openfun_market` 官方名單無法判定，改採歐噴的市場別。"))
    spoke_date: date = Field(..., description="發言日期（公開日）。")
    spoke_time: str = Field(..., description="發言時間 `HH:MM:SS`（台北時間）。")
    announced_at: datetime = Field(..., description="發言日期＋發言時間（+08:00）：市場得知的時間。")
    session: str | None = Field(None, description="`before_open`／`trading_hours`／`after_close`，規則同官方版。")
    seq_no: int = Field(..., description="同一公司當日的發言序號。")
    subject: str = Field(..., description="主旨（原文，可能含換行）。")
    correction_type: str | None = Field(None, description="主旨含「更正」或「補充」時標示。更正公告是另一則，原公告保留。")
    clause: int | None = Field(None, description="符合條款（第幾款）；沒有全文時為 null。")
    event_date: date | None = Field(None, description="事實發生日，**不是公開日**；沒有全文時為 null。")
    has_detail: bool = Field(..., description="歐噴是否有全文；false 時 `description`、`clause`、`event_date` 為 null，不代表公司沒寫。")
    description: str | None = Field(None, description="說明全文；沒有全文時為 null。")


class _OpenFunCoverage(BaseModel):
    is_settled: bool = Field(..., description="發言日是否已過 3 天；全文會晚一點才補上。")
    coverage_status: str = Field(..., description=(
        "`gap_confirmed` 與官方比對確認缺漏；`gap_suspected` 有異常長的空白時段；`no_gap_found` 沒有發現（不保證完整）。"))
    coverage_gaps: list[OpenFunCoverageGap] = Field(..., description="缺漏或可疑的時段；這段時間沒有資料不等於沒有公告。")
    late_night_incomplete: bool = Field(..., description="2022-07-01 起為 true：歐噴幾乎沒有 23:50 之後的公告。")
    count: int = Field(..., description="公告則數。")
    items: list[OpenFunMaterialInfoItem] = Field(..., description="當日公告，依發言時間排序。")
    scope: str = Field(..., description="收錄範圍的限制。")
    source: str = Field(..., description="資料來源與授權標示。")


class OpenFunCompanyMaterialInfoResponse(_OpenFunCoverage):
    """`GET /api/company/{stock_id}/material-information/openfun` 回應。"""

    found: bool = Field(..., description="該公司當日是否有重大訊息。")
    stock_id: str = Field(..., description="查詢股票代號。")
    as_of: date = Field(..., description="查詢日（發言日期）。")
    data_date: date | None = Field(None, description="資料日；成功時等於 `as_of`。")


class OpenFunMarketMaterialInfoResponse(_OpenFunCoverage):
    """`GET /api/market-material-information/openfun` 回應。"""

    found: bool = Field(..., description="當日是否有任何公告；false 時先看 `coverage_status`。")
    date: str = Field(..., description="查詢日（發言日期，`YYYY-MM-DD`）。")
    data_date: str | None = Field(None, description="資料日；當日沒有公告時為 null。")
    no_detail_count: int = Field(..., description="沒有全文的則數。")
    excluded_count: int = Field(..., description="公告當天不是上市櫃公司而排除的則數（多為興櫃）。")
    all_types_count: int = Field(..., description="歐噴當日所有類別的公告數（含未收錄的財報、年報等連結）。")


class CompanyBoardSeat(BaseModel):
    """董監事名單的一個席次（不含姓名）。"""

    seat_no: int = Field(..., description="名單上的順序，從 1 起。")
    title: str | None = Field(None, description="職稱，例如 `董事長`、`獨立董事`、`監察人`；登記時沒有填寫為 null。")
    is_independent: bool = Field(..., description="是否為獨立董事。")
    is_vacant: bool = Field(..., description="是否缺額。")
    represented_entity: str | None = Field(None, description="席次所代表的法人名稱；自然人席次為 null。")
    shares: int | None = Field(None, description="登記的持有股份數（股份有限公司）；登記當時的數字，不是最新持股。登記原文明顯打錯（兩個數字相連、多幾個 0）時為 null。")


class CompanyRegistrationVersion(BaseModel):
    """公司登記的一個版本：那段時間的完整登記內容。"""

    version_no: int = Field(..., description="版本序號，從 1 起，由舊到新。")
    detected_at: datetime | None = Field(None, description=(
        "歐噴在公開登記資料中第一次看到這個版本的時間（+08:00）；2013 年開始記錄以前就有的狀態為 null。"))
    available_date: date | None = Field(None, description=(
        "**回測用這個日期**：`detected_at` 的台北日期；記錄開始前就有的狀態從 2013-02-01 起算。只會比實際公開晚，不會早。null 代表無法判斷。"))
    approval_date: date | None = Field(None, description="最後核准變更日期（主管機關核准日），**不是公開日**。")
    approval_advanced: bool = Field(..., description="核准日期是否比前一版新；false 的變動多半是來源更正或換寫法。")
    is_first: bool = Field(..., description="是否為這家公司的第一個版本。")
    changed_fields: list[str] = Field(..., description=(
        "和前一版不同的欄位；全形半形、空白、臺／台的差別不算。`representative`、`board_members` 代表換人（不提供姓名）。"))
    representative_changed: bool = Field(..., description="代表人是否變更。")
    board_members_changed: bool = Field(..., description="董監事成員是否變更。")
    company_name: str = Field(..., description="公司登記名稱（當時）。")
    status: str | None = Field(None, description="登記現況，例如 `核准設立`、`解散`。")
    authorized_capital: int | None = Field(None, description="資本總額（新台幣元）。無面額股的公司（例如 6969、7812）沒有資本總額，為 null。")
    paid_in_capital: int | None = Field(None, description="實收資本額（新台幣元）。")
    address: str | None = Field(None, description="公司登記地址。")
    registry_office: str | None = Field(None, description="登記機關。")
    setup_date: date | None = Field(None, description="核准設立日期。")
    business_item_codes: list[str] = Field(..., description="所營事業的代碼。")
    board: list[CompanyBoardSeat] | None = Field(None, description="董監事席次；`versions` 端點裡名單和前一版相同時為 null。")


class CompanyRegistrationVersionsResponse(BaseModel):
    """`GET /api/company/{stock_id}/registration/versions` 回應。"""

    stock_id: str = Field(..., description="查詢股票代號。")
    tax_id: str | None = Field(None, description="統一編號；存託憑證沒有，為 null。")
    found: bool = Field(..., description="台灣是否有這家公司的登記；存託憑證與多數外國公司（-KY）為 false。在台灣設分公司的外國公司為 true，但沒有資本額、地址與董監事。")
    fetched_at: datetime | None = Field(None, description="向歐噴讀取的時間（+08:00）。")
    count: int = Field(..., description="版本數。")
    format_only_count: int = Field(..., description="略過的紀錄數：只有欄位增減或寫法改變，內容相同。")
    chain_breaks: int = Field(..., description="變更紀錄前後接不上的次數；不是 0 時，較舊的版本要小心使用。")
    versions: list[CompanyRegistrationVersion] = Field(..., description="所有版本，由舊到新。")
    source: str = Field(..., description="資料來源與授權標示。")


class CompanyRegistrationResponse(BaseModel):
    """`GET /api/company/{stock_id}/registration` 回應。"""

    stock_id: str = Field(..., description="查詢股票代號。")
    tax_id: str | None = Field(None, description="統一編號。")
    as_of: date = Field(..., description="查詢日。")
    found: bool = Field(..., description="查詢日當天是否有已知的版本。")
    data_date: date | None = Field(None, description="所用版本的 `available_date`。")
    fetched_at: datetime | None = Field(None, description="向歐噴讀取的時間（+08:00）。")
    registration: CompanyRegistrationVersion | None = Field(None, description="查詢日已知的最新版本。")
    source: str = Field(..., description="資料來源與授權標示。")


class RevenueResponse(BaseModel):
    """`GET /api/company/{stock_id}/revenue` 回應。"""
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否有資料。")
    stock_id: str = Field(..., description="查詢股票代號。")
    as_of: str = Field(..., description="查詢基準日。")
    latest_month_label: Optional[str] = Field(None, description="as_of 當天已公告的最近一個月的年/月標籤（例 `2026/04`）。")
    data_date: Optional[str] = Field(None, description="`latest_month_label` 該月的月底日。")
    available_date: Optional[str] = Field(
        None, description="該月營收的法定公告期限（次月 10 日），一定 ≤ as_of（point-in-time，見 `app/pit.py`）。")
    latest_month_value: Optional[int] = Field(None, description="最近一個月營收（新台幣元）。")
    latest_month_yoy_pct: Optional[float] = Field(None, description="該月年增率 %。")
    ttm_value: Optional[int] = Field(None, description="最近 12 個完整月份營收加總（TTM 月營收）。")
    ttm_yoy_pct: Optional[float] = Field(None, description="TTM 營收年增率：最近 12 月 vs. 再往前 12 月。")
    source: Optional[str] = Field(None, description="本筆資料來源註記。")


class DividendResponse(BaseModel):
    """`GET /api/company/{stock_id}/dividend` 回應。"""
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否有資料。")
    stock_id: str = Field(..., description="查詢股票代號。")
    as_of: str = Field(..., description="查詢基準日。")
    dividend: Optional[DividendSection] = Field(
        None,
        description="「除息日 ≤ as_of」最後一次股利；FinMind `TaiwanStockDividend`。無合適股利時為 null。",
    )
    source: Optional[str] = Field(None, description="本筆資料來源註記。")


class DividendHistoryResponse(BaseModel):
    """`GET /api/company/{stock_id}/dividend/history` 回應（v0.0.10，rule 15 事件母體）。

    目的：供 PoC SQL 層建立 `dividend_event_list` 使用。每公司一次回完整歷史除息事件，
    避免以規則時間格點重複呼叫 `/dividend?as_of=...`。
    """
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否正常回應（不代表一定有事件；無事件時 events 為空 array）。")
    stock_id: str = Field(..., description="查詢股票代號。")
    events: list[DividendSection] = Field(
        default_factory=list,
        description="歷史所有配息事件，以 `cash_ex_dividend_date` DESC 排序。欄位同 `DividendSection`。",
    )
    source: Optional[str] = Field(None, description="本筆資料來源註記（FinMind or yfinance）。")


class ProductRevenueFilersResponse(BaseModel):
    """`GET /api/product-revenue/filers` 回應（v0.0.10，rule 15 事件母體）。

    MOPS `ajax_t05st08_all` 的對外 wrapper：列出指定民國年月 (`ym`) 與市場 (`market`)下
    真正申報「各項產品業務營收」的公司代碼清單。供 PoC SQL 層 `product_revenue_filer_list`
    使用，避免對未申報的 (公司, 月份) 打 as_of API。
    """
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否正常回應（空清單也回 True）。")
    ym: str = Field(..., description="民國年月 5碼字串，例 `11312`。")
    market: str = Field(..., description="市場別：`sii`（上市）/ `otc`（上櫃）。")
    co_ids: list[str] = Field(
        default_factory=list,
        description="該月該市場於 MOPS t05st08_all 申報的公司代碼清單（升序）。",
    )
    source: Optional[str] = Field(None, description="本筆資料來源註記。")


class CompanyValueChainResponse(BaseModel):
    """`GET /api/company/{stock_id}/value-chain` 回應。"""
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否有資料。")
    stock_id: str = Field(..., description="查詢股票代號。")
    status: str = Field(..., description="載入狀態：`ready` / `loading` / `unavailable`。")
    memberships: list[ChainMembership] = Field(
        default_factory=list,
        description="本公司出現在哪些產業鏈、上中下游、子分類。",
    )
    neighbors_by_chain: dict[str, ChainNeighbors] = Field(
        default_factory=dict,
        description="依產業鏈代碼分組，列出該鏈各分段下的公司（`streams` 彈性表達任意分段名稱）。",
    )
    source: Optional[str] = Field(None, description="本筆資料來源註記。")


class ProductRevenueItem(BaseModel):
    """單一產品項目（出現在「各項產品業務營收統計表」中）。"""
    model_config = ConfigDict(extra="allow")

    rank: str = Field(..., description="產品序號標籤，例如 `(1)`、`(2)`、`其他`。")
    name: str = Field(..., description="產品/業務項目名稱。")
    amount: int = Field(..., description="該項目營收金額（新台幣元；原始 HTML 為仟元，已乘以 1000）。")
    percentage: Optional[float] = Field(
        None,
        description="該項目占合計業務營收淨額 + 銷貨退回及折讓的百分比 %。",
    )


class ProductRevenueResponse(BaseModel):
    """`GET /api/company/{stock_id}/product-revenue` 回應。

    資料來自公開資訊觀測站（MOPS）「各項產品業務營收統計表」(t05st08)。
    """
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否有解析到任何產品項目資料。")
    stock_id: str = Field(..., description="查詢股票代號。")
    as_of: str = Field(..., description="查詢基準日。")
    year: Optional[str] = Field(
        None,
        description="申報年度（民國年，字串，例如 `113` 表示民國 113 年 / 西元 2024）。",
    )
    month: Optional[str] = Field(
        None,
        description="申報月份（zero-padded 兩位數字串，例如 `12`）。月報為公司最近一次申報期間。",
    )
    company_name: Optional[str] = Field(None, description="公司名稱（由 MOPS 表頭解析得到）。")
    items: list[ProductRevenueItem] = Field(
        default_factory=list,
        description="主要產品項目清單，依 MOPS 表中出現順序排列。",
    )
    sales_return: Optional[int] = Field(
        None,
        description="減：銷貨退回及折讓金額（新台幣元）。若 MOPS 表無此欄位則為 null。",
    )
    total_revenue: Optional[int] = Field(
        None,
        description="合計業務營收淨額（新台幣元）。",
    )
    notes: Optional[str] = Field(
        None,
        description="附註訊息（例如「採用 IFRSs 後採自願申報，該公司無申報」）。",
    )
    error: Optional[str] = Field(None, description="MOPS 連線或解析錯誤訊息。")
    source: Optional[str] = Field(None, description="本筆資料來源註記。")


class OhlcvBar(BaseModel):
    """單一交易日的日 K bar（單位統一：金額 = 新台幣元，成交量 = 股）。"""
    model_config = ConfigDict(extra="allow")

    trade_date: str = Field(..., description="交易日（`YYYY-MM-DD`，西元年）。")
    stk_code: str = Field(..., description="股票代號。")
    open: Optional[float] = Field(None, description="開盤價。無成交時為 null。")
    high: Optional[float] = Field(None, description="盤中最高價。")
    low: Optional[float] = Field(None, description="盤中最低價。")
    close: Optional[float] = Field(None, description="收盤價。")
    volume: Optional[float] = Field(
        None,
        description=(
            "成交股數（單位：股）。TPEx tradingStock 為「張」已 ×1000 對齊 TWSE。"
            "上櫃 per-day（dailyQuotes）含鉅額交易，per-month（tradingStock）不含（I044）。"
        ),
    )
    trade_value: Optional[float] = Field(
        None,
        description=(
            "成交金額（單位：新台幣元）。TPEx tradingStock 為「仟元」已 ×1000 對齊 TWSE。"
            "上櫃 per-day 含鉅額交易、per-month 不含（I044）。"
        ),
    )
    transaction_count: Optional[float] = Field(None, description="成交筆數。上櫃 per-day 含鉅額交易筆數、per-month 不含（I044）。")
    change: Optional[float] = Field(
        None,
        description="漲跌價差（相對前一交易日收盤，signed；上漲為正、下跌為負）。",
    )


class OhlcvResponse(BaseModel):
    """`GET /api/ohlcv` 回應。

    依 (股票, 日期範圍) 智能切換上游來源以最小化呼叫次數：

    * `range_days ≤ 7` → `per_day_market`：逐日拉全市場 payload，
      同一日多支股票查詢共享下載（backend cache 命中率高）。
    * `range_days > 7`  → `per_stock_month`：逐月拉單股整月日 K，
      一次 payload 涵蓋約 20 交易日、成本 ~1/20。

    上游 endpoint：
      * 上市 per-day：`https://www.twse.com.tw/exchangeReport/MI_INDEX`（Big5 CSV, ms950）
      * 上市 per-month：`https://www.twse.com.tw/exchangeReport/STOCK_DAY`
      * 上櫃 per-day：`https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes`
      * 上櫃 per-month：`https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock`
    """
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否有查到該股票的市場歸屬。false 表示 stk_code 不在基本資料表中。")
    stk_code: str = Field(..., description="查詢股票代號。")
    market: Optional[str] = Field(None, description="市場別：`上市` / `上櫃`；查無為 null。")
    from_date: str = Field(..., description="查詢起始日（`YYYY-MM-DD`，含）。")
    to_date: str = Field(..., description="查詢結束日（`YYYY-MM-DD`，含）。")
    strategy: str = Field(
        ...,
        description="採用的取樣策略：`per_day_market`（≤7 天）、`per_stock_month`（>7 天），或已下市公司跨市場時的 `per_market_segments`；查無市場時為空字串。",
    )
    rows: list[OhlcvBar] = Field(
        default_factory=list,
        description="日 K bar 陣列，依 `trade_date` 遞增。範圍內若無交易日，回傳空 array。",
    )
    source: Optional[str] = Field(None, description="本筆資料來源註記。")


class InstitutionalNetBuySellRow(BaseModel):
    """單一交易日、單一股票的三大法人買賣超明細（單位：股）。

    * 上市來源：TWSE 「三大法人買賣超日報」T86（欄位順序 19 欄，直接對映）
    * 上櫃來源：TPEx 「三大法人買賣明細資訊」dailyTrade（欄位順序 24 欄，投信 / 自營商合計欄位位置與 TWSE 不同）

    * 「外資」以「不含外資自營商」為主口徑（跟 TWSE T86 主要對外揭露一致）。
    * `total_institutional_net_buy_sell` 為上游 payload 直接提供的合計欄位，**非本 backend 自行加總**。
    """
    model_config = ConfigDict(extra="allow")

    trade_date: str = Field(..., description="交易日（`YYYY-MM-DD`，西元年）。")
    stk_code: str = Field(..., description="股票代號。")
    stock_name: Optional[str] = Field(None, description="股票簡稱；以 `company_basic_info.short_name` 為主，退回 payload 上的名稱。")
    foreign_investors_net_buy_sell: Optional[int] = Field(
        None,
        description="外陸資買賣超股數（不含外資自營商）。上市取 T86 payload 第 5 欄；上櫃取 dailyTrade table[0] 第 5 欄。",
    )
    foreign_dealers_net_buy_sell: Optional[int] = Field(
        None,
        description="外資自營商買賣超股數。上市取 T86 payload 第 8 欄；上櫃取 dailyTrade table[0] 第 8 欄。",
    )
    investment_trust_net_buy_sell: Optional[int] = Field(
        None,
        description="投信買賣超股數。上市取 T86 payload 第 11 欄；上櫃取 dailyTrade table[0] 第 14 欄。",
    )
    dealers_net_buy_sell: Optional[int] = Field(
        None,
        description="自營商買賣超股數合計（自行買賣 + 避險）。上市取 T86 payload 第 12 欄；上櫃取 dailyTrade table[0] 第 23 欄。",
    )
    dealers_proprietary_net_buy_sell: Optional[int] = Field(
        None,
        description="自營商自行買賣買賣超股數。上市取 T86 第 15 欄；上櫃取 dailyTrade 第 17 欄。",
    )
    dealers_hedge_net_buy_sell: Optional[int] = Field(
        None,
        description="自營商避險買賣超股數。上市取 T86 第 18 欄；上櫃取 dailyTrade 第 20 欄。",
    )
    total_institutional_net_buy_sell: Optional[int] = Field(
        None,
        description="三大法人買賣超股數合計。**上游 payload 直接提供**，非本 backend 自行加總。上市取 T86 第 19 欄；上櫃取 dailyTrade 第 24 欄。",
    )


class InstitutionalNetBuySellResponse(BaseModel):
    """`GET /api/institutional-net-buy-sell` 回應。

    * 上游：
      * 上市：<https://www.twse.com.tw/rwd/zh/fund/T86> `?date=YYYYMMDD&selectType=ALL&response=json`
      * 上櫃：<https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade> `?date=YYYY/MM/DD&type=Daily&sect=EW&response=json`
    * 資料起始日：民國 101/5/2 = 2012-05-02。早於此日期不受理（回 400）。上櫃從 2014-12-01 起，之前 `row` 為 null、`reason` 為 `before_source_start`。
    * 每日約收盤後 (T+0 傍晚) 更新。
    * 單位皆為「股」，本 endpoint 無單位轉換（上游本身即為股）。
    * 同一日多支股票查詢共享 backend 磁碟 cache `/tmp/institutional_cache/{market}/{YYYYMMDD}.json.gz`。
    """
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="stk_code 是否在 `company_basic_info` 中；false 表示未知股票。")
    stk_code: str = Field(..., description="查詢股票代號。")
    market: Optional[str] = Field(None, description="市場別：`上市` / `上櫃`；查無為 null。")
    trade_date: str = Field(..., description="查詢交易日（`YYYY-MM-DD`）。")
    row: Optional[InstitutionalNetBuySellRow] = Field(
        None,
        description="三大法人買賣超明細；回溯 10 天內沒有交易日、或該股當日不在 payload 時為 null（上游失敗則整個 endpoint 回 502）。",
    )
    reason: Optional[str] = Field(None, description="`row` 為 null 的原因：`not_in_table`（當天的表沒有這檔，三大法人沒有買賣或停牌）、`before_source_start`（上游還沒開始提供）；其他為 null。")
    source: Optional[str] = Field(None, description="本筆資料來源註記。")


class ForeignOwnershipRow(BaseModel):
    """單一交易日的 TWSE MI_QFIIS 外資持股資料。"""
    model_config = ConfigDict(extra="allow")

    trade_date: str = Field(..., description="資料日期（`YYYY-MM-DD`，西元年）。")
    stock_id: str = Field(..., description="股票代號。")
    stock_name: str = Field(..., description="證券名稱。")
    issued_shares: Optional[float] = Field(None, description="發行股數（股），取 MI_QFIIS 第 4 欄。")
    foreign_investment_available_shares: Optional[float] = Field(None, description="外資及陸資尚可投資股數（股），取第 5 欄。")
    foreign_investment_shares: Optional[float] = Field(None, description="全體外資及陸資持有股數（股），取第 6 欄。")
    foreign_investment_available_ratio_pct: Optional[float] = Field(None, description="尚可投資比率（%），取第 7 欄。")
    foreign_investment_ratio_pct: Optional[float] = Field(None, description="全體外資及陸資持股比率（%），取第 8 欄。")
    foreign_investment_limit_ratio_pct: Optional[float] = Field(None, description="外資及陸資共用法令投資上限比率（%），取第 9 欄。TWSE 2004-07 以前沒有提供（原表印 0.00），為 null。")
    china_investment_limit_ratio_pct: Optional[float] = Field(None, description="陸資法令投資上限比率（%），取第 10 欄。")
    change_reason: Optional[str] = Field(None, description="與前日異動原因（註），取第 11 欄。")
    last_change_date: Optional[str] = Field(None, description="最近一次上市公司申報外資及陸資持股異動日期，轉為 `YYYY-MM-DD`。")


class ForeignOwnershipResponse(BaseModel):
    """`GET /api/company/{stock_id}/foreign-ownership` 回應。"""
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否在指定日期查到該股票的資料。")
    stock_id: str = Field(..., description="查詢股票代號。")
    as_of: str = Field(..., description="查詢基準日，`YYYY-MM-DD`；服務會回傳該日或之前最近可得資料。")
    data_date: Optional[str] = Field(None, description="實際資料日期，等同 `row.trade_date`；若 as_of 為週末或休市日，通常早於 as_of。")
    row: Optional[ForeignOwnershipRow] = Field(None, description="as_of 當日或往前最近交易日的外資持股資料；找不到歷史資料時為 null。")
    source: Optional[str] = Field(None, description="資料源註記：`TWSE MI_QFIIS`（上市）或 `TPEx qfii`（上櫃）。")


class SblHistoryRecord(BaseModel):
    """TWSE SBL t13sa870 單筆完成還券明細。"""
    model_config = ConfigDict(extra="allow")

    transaction_date: Optional[str] = Field(None, description="借券成交日期（西元 `YYYY-MM-DD`）。")
    stock_id: str = Field(..., description="股票代號。")
    stock_name: str = Field(..., description="證券名稱。")
    transaction_type: str = Field(..., description="交易方式，例如 `競價`、`議借`。")
    quantity_lots: Optional[float] = Field(None, description="成交數量，TWSE 原始單位為交易單位／張。")
    fee_rate_pct: Optional[float] = Field(None, description="成交費率（%）。")
    completion_close_price: Optional[float] = Field(None, description="完成還券日收盤價（新台幣元）。")
    completion_date: str = Field(..., description="完成還券日期（西元 `YYYY-MM-DD`）。")
    lending_days: Optional[int] = Field(None, description="借券天數。")


class SblHistoryResponse(BaseModel):
    """`GET /api/company/{stock_id}/sbl-history` 回應。"""
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否找到指定股票的借券還券明細。")
    stock_id: str = Field(..., description="查詢股票代號。")
    as_of: str = Field(..., description="查詢基準日；只接受不晚於此日的完成還券資料。")
    data_date: Optional[str] = Field(None, description="實際找到的最近完成還券日期；可能早於 `as_of`。")
    records: list[SblHistoryRecord] = Field(default_factory=list, description="實際資料日視窗內的借券還券事件明細。")
    source: str = Field(..., description="TWSE SBL t13sa870 官方資料源註記。")


class MarketValuationConstituent(BaseModel):
    """單一成分股樣本（供交叉驗證加總邏輯）。"""
    model_config = ConfigDict(extra="allow")

    stk_code: str = Field(..., description="股票代號。")
    stock_name: Optional[str] = Field(None, description="股票名稱（以 `company_basic_info.short_name` 為主，退回 payload 名稱）。")
    close_price: Optional[float] = Field(None, description="TWSE payload 收盤價（新台幣元）。")
    per: Optional[float] = Field(None, description="TWSE payload 本益比（近四季 EPS 為分母）；<=0 或缺值不納入 PER 加總。")
    pbr: Optional[float] = Field(None, description="TWSE payload 股價淨值比；<=0 或缺值不納入 PBR 加總。")
    dividend_yield_pct: Optional[float] = Field(None, description="TWSE payload 殖利率（%），近四季現金股利 / 收盤價；0 亦計入。")
    estimated_shares: Optional[float] = Field(None, description="估股數 = data_date 當天交易所公布的發行股數（上市 MI_QFIIS、上櫃 TPEx qfii，含庫藏股；I033、I050）；當天沒有才退回 paid_in_capital / 10（面額 10 元慣例，面額不是 10 元的股票會錯），`calculation_method` 寫明。")
    market_cap: Optional[float] = Field(None, description="估市值 = close × estimated_shares（新台幣元）。")
    eps_ttm: Optional[float] = Field(None, description="反推每股純益（近四季）= close / PER。PER <=0 或缺值為 null。")
    bvps: Optional[float] = Field(None, description="反推每股淨值 = close / PBR。PBR <=0 或缺值為 null。")
    dps: Optional[float] = Field(None, description="反推每股股利 = close × dividend_yield / 100。yield 缺值為 null。")
    included_in_per: bool = Field(..., description="此股是否有納入市場 PER 加總。")
    included_in_pbr: bool = Field(..., description="此股是否有納入市場 PBR 加總。")
    included_in_yield: bool = Field(..., description="此股是否有納入市場殖利率加總。")
    financial_report_period: Optional[str] = Field(None, description="TWSE BWIBBU_d「財報年/季」（民國，例 `115/2`）：PER、PBR 用的財報基準；2017-04 前的舊版面沒有此欄，為 null（I025）；TPEx peQryDate 2025-01-02 起才有（`115Q3` 正規化成 `115/3`，I055），之前為 null。")
    dividend_year: Optional[str] = Field(None, description="BWIBBU_d／peQryDate「股利年度」（民國）：殖利率用的股利年度（I025）。")


class CompanyValuationConstituent(MarketValuationConstituent):
    """單股明細，加上三個比率的每股基準能不能用（I087）。官方原值不改。"""
    basis_reference_date: Optional[str] = Field(None, description="比較基準日：財報季底（`financial_report_period`）或之前最近的交易日。沒有財報年/季（上櫃 2025 年以前、上市 2017-04 以前）時為 null。")
    shares_change_ratio: Optional[float] = Field(None, description="data_date 的發行股數 ÷ 基準日的發行股數；1 = 沒有變。基準日還沒掛牌或沒有資料時為 null。")
    shares_status: Literal["ok", "changed", "suspect", "unknown"] = Field(..., description="`changed`：股數變動 20% 以上。`suspect`：官方股數差 5 倍以上，股價卻沒有反向變動，很可能是官方多打或少打一位數；`estimated_shares`、`market_cap` 不可用。`unknown`：沒有基準日可比。")
    per_basis_status: Literal["ok", "shares_changed", "eps_moved_5x", "unknown", "no_value"] = Field(..., description="本益比：`shares_changed` = 股數變動 20% 以上，而每股盈餘沒有跟著換。`eps_moved_5x` = 股數沒變，但每股盈餘和基準日差 5 倍以上：多半是真的盈餘變動，少數是換股前先換成新股數（寶雅 2026-07-29），當天無法分辨，要自己查證。")
    pbr_basis_status: Literal["ok", "shares_changed", "unknown", "no_value"] = Field(..., description="股價淨值比：`shares_changed` = 股數變動 20% 以上，而每股淨值還是舊股數，要等下一季財報。")
    dividend_yield_basis_status: Literal["ok", "shares_changed", "dividend_exceeds_price", "unknown", "no_value"] = Field(..., description="殖利率：`shares_changed` = 每股股利還是舊股數；`dividend_exceeds_price` = 殖利率超過 100%，股利比股價還高。")


class MarketValuationSummary(BaseModel):
    """全市場加總與指標。所有金額單位為新台幣元；市值 / 純益 / 淨值 / 股利加總均為估算值。"""
    model_config = ConfigDict(extra="allow")

    total_market_cap: float = Field(..., description="所有納入計算個股（close + shares 皆有效）的估市值加總（元）。")
    total_market_cap_per_basis: float = Field(..., description="納入 PER 計算個股的市值加總（元），即 market_per 的分子。")
    total_market_cap_pbr_basis: float = Field(..., description="納入 PBR 計算個股的市值加總（元），即 market_pbr 的分子。")
    total_market_cap_yield_basis: float = Field(..., description="納入殖利率計算個股的市值加總（元），即 market_dividend_yield 的分母。")
    total_net_income: float = Field(..., description="所有納入 PER 計算個股的估純益加總（元）= Σ(EPS × shares)。")
    total_book_value: float = Field(..., description="所有納入 PBR 計算個股的估淨值加總（元）= Σ(BVPS × shares)。")
    total_cash_dividend: float = Field(..., description="所有納入殖利率計算個股的估現金股利加總（元）= Σ(DPS × shares)。")

    market_per: Optional[float] = Field(None, description="全市場 P/E = Σ市值 / Σ純益。分母為 0 或無納入股票時為 null。")
    market_pbr: Optional[float] = Field(None, description="全市場 P/B = Σ市值 / Σ淨值。分母為 0 或無納入股票時為 null。")
    market_dividend_yield_pct: Optional[float] = Field(None, description="全市場殖利率 (%) = Σ現金股利 / Σ市值 × 100。")

    total_rows: int = Field(..., description="TWSE payload 原始筆數（該日全上市股票筆數，含後續被排除者）。")
    constituent_count: int = Field(..., description="至少 close + shares 有效、被納入任一指標分母的股票數。")
    per_included: int = Field(..., description="納入 PER 加總的股票數。")
    pbr_included: int = Field(..., description="納入 PBR 加總的股票數。")
    yield_included: int = Field(..., description="納入殖利率加總的股票數。")
    excluded_count: int = Field(..., description="被排除的股票數 = total_rows - constituent_count。原因為缺收盤價或缺 paid_in_capital。")
    excluded_no_price: int = Field(..., description="因缺收盤價被排除的股票數。")
    excluded_no_shares: int = Field(..., description="因缺股數（當天 MI_QFIIS 沒有、現行 paid_in_capital 也沒有）被排除的股票數。")
    shares_from_date: Optional[int] = Field(None, description="股數取自當天 TWSE MI_QFIIS 發行股數的成分股數（I033）。")
    shares_from_current_basic: Optional[int] = Field(None, description="當天 MI_QFIIS 沒有該股、退回現行 `paid_in_capital / 10` 的成分股數；正常應為 0（事後視角，Q006 C6 監控）。")
    not_in_current_list: Optional[int] = Field(None, description="當天有交易、但不在現行上市清單的股票數（之後下市；存活者偏差的量測，pit_audit K4）。")
    sample_constituents: list[MarketValuationConstituent] = Field(
        default_factory=list,
        description="少量成分股明細（預設 5 筆，前綴 payload 順序），供交叉驗證計算。",
    )


class MarketValuationSummaryResponse(BaseModel):
    """`GET /api/market-valuation-summary` 回應。

    * 上游：<https://www.twse.com.tw/exchangeReport/BWIBBU_d> `?date=YYYYMMDD&selectType=ALL&response=json`
    * 對應頁面：<https://www.twse.com.tw/zh/trading/historical/bwibbu-day.html>
    * 資料起始日：2005-09-02（民國 94/9/2）。早於此日期回 400。
    * 每日收盤後更新；非交易日 / 當日尚未收盤 → 回溯最近交易日（最多 14 天），以 `data_date` 標示。
      回溯範圍內都無資料 → 404 (`reason="no_market_data"`)；上游失敗 → 502 (`reason="upstream_error"`)。
    * 磁碟 cache：`/tmp/valuation_cache/twse/{YYYYMMDD}.json.gz`。
    * 全市場指標為 **市值加權**：市值 = 收盤價 × 當天 TWSE MI_QFIIS 發行股數（I033）；當天日檔缺該股時
      退回 `paid_in_capital / 10`（`shares_from_current_basic` 計數）。MI_QFIIS 失敗或交易日日檔整份為空 → 502。
      仍是**估算**（未扣除庫藏股、只有普通股），量級對得上實際值但存在誤差。

    **反推公式**（TWSE payload 只提供比率 + 收盤價）：
      * `每股淨值 BVPS = close / PBR`（PBR > 0 才成立）
      * `每股純益 EPS  = close / PER`（PER > 0 才成立）
      * `每股股利 DPS  = close × yield% / 100`

    **排除規則**：
      * 收盤價缺 / <=0 → 完全排除（無法算市值與任何指標）
      * `paid_in_capital` 缺 → 完全排除
      * PER / PBR / yield 個別缺值時只影響對應指標的加總，個股仍計入其他指標
    """
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否有可用資料；false 表示回溯範圍內無交易日資料或上游失敗。")
    date: str = Field(..., description="查詢日（`YYYY-MM-DD`）。")
    data_date: Optional[str] = Field(None, description="實際資料交易日（`YYYY-MM-DD`）；查詢日為非交易日時早於 `date`，無資料時為 null。")
    reason: Optional[str] = Field(None, description="`found=false` 時的原因：`no_market_data` / `upstream_error`。")
    market_scope: str = Field(..., description="市場範圍描述（本 endpoint 僅上市；上櫃須另接資料源）。")
    calculation_method: str = Field(..., description="計算方法與股數來源：`estimated_market_cap_weighted (shares = TWSE MI_QFIIS issued shares on data_date; fallback paid_in_capital / 10)`。")
    source: str = Field(..., description="資料來源註記。")
    summary: Optional[MarketValuationSummary] = Field(None, description="全市場彙總結果；查無資料時為 null（配合 HTTP 404）。")


class CompanyValuationResponse(BaseModel):
    """`GET /api/company-valuation` 回應（單一上市公司於指定交易日的估值明細）。

    * 上游：同 `/api/market-valuation-summary` （TWSE `BWIBBU_d`）
    * 資料起始日：2005-09-02（民國 94/9/2）。早於此日期回 400。
    * 每日收盤後更新；非交易日 / 當日尚未收盤 → 回溯最近交易日（最多 14 天），以 `data_date` 標示。
      回溯範圍內都無資料 → 404 (`reason="no_market_data"`)；上游失敗 → 502 (`reason="upstream_error"`)。
    * 股票代號不在當日 payload → 404 (`found=false`, `reason="stock_id_not_listed"`)。
    * 缺 close / paid_in_capital → 404 (`found=false`, `reason ∈ {"no_price", "no_shares"}`)。
    * 磁碟 cache 與 `/api/market-valuation-summary` 共用（`/tmp/valuation_cache/twse/{YYYYMMDD}.json.gz`）；同日 by-company + by-market 只會打上游一次。
    * 每股資料來源與反推公式與 `/api/market-valuation-summary` 完全相同，
      因此 `constituent` 內的 EPS / BVPS / DPS / market_cap 與全市場 endpoint 的
      `sample_constituents` 對應項目一致（不會出現「同一天同一檔的兩個 endpoint 數字不對」的情況）。
    """
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否找到該股於指定日（或之前最近交易日）的完整資料。false 表示無交易日資料 / 上游失敗 / 未上市 / 缺 close / 缺 shares。")
    date: str = Field(..., description="查詢日（`YYYY-MM-DD`）。")
    data_date: Optional[str] = Field(None, description="實際資料交易日（`YYYY-MM-DD`）；查詢日為非交易日時早於 `date`，無資料時為 null。")
    stock_id: str = Field(..., description="查詢的股票代號（trim 後）。")
    reason: Optional[str] = Field(
        None,
        description=(
            "當 `found=false` 時的原因："
            "`no_market_data`（回溯範圍內無交易日資料）/ "
            "`upstream_error`（TWSE 上游失敗）/ "
            "`stock_id_not_listed`（代號不在當日 payload 中）/ "
            "`no_price` / `no_shares`（該股當日缺對應欄位）。"
        ),
    )
    calculation_method: str = Field(..., description="計算方法標記，與 `/api/market-valuation-summary` 一致。")
    source: str = Field(..., description="資料來源註記。")
    constituent: Optional[CompanyValuationConstituent] = Field(
        None,
        description="單一公司單股明細（與 `/api/market-valuation-summary` 內的 `sample_constituents` 結構一致）；查無資料時為 null。",
    )


class FinancialAnalysisData(BaseModel):
    """MOPS 財務分析彙整表 (`t51sb02`) 單一公司單一年度資料列。

    上游：`POST https://mops.twse.com.tw/mops/web/t51sb02`
    (application/x-www-form-urlencoded, `year=民國年`, `TYPEK ∈ {sii, otc}`)

    回傳 HTML `<table class="hasBorder">`，本模型逐欄對應該 table 由左至右
    21 個欄位（stock_id / company_name 為字串，其餘為數值，可能為 None）。

    **t51sb02 的比率是公司自行申報、未經查核的值**，原樣回傳。其中 6 個可由會計師
    查核過的年報彙總表重算，放在 `<欄位>_audited`；決策請用 `_audited` 欄（I041、I046）。

    金融 / 保險 / 金控業：流動比率 / 速動比率 / 存貨週轉率 / 平均售貨日數
    等指標不適用，對應欄位為 None。
    """
    model_config = ConfigDict(extra="allow")

    stock_id: str = Field(..., description="公司代號（`t51sb02` 欄位 0）。")
    company_name: Optional[str] = Field(None, description="公司名稱（`t51sb02` 欄位 1）。")
    year: int = Field(..., description="財報年度（西元年，例 `2023`）。內部轉民國年送 MOPS。")
    market: str = Field(..., description="市場別（`sii`=上市 / `otc`=上櫃）。由 endpoint 自動判別，客戶端不需指定。")

    # 財務結構
    debt_ratio: Optional[float] = Field(None, description="負債佔資產比率 %（`t51sb02` 欄位 2）。")
    lt_fund_to_ppe_ratio: Optional[float] = Field(
        None,
        description="長期資金佔不動產廠房設備比率 %（`t51sb02` 欄位 3）。",
    )

    # 償債能力
    current_ratio: Optional[float] = Field(None, description="流動比率 %（`t51sb02` 欄位 4；金融 / 保險 / 金控業不適用）。")
    quick_ratio: Optional[float] = Field(None, description="速動比率 %（`t51sb02` 欄位 5；金融 / 保險 / 金控業不適用）。")
    interest_coverage: Optional[float] = Field(None, description="利息保障倍數（`t51sb02` 欄位 6）。")

    # 經營效率
    ar_turnover: Optional[float] = Field(None, description="應收帳款週轉率（次；`t51sb02` 欄位 7）。")
    avg_collection_days: Optional[float] = Field(None, description="平均收現日數（天；`t51sb02` 欄位 8）。")
    inventory_turnover: Optional[float] = Field(None, description="存貨週轉率（次；`t51sb02` 欄位 9；金融 / 保險 / 金控業不適用）。")
    avg_sales_days: Optional[float] = Field(None, description="平均售貨日數（天；`t51sb02` 欄位 10；金融 / 保險 / 金控業不適用）。")
    fixed_asset_turnover: Optional[float] = Field(None, description="固定資產週轉率（次；`t51sb02` 欄位 11；亦稱不動產、廠房及設備週轉率）。")
    total_asset_turnover: Optional[float] = Field(None, description="總資產週轉率（次；`t51sb02` 欄位 12）。")

    # 獲利能力
    roa: Optional[float] = Field(None, description="總資產報酬率 ROA %（`t51sb02` 欄位 13；公司自填、未經查核）。")
    roe: Optional[float] = Field(None, description="權益報酬率 ROE %（`t51sb02` 欄位 14；公司自填、未經查核，可能用母公司口徑；查核值見 `roe_audited`）。")
    pretax_profit_to_capital_ratio: Optional[float] = Field(
        None,
        description="稅前純益佔實收資本比率 %（`t51sb02` 欄位 15）。",
    )
    net_profit_margin: Optional[float] = Field(None, description="純益率（稅後）%（`t51sb02` 欄位 16；公司自填、未經查核；查核值見 `net_profit_margin_audited`）。")
    eps: Optional[float] = Field(None, description="每股盈餘（元；`t51sb02` 欄位 17；公司自填、未經查核，可能是稀釋 EPS、面額換算或填錯；查核的基本 EPS 見 `eps_audited`）。")

    # 現金流量
    cash_flow_ratio: Optional[float] = Field(None, description="現金流量比率 %（`t51sb02` 欄位 18）。")
    cash_flow_adequacy_ratio: Optional[float] = Field(None, description="現金流量允當比率 %（`t51sb02` 欄位 19）。")
    cash_reinvestment_ratio: Optional[float] = Field(None, description="現金再投資比率 %（`t51sb02` 欄位 20）。")

    # 會計師查核過的年報彙總表重算（I041、I046；公式：證券發行人財務報告編製準則，合併口徑）
    debt_ratio_audited: Optional[float] = Field(None, description="負債佔資產比率 %＝負債總額 ÷ 資產總額（t163sb05 年底）。")
    current_ratio_audited: Optional[float] = Field(None, description="流動比率 %＝流動資產 ÷ 流動負債（t163sb05；未分流動／非流動的金融業為 None）。")
    roe_audited: Optional[float] = Field(None, description="權益報酬率 %＝本期淨利 ÷ 平均權益總額（t163sb04；權益取本年與上年年底 t163sb05 平均）。")
    pretax_profit_to_capital_ratio_audited: Optional[float] = Field(None, description="稅前純益佔實收資本比率 %＝稅前淨利 ÷ 股本。")
    net_profit_margin_audited: Optional[float] = Field(None, description="純益率 %＝本期淨利 ÷ 營業收入（只限一般業樣板；金融業為 None）。")
    eps_audited: Optional[float] = Field(None, description="基本每股盈餘（元；t163sb04 綜合損益表 Q4 累計＝全年）。")
    audited_status: Optional[str] = Field(None, description="`ok`＝查核財報有這家公司；`not_filed`＝MOPS 有回應但查核財報沒有這家（尚未申報或樣板不支援），`_audited` 欄為 None。")
    audited_mismatch_fields: list[str] = Field(default_factory=list, description="自填值和查核值差超過捨入的欄位（EPS 差 > 0.005 元；比率差 > max(0.02 個百分點, 查核值的 1%)）。")
    eps_matches_audited: Optional[bool] = Field(None, description="自填 EPS 是否等於查核的基本 EPS；任一邊缺值時為 None。")
    audited_inputs: Optional[dict] = Field(None, description="重算用的查核財報金額（仟元）與基本 EPS，方便追溯。")
    audited_source: Optional[str] = Field(None, description="查核值的來源頁。")


class FinancialAnalysisResponse(BaseModel):
    """`GET /api/v1/fundamentals/financial-analysis` 回應。

    * 上游：MOPS 財務分析彙整表 `t51sb02`（每次 POST 回全市場當年度資料）
    * 資料起始年：民國 101 / 西元 2012（IFRSs 導入首年）。早於此回 400。
    * 磁碟 cache：`~/.cache/twstock_api/mopsov/t51sb02/{market}_{year_tw}.json.gz`
      （key = (market, 民國年)；一年抓一次全上市 / 上櫃 payload，後續同一年
      不同 stock_id 只會打 dict lookup）。
    * 市場自動判別：先試 `sii`（上市），找不到再試 `otc`（上櫃）；客戶端不需
      區分上市 / 上櫃。
    * 官方頁面：https://mops.twse.com.tw/mops/web/t05st22
    """
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否找到該股於指定年度的財務分析資料。false 代表整批 payload 空或該代號不在 sii/otc 兩市場。")
    year: int = Field(..., description="查詢的西元年。")
    stock_id: str = Field(..., description="查詢的股票代號（trim 後）。")
    reason: Optional[str] = Field(
        None,
        description=(
            "當 `found=false` 時的原因：\n"
            "- `no_market_data`：整批市場 payload 為空（上游未申報 / 網路失敗 / 資料未更新）\n"
            "- `stock_id_not_listed`：sii + otc 都找不到該代號"
        ),
    )
    data: Optional[FinancialAnalysisData] = Field(
        None,
        description="單一公司年度財務分析資料（欄位對照 `t51sb02` 21 欄）；查無資料時為 null。",
    )
    source: str = Field(..., description="資料來源註記。")


class MopsQuarterlyFinancialsData(BaseModel):
    """MOPS t163sb06 / t163sb04 單一公司季度資料。"""
    model_config = ConfigDict(extra="allow")

    stock_id: str = Field(..., description="股票代號，來自 MOPS 全市場表格第 1 欄。")
    company_name: Optional[str] = Field(None, description="公司名稱，來自 MOPS 全市場表格第 2 欄。")
    revenue_millions: Optional[float] = Field(None, description="營業收入，單位為新台幣百萬元；MOPS t163sb06。")
    gross_margin_pct: Optional[float] = Field(None, description="毛利率（%）；MOPS t163sb06。")
    operating_margin_pct: Optional[float] = Field(None, description="營業利益率（%）；MOPS t163sb06。")
    pretax_margin_pct: Optional[float] = Field(None, description="稅前純益率（%）；MOPS t163sb06。")
    net_margin_pct: Optional[float] = Field(None, description="稅後純益率（%）；MOPS t163sb06。")
    eps: Optional[float] = Field(None, description="基本每股盈餘，單位為新台幣元；MOPS t163sb04 最後一欄。")


class MopsQuarterlyFinancialsResponse(BaseModel):
    """`GET /api/company/{stock_id}/quarterly-financials` 回應。"""
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否找到該股票的季度資料。")
    stock_id: str = Field(..., description="查詢股票代號。")
    company_name: Optional[str] = Field(None, description="MOPS 公司名稱。")
    market: Optional[str] = Field(None, description="`sii`（上市）或 `otc`（上櫃）。")
    as_of: str = Field(..., description="查詢基準日（point-in-time：只回此日已公開的季度）；不代表實際財報日期。")
    data_date: Optional[str] = Field(None, description="實際回傳季度結束日。")
    available_date: Optional[str] = Field(
        None, description="該季財報的法定公告期限（Q1 5/15、Q2 8/14（金融業 8/31）、Q3 11/14、Q4 隔年 3/31），一定 ≤ as_of。")
    fiscal_year: Optional[int] = Field(None, description="財報西元年度。")
    quarter: Optional[int] = Field(None, description="財報季度，1 至 4。")
    data: Optional[MopsQuarterlyFinancialsData] = Field(
        None, description="**單季**營收、營益率與 EPS（Q2–Q4 由年初至今累計值減去前一季累計值換算；前一季缺資料時對應欄位為 null）。"
                          "金融業不在 t163sb06，只有 `eps`。")
    data_ytd: Optional[MopsQuarterlyFinancialsData] = Field(
        None, description="MOPS 原始的**年初至今累計**值（Q1 = 1–3 月、Q2 = 1–6 月 …、Q4 = 全年）。")
    source: str = Field(..., description="MOPS 官方來源註記與實際使用的 endpoint。")


# =====================================================================
# TAIFEX 臺股期貨 / 臺指選擇權每日市場摘要（GET /api/market-derivatives-summary）
# =====================================================================

_TAIFEX_DL = "臺灣期貨交易所（TAIFEX）網站下載的 `{path}` 欄位定義（實際取得管道見 `sources`）"


class TaifexAfterHoursSession(BaseModel):
    """近月 TX 的盤後交易時段（前一交易日 15:00 至當日 05:00，TAIFEX 歸入當日；2017-05-15 起）。"""
    model_config = ConfigDict(extra="allow")

    open: Optional[float] = Field(None, description="盤後開盤價（指數點）；futDataDown `交易時段=盤後` 的 `開盤價`。")
    high: Optional[float] = Field(None, description="盤後最高價；`最高價`。")
    low: Optional[float] = Field(None, description="盤後最低價；`最低價`。")
    close: Optional[float] = Field(None, description="盤後收盤價；`收盤價`。")
    volume: Optional[int] = Field(None, description="盤後成交量（口）；`成交量`。")


class TaifexFuturesSummary(BaseModel):
    """臺股期貨（TX）當日摘要。"""
    model_config = ConfigDict(extra="allow")

    commodity: str = Field("TX", description="期貨契約代碼：臺股期貨 TX。")
    contract_month: str = Field(..., description=(
        "近月契約月份（`YYYYMM`）：一般交易時段中最近的單月契約（排除價差 `YYYYMM/YYYYMM` 與週契約）。"
        "到期日（第三個星期三）當天仍是到期的那個月份。" + _TAIFEX_DL.format(path="futDataDown") + "，`commodity_id=TX`。"))
    open: Optional[float] = Field(None, description="近月一般時段開盤價（指數點）；`-` 轉為 null。")
    high: Optional[float] = Field(None, description="近月一般時段最高價。")
    low: Optional[float] = Field(None, description="近月一般時段最低價。")
    close: Optional[float] = Field(None, description="近月一般時段收盤價。")
    change: Optional[float] = Field(None, description="近月漲跌（點），相對前一交易日結算價；1998–2001 年部分日期 TAIFEX 填 `-`（null）。")
    settlement_price: Optional[float] = Field(None, description="近月當日結算價。最後結算日 TAIFEX 不給到期契約的當日結算價（寫 0，2008-12 起），回 null（I052）；最後結算價另外公布。")
    volume: Optional[int] = Field(None, description="近月一般時段成交量（口）。")
    open_interest: Optional[int] = Field(None, description="近月未沖銷契約數（口）。")
    after_hours: Optional[TaifexAfterHoursSession] = Field(None, description="近月盤後時段；2017-05-15 前沒有盤後交易，為 null。")
    regular_volume: int = Field(..., description="所有單月 TX 契約一般時段成交量合計（口）。")
    after_hours_volume: int = Field(..., description="所有單月 TX 契約盤後時段成交量合計（口）。")
    total_volume: int = Field(..., description="`regular_volume + after_hours_volume`（不含價差委託列）。")
    total_open_interest: int = Field(..., description="所有單月 TX 契約未沖銷契約數合計（口）＝全市場 TX 未平倉量。")
    contract_months: int = Field(..., description="當日一般時段有列的單月契約數。")


class TaifexOptionsSummary(BaseModel):
    """臺指選擇權（TXO）當日買賣權成交量、未平倉量與 Put/Call 比。"""
    model_config = ConfigDict(extra="allow")

    commodity: str = Field("TXO", description="選擇權契約代碼：臺指選擇權 TXO（含週選）。")
    put_volume: Optional[int] = Field(None, description="賣權成交量（口，含盤後）；TAIFEX 臺指選擇權 Put/Call 比 " + _TAIFEX_DL.format(path="pcRatioDown") + "。")
    call_volume: Optional[int] = Field(None, description="買權成交量（口，含盤後）；pcRatioDown。")
    put_call_volume_ratio_pct: Optional[float] = Field(None, description="TAIFEX 公布的買賣權成交量比率（%）＝賣權 ÷ 買權 × 100。")
    put_open_interest: Optional[int] = Field(None, description="賣權未平倉量（口）；pcRatioDown。")
    call_open_interest: Optional[int] = Field(None, description="買權未平倉量（口）；pcRatioDown。")
    put_call_oi_ratio_pct: Optional[float] = Field(None, description="TAIFEX 公布的買賣權未平倉量比率（%）。")
    quotes_call_volume: Optional[int] = Field(None, description=(
        "由逐履約價行情加總的買權成交量（一般＋盤後）；" + _TAIFEX_DL.format(path="optDataDown") + "，`commodity_id=TXO`。"
        "與 pcRatioDown 是兩張不同的表，可互相驗證。"))
    quotes_put_volume: Optional[int] = Field(None, description="逐履約價加總的賣權成交量（一般＋盤後）。")
    quotes_call_open_interest: Optional[int] = Field(None, description=(
        "逐履約價加總的買權未沖銷契約數（一般時段列），**不含當日最後結算的契約**：TAIFEX Put/Call 比的未平倉量不計"
        "當日到期的契約（結算後未平倉歸零），行情表仍列出結算前的數字。到期判斷只用當日以前的交易日曆（不看次日）。"))
    quotes_put_open_interest: Optional[int] = Field(None, description="逐履約價加總的賣權未沖銷契約數（一般時段列，不含當日到期契約）。")
    quotes_expiring: Optional[list[str]] = Field(None, description=(
        "當日最後結算的到期別代碼：月選 `YYYYMM` 第三個星期三、週選 `YYYYMMWn` 第 n 個星期三、`YYYYMMFn` 第 n 個星期五；"
        "遇休市順延到下一交易日。"))
    quotes_expiring_call_open_interest: Optional[int] = Field(None, description="當日到期契約在行情表列出的買權未沖銷契約數（未計入 `quotes_call_open_interest`）。")
    quotes_expiring_put_open_interest: Optional[int] = Field(None, description="當日到期契約在行情表列出的賣權未沖銷契約數。")
    quotes_regular_rows: Optional[int] = Field(None, description="當日一般時段 TXO 行情列數（履約價 × 買賣權 × 到期別）。")
    quotes_expiries: Optional[int] = Field(None, description="當日掛牌的到期別數（月選＋週選）。")
    pcr_volume: Optional[float] = Field(None, description="本服務由逐履約價行情計算的成交量 PCR＝`quotes_put_volume ÷ quotes_call_volume`（比值，非 %，四捨五入至小數 4 位）。")
    pcr_oi: Optional[float] = Field(None, description="本服務計算的未平倉 PCR＝`quotes_put_open_interest ÷ quotes_call_open_interest`。")


class TaifexInstitutionalFutures(BaseModel):
    """三大法人臺股期貨（TXF）交易與未平倉；futContractsDateDown。"""
    model_config = ConfigDict(extra="allow")

    identity: str = Field(..., description="身份別：`自營商`／`投信`／`外資及陸資`（早年為 `外資`）。")
    identity_en: str = Field(..., description="`dealer`／`investment_trust`／`foreign`。")
    long_trade_volume: Optional[int] = Field(None, description="多方交易口數。")
    short_trade_volume: Optional[int] = Field(None, description="空方交易口數。")
    net_trade_volume: Optional[int] = Field(None, description="多空交易口數淨額（TAIFEX 原值）。")
    long_open_interest: Optional[int] = Field(None, description="多方未平倉口數。")
    short_open_interest: Optional[int] = Field(None, description="空方未平倉口數。")
    net_open_interest: Optional[int] = Field(None, description="多空未平倉口數淨額（TAIFEX 原值；正＝淨多單）。")
    net_open_interest_amount_thousand: Optional[int] = Field(None, description="多空未平倉契約金額淨額（千元）。")


class TaifexInstitutionalOptions(BaseModel):
    """三大法人臺指選擇權買賣權分計；callsAndPutsDateDown。"""
    model_config = ConfigDict(extra="allow")

    call_put: str = Field(..., description="`CALL` 或 `PUT`。")
    identity: str = Field(..., description="身份別。")
    identity_en: str = Field(..., description="`dealer`／`investment_trust`／`foreign`。")
    buy_trade_volume: Optional[int] = Field(None, description="買方交易口數。")
    sell_trade_volume: Optional[int] = Field(None, description="賣方交易口數。")
    net_trade_volume: Optional[int] = Field(None, description="交易口數買賣淨額。")
    buy_open_interest: Optional[int] = Field(None, description="買方未平倉口數。")
    sell_open_interest: Optional[int] = Field(None, description="賣方未平倉口數。")
    net_open_interest: Optional[int] = Field(None, description="未平倉口數買賣淨額（正＝淨買方）。")
    net_open_interest_amount_thousand: Optional[int] = Field(None, description="未平倉契約金額買賣淨額（千元）。")


class TaifexInstitutional(BaseModel):
    model_config = ConfigDict(extra="allow")

    futures: list[TaifexInstitutionalFutures] = Field(default_factory=list, description=(
        "三大法人臺股期貨；" + _TAIFEX_DL.format(path="futContractsDateDown") + "，`commodityId=TXF`。"))
    options: list[TaifexInstitutionalOptions] = Field(default_factory=list, description=(
        "三大法人臺指選擇權買權／賣權；" + _TAIFEX_DL.format(path="callsAndPutsDateDown") + "，`commodityId=TXO`。"))
    futures_by_identity: dict[str, TaifexInstitutionalFutures] = Field(default_factory=dict, description=(
        "同 `futures`，以 `identity_en`（`dealer`／`investment_trust`／`foreign`）為 key，方便直接取值。"))
    options_by_identity: dict[str, dict[str, TaifexInstitutionalOptions]] = Field(default_factory=dict, description=(
        "同 `options`，以 `CALL`／`PUT` → `identity_en` 為 key。"))


class TaifexSources(BaseModel):
    """每張表的取得管道：`taifex_openapi`（期交所 OpenAPI）、`finmind`（FinMind）、`taifex_download`（期交所網站下載）；null＝沒有資料。"""
    model_config = ConfigDict(extra="allow")

    futures: Optional[str] = Field(None, description="TX 行情。")
    options_quotes: Optional[str] = Field(None, description="TXO 逐履約價行情（`quotes_*`、`pcr_volume`、`pcr_oi` 由它計算）。")
    pcr: Optional[str] = Field(None, description="期交所公布的 Put/Call 比（`put_volume`～`put_call_oi_ratio_pct`）；FinMind 沒有這張表。")
    institutional_futures: Optional[str] = Field(None, description="三大法人臺股期貨。")
    institutional_options: Optional[str] = Field(None, description="三大法人臺指選擇權。")


class MarketDerivativesSummaryResponse(BaseModel):
    """`GET /api/market-derivatives-summary` 回應：TX / TXO 單一交易日的市場層級摘要。"""
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否有資料；false 時 endpoint 回 404。")
    date: str = Field(..., description="查詢日（`YYYY-MM-DD`）。")
    data_date: Optional[str] = Field(None, description="實際交易日：查詢日或之前最近、TX 一般時段已有行情的日子（非交易日、當日尚未收盤會回溯）。")
    reason: Optional[str] = Field(None, description="`found=false` 的原因：`no_market_data`。")
    source: str = Field(..., description="資料的公布者；每張表的取得管道見 `sources`。")
    sources: Optional[TaifexSources] = Field(None, description="每張表實際的取得管道。")
    futures: Optional[TaifexFuturesSummary] = Field(None, description="臺股期貨 TX。")
    options: Optional[TaifexOptionsSummary] = Field(None, description="臺指選擇權 TXO；2001-12-24 以前為 null。")
    institutional: Optional[TaifexInstitutional] = Field(None, description="三大法人期貨／選擇權；`institutional_status != ok` 時為 null。")
    institutional_status: Optional[str] = Field(None, description=(
        "`ok`；`outside_window`：`data_date` 早於 `institutional_window_start`，"
        "沒有免費來源；`missing`：起始日之後，但所有來源都沒有該日資料。"))
    institutional_window_start: Optional[str] = Field(None, description="三大法人可查詢的最早日期，固定是 2018-06-05（FinMind 的第一天）。")
    missing: list[str] = Field(default_factory=list, description="該交易日缺的部分：`pcr`、`options_quotes`、`institutional`。")


class TaiwanVixEstimateTerm(BaseModel):
    """試算值用到的一個 TXO 月契約（計算依據）。"""
    model_config = ConfigDict(extra="allow")

    contract_month: str = Field(..., description="契約月份 `YYYYMM`；不含週契約。")
    final_settlement_date: str = Field(..., description="最後結算日：第三個星期三，遇已知假日順延。")
    days: int = Field(..., description="`data_date` 到最後結算日的日曆天數。")
    schedule_checked: bool = Field(..., description="結算日是否已用休市日曆核對（到 2027-12）；false＝只用第三個星期三推算。")
    strikes: Optional[int] = Field(None, description="算進變異數的履約價數。")
    forward: Optional[float] = Field(None, description="遠期價格 F（點）。")
    forward_source: Optional[str] = Field(None, description=(
        "F 的來源：`tx_close` 同月臺股期貨一般時段收盤價；`put_call_parity` 期貨當天沒有成交，由買賣權平價推算；"
        "`put_call_parity_futures_out_of_line` 期貨和平價推算值差超過 1%（漲跌停），改用平價。"))
    edge_ratio: Optional[float] = Field(None, description=(
        "履約價涵蓋程度：最外側價外選擇權價格 ÷ 價平價格。越接近 0 越完整；急漲急跌後掛牌履約價不夠，值會變大、試算值偏低。"))
    volatility: Optional[float] = Field(None, description="這個月份的年化波動率（%），試算值。")


class TaiwanVixEstimateResponse(BaseModel):
    """`GET /api/taiwan-vix-estimate` 回應：臺指 VIX **試算值，非期交所官方 TAIWAN VIX**。"""
    model_config = ConfigDict(extra="allow")

    found: bool = Field(..., description="是否有交易日；false 時 endpoint 回 404。")
    date: str = Field(..., description="查詢日（`YYYY-MM-DD`）。")
    data_date: str = Field(..., description="實際交易日。")
    available_date: str = Field(..., description="可得日：`data_date` 的次一日曆日。結算價收盤後才公布，沒有確切公布時刻，保守認定。")
    is_official: bool = Field(..., description="固定為 false：這是本服務的試算值，不是期交所公布值。")
    method: str = Field(..., description="算法簡述。")
    price_basis: str = Field(..., description="選擇權價格：`daily_settlement` 每日結算價（官方用 13:45 買賣報價中價）。")
    rate: float = Field(..., description="固定的無風險年利率；官方用 TAIBOR 內插。變動 1 個百分點，結果約變 0.1%。")
    vix_estimate: Optional[float] = Field(None, description="試算值（年化 %，30 天）；算不出來為 null，原因在 `reason`，不補 0、不沿用前一天。")
    reason: Optional[str] = Field(None, description="算不出來的原因；有值時 `vix_estimate` 為 null。")
    strikes_truncated: Optional[bool] = Field(None, description=(
        "true＝有月份的 `edge_ratio` 超過 0.25，掛牌履約價不夠，試算值比完整履約價算出的低約一成以上；官方指數用同一批掛牌履約價，也有這個問題。"))
    near: Optional[TaiwanVixEstimateTerm] = Field(None, description="近月。到期前兩個交易日起換成下一個月。")
    next: Optional[TaiwanVixEstimateTerm] = Field(None, description="次近月。")
    sources: Optional[dict[str, Optional[str]]] = Field(None, description="`tx`、`txo` 行情的取得管道：`taifex_openapi` 或 `finmind`。")


# ---------- US stocks (Yahoo Finance prices, SEC numbers) ----------
class UsStockExcludedRange(BaseModel):
    """一段沒有收錄的日期（含頭尾）。"""

    first_date: date = Field(..., description="第一天。")
    last_date: date = Field(..., description="最後一天。")


class UsStockCoverage(BaseModel):
    """一個代號的股價涵蓋範圍（一次下載的結果）。"""

    symbol: str = Field(..., description="美股代號。")
    obtained_date: date = Field(..., description="取得日（台北）。")
    name: str | None = Field(None, description="上游的名稱。")
    instrument_type: str | None = Field(None, description="`EQUITY` 或 `ETF`。")
    exchange: str | None = Field(None, description="交易所。")
    first_date: date = Field(..., description="第一個交易日。")
    last_date: date = Field(..., description="最後一個交易日。")
    day_count: int = Field(..., description="有價格的交易日數。")
    price_check_failed_days: int = Field(..., description="無法還原實際成交價的天數。")
    status: Literal["ok", "short_history"] = Field(..., description="`short_history`：不到 60 天，通常是下市後上游移除了歷史。")
    incomplete_days: list[date] = Field(..., description="上游有這一天但缺價格，沒有收錄。")
    excluded_ranges: list[UsStockExcludedRange] = Field(..., description="上游填了價格、但連續 20 天以上沒有任何成交的區間，沒有收錄。跨過這種區間的報酬是整段期間的，不是單日的。")
    unclassified_events: list[date] = Field(..., description="還沒分類的分割事件；之後的估值留空，要在 `app/us_price_events.csv` 補上。")


class UsStockBar(BaseModel):
    """一個交易日。`open`…`close`、`volume`、`dividend` 都是當天實際的數字，沒有還原。"""

    symbol: str = Field(..., description="美股代號。")
    trade_date: date = Field(..., description="交易日（美東）。")
    open: float = Field(..., description="開盤價：當天實際成交價，美元。")
    high: float = Field(..., description="最高價，同上。")
    low: float = Field(..., description="最低價，同上。")
    close: float = Field(..., description="收盤價，同上。")
    volume: int = Field(..., description="成交股數（當天的股數）。早年有些日子是 0。")
    dividend: float | None = Field(None, description="除息日當天的每股分派（當天的股數基準，美元）。`event_kind = spin_off` 而且有值時，是分給股東的股票價值，不是現金。分拆以前的金額有最多約 0.5% 的進位誤差。")
    split_ratio: float | None = Field(None, description="除權日的價格調整比率：分割、股票股利、分拆。10 代表一拆十。")
    event_kind: Literal["share_split", "stock_dividend", "spin_off", "recapitalization", "different_security", "unclassified",
                        "special_dividend", "doubtful_dividend", "corrected_dividend"] | None = Field(
        None, description="事件種類。`spin_off` 是分拆或分派股票，只調整價格，股數不變；`doubtful_dividend` 是上游的股利看來有誤，正確金額不明；`corrected_dividend` 是上游的金額有誤或漏列，`dividend` 已改成公司申報或公布的金額。")
    share_ratio: float | None = Field(None, description="一股變成幾股；分拆是 1。空白代表不是單純的比率或還沒分類。")
    split_factor: float = Field(..., description="從第一個交易日累乘到當天的 `split_ratio`。`close × split_factor` 可跨日比較。只含當天以前的事件。")
    total_return_factor: float = Field(..., description="同上，再加上股利再投入。兩天的 `close × total_return_factor` 相除就是含息報酬。")
    return_status: Literal["ok", "value_missing", "dividend_doubtful", "unclassified"] = Field(
        ..., description="當天的報酬能不能用。`value_missing`：分拆的價值不明，跌幅不是真的虧損，沒有估計；`dividend_doubtful`：上游的股利可疑，沒有計入；`unclassified`：事件還沒分類。期間含有不是 `ok` 的日子，兩種還原價的報酬都不可用。")
    price_check: Literal["cents", "not_testable", "failed"] = Field(
        ..., description="還原是否可靠：`cents` 還原後是整數美分；`not_testable` 2001-04-10 以前或天數太少；`failed` 有未知的調整，價格水準不可用。")
    change_type: Literal["first", "revised"] = Field(..., description="`revised`：上游後來更正，從取得日起算。")
    available_date: date = Field(..., description="台灣可以使用的第一天：美股收盤是台灣隔天凌晨。")
    available_basis: Literal["us_close", "obtained"] = Field(..., description="`us_close` 交易日的隔天；`obtained` 更正的版本，取得日。")
    obtained_date: date = Field(..., description="本系統取得日。")


class UsStockAdjustedBar(UsStockBar):
    split_adjusted_close: float = Field(..., description="以 `data_date` 為基準的分割調整收盤價，只用到 `as_of` 已知的事件。不是當時的成交價。")
    total_return_close: float = Field(..., description="同上，再還原股利。不是當時的成交價。")


class UsStockPricesResponse(BaseModel):
    """`GET /api/us-stock/companies/{symbol}/prices` 回應。"""

    symbol: str = Field(..., description="美股代號。")
    as_of: date = Field(..., description="查詢日（台北）。")
    data_date: date = Field(..., description="`as_of` 當天可得的最後一個交易日（美東）。")
    count: int = Field(..., description="筆數。")
    coverage: UsStockCoverage = Field(..., description="涵蓋範圍（最近一次下載）。")
    items: list[UsStockAdjustedBar] = Field(..., description="由新到舊。")
    source: str = Field(..., description="資料來源與使用限制。")


class UsStockUpdate(BaseModel):
    symbol: str = Field(..., description="美股代號。")
    obtained_date: date = Field(..., description="取得日（台北）。")


class UsStockUpdateListResponse(BaseModel):
    """`GET /api/us-stock/updates` 回應。"""

    count: int = Field(..., description="筆數。")
    updates: list[UsStockUpdate] = Field(..., description="哪個代號在哪一天取得了新內容。")
    symbols_in_scope: int = Field(..., description="清單的代號數。")
    not_downloaded: list[str] = Field(..., description="清單裡還沒下載的代號。")


class UsStockUpdatePricesResponse(BaseModel):
    """`GET /api/us-stock/updates/{symbol}/prices` 回應。"""

    symbol: str = Field(..., description="美股代號。")
    obtained_date: date = Field(..., description="取得日。")
    count: int = Field(..., description="筆數。")
    coverage: list[UsStockCoverage] = Field(..., description="這次下載後的涵蓋範圍，固定一筆。")
    items: list[UsStockBar] = Field(..., description="這次新增或更正的交易日。")
    source: str = Field(..., description="資料來源與使用限制。")


class UsHistoryBar(BaseModel):
    """一家公司的一個交易日。`open`…`close` 是當天實際成交價，沒有還原。`change_type` 是 `removed` 時，除了代號與日期都是空的。"""

    security_id: str = Field(..., description="證券：第一個代號加第一個交易日，例 `FB-20180102`。改名後不變；代號換給別家公司時不同。")
    trade_date: date = Field(..., description="交易日（美東）。")
    symbol: str = Field(..., description="當天使用的代號。")
    open: float | None = Field(None, description="開盤價，美元。")
    high: float | None = Field(None, description="最高價。")
    low: float | None = Field(None, description="最低價。上游是 0 時留空。")
    close: float | None = Field(None, description="收盤價。")
    volume: int | None = Field(None, description="成交股數。上游的成交量和 `us_stock_daily` 常有幾個百分點的差異。")
    dividend: float | None = Field(None, description="除息日當天的每股股利（當天的股數基準，美元）。有修正時是修正後的值，因子用的也是它。")
    dividend_listed: float | None = Field(None, description="上游原本列的金額。和 `dividend` 不同時，原因看 `dividend_basis`。")
    dividend_basis: Literal[tuple(US_HISTORY_DIVIDEND_BASES)] | None = Field(
        None, description="`dividend` 的依據。`listed`：只有上游這一個來源，**沒有核對過**；`confirmed`：和 `us_stock_daily` 一致；`second_source`：上游漏列、金額或日期不同，改用 `us_stock_daily`；"
                          "`split_basis`：上游用了分割另一邊的股數基準，已換回當天的基準；`duplicate`：同一筆股利 12 天內列了兩次，這天不算；`not_paid`：`us_stock_daily` 這天沒有股利，不算。")
    split_ratio: float | None = Field(None, description="分割比率，10 代表一拆十。放在價格實際反映的那一天。")
    event_kind: Literal["share_split", "spin_off", "different_security"] | None = Field(None, description="事件種類。`different_security`：同一個代號在這天換成另一種股份。")
    split_factor: float | None = Field(None, description="從第一個交易日累乘到當天的 `split_ratio`，定義同 `us_stock_daily`。")
    total_return_factor: float | None = Field(None, description="同上，再加上股利再投入。兩天的 `close × total_return_factor` 相除就是含息報酬。")
    return_status: Literal["ok", "value_missing", "dividend_gap", "dividend_doubtful", "unclassified"] | None = Field(
        None, description="當天的報酬能不能用。`value_missing`：分拆的價值不明；`dividend_gap`：固定配息、但沒有第二個來源可以核對的公司，這天前後 10 個交易日內應該有一筆股利但上游沒有（日期是推估的，沒有補值；事後才看得出來）；"
                         "`dividend_doubtful`：股利大於股價，金額照列但沒有計入因子；`unclassified`：換成另一種股份，前後不可比較。")
    price_check: Literal["ok", "stale_close", "bad_range"] | None = Field(
        None, description="`stale_close`：上游把前一天的收盤價當成今天的，收盤價不可用；`bad_range`：開盤或收盤超出最高最低價，或最低價不到開收盤的一半、最高價超過開收盤的兩倍，最高最低價不可用。")
    days_since_previous: int | None = Field(None, description="距離前一筆價格幾個交易日。大於 1 代表中間缺資料，這天的報酬是好幾天的。")
    change_type: Literal["first", "revised", "removed"] = Field(..., description="`revised`：後來更正；`removed`：這天的價格後來從來源移除，沒有值。兩者都從取得日起算。")
    available_date: date = Field(..., description="台灣可以使用的第一天：交易日的隔天，同 `us_stock_daily`。")
    available_basis: Literal["us_close", "obtained"] = Field(..., description="`us_close` 交易日的隔天；`obtained` 更正或移除的版本，取得日。")
    obtained_date: date = Field(..., description="本系統取得日。")


class UsHistoryAdjustedBar(UsHistoryBar):
    split_adjusted_close: float = Field(..., description="以 `data_date` 為基準的分割調整收盤價，只用到 `as_of` 已知的事件。")
    total_return_close: float = Field(..., description="同上，再還原股利。")


class UsHistorySecurity(BaseModel):
    """一家公司的價格範圍，以及為什麼停止。整列都是取得日才知道的事，不可用在回測的決策。"""

    security_id: str = Field(..., description="證券。")
    obtained_date: date = Field(..., description="本系統取得日。")
    name: str | None = Field(None, description="公司名稱。")
    symbols: list[str] = Field(..., description="用過的代號，由舊到新。")
    sp500_member: bool = Field(..., description="1996 年以後是否曾是 S&P 500 成分股。")
    first_date: date = Field(..., description="第一筆價格。")
    last_date: date = Field(..., description="最後一筆價格。")
    day_count: int = Field(..., description="有價格的交易日數。")
    end_status: Literal[tuple(US_HISTORY_END_STATUSES)] = Field(
        ..., description="`trading`：到檔案結束都有價格；`acquired` 被併購或下市；`bankruptcy` 破產或被接管；`symbol_changed` 改用我們沒有收錄的代號；`ended_unknown`：價格停止但原因不明，可能是資料缺漏；`removed`：重新建立後不再有這個證券（例如併入另一個 `security_id`）。")
    last_trade_date: date | None = Field(None, description="公告或交易所證實的最後交易日。空白代表沒有逐日查證。晚於 `last_date` 代表上游缺最後幾天；早於代表最後幾筆不是交易所的成交。")
    end_index_date: date | None = Field(None, description="因為這件事從 S&P 500 移除的日子。")
    end_source: str | None = Field(None, description="原因的來源網址。")
    missing_days: list[date] = Field(..., description="第一筆到最後一筆之間缺少的交易日。")
    stale_close_days: int = Field(..., description="收盤價是前一天的天數。")
    dividend_gap_days: list[date] = Field(..., description="推估漏了股利的日子。")
    dividends_checked_after: date | None = Field(None, description="股利從這天之後（不含）到 `dividends_checked_until` 都和 `us_stock_daily` 核對過。空白代表這家公司的股利沒有第二個來源，已下市的公司大多如此。")
    dividends_checked_until: date | None = Field(None, description="核對到這天（含）。")
    rejected_splits: list[date] = Field(..., description="上游列出、但價格沒有反映的分割，沒有採用。")


class UsHistoryPricesResponse(BaseModel):
    """`GET /api/us-history/securities/{symbol}/prices` 回應。"""

    security_id: str = Field(..., description="證券。")
    symbol: str = Field(..., description="`data_date` 當天的代號。")
    as_of: date = Field(..., description="查詢日（台北）。")
    data_date: date = Field(..., description="`as_of` 當天可得的最後一個交易日。公司下市後會停在最後一筆。")
    count: int = Field(..., description="筆數。")
    items: list[UsHistoryAdjustedBar] = Field(..., description="由新到舊。")
    source: str = Field(..., description="資料來源與授權。")


class Sp500Member(BaseModel):
    """當天的一檔成分股。"""

    symbol: str = Field(..., description="成分股清單上的代號。")
    company: str = Field(..., description="公司名稱。")
    start_date: date = Field(..., description="這段期間的生效日。1996-01-02 是清單的起點。")
    security_id: str | None = Field(None, description="對應的證券。空白代表沒有它的價格。")
    price: UsHistoryBar | None = Field(None, description="`as_of` 當天可得的最後一筆價格；超過十天以前的不列。")


class Sp500Response(BaseModel):
    """`GET /api/us-history/sp500` 回應。"""

    as_of: date = Field(..., description="查詢日（台北）。")
    count: int = Field(..., description="成分股數（約 500 檔，同一家公司可以有兩種股份）。")
    with_price: int = Field(..., description="有價格的檔數。")
    items: list[Sp500Member] = Field(..., description="成分股。")
    source: str = Field(..., description="資料來源與授權。")


class Sp500Membership(BaseModel):
    """一檔成分股的一段期間，生效日當天算在內，`end_date` 當天已不是成分股。"""

    symbol: str = Field(..., description="代號。改名時前一段結束、後一段開始。")
    company: str = Field(..., description="公司名稱。")
    start_date: date = Field(..., description="生效日。")
    end_date: date | None = Field(None, description="移除的生效日；空白代表仍是成分股。這天以前還不知道。")
    security_id: str | None = Field(None, description="對應 `us_history_daily` 的證券。空白代表沒有價格。")
    price_days: int = Field(..., description="這段期間有價格的天數（只收 2018 年以後）。")
    available_date: date = Field(..., description="等於 `start_date`。實際公告通常早幾天，來源沒有全部列出公告日。")


class Sp500Change(BaseModel):
    """一次加入或移除。"""

    change_date: date = Field(..., description="生效日。")
    action: Literal["add", "remove"] = Field(..., description="加入或移除。")
    symbol: str = Field(..., description="代號。")
    company: str = Field(..., description="公司名稱。")
    reason: str = Field(..., description="原因：`acquired`、`bankruptcy`、`rename`、`replacement`、`market cap`、`spin-off`、`domicile`。")
    related_symbol: str | None = Field(None, description="同一次異動的另一檔，或改名前後的代號。")
    note: str | None = Field(None, description="說明。")
    source_url: str | None = Field(None, description="公告的網址；較早的多半沒有。")
    available_date: date = Field(..., description="等於 `change_date`。")


class UsHistoryUpdate(BaseModel):
    security_id: str = Field(..., description="證券。")
    obtained_date: date = Field(..., description="取得日（台北）。")


class Sp500Update(BaseModel):
    obtained_date: date = Field(..., description="取得日（台北）。")


class UsHistoryUpdateListResponse(BaseModel):
    """`GET /api/us-history/updates` 回應。"""

    count: int = Field(..., description="股價更新的筆數。")
    updates: list[UsHistoryUpdate] = Field(..., description="哪家公司在哪一天有新內容。")
    sp500_updates: list[Sp500Update] = Field(..., description="成分股清單在哪一天有新內容。")
    source: str = Field(..., description="資料來源與授權。")


class UsHistoryUpdatePricesResponse(BaseModel):
    """`GET /api/us-history/updates/{security_id}/prices` 回應。"""

    security_id: str = Field(..., description="證券。")
    obtained_date: date = Field(..., description="取得日。")
    count: int = Field(..., description="筆數。")
    coverage: list[UsHistorySecurity] = Field(..., description="涵蓋範圍，固定一筆。")
    items: list[UsHistoryBar] = Field(..., description="這次新增或更正的交易日。")
    source: str = Field(..., description="資料來源與授權。")


class Sp500UpdateResponse(BaseModel):
    """`GET /api/us-history/sp500/updates/{obtained_date}` 回應。"""

    obtained_date: date = Field(..., description="取得日。")
    membership: list[Sp500Membership] = Field(..., description="1996 年起的全部期間。")
    changes: list[Sp500Change] = Field(..., description="1996 年起的全部異動。")
    source: str = Field(..., description="資料來源與授權。")


UsValuationStatus = Literal[tuple(US_VALUATION_STATUSES)]


class UsValuationDay(BaseModel):
    """一個交易日的估值。算不出來的倍數是空的，原因在對應的 `*_status`。"""

    symbol: str = Field(..., description="美股代號。")
    trade_date: date = Field(..., description="交易日（美東）。")
    basis_date: date = Field(..., description="使用的財報依據（`bases[].basis_date`）。")
    report_frequency: Literal["quarterly", "annual"] = Field(
        ..., description="`quarterly` 近四季；`annual` 只有年報的外國公司，用最近一份年報，財報最舊可能超過一年，不要和近四季的倍數直接比較。")
    fx_date: date | None = Field(None, description="匯率的日期；財報是美元時空白。")
    fx_rate: float | None = Field(None, description="一美元等於多少財報幣別（聯準會 H.10，當天已公布的最新一筆）；財報是美元時空白。")
    shares: int | None = Field(None, description="換算到當天分割基準的流通股數（全部股別）；ADR 是換算成 ADR 的單位數。")
    shares_source: Literal["cover", "balance_sheet", "basic_average", "diluted_average"] | None = Field(
        None, description="`cover` 申報封面的流通股數（分股別列出時是加總）；`balance_sheet` 資產負債表的流通股數；"
                          "`basic_average` 前兩者沒有或不可信，改用基本平均股數；`diluted_average` 連基本平均也沒有，用稀釋平均股數（略高）。")
    market_cap: int | None = Field(None, description="市值（美元）：當天實際收盤價 × `shares`。")
    pe_ttm: float | None = Field(None, description="本益比：股價 ÷ 近四季稀釋 EPS，以股價 × 稀釋平均股數 ÷ 歸屬母公司淨利計算，和市值的股數不同。虧損時空白。")
    pb: float | None = Field(None, description="股價淨值比：市值（換成財報幣別）÷ 歸屬母公司權益。")
    ps_ttm: float | None = Field(None, description="股價營收比：市值（換成財報幣別）÷ 近四季營收。")
    market_cap_status: UsValuationStatus = Field(..., description="市值的狀態；`ok` 以外都是空白的原因。")
    pe_status: UsValuationStatus = Field(..., description="本益比的狀態。")
    pb_status: UsValuationStatus = Field(..., description="股價淨值比的狀態。")
    ps_status: UsValuationStatus = Field(..., description="股價營收比的狀態。")
    change_type: Literal["first", "revised"] = Field(..., description="`revised`：之後補到財報或更正，從取得日起算。")
    available_date: date = Field(..., description="台灣可以使用的第一天。")
    available_basis: Literal["us_close", "obtained"] = Field(..., description="同股價。")
    obtained_date: date = Field(..., description="本系統計算的日子。")


class UsValuationBasis(BaseModel):
    """某一天起使用的財報數字：當天已公開的版本，不含之後的重編。"""

    symbol: str = Field(..., description="美股代號。")
    basis_date: date = Field(..., description="從這個交易日起使用（該申報的台北可得日）。")
    report_frequency: Literal["quarterly", "annual"] = Field(..., description="`annual`：只有年報的外國公司，以下都是最近一份年報的數字。")
    currency: str = Field(..., description="淨利、營收、權益的幣別（`USD`、`TWD`、`EUR`、`CNY` 等）。")
    shares_per_unit: float = Field(..., description="一個上市單位等於幾股普通股；ADR 以外是 1。`outstanding_shares`、`diluted_shares` 已經除過。")
    period_end: date | None = Field(None, description="近四季（或年報）的期末日。")
    net_income_ttm: float | None = Field(None, description="近四季歸屬母公司淨利（`currency`）。")
    net_income_method: Literal["annual", "quarters", "year_to_date"] | None = Field(
        None, description="`annual` 年報數字；`quarters` 連續四季相加；`year_to_date` 去年全年＋今年累計－去年同期累計。")
    net_income_basis: Literal["net_income", "eps_x_shares"] | None = Field(
        None, description="`eps_x_shares`：公司沒有申報歸屬母公司淨利，用同一份申報的稀釋 EPS × 稀釋股數。")
    revenue_ttm: float | None = Field(None, description="近四季營收（`currency`）。")
    revenue_method: Literal["annual", "quarters", "year_to_date"] | None = Field(None, description="同 `net_income_method`。")
    equity: float | None = Field(None, description="歸屬母公司權益（`currency`）。")
    equity_date: date | None = Field(None, description="權益的日期。")
    equity_basis: Literal["parent", "from_total"] | None = Field(
        None, description="`from_total`：公司只申報權益總額，扣掉同日少數股權；整份申報沒有少數股權時就是總額。")
    outstanding_shares: float | None = Field(None, description="市值用的股數，還沒換算分割；連基本平均股數都沒有時空白。")
    outstanding_date: date | None = Field(None, description="股數的計算日；`basic_average` 是平均期間的第一天。")
    outstanding_source: Literal["cover", "balance_sheet", "basic_average"] | None = Field(None, description="同 `shares_source`。")
    outstanding_filing_date: date | None = Field(None, description="該股數的申報日；之後生效的分割才需要換算。")
    outstanding_to_basic: float | None = Field(None, description="流通股數 ÷ 同期基本平均股數（沒有就用稀釋的），用來檢查是否只含一種股別或填錯單位；兩者都沒有申報時空白。")
    diluted_shares: float | None = Field(None, description="申報的稀釋加權平均股數，還沒換算分割。")
    diluted_period_start: date | None = Field(None, description="平均期間的第一天。")
    diluted_period_end: date | None = Field(None, description="平均期間的最後一天。年報沒有第四季平均，用第三季的。")
    diluted_filing_date: date | None = Field(None, description="該股數的申報日；之後生效的分割才需要換算。")
    newest_accession: str = Field(..., description="當時最新一份申報的編號。")
    newest_form: str = Field(..., description="該申報的表格。")
    diluted_shares_status: UsValuationStatus = Field(..., description="稀釋股數的狀態。")
    net_income_status: UsValuationStatus = Field(..., description="淨利的狀態。")
    revenue_status: UsValuationStatus = Field(..., description="營收的狀態。")
    equity_status: UsValuationStatus = Field(..., description="權益的狀態。")
    change_type: Literal["first", "revised"] = Field(..., description="同估值。")
    available_date: date = Field(..., description="台灣可得日；`revised` 是取得日。")
    obtained_date: date = Field(..., description="本系統計算的日子。")


class UsValuationResponse(BaseModel):
    """`GET /api/us-stock/companies/{symbol}/valuation` 回應。"""

    symbol: str = Field(..., description="美股代號。")
    as_of: date = Field(..., description="查詢日（台北）。")
    data_date: date = Field(..., description="使用的交易日（美東）。")
    close: float = Field(..., description="當天實際收盤價。")
    item: UsValuationDay = Field(..., description="估值。")
    basis: UsValuationBasis = Field(..., description="使用的財報數字。")
    status_text: dict[str, str] = Field(..., description="四個狀態的中文說明。")
    source: str = Field(..., description="資料來源與使用限制。")


class UsStockUpdateValuationResponse(BaseModel):
    """`GET /api/us-stock/updates/{symbol}/valuation` 回應。"""

    symbol: str = Field(..., description="美股代號。")
    obtained_date: date = Field(..., description="計算日。")
    count: int = Field(..., description="`items` 的筆數。")
    items: list[UsValuationDay] = Field(..., description="這次新增或改變的交易日。")
    bases: list[UsValuationBasis] = Field(..., description="這次新增或改變的財報依據。")
    source: str = Field(..., description="資料來源與使用限制。")


# ---------- US listed securities (SEC) ----------
class UsListedItem(BaseModel):
    """SEC 清單上的一個代號。`ticker`、`cik`、`company_name`、`exchange` 是原始值。"""

    ticker: str = Field(..., description="代號，股別用連字號（`BRK-B`）。")
    cik: int = Field(..., description="SEC 登記人編號（CIK）。")
    company_name: str | None = Field(None, description="SEC 登記的公司名稱。")
    exchange: str | None = Field(None, description="交易所；SEC 沒有填時是 null。")
    security_kind: str | None = Field(None, description="**由代號推論**：`preferred`、`warrant`、`unit`、`right`、`when_issued`、`share_class`；null 是看不出來。")
    kind_basis: str | None = Field(None, description="推論依據：`ticker_suffix`（連字號後面）或 `nasdaq_fifth_letter`（第五個字母，而且同公司有前四碼的代號）。")


class UsListedChange(UsListedItem):
    """一個代號的異動。`removed` 的名稱與交易所是最後一次看到的值。"""

    available_date: date = Field(..., description="看到異動的日期（台北）。前面有漏掉的日子時，實際日期可能更早。")
    change_type: str = Field(..., description="`first`（第一份快照就有）、`added`、`changed`、`removed`（不在清單，不等於下市）。")
    previous_company_name: str | None = Field(None, description="`changed`：原本的名稱。")
    previous_exchange: str | None = Field(None, description="`changed`：原本的交易所。")
    previous_security_kind: str | None = Field(None, description="`changed`：原本推論的種類。同公司多了或少了其他代號時會改變。")
    related_ticker: str | None = Field(None, description="同公司同一天一個代號消失、一個新增時的另一個代號，**推論**為改代號。")


class _UsListedAnswer(BaseModel):
    as_of: date = Field(..., description="查詢日。")
    available_date: date = Field(..., description="使用的快照的取得日，`<= as_of`。")
    list_date: date = Field(..., description="這份內容第一次出現的取得日。")
    days_old: int = Field(..., description="快照比查詢日早幾天。")
    source: str = Field(..., description="資料來源。")


class UsListedResponse(_UsListedAnswer):
    """`GET /api/us-listed/securities` 回應。"""

    count: int = Field(..., description="代號數。")
    items: list[UsListedItem] = Field(..., description="代號清單。")


class UsListedTickerResponse(_UsListedAnswer):
    """`GET /api/us-listed/securities/{ticker}` 回應。"""

    ticker: str = Field(..., description="查詢的代號（SEC 的寫法）。")
    found: bool = Field(..., description="當天是否在清單上。")
    reason: str | None = Field(None, description="`found=false` 的原因：`removed` 快照看過它消失；`never_in_list` 快照裡從來沒有。")
    count: int = Field(..., description="對應的公司數。")
    items: list[UsListedItem] = Field(..., description="對應的公司。")
    history: list[UsListedChange] = Field(..., description="第一份快照之後，到 `as_of` 為止的異動。")


class UsListedCheck(BaseModel):
    """讀到清單的一天。"""

    obtained_date: date = Field(..., description="取得日（台北）。")
    available_date: date = Field(..., description="可用日，等於取得日。SEC 的檔案沒有產生時間。")
    obtained_at: str = Field(..., description="取得時間（台北）。")
    list_date: date = Field(..., description="這份內容第一次出現的取得日。")
    is_new_list: bool = Field(..., description="內容是否和前一次不同。")
    list_sha256: str = Field(..., description="內容的 SHA-256（排序後，和上游的順序無關）。")
    previous_date: date | None = Field(None, description="前一次讀到清單的日期。")
    missed_days: int = Field(..., description="和前一次之間漏掉幾天。")
    ticker_count: int = Field(..., description="代號數。")
    company_count: int = Field(..., description="公司（CIK）數。")
    missing_cik: int = Field(..., description="沒有 CIK 而沒有收錄的列數。")
    missing_ticker: int = Field(..., description="沒有代號而沒有收錄的列數。")
    duplicate_rows: int = Field(..., description="代號與 CIK 都重複而沒有收錄的列數。")
    missing_name: int = Field(..., description="沒有名稱的代號數。")
    missing_exchange: int = Field(..., description="沒有交易所的代號數。")
    exchanges: dict[str, int] = Field(..., description="各交易所的代號數；`none` 是沒有填的。")
    added_count: int = Field(..., description="新增的代號數。")
    changed_count: int = Field(..., description="名稱、交易所或推論的種類改變的代號數。")
    removed_count: int = Field(..., description="消失的代號數。")


class UsListedChecksResponse(BaseModel):
    """`GET /api/us-listed/checks` 回應。"""

    count: int = Field(..., description="天數。")
    checks: list[UsListedCheck] = Field(..., description="由舊到新。")
    source: str = Field(..., description="資料來源。")


class UsListedCheckResponse(UsListedCheck):
    """`GET /api/us-listed/checks/{obtained_date}` 回應。"""

    change_count: int = Field(..., description="`changes` 的列數。")
    changes: list[UsListedChange] = Field(..., description="和前一次相比的異動；第一天是整份清單。")
    source: str = Field(..., description="資料來源。")
