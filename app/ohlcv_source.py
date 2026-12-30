"""OHLCV 歷史行情資料源（TWSE + TPEx 融合）。

提供 `get_ohlcv(stk_code, from_date, to_date)` — 依 (股票, 日期範圍) 智能切換上游：

  * range_days ≤ 7 → 逐日呼叫 per-day 全市場 endpoint，從全市場 payload filter 出該股：
      - 上市：`https://www.twse.com.tw/exchangeReport/MI_INDEX?response=csv&date=YYYYMMDD&type=ALLBUT0999`（Big5 CSV）
      - 上櫃：`https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?date=YYYY/MM/DD&id=&response=json&type=EW`
    優點：同一日多支股票查詢共用單一 payload；適合當日 / 本週監控。
  * range_days > 7  → 逐月呼叫 per-stock-per-month endpoint（單股單月整月日 K）：
      - 上市：`https://www.twse.com.tw/exchangeReport/STOCK_DAY?response=json&date=YYYYMMDD&stockNo=XXXX`
      - 上櫃：`https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock?code=XXXX&date=YYYY/MM/DD&id=&response=json`
    優點：一次回傳約 20 個交易日、成本 1/20；適合歷史回填。

輸出統一 schema（單位對齊到「股 / 元」）：
  {trade_date, open, high, low, close, volume, trade_value, transaction_count, change}

**磁碟 cache**：
  * per-day 全市場 payload：/tmp/ohlcv_cache/{market}/{YYYYMMDD}.json.gz
  * per-stock-per-month（僅「已結束的月份」且上游 stat=OK）：
    /tmp/ohlcv_cache/{twse_stock_day|tpex_trading_stock}/{stk_code}/{YYYYMM01}.json.gz
    已結束月份的日 K 不會再變；當月仍每日更新，不 cache。pg_ivm 的 raw_ohlcv_monthly 與
    ohlcv_daily 兩個 IMMV 會各呼叫一次 /api/ohlcv（GUC 記憶活不過單一 IMMV 維護），
    uvicorn 多 worker 下記憶體 cache 也不共用，因此用磁碟 cache 讓第二次呼叫不再打 TWSE / TPEx。
  容器內 /tmp（重啟即消失）。

**整個請求的時限**（`TOTAL_BUDGET_S`）：超過就回 `reason="upstream_timeout"`，`error` 寫明在等哪個上游與日期。
  已經開始的下載不會中斷，跑完照常寫磁碟 cache；同一個檔案正在下載時，後來的請求會等同一份，不另外打上游。
"""
from __future__ import annotations

import asyncio
import csv
import gzip
import json
import logging
import os
import re
from datetime import date, datetime, timedelta
from io import StringIO
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

import httpx

from .delisted_source import delisted_on, loading_source
from .local_dirs import TMP, local_dir
from .request_deadline import run_with_deadline, shared
from .sources import (
    SourceError,
    _classify_http_exc,
    _http_get,
    UpstreamFetchError,
    _record_source_error,
    ensure_source_errors_buffer,
    get_source_errors,
    load_basic_table,
    record_bad_payload,
    source_error_causes,
    tpex_payload_state,
    twse_payload_state,
)

logger = logging.getLogger("twstock_api.ohlcv")

CACHE_ROOT = local_dir(TMP / "ohlcv_cache")
SMART_SWITCH_DAY_THRESHOLD = 7  # ≤7 天走 per-day 全市場，>7 天走 per-stock-per-month
MAX_RANGE_DAYS = 366  # endpoint 對外契約：一次最多 366 天

# TWSE STOCK_DAY (per-stock-per-month) 官方 hard block：查詢日期小於此值 → server 回
#   {"stat": "查詢日期小於99年1月4日，請重新查詢!", "total": 0}
# MI_INDEX (per-day-market) 下限較寬（民國 93/2/11 = 2004-02-11），
# 因此上市個股任何 from < 此日期都必須強走 per_day_market 才能取得完整資料。
TWSE_STOCK_DAY_MIN_DATE = date(2010, 1, 4)

# 一次 `/api/ohlcv` 請求的整體時間上限，必須明顯低於 Postgres 的 `http.timeout_msec`（45 秒）。
TOTAL_BUDGET_S = 35.0
# 單次等待上限（httpx 的每階段逾時：這麼久沒有收到任何資料才算卡住）。重試次數維持原樣（被封鎖時不多打），
# 只縮短等待，讓單一檔案每次都卡住時仍能在 TOTAL_BUDGET_S 內得到明確的失敗原因：
#   MI_INDEX 3 × 10 + 0.6 + 1.2 = 31.8 秒；其他 2 × 15 + 0.6 = 30.6 秒。
# 原本是 30 秒 × 3 與 20–30 秒 × 2，最長 41–92 秒，資料庫會先放棄。
MI_INDEX_ATTEMPT_TIMEOUT_S = 10.0
ATTEMPT_TIMEOUT_S = 15.0


# =============================================================================
# 內部：磁碟 cache（per-day 全市場 payload）
# =============================================================================

def _cache_path(market: str, d: date) -> Path:
    return CACHE_ROOT / market / f"{d.strftime('%Y%m%d')}.json.gz"


def _cache_read(market: str, d: date) -> Optional[Any]:
    p = _cache_path(market, d)
    if not p.exists():
        return None
    try:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:  # 損壞就丟掉重抓
        logger.warning("ohlcv cache read failed %s: %s (discarding)", p, e)
        try:
            p.unlink()
        except Exception:
            pass
        return None


def _cache_write(market: str, d: date, payload: Any) -> None:
    p = _cache_path(market, d)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        # 原子寫：先寫到 .tmp 再 rename
        # tmp 名含 pid：多 worker 同時寫同一檔時不會互相覆蓋 tmp
        tmp = p.with_suffix(p.suffix + f".{os.getpid()}.tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        tmp.replace(p)
    except Exception as e:
        logger.warning("ohlcv cache write failed %s: %s", p, e)


def _is_completed_month(month_start: date, today: Optional[date] = None) -> bool:
    """month_start 所在月份是否已結束（嚴格早於今天所在月份）。"""
    today = today or date.today()
    return (month_start.year, month_start.month) < (today.year, today.month)


# =============================================================================
# 內部：共用下載
# =============================================================================

# (上游, 檔案, 股票或 "", 日期) → 正在進行的下載。完成就移除，之後由磁碟 cache 接手。
_downloads: dict[tuple, asyncio.Task] = {}


def _join_download(key: tuple, fetch: Callable[[], Awaitable[Any]]) -> asyncio.Task:
    """同一個檔案正在下載就回那個 task，否則開始下載。"""
    task = _downloads.get(key)
    if task is None:
        task = asyncio.ensure_future(fetch())
        _downloads[key] = task

        def _forget(done: asyncio.Task) -> None:
            if _downloads.get(key) is done:
                del _downloads[key]
        task.add_done_callback(_forget)
    return task


class _Pending:
    """一批並行下載中還沒完成的項目，逾時時只列出真正還在等的日期。"""

    def __init__(self, source: str, name: str, stk_code: str = ""):
        self.source, self.name, self.stk_code = source, name, stk_code
        self.items: list[str] = []

    def describe(self) -> str:
        return " ".join(filter(None, (self.name, self.stk_code, ", ".join(sorted(self.items)))))

    async def get(self, d: date, label: str, fetch: Callable[[], Awaitable[Any]]) -> Any:
        self.items.append(label)
        key = (self.source, self.name, self.stk_code, d)
        result = await shared(lambda: _join_download(key, fetch), self.describe, self.source)
        self.items.remove(label)        # 不用 finally：被取消（期限到）時要留著，才說得出在等誰
        return result


# =============================================================================
# 內部：日期工具
# =============================================================================

def _month_starts(from_d: date, to_d: date) -> list[date]:
    """列出 [from_d, to_d] 涵蓋的所有月份的 1 號。"""
    out: list[date] = []
    y, m = from_d.year, from_d.month
    while (y, m) <= (to_d.year, to_d.month):
        out.append(date(y, m, 1))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def _iter_dates(from_d: date, to_d: date):
    d = from_d
    while d <= to_d:
        yield d
        d += timedelta(days=1)


_ROC_SLASH_RE = re.compile(r"\s*(\d{2,3})/(\d{1,2})/(\d{1,2})(?!\d)")


def _parse_roc_slash(roc: str) -> Optional[date]:
    """民國年 'YYY/MM/DD' → date；失敗回 None。

    日期後面的註記符號忽略：TPEx tradingStock 把掛牌首日寫成 `115/09/03*`（I042），
    原本 `int("03*")` 失敗，整列被丟掉。
    """
    m = _ROC_SLASH_RE.match(str(roc)) if roc is not None else None
    if not m:
        return None
    try:
        return date(int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _parse_num(s: Any) -> Optional[float]:
    """把含千分位逗號 / 前導 + / 空白的字串轉 float；轉不出來回 None。"""
    if s is None:
        return None
    txt = str(s).strip().replace(",", "").lstrip("+")
    if txt in ("", "-", "--", "X", "x"):
        return None
    try:
        return float(txt)
    except Exception:
        return None


# =============================================================================
# TWSE STOCK_DAY — per-stock-per-month
# =============================================================================

TWSE_STOCK_DAY_URL = "https://www.twse.com.tw/exchangeReport/STOCK_DAY"


def _record_unparsed(source: str, url: str, raw_count: int) -> None:
    """上游回 OK 且有資料列、卻一列都解析不出來：欄位或日期格式變了，不是「無交易」。

    這種回應不可快取成空結果（I010：完成月份／歷史日期會被永久凍結成資料空洞）。
    """
    _record_source_error(SourceError(
        source=source, url=url, status_code=None,
        message=f"{raw_count} raw rows but none parsed (layout changed?)",
    ))


def _record_partially_unparsed(source: str, url: str, raw_count: int, parsed_count: int) -> None:
    """部分列解析失敗（I042：首日列被默默丟掉）。仍回傳解析出的列，但記錄下來、不快取。"""
    _record_source_error(SourceError(
        source=source, url=url, status_code=None,
        message=f"{raw_count} raw rows but only {parsed_count} parsed (row annotation?)",
    ))


async def _fetch_twse_stock_day(stk_code: str, month_start: date) -> list[dict]:
    """回傳指定股票、指定月份的日 K 陣列（原始 payload rows，未 filter 日期範圍）。"""
    cache_key = f"twse_stock_day/{stk_code}"
    cacheable = _is_completed_month(month_start)
    if cacheable:
        cached = _cache_read(cache_key, month_start)
        if cached is not None:
            return cached
    url = f"{TWSE_STOCK_DAY_URL}?response=json&date={month_start.strftime('%Y%m%d')}&stockNo={stk_code}"
    try:
        data = await _http_get(url, timeout=ATTEMPT_TIMEOUT_S, retries=2, source_name="TWSE")
    except Exception as exc:
        # 不回 []：空月會被 route 以 200 回傳並凍結在 pop（2026-11-26 重建時 454 個空月，I010 同類）
        raise UpstreamFetchError(
            f"TWSE STOCK_DAY request failed for {stk_code} {month_start:%Y-%m}: {_classify_http_exc(exc, url)[1]}") from exc
    state = twse_payload_state(data)
    if state == "error" and str((data or {}).get("stat") or "").startswith("查詢日期小於"):
        state = "no_data"           # STOCK_DAY 下限（2010-01-04）以前的月份：明確的無資料回應
    if state == "error":
        record_bad_payload("TWSE", url, data)
        raise UpstreamFetchError(f"TWSE STOCK_DAY unexpected payload for {stk_code} {month_start:%Y-%m}")
    if state == "no_data":          # 該月無交易（尚未上市 / 已下市 / 停止交易）
        return []
    raw = data.get("data") or []
    rows = _normalize_twse_stock_day_rows(raw, stk_code)
    if raw and not rows:
        _record_unparsed("TWSE", url, len(raw))
        raise UpstreamFetchError(f"TWSE STOCK_DAY unparsed rows for {stk_code} {month_start:%Y-%m}")
    if len(rows) < len(raw):
        _record_partially_unparsed("TWSE", url, len(raw), len(rows))
        cacheable = False           # 不快取殘缺的月份：修好解析後重爬就會拿到完整月份
    if cacheable:
        _cache_write(cache_key, month_start, rows)
    return rows


def _normalize_twse_stock_day_rows(rows: list[list], stk_code: str) -> list[dict]:
    """TWSE STOCK_DAY data 欄位順序：
       [0]日期(民國)  [1]成交股數  [2]成交金額  [3]開盤  [4]最高  [5]最低
       [6]收盤  [7]漲跌  [8]成交筆數  [9]註記
    """
    out: list[dict] = []
    for r in rows:
        if len(r) < 9:
            continue
        d = _parse_roc_slash(r[0])
        if not d:
            continue
        out.append({
            "trade_date": d.isoformat(),
            "stk_code": stk_code,
            "open": _parse_num(r[3]),
            "high": _parse_num(r[4]),
            "low": _parse_num(r[5]),
            "close": _parse_num(r[6]),
            "volume": _parse_num(r[1]),
            "trade_value": _parse_num(r[2]),
            "transaction_count": _parse_num(r[8]),
            "change": _parse_num(r[7]),
        })
    return out


# =============================================================================
# TWSE MI_INDEX — per-day 全市場 CSV（Big5, ms950）
# =============================================================================

TWSE_MI_INDEX_URL = "https://www.twse.com.tw/exchangeReport/MI_INDEX"


async def _fetch_twse_mi_index_day(d: date) -> dict[str, dict]:
    """回傳 stk_code -> row dict（該日全上市股票）。cache miss 時打上游、寫磁碟 cache。

    只有明確休市（TWSE 回空 body）才回 `{}`；下載失敗或錯誤頁拋 `UpstreamFetchError`，
    讓 `get_ohlcv` 回 502，不會把失敗日當成休市略過、回 200 的不完整資料（I010）。
    """
    cached = _cache_read("twse", d)
    if cached is not None:
        return cached

    url = f"{TWSE_MI_INDEX_URL}?response=csv&date={d.strftime('%Y%m%d')}&type=ALLBUT0999"
    text: Optional[str] = None
    last_exc: Optional[Exception] = None
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(
                timeout=MI_INDEX_ATTEMPT_TIMEOUT_S, follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 (twstock_api)"},
            ) as client:
                r = await client.get(url)
                r.raise_for_status()
                # TWSE 回 Big5（ms950）
                text = r.content.decode("ms950", errors="replace")
            break
        except Exception as e:
            last_exc = e
            if attempt < 2:
                await asyncio.sleep(0.6 * (attempt + 1))
    if text is None:
        assert last_exc is not None
        status, msg, rl = _classify_http_exc(last_exc, url)
        _record_source_error(SourceError(
            source="TWSE", url=url, status_code=status, message=msg, is_rate_limited=rl,
        ))
        raise UpstreamFetchError(f"TWSE MI_INDEX request failed for {d}: {msg}")

    if not text.strip():
        parsed: dict[str, dict] = {}       # 非交易日：TWSE 回空 body
    else:
        parsed = _parse_twse_mi_index_csv(text, d)
        if not parsed:                     # 有內容卻解析不出個股區塊 = 封鎖頁 / 錯誤頁（I010）
            record_bad_payload("TWSE", url, {"stat": text[:80]})
            raise UpstreamFetchError(f"TWSE MI_INDEX unexpected payload for {d}")
    if parsed or d < date.today():
        _cache_write("twse", d, parsed)
    return parsed


def _parse_twse_mi_index_csv(text: str, d: date) -> dict[str, dict]:
    """從 MI_INDEX CSV 抽出「證券代號」個股區塊，回 stk_code -> row。

    CSV 是多區塊格式：找到 header 行含 `"證券代號","證券名稱",...` 之後開始收，
    每列以 `="XXXX"` 起頭（Excel 防前導 0 轉義），直到遇到非 `="` 起頭列或空白列。

    個股區塊欄位順序（16 欄）：
      [0]證券代號  [1]證券名稱  [2]成交股數  [3]成交筆數  [4]成交金額
      [5]開盤價  [6]最高價  [7]最低價  [8]收盤價  [9]漲跌(+/-)  [10]漲跌價差
      [11]最後揭示買價  [12]最後揭示買量  [13]最後揭示賣價  [14]最後揭示賣量  [15]本益比
    """
    out: dict[str, dict] = {}
    reader = csv.reader(StringIO(text))
    in_stock_block = False
    for row in reader:
        if not row:
            in_stock_block = False
            continue
        first = row[0].strip() if row[0] else ""
        if first == "證券代號" and len(row) >= 15:
            in_stock_block = True
            continue
        if not in_stock_block:
            continue
        # 有效個股列：first 形如 ="2330" 或直接 2330
        code = first.lstrip("=").strip('"').strip()
        if not code or not code[0].isdigit():
            in_stock_block = False
            continue
        if len(row) < 11:
            continue
        # 漲跌方向 (+/-) 與漲跌價差組合成 signed change。
        # 方向是 `X`（除權息日，價差欄填 0.00）或其他非 +/-/空白的註記時 change = None，
        # 與 STOCK_DAY 的 `X0.00` → None 一致（I043：原本保留 0.00，除權息日被記成平盤）。
        sign = row[9].strip() if len(row) > 9 else ""
        diff_txt = row[10].strip() if len(row) > 10 else ""
        change: Optional[float] = _parse_num(diff_txt) if sign in ("+", "-", "") else None
        if change is not None and sign == "-":
            change = -change
        out[code] = {
            "trade_date": d.isoformat(),
            "stk_code": code,
            "open": _parse_num(row[5]),
            "high": _parse_num(row[6]),
            "low": _parse_num(row[7]),
            "close": _parse_num(row[8]),
            "volume": _parse_num(row[2]),
            "trade_value": _parse_num(row[4]),
            "transaction_count": _parse_num(row[3]),
            "change": change,
        }
    return out


# =============================================================================
# TPEx tradingStock — per-stock-per-month JSON
# =============================================================================

TPEX_TRADING_STOCK_URL = "https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock"


async def _fetch_tpex_trading_stock(stk_code: str, month_start: date) -> list[dict]:
    cache_key = f"tpex_trading_stock/{stk_code}"
    cacheable = _is_completed_month(month_start)
    if cacheable:
        cached = _cache_read(cache_key, month_start)
        if cached is not None:
            return cached
    url = (
        f"{TPEX_TRADING_STOCK_URL}?code={stk_code}"
        f"&date={month_start.strftime('%Y/%m/%d')}&id=&response=json"
    )
    try:
        data = await _http_get(url, timeout=ATTEMPT_TIMEOUT_S, retries=2, source_name="TPEx")
    except Exception as exc:
        raise UpstreamFetchError(
            f"TPEx tradingStock request failed for {stk_code} {month_start:%Y-%m}: {_classify_http_exc(exc, url)[1]}") from exc
    if not isinstance(data, dict) or str(data.get("stat") or "").lower() != "ok":
        record_bad_payload("TPEx", url, data)
        raise UpstreamFetchError(f"TPEx tradingStock unexpected payload for {stk_code} {month_start:%Y-%m}")
    tables = data.get("tables") or []
    rows = tables[0].get("data") if tables else []
    out = _normalize_tpex_trading_stock_rows(rows or [], stk_code)
    if rows and not out:
        _record_unparsed("TPEx", url, len(rows))
        raise UpstreamFetchError(f"TPEx tradingStock unparsed rows for {stk_code} {month_start:%Y-%m}")
    if len(out) < len(rows):
        _record_partially_unparsed("TPEx", url, len(rows), len(out))
        cacheable = False           # 不快取殘缺的月份（I042）
    if cacheable:
        _cache_write(cache_key, month_start, out)
    return out


def _normalize_tpex_trading_stock_rows(rows: list[list], stk_code: str) -> list[dict]:
    """TPEx tradingStock data 欄位順序：
       [0]日期(民國)  [1]成交張數(*1000=股)  [2]成交仟元(*1000=元)
       [3]開盤  [4]最高  [5]最低  [6]收盤  [7]漲跌  [8]筆數
    """
    out: list[dict] = []
    for r in rows:
        if len(r) < 9:
            continue
        d = _parse_roc_slash(r[0])
        if not d:
            continue
        vol_shares = _parse_num(r[1])
        val_ktwd = _parse_num(r[2])
        out.append({
            "trade_date": d.isoformat(),
            "stk_code": stk_code,
            "open": _parse_num(r[3]),
            "high": _parse_num(r[4]),
            "low": _parse_num(r[5]),
            "close": _parse_num(r[6]),
            "volume": vol_shares * 1000 if vol_shares is not None else None,
            "trade_value": val_ktwd * 1000 if val_ktwd is not None else None,
            "transaction_count": _parse_num(r[8]),
            "change": _parse_num(r[7]),
        })
    return out


# =============================================================================
# TPEx dailyQuotes — per-day 全市場 JSON
# =============================================================================

TPEX_DAILY_QUOTES_URL = "https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes"


async def _fetch_tpex_daily_quotes(d: date) -> dict[str, dict]:
    """回傳 stk_code -> row dict（該日全上櫃股票）；休市回 `{}`，上游失敗拋 `UpstreamFetchError`。"""
    quotes = await fetch_tpex_daily_quotes_checked(d)
    if quotes is None:
        raise UpstreamFetchError(f"TPEx dailyQuotes failed for {d}")
    return quotes


async def fetch_tpex_daily_quotes_checked(d: date) -> Optional[dict[str, dict]]:
    """同 `_fetch_tpex_daily_quotes`，但上游失敗回 `None`（不 cache），與非交易日的 `{}` 區分。"""
    cached = _cache_read("tpex", d)
    if cached is not None:
        return cached

    url = (
        f"{TPEX_DAILY_QUOTES_URL}?date={d.strftime('%Y/%m/%d')}"
        f"&id=&response=json&type=EW"
    )
    try:
        data = await _http_get(url, timeout=ATTEMPT_TIMEOUT_S, retries=2, source_name="TPEx")
    except Exception:
        return None
    if tpex_payload_state(data, d) == "error":
        record_bad_payload("TPEx", url, data)   # 不 cache：限流 / 錯誤不是非交易日（I010）
        return None

    parsed = _parse_tpex_daily_quotes(data, d)  # 非交易日：stat ok + 空表 → {}
    tables = data.get("tables") or []
    raw_rows = (tables[0].get("data") or []) if tables else []
    if raw_rows and not parsed:                 # 主表有資料卻解析不出來 ≠ 休市，不 cache
        _record_unparsed("TPEx", url, len(raw_rows))
        return None
    if parsed or d < date.today():
        _cache_write("tpex", d, parsed)
    return parsed


def _parse_tpex_daily_quotes(data: dict, d: date) -> dict[str, dict]:
    """TPEx dailyQuotes payload 結構：
       {stat: 'ok', date: 'YYYYMMDD', tables: [
           {title:'上櫃股票行情', fields:[...], data:[[...], ...]},
           {title:'管理股票', ...}, ...
       ]}
       取 tables[0]（上櫃股票行情主表）。欄位順序（實測）：
       [0]代號  [1]名稱  [2]收盤  [3]漲跌  [4]開盤  [5]最高  [6]最低
       [7]均價  [8]成交股數  [9]成交金額(元)  [10]成交筆數  [11..]買賣揭示 etc.
    """
    out: dict[str, dict] = {}
    tables = data.get("tables") or []
    if not tables:
        return out
    rows = tables[0].get("data") or []
    for r in rows:
        if len(r) < 11:
            continue
        code = str(r[0]).strip()
        if not code:
            continue
        out[code] = {
            "trade_date": d.isoformat(),
            "stk_code": code,
            "open": _parse_num(r[4]),
            "high": _parse_num(r[5]),
            "low": _parse_num(r[6]),
            "close": _parse_num(r[2]),
            "volume": _parse_num(r[8]),       # 已是「股」
            "trade_value": _parse_num(r[9]),  # 已是「元」
            "transaction_count": _parse_num(r[10]),
            "change": _parse_num(r[3]),
        }
    return out


# =============================================================================
# 對外主函式
# =============================================================================

async def _resolve_market(stk_code: str, on: Optional[date] = None) -> Optional[str]:
    """回傳 '上市' / '上櫃' / None（查無）。

    現行清單查不到時，退回已下市名單（`on` 早於終止日才算，I034）。
    """
    basic = await load_basic_table()
    row = basic.get(stk_code)
    if not row and on is not None:
        row = await delisted_on(stk_code, on)
    if not row:
        return None
    return row.get("market")


def _market_ranges(row: dict, from_date: date, to_date: date) -> list[tuple[str, date, date]]:
    ranges = []
    start = from_date
    for segment in row.get("market_history") or []:
        end_of_segment = min(to_date, date.fromisoformat(segment["until"]) - timedelta(days=1))
        if start <= end_of_segment:
            ranges.append((segment["market"], start, end_of_segment))
        start = max(start, date.fromisoformat(segment["until"]))
        if start > to_date:
            break
    return ranges


async def get_ohlcv(
    stk_code: str,
    from_date: date,
    to_date: date,
) -> dict:
    """依 (股票, 日期範圍) 智能切換上游取得日 OHLCV。

    回傳：
      {
        "found": bool,           # 是否有查到 market；range 內無交易日 rows=[] 但 found=True
        "stk_code": str,
        "market": "上市" | "上櫃" | None,
        "from_date": "YYYY-MM-DD",
        "to_date": "YYYY-MM-DD",
        "strategy": "per_day_market" | "per_stock_month",
        "rows": [ {trade_date, stk_code, open, high, low, close,
                   volume, trade_value, transaction_count, change}, ... ],
        "source": str,
      }

    交易日排序遞增。單位統一：volume=股、trade_value=元、金額欄位 float。

    失敗時 `found=False`、`rows=[]`，`error` 寫明上游與日期：
      * `reason="upstream_error"`：上游失敗（endpoint 回 502）
      * `reason="upstream_timeout"`：超過 TOTAL_BUDGET_S（endpoint 回 504）；下載會繼續，之後的呼叫可沿用
    """
    ensure_source_errors_buffer()
    seen = len(get_source_errors())
    try:
        result = await run_with_deadline(_get_ohlcv(stk_code, from_date, to_date), TOTAL_BUDGET_S)
    except UpstreamFetchError as exc:       # _get_ohlcv 自己處理上游失敗，傳到這裡的只有期限到
        result = {
            "found": False, "stk_code": stk_code, "market": None,
            "from_date": from_date.isoformat(), "to_date": to_date.isoformat(),
            "strategy": "", "rows": [], "source": None, "reason": "upstream_timeout", "error": str(exc),
        }
    if result.get("reason"):
        recorded = source_error_causes(seen)
        if recorded and result["error"] not in recorded:
            result["error"] += f" [{recorded}]"
        logger.error("[ohlcv] %s stk_code=%s %s..%s :: %s",
                     result["reason"], stk_code, from_date, to_date, result["error"])
    return result


async def _get_ohlcv(stk_code: str, from_date: date, to_date: date) -> dict:
    try:
        basic = await shared(load_basic_table, "listed-company list", loading_source)
        company = basic.get(stk_code)
        if company:
            current_market = company.get("market")
            ranges = [(current_market, from_date, to_date)] if current_market else []
        else:
            delisted = await shared(
                lambda: delisted_on(stk_code, from_date), "delisted-company list", loading_source)
            ranges = _market_ranges(delisted, from_date, to_date) if delisted else []
    except UpstreamFetchError as exc:
        return {
            "found": False, "stk_code": stk_code, "market": None,
            "from_date": from_date.isoformat(), "to_date": to_date.isoformat(),
            "strategy": "", "rows": [], "source": None, "reason": "upstream_error", "error": str(exc),
        }

    if not ranges:
        return {
            "found": False,
            "stk_code": stk_code,
            "market": None,
            "from_date": from_date.isoformat(),
            "to_date": to_date.isoformat(),
            "strategy": "",
            "rows": [],
            "source": "basic_table_lookup",
        }

    try:
        rows = []
        strategies = []
        for market, range_start, range_end in ranges:
            range_days = (range_end - range_start).days + 1
            strategy = "per_day_market" if range_days <= SMART_SWITCH_DAY_THRESHOLD else "per_stock_month"
            if market == "上市" and range_start < TWSE_STOCK_DAY_MIN_DATE:
                strategy = "per_day_market"
            strategies.append(strategy)
            if strategy == "per_day_market":
                rows.extend(await _collect_per_day_market(stk_code, market, range_start, range_end))
            else:
                rows.extend(await _collect_per_stock_month(stk_code, market, range_start, range_end))
    except UpstreamFetchError as exc:
        # route 回 502：不被 DB http_cache 快取，也不會以「該月無交易」凍結進 pop
        return {
            "found": False, "stk_code": stk_code, "market": market,
            "from_date": from_date.isoformat(), "to_date": to_date.isoformat(),
            "strategy": strategy, "rows": [], "source": None, "reason": "upstream_error", "error": str(exc),
        }

    rows.sort(key=lambda x: x["trade_date"])
    market = ranges[0][0]
    strategy = strategies[0] if len(strategies) == 1 else "per_market_segments"
    return {
        "found": True,
        "stk_code": stk_code,
        "market": market,
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "strategy": strategy,
        "rows": rows,
        "source": (
            "TWSE + TPEx (market-history segments)" if strategy == "per_market_segments" else
            "TWSE MI_INDEX (per-day)" if strategy == "per_day_market" and market == "上市" else
            "TPEx dailyQuotes (per-day)" if strategy == "per_day_market" and market == "上櫃" else
            "TWSE STOCK_DAY (per-stock-per-month)" if market == "上市" else
            "TPEx tradingStock (per-stock-per-month)"
        ),
    }


async def _collect_per_day_market(
    stk_code: str, market: str, from_d: date, to_d: date,
) -> list[dict]:
    """逐日呼叫全市場 endpoint，filter 出指定 stk_code。同 batch 內並發拉最多 5 個日期。"""
    fetch = _fetch_twse_mi_index_day if market == "上市" else _fetch_tpex_daily_quotes
    pending = _Pending("TWSE", "MI_INDEX") if market == "上市" else _Pending("TPEx", "dailyQuotes")
    days = list(_iter_dates(from_d, to_d))
    sem = asyncio.Semaphore(5)

    async def _one(d: date) -> Optional[dict]:
        async with sem:
            day_map = await pending.get(d, d.isoformat(), lambda: fetch(d))
        return day_map.get(stk_code) if day_map else None

    results = await asyncio.gather(*(_one(d) for d in days))
    return [r for r in results if r is not None]


async def _collect_per_stock_month(
    stk_code: str, market: str, from_d: date, to_d: date,
) -> list[dict]:
    """逐月呼叫 per-stock-per-month endpoint，並 filter 到 [from_d, to_d]。並發最多 3 個月。"""
    fetch = _fetch_twse_stock_day if market == "上市" else _fetch_tpex_trading_stock
    pending = _Pending("TWSE", "STOCK_DAY", stk_code) if market == "上市" else _Pending("TPEx", "tradingStock", stk_code)
    months = _month_starts(from_d, to_d)
    sem = asyncio.Semaphore(3)

    async def _one(m: date) -> list[dict]:
        async with sem:
            return await pending.get(m, f"{m:%Y-%m}", lambda: fetch(stk_code, m))

    per_month = await asyncio.gather(*(_one(m) for m in months))
    from_iso, to_iso = from_d.isoformat(), to_d.isoformat()
    out: list[dict] = []
    for month_rows in per_month:
        for r in month_rows:
            if from_iso <= r["trade_date"] <= to_iso:
                out.append(r)
    return out
