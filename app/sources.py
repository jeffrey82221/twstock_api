"""免費公開資料來源 client。

來源：
- TWSE OpenAPI: 上市公司基本資料 t187ap03_L
- TPEx OpenAPI: 上櫃公司基本資料 mopsfin_t187ap03_O
- FinMind v4: 月營收、季財報、股利政策（免費 300 req/hr，無需 token）
"""
from __future__ import annotations

import asyncio
import contextvars
import html
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Optional

import httpx
from cachetools import TTLCache

from . import mopsov_client, pit
from .errors import UpstreamFetchError

# =====================================================================
# Logging + 來源端錯誤訊號
# =====================================================================
# 統一 logger。uvicorn 預設 INFO、本模組 WARNING 以上會被輸出到 stderr。
logger = logging.getLogger("twstock_api.sources")


@dataclass
class SourceError:
    """代表一次「來源 API 取不到資料」的錯誤狀態。"""
    source: str          # 來源名稱，例 TWSE / TPEx / FinMind / GCIS / MOPS
    url: str             # 出錯的 URL（包含 query）
    status_code: Optional[int]   # HTTP 狀態碼；DNS/timeout/SSL 等本地端錯誤為 None
    message: str         # 原始錯誤 / response 前頭記號
    is_rate_limited: bool = False  # 是否為 429 / 反爬型錯誤

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "url": self.url,
            "status_code": self.status_code,
            "message": self.message,
            "is_rate_limited": self.is_rate_limited,
        }


# 以 ContextVar 儲存本次請求生命週期內「累計到的來源端錯誤」。
# FastAPI 在 async 請求中會為每個 request 独立複製 context，互不干擾。
_request_source_errors: contextvars.ContextVar[Optional[list]] = contextvars.ContextVar(
    "twstock_api_source_errors", default=None
)


def reset_source_errors() -> None:
    """每個 endpoint 進入 service 層時呼叫，清空上一輪的錯誤記錄。"""
    _request_source_errors.set([])


def ensure_source_errors_buffer() -> bool:
    """確保 buffer 存在。回傳是否為本次初始化（True 表示原本是 None、現在創建了）。

    打破嵌套 reset 問題：只有「最外層」進入者創建 buffer，
    內層 query 嵌套時變成「加入現有 buffer」而不是清空重來。
    """
    if _request_source_errors.get() is None:
        _request_source_errors.set([])
        return True
    return False


def get_source_errors() -> list[SourceError]:
    """讀取本次請求期間累計到的來源錯誤。"""
    errs = _request_source_errors.get()
    return list(errs) if errs else []


def source_error_causes(since: int = 0) -> str:
    """本次請求第 `since` 筆之後的來源錯誤，合成一行（給 endpoint 的 detail 用）。"""
    return "; ".join(
        f"{e.source} status={e.status_code}{' (rate limited)' if e.is_rate_limited else ''}: {e.message}"
        for e in get_source_errors()[since:])


def _record_source_error(err: SourceError) -> None:
    """寫入請求級的錯誤並同時 log。若未在 request context下，只 log 不寫入。"""
    log_msg = (
        f"[source-error] source={err.source} status={err.status_code} "
        f"rate_limited={err.is_rate_limited} url={err.url} :: {err.message}"
    )
    if err.is_rate_limited or (err.status_code and err.status_code >= 500):
        logger.error(log_msg)
    else:
        logger.warning(log_msg)
    errs = _request_source_errors.get()
    if errs is not None:
        errs.append(err)


# Total wall-clock budget for one API request that fans out to slow
# full-market upstreams (MOPS). Must stay below the Postgres
# `http.timeout_msec` (45s, db/setting.sql) so the caller always gets a
# handled HTTP response instead of a curl timeout. httpx's `timeout=` is
# per phase (connect / each read), not a total, and the sources retry, so
# without this cap one request can run for minutes.
UPSTREAM_TOTAL_BUDGET_S = 25.0

# Strong refs to upstream tasks that outlived their caller's budget; they
# keep running so their result lands in the disk cache for the next call.
_background_upstream_tasks: set[asyncio.Task] = set()


class UpstreamBudgetExceeded(Exception):
    """Raised by `run_within_budget` when the total budget runs out."""


async def run_within_budget(coro, budget_s: float = UPSTREAM_TOTAL_BUDGET_S):
    """Await `coro` for at most `budget_s` seconds.

    On timeout the underlying task is *not* cancelled (it is shielded and
    kept referenced), so a slow-but-healthy upstream download still
    finishes and populates the disk cache; the caller gets
    `UpstreamBudgetExceeded` immediately and can answer with a 504.

    mopsov requests are the exception: once the budget is over none is started
    any more (`mopsov_client.start_deadline`); the one in flight finishes.
    """
    token = mopsov_client.start_deadline(budget_s)
    try:
        task = asyncio.ensure_future(coro)     # copies the context, deadline included
    finally:
        mopsov_client.reset_deadline(token)
    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout=budget_s)
    except asyncio.TimeoutError:
        _background_upstream_tasks.add(task)
        task.add_done_callback(_background_upstream_tasks.discard)
        # Swallow the eventual exception of the detached task so asyncio
        # does not log "Task exception was never retrieved".
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        raise UpstreamBudgetExceeded(f"upstream exceeded {budget_s:.0f}s budget") from None


def _classify_http_exc(exc: Exception, url: str) -> tuple[Optional[int], str, bool]:
    """從 httpx 例外抽出 (status_code, message, is_rate_limited)。"""
    status: Optional[int] = None
    body_preview: str = ""
    is_rate_limited = False
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        try:
            body_preview = exc.response.text[:200]
        except Exception:
            body_preview = ""
        # 429 是明確 rate-limit；403 常見於反爬、部分 5xx 也常伴隨限流。
        # 3xx 走到這裡代表 follow_redirects 後仍停在轉址（沒有可跟的 Location）：
        # TWSE 的 WAF 對被擋的 IP（例如 GitHub Actions runner）回 307 + 封鎖頁，
        # 不是「該日無資料」，應視為限流。
        if status in (403, 429) or 300 <= status < 400:
            is_rate_limited = True
    elif isinstance(exc, httpx.TimeoutException):
        body_preview = "timeout"
    elif isinstance(exc, httpx.HTTPError):
        body_preview = str(exc)[:200]
    else:
        body_preview = f"{type(exc).__name__}: {str(exc)[:200]}"
    msg = f"{type(exc).__name__}"
    if body_preview:
        msg = f"{msg}: {body_preview}"
    return status, msg, is_rate_limited


# ---- TWSE / TPEx per-day payload: data, "no data", or failure (I010) ----
# Per-day adapters cache an empty payload as "non-trading day". Only an explicit
# no-data answer may be cached that way; anything else (throttle / block / error
# JSON, or a TPEx table for a different date) is an upstream failure. Caching those
# turned 329 trading days of T86 and 751 of BWIBBU_d into permanent holes.
TWSE_NO_DATA_STAT = "很抱歉，沒有符合條件的資料"


def twse_payload_state(data: Any) -> str:
    """`ok` (stat OK), `no_data` (TWSE's explicit no-data stat) or `error`."""
    if not isinstance(data, dict):
        return "error"
    stat = str(data.get("stat") or "").strip()
    if stat.upper() == "OK":
        return "ok"
    if stat.startswith(TWSE_NO_DATA_STAT):
        return "no_data"
    return "error"


def tpex_payload_state(data: Any, d: date) -> str:
    """`ok` or `error` for a TPEx `www` JSON payload requested for date `d`.

    TPEx answers a holiday with stat `ok` and empty tables, so `ok` covers both
    trading and non-trading days. The payload must be for `d`: out-of-range dates
    on some TPEx endpoints silently return today's table instead.
    """
    if not isinstance(data, dict) or str(data.get("stat") or "").strip().lower() != "ok":
        return "error"
    want = {d.strftime("%Y%m%d"), f"{d.year - 1911}{d:%m%d}"}
    found = [data.get("date")] + [t.get("date") for t in data.get("tables") or [] if isinstance(t, dict)]
    found = [re.sub(r"\D", "", str(v)) for v in found if v]
    if found and not any(v in want for v in found):
        return "error"
    return "ok"


def record_bad_payload(source: str, url: str, data: Any) -> None:
    """Record an upstream answer that is neither data nor an explicit "no data"."""
    stat = data.get("stat") if isinstance(data, dict) else type(data).__name__
    _record_source_error(SourceError(
        source=source, url=url, status_code=None,
        message=f"unexpected payload (stat={str(stat)[:80]!r})", is_rate_limited=True,
    ))

# ---- 端點 ----
TWSE_BASIC_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"
TPEX_BASIC_URL = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O"
FINMIND_URL = "https://api.finmindtrade.com/api/v4/data"
# t187ap05 每月營業收入彙總表（上市 _L / 上櫃 _O）— 公開發行公司「最新一個月」全市場資料
# 上市：openapi.twse.com.tw 提供 JSON；上櫃：同網域目前無 _O，改用 mopsfin.twse.com.tw 的 CSV
TWSE_REVENUE_L_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"
TPEX_REVENUE_O_CSV_URL = "https://mopsfin.twse.com.tw/opendata/t187ap05_O.csv"
# 經濟部商工 - 公司登記基本資料(應用三)，含「所營事業 Cmp_Business」
GCIS_BUSINESS_URL = "https://data.gcis.nat.gov.tw/od/data/api/236EE382-4942-41A9-BD03-CA0709025E7C"
# MOPS 公開資訊觀測站「各項產品業務營收統計表 t05st08」
MOPS_REDIRECT_URL = "https://mops.twse.com.tw/mops/api/redirectToOld"
MOPS_T05ST08_URL = "https://mopsov.twse.com.tw/mops/web/ajax_t05st08"

# ---- 快取 ----
# 基本資料：每天刷新一次
_basic_cache: TTLCache = TTLCache(maxsize=4, ttl=60 * 60 * 24)
# 財務數據：每小時刷新（FinMind 上限 300/hr）
_finmind_cache: TTLCache = TTLCache(maxsize=2048, ttl=60 * 60)
# 所營事業：每天刷新（資料每天更新一次）
_business_cache: TTLCache = TTLCache(maxsize=4096, ttl=60 * 60 * 24)
_business_not_registered: set[str] = set()   # 經濟部查無此統編的公司（I031）
_business_no_items: set[str] = set()         # 有登記但 Cmp_Business 是空清單（多為外國公司認許，I031）
# MOPS 產品營收：6 小時（月報性質，不需頻繁重取）
_product_revenue_cache: TTLCache = TTLCache(maxsize=2048, ttl=60 * 60 * 6)
# MOPS (YM, TYPEK) → (set of co_ids, form_fields, step2_url)，6 小時；同月清單跨使用者共用
_mops_filer_cache: TTLCache = TTLCache(maxsize=4096, ttl=60 * 60 * 6)
# MOPS 指定期間（YM, stock_id）→ 產品營收 dict，6 小時
_product_revenue_at_cache: TTLCache = TTLCache(maxsize=4096, ttl=60 * 60 * 6)
# MOPS 該公司「最後申報期」(year, month) 或 None，24 小時；來自 t05st08（單一公司）快取加速回溯
_last_filed_cache: TTLCache = TTLCache(maxsize=4096, ttl=60 * 60 * 24)
_last_filed_notes: TTLCache = TTLCache(maxsize=4096, ttl=60 * 60 * 24)   # 與 _last_filed_cache 同步：單一公司頁的 notes
# TWSE/TPEx t187ap05 每月營收彙總表：每市場一次取全市場 1000+ 筆，cache 1 小時
_twse_revenue_cache: TTLCache = TTLCache(maxsize=4, ttl=60 * 60)
# MOPS t21sc03 歷史月營收彙總表：以 (market_code, roc_year, month) 為 key 快取整張表 (dict[stock_id] = row)
# 磁碟快取（mopsov_client.CACHE_DIR/revenue）的記憶體副本，省去重複解壓；是否過期以磁碟檔為準
_mops_revenue_history_cache: TTLCache = TTLCache(maxsize=200, ttl=60 * 60 * 24)

_basic_lock = asyncio.Lock()
_BASIC_MINIMUM_COUNTS = {"上市": 500, "上櫃": 300}


async def _http_get(
    url: str,
    params: Optional[dict] = None,
    timeout: float = 30.0,
    retries: int = 3,
    source_name: Optional[str] = None,
    verify: bool = True,
    empty_ok: bool = False,
) -> Any:
    """通用 HTTP GET，內建重試 + 錯誤記錄。

    若所有重試均失敗，會：
      1. 透過 _record_source_error 寫入請求級錯誤 + log warning/error
      2. 釋出原始例外（保留舊行為）讓上層自行决定是否吃掉
    """
    last_exc: Optional[Exception] = None
    for attempt in range(retries):
        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                follow_redirects=True,
                verify=verify,
            ) as client:
                r = await client.get(url, params=params)
                r.raise_for_status()
                # empty_ok：HTTP 200 空 body 是合法的「查無資料」（GCIS 對外國註冊公司，I031），回 None 不記錯
                if empty_ok and not r.content.strip():
                    return None
                return r.json()
        except Exception as e:
            last_exc = e
            if attempt < retries - 1:
                await asyncio.sleep(0.6 * (attempt + 1))
    assert last_exc is not None
    if source_name is not None:
        status, msg, rl = _classify_http_exc(last_exc, url)
        _record_source_error(SourceError(
            source=source_name, url=url, status_code=status, message=msg, is_rate_limited=rl,
        ))
    raise last_exc


# ---------- 基本資料 ----------
# Which upstream load_basic_table() is reading right now (None = idle). Diagnostics only: a caller whose
# own budget runs out can name the upstream it was waiting for.
basic_table_loading_from: Optional[str] = None
# Per httpx phase (no data at all for this long). With 30 s, one stuck connection used up the caller's whole budget.
BASIC_ATTEMPT_TIMEOUT_S = 10.0


async def load_basic_table() -> dict[str, dict]:
    """回傳 stock_id -> 基本資料 dict（標準化欄位）。
    合併上市 + 上櫃，欄位名統一為中文 key。
    """
    global basic_table_loading_from
    if "merged" in _basic_cache:
        return _basic_cache["merged"]

    async with _basic_lock:
        if "merged" in _basic_cache:
            return _basic_cache["merged"]

        # 序列拉避免帶註並發被 TWSE 拒絕
        try:
            basic_table_loading_from = "TWSE"
            try:
                twse_data = await _http_get(TWSE_BASIC_URL, timeout=BASIC_ATTEMPT_TIMEOUT_S, source_name="TWSE")
            except Exception as e:
                twse_data = e
            basic_table_loading_from = "TPEx"
            try:
                tpex_data = await _http_get(TPEX_BASIC_URL, timeout=BASIC_ATTEMPT_TIMEOUT_S, source_name="TPEx")
            except Exception as e:
                tpex_data = e
        finally:
            basic_table_loading_from = None

        merged: dict[str, dict] = {}

        if not isinstance(twse_data, Exception):
            for row in twse_data:
                code = _text(row.get("公司代號"))
                if not code:
                    continue
                merged[code] = {
                    "market": "上市",
                    "stock_id": code,
                    "company_name": _text(row.get("公司名稱")),
                    "short_name": _text(row.get("公司簡稱")),
                    "industry_code": _text(row.get("產業別")),
                    "tax_id": _text(row.get("營利事業統一編號")),
                    "chairman": _text(row.get("董事長")),
                    "general_manager": _text(row.get("總經理")),
                    "paid_in_capital": _to_int(row.get("實收資本額")),
                    "incorporation_date": _text(row.get("成立日期")),
                    "listing_date": _text(row.get("上市日期")),
                    "address": _text(row.get("住址")),
                    "website": _text(row.get("網址")),
                    "english_name": _text(row.get("英文簡稱")),
                }

        if not isinstance(tpex_data, Exception):
            for row in tpex_data:
                code = _text(row.get("SecuritiesCompanyCode"))
                if not code:
                    continue
                merged[code] = {
                    "market": "上櫃",
                    "stock_id": code,
                    "company_name": _text(row.get("CompanyName")),
                    "short_name": _text(row.get("CompanyAbbreviation")),
                    "industry_code": _text(row.get("SecuritiesIndustryCode")),
                    "tax_id": _text(row.get("UnifiedBusinessNo.")),
                    "chairman": _text(row.get("Chairman")),
                    "general_manager": _text(row.get("GeneralManager")),
                    "paid_in_capital": _to_int(row.get("Paidin.Capital.NTDollars")),
                    "incorporation_date": _text(row.get("DateOfIncorporation")),
                    "listing_date": _text(row.get("DateOfListing")),
                    "address": _text(row.get("Address")),
                    "website": _text(row.get("WebAddress")),
                    "english_name": _text(row.get("Symbol")),
                }

        if isinstance(twse_data, Exception):
            raise UpstreamFetchError(f"TWSE listed-company list failed: {twse_data}") from twse_data
        if isinstance(tpex_data, Exception):
            raise UpstreamFetchError(f"TPEx listed-company list failed: {tpex_data}") from tpex_data

        counts = {
            market: sum(row["market"] == market for row in merged.values())
            for market in _BASIC_MINIMUM_COUNTS
        }
        incomplete = {
            market: count for market, count in counts.items()
            if count < _BASIC_MINIMUM_COUNTS[market]
        }
        if incomplete:
            raise UpstreamFetchError(f"listed-company list is incomplete: {incomplete}")

        _basic_cache["merged"] = merged
        return merged


def _text(v: Any) -> str:
    """上游文字欄位：去頭尾空白並解 HTML 字元參照（I051）。

    TWSE t187ap03_L、TPEx mopsfin_t187ap03_O 把 Big5 以外的罕用字輸出成 `&#21452;`（双）這類數字字元參照，
    原樣存進資料庫時同一個人名在不同表對不上（3714 董事長「某&#21452;某」= 某双某）。
    """
    return html.unescape(str(v or "")).strip()


def _to_int(v: Any) -> Optional[int]:
    if v is None:
        return None
    s = str(v).replace(",", "").strip()
    if not s or s in ("-", "－"):
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


# ---------- FinMind ----------
async def finmind_fetch(dataset: str, stock_id: str, start_date: str, end_date: str) -> list[dict]:
    """查 FinMind 任一 dataset。回傳 list of rows。"""
    cache_key = (dataset, stock_id, start_date, end_date)
    if cache_key in _finmind_cache:
        return _finmind_cache[cache_key]

    params = {
        "dataset": dataset,
        "data_id": stock_id,
        "start_date": start_date,
        "end_date": end_date,
    }
    try:
        data = await _http_get(FINMIND_URL, params=params, timeout=30.0, source_name="FinMind")
    except Exception:
        # _http_get 已記錄來源錯誤，這裡以空 list 帶出並不進快取避免複製錯誤快取。
        return []

    if not isinstance(data, dict) or data.get("msg") != "success":
        # FinMind 回 200 但 msg!=success（常見於 rate limit / token 不足 / 參數錯）
        msg_text = (data.get("msg") if isinstance(data, dict) else None) or "non-success response"
        status_hint = data.get("status") if isinstance(data, dict) else None
        is_rl = isinstance(msg_text, str) and (
            "limit" in msg_text.lower() or "次數" in msg_text or "超過" in msg_text
        )
        _record_source_error(SourceError(
            source="FinMind",
            url=f"{FINMIND_URL}?dataset={dataset}&data_id={stock_id}",
            status_code=status_hint if isinstance(status_hint, int) else 200,
            message=f"FinMind 回應非 success：msg={msg_text!r}",
            is_rate_limited=is_rl,
        ))
        rows: list[dict] = []
    else:
        rows = data.get("data") or []

    _finmind_cache[cache_key] = rows
    return rows


async def get_month_revenue(stock_id: str, start_date: str, end_date: str) -> list[dict]:
    return await finmind_fetch("TaiwanStockMonthRevenue", stock_id, start_date, end_date)


async def get_financial_statements(stock_id: str, start_date: str, end_date: str) -> list[dict]:
    return await finmind_fetch("TaiwanStockFinancialStatements", stock_id, start_date, end_date)


async def get_dividend(stock_id: str, start_date: str, end_date: str) -> list[dict]:
    return await finmind_fetch("TaiwanStockDividend", stock_id, start_date, end_date)


# ---------- TWSE/TPEx 每月營業收入彙總表 t187ap05 ----------
async def get_twse_monthly_revenue_all(market_code: str) -> list[dict]:
    """一次取得全市場「最新一個月」每月營業收入彙總表 t187ap05。

    參數：
      - market_code: 'L'（上市）或 'O'（上櫃）

    回傳：list[dict]，每列至少包含：
      - 出表日期、資料年月（民國 YYYMM）、公司代號、公司名稱、產業別
      - 營業收入-當月營收、營業收入-上月營收、營業收入-去年當月營收（單位：仟元）
      - 營業收入-上月比較增減(%)、營業收入-去年同月增減(%)
      - 累計營業收入-當月累計營收、累計營業收入-去年累計營收、累計營業收入-前期比較增減(%)
      - 備註

    上市使用 openapi.twse.com.tw 提供的 JSON；上櫃使用 mopsfin.twse.com.tw 提供的 CSV
    （目前 openapi.twse.com.tw 無 _O 變體；TPEx openapi 入口也無對應 _O JSON）。
    結果以 market_code 為 key 進 _twse_revenue_cache，TTL 1 小時。
    """
    market_code = (market_code or "").upper().strip()
    if market_code not in ("L", "O"):
        return []
    if market_code in _twse_revenue_cache:
        return _twse_revenue_cache[market_code]

    source_name = "TWSE" if market_code == "L" else "TPEx"
    try:
        if market_code == "L":
            data = await _http_get(
                TWSE_REVENUE_L_URL, timeout=20.0, retries=2, source_name=source_name,
            )
            rows = data if isinstance(data, list) else []
        else:
            # CSV：以 httpx 直接抓，header 帶 user-agent 避免被擋；解析後組成 list[dict]
            url = TPEX_REVENUE_O_CSV_URL
            rows = []
            last_exc: Optional[Exception] = None
            for attempt in range(3):
                try:
                    async with httpx.AsyncClient(
                        timeout=30.0, follow_redirects=True,
                        headers={"User-Agent": "Mozilla/5.0 (twstock_api)"},
                    ) as client:
                        r = await client.get(url)
                        r.raise_for_status()
                        text = r.content.decode("utf-8-sig", errors="replace")
                    break
                except Exception as e:
                    last_exc = e
                    if attempt < 2:
                        await asyncio.sleep(0.6 * (attempt + 1))
            else:
                text = None
            if text is None:
                assert last_exc is not None
                status, msg, rl = _classify_http_exc(last_exc, url)
                _record_source_error(SourceError(
                    source=source_name, url=url, status_code=status, message=msg, is_rate_limited=rl,
                ))
                rows = []
            else:
                import csv as _csv
                from io import StringIO
                reader = _csv.DictReader(StringIO(text))
                rows = [dict(r) for r in reader]
    except Exception as e:
        # _http_get 已記錄錯誤；這裡空 list 不進 cache 避免複製錯誤
        logger.warning("get_twse_monthly_revenue_all(%s) failed: %s", market_code, e)
        return []

    _twse_revenue_cache[market_code] = rows
    return rows


# ---------- MOPS 歷史月營收（t21sc03 公告 HTML 頁） ----------
# 公開資訊觀測站 (MOPS) 採用 IFRSs 後每月營業收入彙總表，依「市場別 / 民國年 / 月份」公告。
# 自 2025-02-23 起，新版 MOPS 網域改為 mops.twse.com.tw，舊版 nas/t21/... 靜態檔路徑
# 仍保留於 mopsov.twse.com.tw（原網站網址）。
#
#   https://mopsov.twse.com.tw/nas/t21/{kind}/t21sc03_{民國YYY}_{M}_{co_type}.html
#     kind     = sii (上市) / otc (上櫃) / rotc (興櫃) / pub (公開發行)
#     民國YYY  = 西元年 - 1911
#     M        = 月份 1~12
#     co_type  = 0 (本國公司) / 1 (外國 KY 公司)
#
# 表格欄位（11 欄）：公司代號 / 公司名稱 / 當月營收 / 上月營收 / 去年當月營收 /
#   上月比較增減(%) / 去年同月增減(%) / 當月累計營收 / 去年累計營收 / 前期比較增減(%) / 備註
# 金額單位為「仟元」（與 t187ap05 一致）。
MOPS_HISTORY_BASE = "https://mopsov.twse.com.tw/nas/t21"


def _market_code_to_kind(market_code: str) -> str:
    """L 上市→sii，O 上櫃→otc。"""
    market_code = (market_code or "").upper().strip()
    return "sii" if market_code == "L" else "otc" if market_code == "O" else ""


def _parse_mops_revenue_html(html_text: str) -> dict[str, dict]:
    """解析 MOPS t21sc03 整張頁面 → {公司代號: {欄位...}}。

    頁面每個產業/類別重複包了多個 <table>，data row 首欄為 4 位數字公司代號。
    欄數：2013 年起 11 欄（含「備註」）；2012 年以前（IFRS 前）10 欄、沒有「備註」
    （2026-11-25 實測；舊版只收 11 欄，2010-01～2012-12 的頁面全部解析成空）。
    """
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html_text, "lxml")
    out: dict[str, dict] = {}
    for tbl in soup.find_all("table"):
        for tr in tbl.find_all("tr"):
            cells = tr.find_all(["td", "th"])
            if len(cells) not in (10, 11):
                continue
            vals = [c.get_text(strip=True) for c in cells]
            code = vals[0]
            # 4 位數字 = 一般股票代號；ETF / KY / 興櫃可能 5~6 位，這裡仍接受 4~6 位數字
            if not (code.isdigit() and 4 <= len(code) <= 6):
                continue
            if code in out:
                # 同公司可能在頁面內出現多次（不同 anchor / 分頁），第一筆即可
                continue
            out[code] = {
                "公司代號": code,
                "公司名稱": vals[1],
                "當月營收": vals[2],
                "上月營收": vals[3],
                "去年當月營收": vals[4],
                "上月比較增減(%)": vals[5],
                "去年同月增減(%)": vals[6],
                "當月累計營收": vals[7],
                "去年累計營收": vals[8],
                "前期比較增減(%)": vals[9],
                "備註": vals[10] if len(vals) > 10 else "",
            }
    return out


def _mops_revenue_page_complete(text: str) -> bool:
    """MOPS t21sc03 彙總頁是否完整（I023）。

    - 以 </html> 結尾（115/9 截斷頁斷在一列中間）。
    - 每個「產業別」段落都以該段的「合計」列收尾，所以最後一個「合計」要在最後一個「產業別」之後。
      2013 年後的頁面另有「全部國內上市／上櫃公司合計」，2010–2012 的頁面沒有，所以不能拿它當判準。
    - 尚未公布的月份是 HTTP 200 的「查無資料」頁（沒有任何產業段），屬於正常的空頁。
    """
    if not text.rstrip().lower().endswith("</html>"):
        return False
    last_section = text.rfind("產業別")
    if last_section < 0:
        return "查無資料" in text
    return text.rfind("合計") > last_section


# t21sc03 靜態頁的最早月份；更早的月份是 404（2026-11 實測），不必送請求。
MOPS_REVENUE_FIRST_MONTH = {"sii": (2009, 12), "otc": (2010, 1)}
# 月營收在次月 10 日到期；遇連假會順延，再留幾天給遲交的公司，之後的頁面才長期保存。
_MONTHLY_GRACE_DAYS = 15


def _monthly_final_on(year: int, month: int) -> date:
    return pit.revenue_available_date(year, month) + timedelta(days=_MONTHLY_GRACE_DAYS)


def _revenue_page_path(kind: str, roc_year: int, month: int):
    return mopsov_client.CACHE_DIR / "revenue" / f"{kind}_{roc_year}_{month:02d}.json.gz"


def _cached_revenue_page(kind: str, roc_year: int, month: int) -> Optional[dict[str, dict]]:
    key, path = (kind, roc_year, month), _revenue_page_path(kind, roc_year, month)
    final_on = _monthly_final_on(roc_year + 1911, month)
    if key in _mops_revenue_history_cache and not mopsov_client.is_stale(path, final_on):
        return _mops_revenue_history_cache[key]
    page = mopsov_client.read_page(path, final_on)
    if page is not None:
        _mops_revenue_history_cache[key] = page
    return page


async def _fetch_mops_revenue_page(kind: str, roc_year: int, month: int) -> dict[str, dict]:
    """單一 (kind, 民國年, 月份) 的 MOPS 月營收頁，回傳 {stock_id: row}；先讀磁碟快取。

    - 404 或「查無資料」＝該月沒有頁面：回空 dict 並快取。
    - 下載失敗、頁面不完整：記 source error、不快取、拋 UpstreamFetchError。回空 dict 會讓呼叫端
      把少了幾個月的歷史當成完整結果。
    """
    async with mopsov_client.page_lock("revenue", kind, roc_year, month):
        cached = _cached_revenue_page(kind, roc_year, month)
        if cached is not None:
            return cached

        # 嘗試 _0（本國公司）；同 (year, month) 對外國 KY 公司是 _1，這裡只關心本國
        # （ETF / KY 透過 5483 之類仍取得到，因為本國上櫃也以 _0 彙整）
        url = f"{MOPS_HISTORY_BASE}/{kind}/t21sc03_{roc_year}_{month}_0.html"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
        }
        for attempt in range(3):
            try:
                async with mopsov_client.new_client(timeout=30.0, headers=headers) as client:
                    r = await mopsov_client.send(client, "GET", url)
                    if r.status_code == 404:   # 該月份尚未公告 / 不存在
                        parsed: dict[str, dict] = {}
                        break
                    r.raise_for_status()
                    text = r.content.decode("cp950", errors="replace")   # MOPS t21sc03 標 big5，實際是 cp950（碁，I082）
                # HTTP 200 但頁面被截斷（I023：115/9 頁只有前 133 KB）：截斷點之後的公司會被當成「該月沒資料」。
                if not _mops_revenue_page_complete(text):
                    raise UpstreamFetchError("truncated page (no closing </html> or grand-total row)")
                parsed = _parse_mops_revenue_html(text)
                break
            except mopsov_client.MopsovStop:
                raise
            except Exception as exc:
                status, msg, rl = _classify_http_exc(exc, url)
                if attempt < 2 and isinstance(exc, httpx.HTTPError) and (status is None or status >= 500):
                    continue
                _record_source_error(SourceError(
                    source="MOPS", url=url, status_code=status, message=msg, is_rate_limited=rl))
                raise UpstreamFetchError(f"MOPS t21sc03 {kind} {roc_year}/{month}: {msg}") from exc

        mopsov_client.write_page(_revenue_page_path(kind, roc_year, month), parsed)
        _mops_revenue_history_cache[(kind, roc_year, month)] = parsed
        return parsed


async def get_mops_revenue_history(
    stock_id: str,
    market_code: str,
    as_of_year: int,
    as_of_month: int,
    months: int = 26,
) -> list[dict]:
    """取得某公司過去 N 個月的 MOPS 月營收（最新月→舊月）。

    輸入：
      - stock_id: 股票代號
      - market_code: 'L'（上市）→ sii / 'O'（上櫃）→ otc
      - as_of_year, as_of_month: 查詢基準月（西元年, 月）。最新一筆會由「上一個月」開始往回掃，
        因為每月營收公佈日是「次月 10 日前」，故查 (as_of_year, as_of_month) 當月可能尚未公佈。
      - months: 要回溯抓的月數（含起始月）。預設 26 個月（剛好夠算 24 個月內的 TTM + TTM-YoY）。

    回傳 list[dict]，每列以 FinMind TaiwanStockMonthRevenue 同型欄位輸出：
      - revenue_year: 西元年
      - revenue_month: 月份 1~12
      - revenue: 當月營收（元；MOPS 仟元 ×1000）
      - date: 該月最後一日 YYYY-MM-DD（與 FinMind 同 convention：以資料月「次月 10 日」之前→這裡使用 EOM）

    該公司未在表中、或沒有頁面的月份跳過；任何一頁下載失敗就拋 UpstreamFetchError，不回傳缺月的歷史。
    """
    kind = _market_code_to_kind(market_code)
    if not kind:
        return []

    # 從 (as_of_year, as_of_month - 1) 開始往回算 N 個月
    start_year = as_of_year
    start_month = as_of_month - 1
    if start_month <= 0:
        start_month += 12
        start_year -= 1

    target_months: list[tuple[int, int]] = []  # (西元年, 月)
    y, m = start_year, start_month
    for _ in range(months):
        target_months.append((y, m))
        m -= 1
        if m == 0:
            m = 12
            y -= 1

    # 所有 mopsov 請求共用最小間隔，所以逐頁讀。缺的頁數超過 API 時限時，一頁都不抓就回覆原因。
    target_months = [ym for ym in target_months if ym >= MOPS_REVENUE_FIRST_MONTH[kind]]
    missing = [(yr, mo) for yr, mo in target_months if _cached_revenue_page(kind, yr - 1911, mo) is None]
    if missing:
        (y0, m0), (y1, m1) = min(missing), max(missing)
        mopsov_client.ensure_affordable(
            len(missing), f"monthly revenue of {stock_id}",
            f"revenue --from {y0}-{m0:02d} --to {y1}-{m1:02d} --market {kind}")
    results = [(yr, mo, await _fetch_mops_revenue_page(kind, yr - 1911, mo)) for yr, mo in target_months]

    rows: list[dict] = []
    sid = str(stock_id).strip()
    for (yr, mo, table) in results:
        row = table.get(sid)
        if not row:
            continue
        # 「當月營收」是仟元 → 轉元
        raw = row.get("當月營收") or ""
        cleaned = str(raw).replace(",", "").strip()
        if not cleaned or cleaned in ("-", "--", "－"):
            continue
        try:
            value = int(float(cleaned)) * 1000  # 仟元 → 元
        except ValueError:
            continue
        # date 用該月最後一天（與 FinMind month_revenue date 慣例一致：'YYYY-MM-DD'）
        import calendar as _cal
        last_day = _cal.monthrange(yr, mo)[1]
        rows.append({
            "date": f"{yr:04d}-{mo:02d}-{last_day:02d}",
            "revenue_year": yr,
            "revenue_month": mo,
            "revenue": value,
        })

    # 已照 newest→oldest 順序（target_months 即是 newest→oldest）
    return rows


# ---------- 商工：所營事業 ----------
_BUSINESS_CODE_IN_DESC = re.compile(r"^([A-Z]{1,2}\d{5,6})\s+(\S.*)$")

def business_scope_not_registered(tax_id: str) -> bool:
    """True 表示經濟部公司登記查無此統編（get_business_scope 回空清單的原因，I031）。"""
    return (tax_id or "").strip() in _business_not_registered


def business_scope_registry_status(tax_id: str) -> Optional[str]:
    """get_business_scope 回空清單的合法原因：`not_in_gcis`（查無登記）／`no_business_items`（有登記、沒有營業項目），
    其他情況 None（I031）。"""
    t = (tax_id or "").strip()
    if t in _business_not_registered:
        return "not_in_gcis"
    if t in _business_no_items:
        return "no_business_items"
    return None


async def get_business_scope(tax_id: str) -> list[dict]:
    """以營利事業統一編號查詢商工 API，回傳 Cmp_Business 列表。

    每個 item 結構：
      - Business_Seq_NO: 序號
      - Business_Item: 行業代碼（純空白字串代表為「敘述性條目」）
      - Business_Item_Desc: 描述文字
    """
    tax_id = (tax_id or "").strip()
    if not tax_id:
        return []
    if tax_id in _business_cache:
        return _business_cache[tax_id]

    # 商工 API 必須以原樣 query string 傳遞（$ 須編碼為 %24）
    url = (
        f"{GCIS_BUSINESS_URL}"
        f"?%24format=json&%24filter=Business_Accounting_NO%20eq%20{tax_id}"
    )
    try:
        # GCIS currently serves a certificate chain rejected by some macOS
        # Python/OpenSSL builds; the official endpoint remains HTTPS.
        data = await _http_get(
            url,
            timeout=20.0,
            retries=2,
            source_name="GCIS",
            verify=False,
            empty_ok=True,
        )
    except Exception:
        return []

    if not isinstance(data, list) or not data:
        # 200 空 body 或 []：經濟部公司登記查無此統編（外國註冊的 KY／開曼控股公司，I031），不是上游失敗
        _business_cache[tax_id] = []
        _business_not_registered.add(tax_id)
        return []

    items = data[0].get("Cmp_Business") or []
    if not items:
        _business_no_items.add(tax_id)
    out: list[dict] = []
    for it in items:
        code = (it.get("Business_Item") or "").strip()
        desc = (it.get("Business_Item_Desc") or "").strip()
        if not desc:
            continue
        # 商工有時把代碼寫在說明欄、代碼欄留空（例：6695「CC01080\t電子零組件製造業」，I029）
        if not code:
            m = _BUSINESS_CODE_IN_DESC.match(desc)
            if m:
                code, desc = m.group(1), m.group(2).strip()
        # 去除前綴序號標點，例如「１．」「2.」
        clean_desc = desc.lstrip("０１２３４５６７８９0123456789．. 、").strip()
        out.append({
            "code": code,  # 空字串代表為敘述條目
            "desc": clean_desc or desc,
            "is_narrative": code == "",
        })
    _business_cache[tax_id] = out
    return out


# ---------- MOPS：各項產品業務營收統計表 t05st08 ----------
# 反爬說明：MOPS 新版 SPA 對舊版頁面採「兩段式」呼叫：
#   1) POST /mops/api/redirectToOld  →  回傳含加密 parameters 的 mopsov 舊版 URL
#   2) GET 該 URL  →  回 autoForm HTML，內含 yearmonth/year/month/TYPEK
#   3) POST mopsov ajax_t05st08（form-urlencoded，帶 step 2 參數）→ 拿到真正的 table HTML
# 必要 headers：Origin / Referer / User-Agent / Accept-Language，否則 WAF 會擋。
_MOPS_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    "Origin": "https://mops.twse.com.tw",
    "Referer": "https://mops.twse.com.tw/mops/",
}


# MOPS t05st08 explicit "nothing to report" answers (anything else unparsed is a failure).
# 外國發行人（KY 股）出現在全市場申報名單裡，但單一公司頁與明細頁都回「免申報」。
_MOPS_T05ST08_NO_DATA = {
    "外國發行人免申報": "外國發行人免申報各項產品業務營收。",
    "該公司無申報": "該公司未申報各項產品業務營收（採 IFRSs 後採自願申報）。",
    "無此資料": "該公司無申報或該期間無資料。",
}


def _mops_t05st08_no_data(html: str) -> Optional[str]:
    """The note for an explicit MOPS no-data page, or None."""
    for marker, note in _MOPS_T05ST08_NO_DATA.items():
        if marker in html:
            return note
    return None


def _parse_mops_autoform(html: str) -> Optional[dict]:
    """從 step 1 回傳的 autoForm HTML 抽出 year/month/TYPEK/yearmonth。"""
    import re

    fields = {}
    for m in re.finditer(
        r"<input[^>]+name=['\"]([^'\"]+)['\"][^>]*value=['\"]([^'\"]*)['\"]",
        html,
        flags=re.IGNORECASE,
    ):
        fields[m.group(1)] = m.group(2)
    if "year" not in fields or "month" not in fields:
        return None
    return {
        "year": fields.get("year", ""),
        "month": fields.get("month", ""),
        "TYPEK": fields.get("TYPEK", ""),
        "yearmonth": fields.get("yearmonth", ""),
    }


def _parse_mops_table(html: str) -> dict:
    """從 step 2 回傳的 HTML 解析「各項產品業務營收」表。

    回傳：
      {
        "found": True/False,
        "year": "113", "month": "12",       # 民國年/月
        "company_name": "...",
        "items": [{"rank": "(1)", "name": "晶圓", "amount": 106545248_000}, ...],
        "sales_return": 4647193_000 or None,  # 銷貨退回及折讓
        "total_revenue": 117364912_000,       # 業務營收淨額（仟元換算為元）
        "notes": "..."
      }
    金額一律以「元」回傳（原始 HTML 為仟元，乘以 1000）。
    """
    import re

    result: dict = {
        "found": False,
        "year": None,
        "month": None,
        "company_name": None,
        "items": [],
        "sales_return": None,
        "total_revenue": None,
        "notes": None,
    }

    # 公司名稱
    m = re.search(r"<span style='color:blue;'>\(([^)]+)\)\s*([^<]+?)</span>", html)
    if m:
        result["company_name"] = m.group(2).strip()

    # 年月
    ym = re.search(
        r"民國</TD>\s*<TD>(\d+)</TD>\s*<TD>年</TD>\s*<TD>(\d+)</TD>\s*<TD>月</TD>",
        html,
        flags=re.IGNORECASE,
    )
    if ym:
        result["year"] = ym.group(1)
        result["month"] = ym.group(2).zfill(2)

    # 明確的「無申報／免申報」頁
    no_data = _mops_t05st08_no_data(html)
    if no_data:
        result["notes"] = no_data
        result["no_data"] = True
        return result

    # 找 class='hasBorder' 表
    tbl_m = re.search(
        r"<TABLE[^>]*class=['\"]hasBorder['\"][^>]*>(.*?)</TABLE>",
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not tbl_m:
        return result

    tbl_html = tbl_m.group(1)

    def _clean_amount(s: str) -> Optional[int]:
        s = re.sub(r"&nbsp;|\s|,", "", s)
        s = re.sub(r"<[^>]+>", "", s)
        if not s or s == "-":
            return None
        try:
            # 原 HTML 為「仟元」，轉換為元
            return int(float(s)) * 1000
        except (ValueError, TypeError):
            return None

    def _clean_text(s: str) -> str:
        s = re.sub(r"&nbsp;", " ", s)
        s = re.sub(r"<[^>]+>", "", s)
        return s.strip()

    # 解析每一列
    rows = re.findall(
        r"<TR[^>]*class=['\"](?:odd|even)['\"][^>]*>(.*?)</TR>",
        tbl_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    for row in rows:
        cells = re.findall(r"<TD[^>]*>(.*?)</TD>", row, flags=re.IGNORECASE | re.DOTALL)
        if len(cells) < 3:
            continue
        c1 = _clean_text(cells[0])
        c2 = _clean_text(cells[1])
        c3_amount = _clean_amount(cells[2])

        # 「(1)」～「(10)」、「其他」為產品項目
        is_item = bool(re.match(r"^\(\d+\)$", c1)) or c1 == "其他"
        if is_item:
            # 負數列是合法的（I022）：一般公司是「產品別調整」，金融業是損失科目；丟掉會讓合計 > 營收淨額。
            # 空白與 0 仍跳過（未使用的名次欄位，例：5206 民國 111/03）。
            if c2 and c3_amount is not None and c3_amount != 0:
                result["items"].append({
                    "rank": c1,
                    "name": c2,
                    "amount": c3_amount,
                })
            continue

        # 銷貨退回及折讓
        if c1 == "減" or "銷貨退回" in c2:
            result["sales_return"] = c3_amount
            continue

        # 業務營收淨額（合計）
        if c1 == "合計" or "業務營收淨額" in c2:
            result["total_revenue"] = c3_amount
            continue

    # 營收淨額 0（例：建商當月無認列收入，5206 民國 111/03）也是成功申報
    if result["items"] or result["total_revenue"] is not None:
        result["found"] = True

    # 為每一項算佔比
    if result["found"] and result["total_revenue"]:
        denom = result["total_revenue"] + (result["sales_return"] or 0)
        for it in result["items"]:
            it["percentage"] = round(it["amount"] / denom * 100, 2) if denom else None

    return result


async def get_product_revenue(stock_id: str) -> dict:
    """查詢 MOPS 各項產品業務營收統計表（t05st08）。

    回傳結構：
      {
        "found": bool,
        "year": "113" | None,         # 民國年
        "month": "12" | None,         # 月份 (zero-padded)
        "company_name": str | None,
        "items": [{"rank": "(1)", "name": str, "amount": int, "percentage": float}],
        "sales_return": int | None,   # 銷貨退回及折讓（元）
        "total_revenue": int | None,  # 業務營收淨額（元）
        "notes": str | None,
        "error": str | None,
      }
    金額一律以「元」為單位（原 MOPS 為仟元已轉換）。
    """
    stock_id = (stock_id or "").strip()
    if not stock_id:
        return {"found": False, "error": "stock_id 不可為空"}
    if stock_id in _product_revenue_cache:
        return _product_revenue_cache[stock_id]

    out: dict = {
        "found": False,
        "year": None,
        "month": None,
        "company_name": None,
        "items": [],
        "sales_return": None,
        "total_revenue": None,
        "notes": None,
        "error": None,
    }

    try:
        async with mopsov_client.new_client(timeout=30.0, headers=_MOPS_HEADERS) as client:
            # Step 1: POST redirectToOld 取得加密 URL
            redirect_payload = {
                "apiName": "ajax_t05st08",
                "parameters": {
                    "co_id": stock_id,
                    "isnew": "true",
                    "encodeURIComponent": 1,
                    "step": 1,
                    "firstin": 1,
                    "off": 1,
                },
            }
            r1 = await mopsov_client.send(client, "POST", MOPS_REDIRECT_URL, json=redirect_payload)
            r1.raise_for_status()
            data1 = r1.json()
            if data1.get("code") != 200 or not data1.get("result", {}).get("url"):
                out["error"] = f"MOPS redirectToOld 失敗：{data1.get('message', 'unknown')}"
                record_bad_payload("MOPS", MOPS_REDIRECT_URL, {"stat": f"redirectToOld {data1.get('code')}"})
                return out          # 不快取
            mopsov_url = data1["result"]["url"]

            # Step 2: GET mopsov 加密 URL → autoForm HTML
            r2 = await mopsov_client.send(client, "GET", mopsov_url)
            r2.raise_for_status()
            r2.encoding = r2.encoding or "utf-8"
            html2 = r2.text

            # 該公司無申報／外國發行人免申報：直接從 step 2 HTML 偵測
            no_data = _mops_t05st08_no_data(html2)
            if no_data:
                out["notes"] = no_data
                _product_revenue_cache[stock_id] = out
                return out

            form_fields = _parse_mops_autoform(html2)
            if not form_fields:
                # 也許 step 2 HTML 直接已經是 table（少數公司會這樣）
                parsed = _parse_mops_table(html2)
                if parsed["found"]:
                    out.update(parsed)
                    _product_revenue_cache[stock_id] = out
                else:   # 錯誤頁／WAF 頁：記 source error、不快取（I010 同類）
                    out["error"] = "MOPS step 2 未含 autoForm，也未含資料表。"
                    record_bad_payload("MOPS", MOPS_T05ST08_URL, {"stat": f"t05st08 step 2 unparsed {stock_id}"})
                return out

            # Step 3: POST 完整參數取得 table HTML
            form_payload = {
                "encodeURIComponent": "1",
                "run": "",
                "steps": "1",
                "yearmonth": form_fields.get("yearmonth", ""),
                "colorchg": "",
                "TYPEK": form_fields.get("TYPEK", ""),
                "co_id": stock_id,
                "off": "1",
                "year": form_fields.get("year", ""),
                "month": form_fields.get("month", ""),
                "firstin": "true",
            }
            r3 = await mopsov_client.send(
                client, "POST", MOPS_T05ST08_URL,
                data=form_payload,
                headers={
                    **_MOPS_HEADERS,
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Referer": MOPS_T05ST08_URL,
                    "Origin": "https://mopsov.twse.com.tw",
                },
            )
            r3.raise_for_status()
            r3.encoding = r3.encoding or "utf-8"
            html3 = r3.text
            parsed = _parse_mops_table(html3)
            if not parsed["found"]:
                # 若 step 3 沒成功，至少使用 step 2 的 year/month
                out["year"] = form_fields.get("year")
                out["month"] = form_fields.get("month", "").zfill(2) if form_fields.get("month") else None
                if parsed.get("no_data"):
                    out["notes"] = parsed["notes"]
                    _product_revenue_cache[stock_id] = out
                else:   # 有申報期卻解析不到明細 = 錯誤頁：不可當成「未申報」快取
                    out["error"] = "MOPS step 3 未解析到產品營收表內容。"
                    record_bad_payload("MOPS", MOPS_T05ST08_URL, {"stat": f"t05st08 step 3 unparsed {stock_id}"})
                return out
            out.update(parsed)

    except mopsov_client.MopsovStop:
        raise                   # 沒有送出請求（封鎖或時限）：不可變成「查無」
    except httpx.HTTPError as e:
        status, msg, rl = _classify_http_exc(e, MOPS_REDIRECT_URL)
        _record_source_error(SourceError(
            source="MOPS", url=MOPS_REDIRECT_URL, status_code=status,
            message=msg, is_rate_limited=rl,
        ))
        out["error"] = f"MOPS 連線錯誤：{type(e).__name__}: {str(e)[:120]}"
    except Exception as e:
        _record_source_error(SourceError(
            source="MOPS", url=MOPS_REDIRECT_URL, status_code=None,
            message=f"{type(e).__name__}: {str(e)[:200]}",
        ))
        out["error"] = f"MOPS 解析錯誤：{type(e).__name__}: {str(e)[:120]}"

    if not out.get("error"):   # 上游失敗不快取，下次重試
        _product_revenue_cache[stock_id] = out
    return out


# =====================================================================
# MOPS 主要產品比重 — 指定日期回溯查詢
# =====================================================================
# 設計：MOPS 「各項產品業務營收統計表」採用 IFRSs 後改為自願申報，
#   主要 IFRS 上市公司（如 2330/2454/2603）只到某個歷史月份就停止申報。
#
# 三個 API 的角色：
#   1. ajax_t05st08（單一公司）：永遠回該公司「最後一次申報」的年月與明細，不接受年月參數。
#      → 透過這個可以一次拿到該公司的 last_filed_ym。
#   2. ajax_t05st08_all (YM, TYPEK)：可指定 YM=民國年月 5 碼，回該月該市場所有申報公司。
#   3. POST /mops/web/ajax_t05st08（帶 form-fm + co_id）：由上面該月拿該公司明細表。
#
# 加速回溯策略：
#   * 先查 last_filed_ym（stock_id 為 key 的 24h 快取）；
#     - 若 as_of ≥ last_filed_ym：直接跳到 last_filed_ym 拿明細—一次命中。
#     - 若 as_of < last_filed_ym：從 as_of 所在月份往回走，上限 last_filed_ym 之前任何月。
#   * 同月 (YM, TYPEK) 申報清單的快取兩層共用，不同使用者可重複命中。
MOPS_REDIRECT_URL_FOR_ALL = "https://mops.twse.com.tw/mops/api/redirectToOld"
_MAX_LOOKBACK_MONTHS_HARD = 240  # 硬上限防呆（MOPS 本表大約 2006 起，240 個月 = 20 年）


def _to_minguo_ym(year: int, month: int) -> str:
    """西元年月 → 民國年月 5 碼字串。例 2024,12 → '11312'。"""
    return f"{year - 1911}{month:02d}"


def _yyyy_mm_iter(start_year: int, start_month: int, max_steps: int):
    """從 (start_year, start_month) 開始往回走，yield 西元 (year, month)。"""
    y, m = start_year, start_month
    for _ in range(max_steps):
        yield y, m
        m -= 1
        if m == 0:
            m = 12
            y -= 1


async def _resolve_typek_for_stock(stock_id: str) -> list[str]:
    """根據 basic 資料推斷該公司 TYPEK；找不到時回傳兩者皆試。"""
    try:
        basic = await get_basic_data()
    except Exception:
        return ["sii", "otc"]
    item = basic.get(stock_id) if isinstance(basic, dict) else None
    market = (item or {}).get("market") if isinstance(item, dict) else None
    if market == "上市":
        return ["sii", "otc"]  # 主要 sii，fallback otc
    if market == "上櫃":
        return ["otc", "sii"]
    return ["sii", "otc"]


async def get_product_revenue_filers(ym: str, market: str) -> list[str]:
    """對外 wrapper：回傳指定民國年月 (YM) 與市場 (market) 下，於 MOPS t05st08_all
    申報“各項產品業務營收”的公司代碼清單（回排序後的 list）。

    參數：
        ym: 民國年月 5碼字串，例 `11312` = 民國 113 年 12 月。
        market: `sii`（上市）或 `otc`（上櫃）。

    用途：PoC SQL 層以此當作 product_revenue 的事件母體 (Rule 15)，
         避免對未申報的 (公司, 月份) 打 API。
    """
    if not ym or not isinstance(ym, str) or len(ym) != 5 or not ym.isdigit():
        return []
    if market not in ("sii", "otc"):
        return []
    try:
        async with mopsov_client.new_client(timeout=30.0, headers=_MOPS_HEADERS) as client:
            co_ids, _form_fields, _url2 = await _fetch_filer_list(client, ym, market)
    except mopsov_client.MopsovStop:
        raise                   # 沒有送出請求（封鎖或時限）：不可變成「查無」
    except Exception as e:
        status, msg, rl = _classify_http_exc(e, MOPS_REDIRECT_URL_FOR_ALL)
        _record_source_error(SourceError(
            source="MOPS",
            url=MOPS_REDIRECT_URL_FOR_ALL,
            status_code=status,
            message=f"get_product_revenue_filers({ym},{market}) failed: {msg}",
            is_rate_limited=rl,
        ))
        return []
    return sorted(co_ids)


def _filer_list_path(ym: str, typek: str):
    return mopsov_client.CACHE_DIR / "product_filers" / f"{ym}_{typek}.json.gz"


def _product_detail_path(ym: str, stock_id: str):
    return mopsov_client.CACHE_DIR / "product_revenue" / ym / f"{stock_id}.json.gz"


def _minguo_ym_final_on(ym: str) -> date:
    return _monthly_final_on(int(ym[:-2]) + 1911, int(ym[-2:]))


def _cached_filer_list(ym: str, typek: str) -> Optional[tuple[set[str], Optional[dict], Optional[str]]]:
    path, final_on = _filer_list_path(ym, typek), _minguo_ym_final_on(ym)
    if (ym, typek) in _mops_filer_cache and not mopsov_client.is_stale(path, final_on):
        return _mops_filer_cache[(ym, typek)]
    page = mopsov_client.read_page(path, final_on)
    if page is None:
        return None
    result = (set(page[0]), page[1], page[2])
    _mops_filer_cache[(ym, typek)] = result
    return result


async def _product_detail(client: httpx.AsyncClient, stock_id: str, ym: str, form_fields: dict, referer: str) -> dict:
    """`_fetch_detail_at` 加磁碟快取；只存解析成功或明確「免申報／無申報」的結果。"""
    path = _product_detail_path(ym, stock_id)
    async with mopsov_client.page_lock("detail", ym, stock_id):
        cached = mopsov_client.read_page(path, _minguo_ym_final_on(ym))
        if cached is not None:
            return cached
        parsed = await _fetch_detail_at(client, stock_id, form_fields, referer)
        if parsed.get("found") or parsed.get("no_data"):
            mopsov_client.write_page(path, parsed)
        return parsed


async def _fetch_filer_list(client: httpx.AsyncClient, ym: str, typek: str) -> tuple[set[str], Optional[dict], Optional[str]]:
    """取得 (YM, TYPEK) 的申報公司清單與 form-fm 欄位。

    回傳：(co_ids_set, form_fields, step2_url)
    set 為空表示 MOPS 明確回「查無資料」（該月該市場無人申報）；其他拿不到清單的情況都拋例外、不快取
    （原本把失敗當成空清單快取 6 小時，(ym, market) 會被當成無人申報）。
    form_fields 為 step2 HTML 內 <form name='fm'> 的所有 hidden input；
    step2_url 用於 step3 的 Referer。
    """
    async with mopsov_client.page_lock("filers", ym, typek):
        cached = _cached_filer_list(ym, typek)
        if cached is not None:
            return cached
        r1 = await mopsov_client.send(
            client, "POST", MOPS_REDIRECT_URL_FOR_ALL,
            json={
                "apiName": "ajax_t05st08_all",
                "parameters": {
                    "YM": ym,
                    "TYPEK": typek,
                    "skind": "",
                    "encodeURIComponent": 1,
                    "step": 1,
                    "firstin": True,
                    "id": "",
                },
            },
        )
        r1.raise_for_status()
        data1 = r1.json()
        url2 = (data1.get("result") or {}).get("url") or data1.get("url")
        if not url2:
            raise UpstreamFetchError(f"redirectToOld gave no URL (code {data1.get('code')})")

        r2 = await mopsov_client.send(client, "GET", url2)
        r2.raise_for_status()
        r2.encoding = r2.encoding or "utf-8"
        html = r2.text

        # 解析 form name='fm' 的 hidden inputs（step3 需要）
        # 重要：MOPS 該頁的 <form name='fm'> 並未閉合，hidden inputs 緊跟 form 開頭出現，
        # 因此不使用 `(.*?)</form>` 匹配，改抓 form open 之後的連續 hidden input。
        import re
        form_fields: dict[str, str] = {}
        form_open = re.search(
            r"<form[^>]*name=['\"]fm['\"][^>]*>",
            html,
            flags=re.IGNORECASE,
        )
        if form_open:
            head = html[form_open.end(): form_open.end() + 1500]
            for im in re.finditer(
                r"<input[^>]+name=[\"']([^\"']+)[\"'][^>]*value=[\"']([^\"']*)[\"']",
                head,
                flags=re.IGNORECASE,
            ):
                form_fields[im.group(1)] = im.group(2)

        # 解析該月該市場的所有公司代號
        # MOPS 清單頁每列「詳細資料」按鈕都帶有 onclick="co_id.value='1323';ajax1(...)"
        co_ids: set[str] = set()
        for m in re.finditer(
            r"co_id\.value\s*=\s*['\"](\d{3,6})['\"]",
            html,
            flags=re.IGNORECASE,
        ):
            co_ids.add(m.group(1))
        # 備援：表格 cell 中的純數字（4~6 碼）
        if not co_ids:
            for m in re.finditer(
                r"<td[^>]*>\s*(\d{4,6})\s*</td>",
                html,
                flags=re.IGNORECASE,
            ):
                co_ids.add(m.group(1))

        mopsov_client.check_table_page(html, bool(co_ids))
        result = (co_ids, form_fields if form_fields else None, url2)
        mopsov_client.write_page(_filer_list_path(ym, typek), [sorted(co_ids), result[1], url2])
        _mops_filer_cache[(ym, typek)] = result
        return result


async def _fetch_detail_at(client: httpx.AsyncClient, stock_id: str, form_fields: dict, referer: str) -> dict:
    """以 step3 POST 取得某月該公司之產品營收明細，回傳 _parse_mops_table() 結果。"""
    payload = dict(form_fields)  # 包含 colorchg/yearmonth/year/month/TYPEK/off/steps/firstin
    payload["co_id"] = stock_id
    # 確保有 encodeURIComponent
    payload.setdefault("encodeURIComponent", "1")

    r = await mopsov_client.send(
        client, "POST", MOPS_T05ST08_URL,
        data=payload,
        headers={
            **_MOPS_HEADERS,
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": referer,
            "Origin": "https://mopsov.twse.com.tw",
        },
    )
    r.raise_for_status()
    r.encoding = r.encoding or "utf-8"
    parsed = _parse_mops_table(r.text)
    return parsed


async def _get_last_filed_ym(stock_id: str) -> Optional[tuple[int, int]]:
    """利用 t05st08（單一公司）取得該公司「最後申報期」的 (西元年, 月)。

    - 主要作用為「加速」：縮短回溯起點。
    - 以 stock_id 為 key 快取 24h（這個值極為穩定—IFRS 上市公司離現在已停止申報多年）。
    - 若該公司從未申報或上游失效，回 None。
    """
    if stock_id in _last_filed_cache:
        return _last_filed_cache[stock_id]

    raw = await get_product_revenue(stock_id)
    if raw.get("error"):
        # 上游失敗（已記 source error）≠「從未申報」：不快取，讓呼叫端回報失敗（I010 同類）
        raise UpstreamFetchError(raw["error"])
    last: Optional[tuple[int, int]] = None
    _last_filed_notes[stock_id] = raw.get("notes")   # 例：外國發行人免申報
    if raw.get("found") and raw.get("year") and raw.get("month"):
        try:
            mg_year = int(raw["year"])
            m = int(raw["month"])
            last = (mg_year + 1911, m)
        except (ValueError, TypeError):
            last = None
    _last_filed_cache[stock_id] = last
    return last


async def get_product_revenue_at(stock_id: str, as_of_year: int, as_of_month: int) -> dict:
    """查詢「指定日期之前的最晚申報期」之主要產品比重。

    參數：
      - stock_id：股票代號
      - as_of_year/as_of_month：西元年月（含當月，由此往回找）

    加速策略：
      1. 先查 last_filed_ym（來自 t05st08、stock_id 為 key 的 24h 快取）。
      2. 若 as_of ≥ last_filed_ym：起點跳到 last_filed_ym，首輪即命中。
      3. 若 as_of < last_filed_ym：從 as_of 往回走；由於 IFRS 後多為年底一次申報，
         可能需數個月才命中上一個年度申報之月。
      4. 若取不到 last_filed_ym，退為全面回溯至硬上限 (240 個月)。

    回傳結構與 `get_product_revenue()` 相同（year/month 為民國年）。
    """
    stock_id = (stock_id or "").strip()
    if not stock_id:
        return {"found": False, "error": "stock_id 不可為空"}

    as_of_t = (as_of_year, as_of_month)
    # 快取 key：以「該月 YM」為粒度（同公司同月之結果穩定）
    start_ym = _to_minguo_ym(as_of_year, as_of_month)
    cache_key = f"{stock_id}@{start_ym}"
    if cache_key in _product_revenue_at_cache:
        return _product_revenue_at_cache[cache_key]

    out: dict = {
        "found": False,
        "year": None,
        "month": None,
        "company_name": None,
        "items": [],
        "sales_return": None,
        "total_revenue": None,
        "notes": None,
        "error": None,
    }

    # 步驟 0：起始月的申報名單已在磁碟而且有這家公司 → 就是答案，省去查最後申報期的 3 次請求。
    listed_typek = next((typek for typek in ("sii", "otc")
                         if (hit := _cached_filer_list(start_ym, typek)) and stock_id in hit[0] and hit[1]), None)

    # 步驟 1：取 last_filed_ym（快取加速）
    try:
        last_filed = as_of_t if listed_typek else await _get_last_filed_ym(stock_id)
    except mopsov_client.MopsovStop:
        raise
    except UpstreamFetchError as e:
        out["error"] = str(e)
        return out          # 不快取：上游恢復後重查

    # 步驟 2：決定回溯起點與上限步數
    if last_filed is None:
        # t05st08 未回傳該公司 — 代表 MOPS 根本沒有此公司任何申報記錄，直接短路。
        exempt = _last_filed_notes.get(stock_id)
        out["notes"] = exempt if exempt and "免申報" in exempt else (
            "公開資訊觀測站查無該公司「各項產品業務營收統計表」任何申報記錄。"
            "可能原因：代號不存在、公司未上市柜、或採用 IFRSs 後未曾自願揭露。"
        )
        _product_revenue_at_cache[cache_key] = out
        return out

    if last_filed <= as_of_t:
        # as_of ≥ last_filed—直接從 last_filed 出發（首輪命中）
        start_y, start_m = last_filed
        max_steps = 6  # 少量預留，防某些月 TYPEK 清單上游未回
        lower_bound = last_filed
    else:
        # as_of < last_filed—從 as_of 往回找。由於 last_filed 看得見，
        # 最多只需走到「該公司出現的趨近」之月，其間仍可能不連續申報，
        # 所以仍使用硬上限，但該公司「必定」能被找到（因為 last_filed 存在）。
        start_y, start_m = as_of_year, as_of_month
        max_steps = _MAX_LOOKBACK_MONTHS_HARD
        lower_bound = None

    typek_order = [listed_typek] if listed_typek else await _resolve_typek_for_stock(stock_id)

    try:
        async with mopsov_client.new_client(timeout=30.0, headers=_MOPS_HEADERS) as client:
            found_at: Optional[tuple[str, str, dict, str]] = None
            for y, m in _yyyy_mm_iter(start_y, start_m, max_steps):
                # 提前終止：走到 last_filed 之前仍未命中 → 出來
                if lower_bound is not None and (y, m) < lower_bound:
                    break
                ym = _to_minguo_ym(y, m)
                for typek in typek_order:
                    co_ids, form_fields, step2_url = await _fetch_filer_list(client, ym, typek)
                    if not co_ids or not form_fields:
                        continue
                    if stock_id in co_ids:
                        found_at = (ym, typek, form_fields, step2_url or MOPS_T05ST08_URL)
                        break
                if found_at:
                    break

            if not found_at:
                if last_filed is not None:
                    lf_mg = last_filed[0] - 1911
                    out["notes"] = (
                        f"該公司最後申報期為民國 {lf_mg}/{last_filed[1]:02d}"
                        f"（西元 {last_filed[0]}/{last_filed[1]:02d}），晚於指定日期。"
                        "「在該日期之前」查無該公司的申報記錄。"
                    )
                else:
                    out["notes"] = (
                        f"自 {as_of_year}/{as_of_month:02d} 起回溯 {max_steps} 個月，"
                        "未在公開資訊觀測站找到該公司之「各項產品業務營收統計表」申報記錄。"
                        "採用 IFRSs 後此表為自願申報，部分公司已停止揭露。"
                    )
                _product_revenue_at_cache[cache_key] = out
                return out

            ym, typek, form_fields, step2_url = found_at
            parsed = await _product_detail(client, stock_id, ym, form_fields, step2_url)
            if parsed.pop("no_data", False):
                out["year"] = form_fields.get("year")
                month_v = form_fields.get("month", "")
                out["month"] = month_v.zfill(2) if month_v else None
                out["notes"] = parsed["notes"]
                _product_revenue_at_cache[cache_key] = out
                return out
            if not parsed.get("found"):
                out["year"] = form_fields.get("year")
                month_v = form_fields.get("month", "")
                out["month"] = month_v.zfill(2) if month_v else None
                out["notes"] = parsed.get("notes") or (
                    f"找到該公司於民國 {form_fields.get('year')}/{month_v} 申報，但解析明細表失敗。"
                )
                # 申報名單有該公司、明細卻解析不到 = MOPS 回了錯誤頁 / WAF 頁：記 source error、不快取
                # （2026-11-26 重建時 7 列；重打即成功）
                record_bad_payload("MOPS", MOPS_T05ST08_URL, {"stat": f"t05st08 detail unparsed {stock_id} {ym}"})
                return out

            out.update(parsed)
    except mopsov_client.MopsovStop:
        raise                   # 沒有送出請求（封鎖或時限）：不可變成「查無」
    except httpx.HTTPError as e:
        status, msg, rl = _classify_http_exc(e, MOPS_REDIRECT_URL)
        _record_source_error(SourceError(
            source="MOPS", url=MOPS_REDIRECT_URL, status_code=status,
            message=msg, is_rate_limited=rl,
        ))
        out["error"] = f"MOPS 連線錯誤：{type(e).__name__}: {str(e)[:120]}"
    except Exception as e:
        _record_source_error(SourceError(
            source="MOPS", url=MOPS_REDIRECT_URL, status_code=None,
            message=f"{type(e).__name__}: {str(e)[:200]}",
        ))
        out["error"] = f"MOPS 處理錯誤：{type(e).__name__}: {str(e)[:120]}"

    if not out.get("error"):  # 上游暫時失敗不快取，下次重試
        _product_revenue_at_cache[cache_key] = out
    return out
