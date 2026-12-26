"""已下市（終止上市／終止上櫃）公司名單與「某日是否仍上市」查詢（verify_questions I034 方案 A）。

上游：
  * TWSE 終止上市：`GET https://openapi.twse.com.tw/v1/company/suspendListingCsvAndHtml`
    → [{"DelistingDate": "115/11/18", "Company": "永冠-KY", "Code": "1589"}, ...]（2001 起）
  * TPEx 終止上櫃：`POST https://www.tpex.org.tw/www/zh-tw/company/deListed`
    form `date=ALL&response=json&paging-offset=0&paging-size=N`
    → {"tables": [{"fields": [代號, 名稱, 終止上櫃日期(民國 111-11-11), 原因, 網址], "data": [...], "totalCount": N}]}
    不帶 paging-size 只回 10 筆。終止上櫃包含「轉上市」（原因多為業務規則第 12 條之 2）。

合併規則（`merge_delisted`）：
  * 只收**不在現行上市櫃清單**的代號（現行公司由 `load_basic_table()` 負責，行為不變）。
  * 同一代號在兩份名單都出現（先上櫃、轉上市、再終止上市）時，依終止日排序成 `market_history`：
    終止日之前的最後一段市場別就是那天的市場別。
  * 代號會重複使用（例：2301 在 TWSE 2001 年終止名單，現在仍上市）：現行清單優先，因此不受影響；
    兩家已下市公司共用代號時只有最後一段區間正確（本系統的取樣從 2017-05 起，影響可忽略）。
  * 名單沒有上市日與產業別：`listing_date` 留空，產業別不提供（MOPS 也已移除下市公司，見 I034）。

`listed_info(code, on)`：現行清單有 → 現行資料；否則已下市名單有、且 `on` 早於終止日 → 帶當時市場別的列；
否則 None。給 adapter 在 `load_basic_table()` 查不到時退回使用。
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import date
from typing import Any, Optional

import httpx
from cachetools import TTLCache

from . import sources
from .sources import (
    SourceError,
    UpstreamFetchError,
    _classify_http_exc,
    _http_get,
    _record_source_error,
    load_basic_table,
)

logger = logging.getLogger(__name__)

TWSE_DELISTED_URL = "https://openapi.twse.com.tw/v1/company/suspendListingCsvAndHtml"
TPEX_DELISTED_URL = "https://www.tpex.org.tw/www/zh-tw/company/deListed"
TPEX_PAGE_SIZE = 5000
# 單次等待上限（httpx 的每階段逾時：這麼久沒有收到任何資料才算卡住）。名單很小（TWSE 18 KB、TPEx 71 KB），
# 2026-12 本機每次 0.1–0.2 秒。原本 TPEx 是 60 秒且不重試，卡住一次就超過 Postgres 的 45 秒 http.timeout_msec。
ATTEMPT_TIMEOUT_S = 10.0
ATTEMPTS = 3
# `/api/companies/delisted` 整個請求的上限。只限制等待的請求；共用的載入本身會跑完並寫入快取。
TOTAL_BUDGET_S = 35.0
SOURCE = "TWSE OpenAPI suspendListingCsvAndHtml + TPEx company/deListed"

_cache: TTLCache = TTLCache(maxsize=2, ttl=60 * 60 * 24)
_lock = asyncio.Lock()
# 目前正在讀哪個上游（None = 沒有在讀）。只供診斷：呼叫端自己的時間上限用完時，可以指出在等誰。
loading_from: Optional[str] = None

# 合併後（排除 -DR）每個市場的筆數下限（2026-12-02：不在現行清單的終止上市 263、終止上櫃 441）。
# 在載入層檢查：非空但被截斷的名單（例：TWSE 只回 1 筆）不得回傳或快取，否則缺的公司整段 TTL 被判成查無資料。
MIN_COUNTS = {"上市": 200, "上櫃": 300}


def market_counts(table: dict[str, dict]) -> dict[str, int]:
    """各市場的已下市公司數（排除臺灣存託憑證 -DR，與 /api/companies/delisted 相同口徑）。"""
    return {m: sum(1 for r in table.values() if r["market"] == m and not r["company_name"].endswith("-DR"))
            for m in MIN_COUNTS}


def short_markets(table: dict[str, dict]) -> dict[str, int]:
    """筆數低於 MIN_COUNTS 的市場 → 實際筆數；空 dict 代表完整。"""
    return {m: n for m, n in market_counts(table).items() if n < MIN_COUNTS[m]}


def roc_to_iso(value: Any) -> Optional[str]:
    """'115/11/18'、'090/01/20'、'111-11-11' → 'YYYY-MM-DD'；無法解析回 None。"""
    m = re.fullmatch(r"\s*(\d{2,3})[/-](\d{1,2})[/-](\d{1,2})\s*", str(value or ""))
    if not m:
        return None
    try:
        return date(int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return None


def parse_twse_delisted(rows: Any) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("TWSE delisted list is empty or invalid")
    out = []
    for r in rows:
        if not isinstance(r, dict):
            raise ValueError("TWSE delisted list contains an invalid row")
        code, day = str(r.get("Code") or "").strip(), roc_to_iso(r.get("DelistingDate"))
        if not code or not day:
            raise ValueError("TWSE delisted list contains an invalid row")
        out.append({"stk_code": code, "company_name": str(r.get("Company") or "").strip(),
                    "market": "上市", "delisting_date": day, "reason": None})
    return out


def parse_tpex_delisted(payload: Any) -> list[dict]:
    tables = (payload or {}).get("tables") if isinstance(payload, dict) else None
    if not tables:
        return []
    table = tables[0] or {}
    fields = table.get("fields") or []
    idx = {name: i for i, name in enumerate(fields)}
    i_code, i_name = idx.get("股票代號", 0), idx.get("公司名稱", 1)
    i_day, i_reason = idx.get("終止上櫃日期", 2), idx.get("終止上櫃原因", 3)
    out = []
    for r in table.get("data") or []:
        if not isinstance(r, list) or len(r) <= max(i_code, i_day):
            continue
        code, day = str(r[i_code] or "").strip(), roc_to_iso(r[i_day])
        if code and day:
            reason = str(r[i_reason]).strip() if len(r) > i_reason and r[i_reason] else None
            out.append({"stk_code": code, "company_name": str(r[i_name] or "").strip(),
                        "market": "上櫃", "delisting_date": day, "reason": reason})
    return out


def tpex_total_count(payload: Any) -> Optional[int]:
    try:
        return int(payload["tables"][0]["totalCount"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def merge_delisted(events: list[dict], current_codes: set[str]) -> dict[str, dict]:
    by_code: dict[str, list[dict]] = {}
    for e in events:
        if e["stk_code"] in current_codes:
            continue
        by_code.setdefault(e["stk_code"], []).append(e)
    merged: dict[str, dict] = {}
    for code, evs in by_code.items():
        evs.sort(key=lambda e: (e["delisting_date"], e["market"]))
        last = evs[-1]
        merged[code] = {
            "stock_id": code,
            "stk_code": code,
            "company_name": last["company_name"],
            "short_name": last["company_name"],
            "market": last["market"],
            "delisting_date": last["delisting_date"],
            "reason": last["reason"],
            "market_history": [{"market": e["market"], "until": e["delisting_date"]} for e in evs],
            "listing_date": "",
            "industry_code": "",
            "paid_in_capital": None,
            "delisted": True,
        }
    return merged


async def _fetch_twse_rows() -> Any:
    return await _http_get(TWSE_DELISTED_URL, timeout=ATTEMPT_TIMEOUT_S, retries=ATTEMPTS, source_name="TWSE")


async def _fetch_tpex_payload() -> Any:
    form = {"date": "ALL", "response": "json", "paging-offset": "0", "paging-size": str(TPEX_PAGE_SIZE)}
    for attempt in range(1, ATTEMPTS + 1):
        try:
            async with httpx.AsyncClient(timeout=ATTEMPT_TIMEOUT_S, follow_redirects=True,
                                         headers={"User-Agent": "Mozilla/5.0"}) as client:
                r = await client.post(TPEX_DELISTED_URL, data=form)
                r.raise_for_status()
                return r.json()
        except Exception as e:  # noqa: BLE001 - classified and recorded below
            status, msg, rl = _classify_http_exc(e, TPEX_DELISTED_URL)
            if attempt == ATTEMPTS:
                _record_source_error(SourceError(
                    source="TPEx", url=TPEX_DELISTED_URL, status_code=status, message=msg, is_rate_limited=rl))
                raise
            logger.warning("TPEx delisted list attempt %d/%d failed status=%s :: %s", attempt, ATTEMPTS, status, msg)
            await asyncio.sleep(0.6 * attempt)


async def load_delisted_table() -> dict[str, dict]:
    """代號 → 已下市公司資料（不含現行上市櫃）；不完整來源不得回傳或快取。"""
    global loading_from
    if "merged" in _cache:
        return _cache["merged"]
    async with _lock:
        if "merged" in _cache:
            return _cache["merged"]
        events: list[dict] = []
        try:
            loading_from = "TWSE"
            twse_rows = parse_twse_delisted(await _fetch_twse_rows())
            events += twse_rows
        except Exception as e:  # noqa: BLE001 - one market failing must not hide the other
            logger.warning("TWSE delisted list failed: %s", e)
            raise UpstreamFetchError(f"TWSE delisted list failed: {e}") from e
        finally:
            loading_from = None
        try:
            loading_from = "TPEx"
            payload = await _fetch_tpex_payload()
            rows = parse_tpex_delisted(payload)
            total = tpex_total_count(payload)
            if total is None or total <= 0 or total != len(rows):
                raise ValueError(f"TPEx delisted list incomplete: {len(rows)} of {total}")
            events += rows
        except Exception as e:  # noqa: BLE001
            logger.warning("TPEx delisted list failed: %s", e)
            raise UpstreamFetchError(f"TPEx delisted list failed: {e}") from e
        finally:
            loading_from = None
        try:
            current_table = await load_basic_table()
        except Exception as e:  # noqa: BLE001
            logger.warning("current listed-company list failed: %s", e)
            raise UpstreamFetchError(f"current listed-company list failed: {e}") from e
        merged = merge_delisted(events, set(current_table))
        short = short_markets(merged)
        if short:
            logger.warning("delisted-company list incomplete: %s", short)
            raise UpstreamFetchError(f"delisted-company list is incomplete: {short}")
        _cache["left_tpex"] = {r["stk_code"]: r["delisting_date"] for r in rows if r["stk_code"] in current_table}
        _cache["merged"] = merged
        return merged


async def left_tpex_on(stock_id: str) -> Optional[str]:
    """現行公司曾經終止上櫃的日期（ISO；多半是轉上市）；沒有 → None。現行清單的上市日看不出更早的上櫃期間。"""
    await load_delisted_table()
    return _cache.get("left_tpex", {}).get(stock_id)


def loading_source() -> str:
    """現行清單或已下市名單目前正在讀哪個上游（下市名單的載入最後也會讀現行清單，所以兩個標記都看）。"""
    return loading_from or sources.basic_table_loading_from or "TWSE/TPEx"


def market_on(row: dict, on: date) -> Optional[str]:
    """已下市公司在 `on` 當天的市場別；`on` 不早於最後終止日 → None（已不在市場上）。"""
    for seg in row.get("market_history") or []:
        if on.isoformat() < seg["until"]:
            return seg["market"]
    return None


async def listed_info(stock_id: str, on: date) -> Optional[dict]:
    """`on` 當天仍上市櫃的公司資料：現行清單優先，其次已下市名單（終止日之前）。"""
    code = (stock_id or "").strip()
    current = (await load_basic_table()).get(code)
    if current:
        return current
    row = (await load_delisted_table()).get(code)
    if not row:
        return None
    market = market_on(row, on)
    if market is None:
        return None
    return {**row, "market": market}


async def delisted_on(stock_id: str, on: date) -> Optional[dict]:
    """只查已下市名單：`on` 早於終止日 → 帶當時市場別的列，否則 None。

    adapter 先用自己的 `load_basic_table()` 查現行公司（測試會 patch 那個名字），查不到才呼叫這裡。
    """
    row = (await load_delisted_table()).get((stock_id or "").strip())
    if not row:
        return None
    market = market_on(row, on)
    return {**row, "market": market} if market else None
