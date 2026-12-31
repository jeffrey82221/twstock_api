"""FinMind TaiwanStockNews source adapter."""
from __future__ import annotations

import asyncio
import os
from datetime import date, datetime
from typing import Any, Optional

import httpx
from cachetools import TTLCache

from .errors import UpstreamFetchError, UpstreamQuotaError
from .sources import SourceError, _classify_http_exc, _record_source_error

API_URL = "https://api.finmindtrade.com/api/v4/data"
DATASET = "TaiwanStockNews"
# FinMind has next to no news before this month: 2026-12-31, 423 companies on one day each and TSMC and Hon Hai on 26 more
# days (I086). An empty day before it means "not collected", not "no news".
MIN_DATE = date(2021, 2, 1)

_day_cache: TTLCache[tuple[str, date], list[dict[str, Any]]] = TTLCache(maxsize=4096, ttl=21600)
_cache_lock = asyncio.Lock()


def _failure(message: str, stock_id: str, day: date, status: Optional[int] = None, quota: bool = False) -> UpstreamFetchError:
    """Recorded and answered as 503: a timeout used to be an unlogged 500, which nothing could tell from a bug of ours."""
    url = f"{API_URL}?dataset={DATASET}&data_id={stock_id}&start_date={day}"
    _record_source_error(SourceError(source="FinMind", url=url, status_code=status, message=message, is_rate_limited=quota))
    return (UpstreamQuotaError if quota else UpstreamFetchError)(f"FinMind {DATASET}: {message}")


async def _fetch_day(stock_id: str, day: date) -> list[dict[str, Any]]:
    cache_key = (stock_id, day)
    async with _cache_lock:
        cached = _day_cache.get(cache_key)
    if cached is not None:
        return cached

    headers = {}
    token = os.getenv("FINMIND_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    params = {"dataset": DATASET, "data_id": stock_id, "start_date": day.isoformat()}
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            response = await client.get(API_URL, params=params, headers=headers)
            response.raise_for_status()
        payload = response.json()
    except httpx.HTTPError as exc:
        status, message, limited = _classify_http_exc(exc, API_URL)
        raise _failure(message, stock_id, day, status, quota=limited or status == 402) from exc
    except ValueError as exc:
        raise _failure(f"not JSON: {response.text[:100]!r}", stock_id, day, response.status_code) from exc
    if not isinstance(payload, dict) or payload.get("status") != 200:
        status, message = (payload.get("status"), payload.get("msg")) if isinstance(payload, dict) else (None, payload)
        raise _failure(f"unexpected answer: {str(message)[:100]!r}", stock_id, day, status if isinstance(status, int) else None, quota=status == 402)
    rows = payload.get("data") or []
    async with _cache_lock:
        _day_cache[cache_key] = rows
    return rows


def _row_datetime(row: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(str(row["date"]).replace("Z", "+00:00"))


def _dedupe_by_link(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同一個 link 只留一列（I018）：FinMind 以「標題版本＋來源」為單位，「不斷更新」的文章會有多個標題版本，
    Yahoo股市／奇摩股市轉載同一 link 時 source 不同。保留時間最新的那一列（最後的標題）；沒有 link 的列照留。"""
    latest: dict[str, dict[str, Any]] = {}
    keep: list[dict[str, Any]] = []
    for row in rows:
        link = (row.get("link") or "").strip()
        if not link:
            keep.append(row)
            continue
        prev = latest.get(link)
        if prev is None or _row_datetime(row) > _row_datetime(prev):
            latest[link] = row
    return keep + list(latest.values())


async def get_news(stock_id: str, as_of: date) -> dict[str, Any]:
    normalized_id = stock_id.strip()
    if not normalized_id:
        raise ValueError("stock_id must not be empty")
    rows = _dedupe_by_link(await _fetch_day(normalized_id, as_of))
    if rows:
        return {
            "found": True,
            "stock_id": normalized_id,
            "as_of": as_of.isoformat(),
            "data_date": as_of.isoformat(),
            "items": sorted(rows, key=_row_datetime, reverse=True),
            "source": "FinMind TaiwanStockNews",
        }
    return {
        "found": False,
        "stock_id": normalized_id,
        "as_of": as_of.isoformat(),
        "data_date": None,
        "items": [],
        "source": "FinMind TaiwanStockNews",
    }