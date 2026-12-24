"""MOPS 重大訊息 (material information) — one full-market page per calendar day.

Upstream (free, no key, UTF-8 HTML), probed 2026-12-24:

    POST https://mopsov.twse.com.tw/mops/web/ajax_t05st02
      form: step=1 step00=0 firstin=1 off=1 TYPEK=all year=<民國年> month=<MM> day=<DD>

Each row is a small form whose hidden inputs carry every field, including the full text:
`h{i}0` company name, `h{i}1` stock id, `h{i}2` 發言日期 (YYYYMMDD), `h{i}3` 發言時間 (HMMSS, not zero padded, `0` = not given),
`h{i}4` 主旨, `h{i}5` 序號, `h{i}6` 符合條款, `h{i}7` 事實發生日 (YYYYMMDD, `0` = not given), `h{i}8` 說明.

**Day boundary**: the page of day D says "本日重大訊息包含前一日17:30以後之訊息": it holds (D-1) 17:30 – D 24:00.
Every announcement of D is therefore on D's own page, and the rows of D-1 on it are duplicates of D-1's page.
This module keeps only 發言日期 == D.

**Point in time**: an announcement is known at 發言日期 + 發言時間 (`announced_at`, Asia/Taipei). 事實發生日
(`event_date`) is the date of the event; it can be before or after the announcement and is never a known date.
更正 / 補充 announcements are separate rows with their own time; the original row stays.

**Not point in time**: company name and market (`sii` / `otc` / `rotc` / `pub`) are MOPS's *current* values, also on
old pages. A company that has since delisted shows as `pub`, so filtering history by market drops it (survivorship).
All four markets are returned and `market` is only a label.

**No data vs failure**: MOPS answers an empty day with "查無…重大訊息資料". Only that text counts as "no
announcements"; any other page without rows (block page, truncated page, new layout) raises `UpstreamFetchError`.
"""
from __future__ import annotations

import gzip
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx

from . import mopsov_client
from .sources import (
    SourceError, UpstreamBudgetExceeded, UpstreamFetchError, _classify_http_exc, _record_source_error,
    run_within_budget,
)

T05ST02_URL = "https://mopsov.twse.com.tw/mops/web/ajax_t05st02"
SOURCE = "MOPS 公開資訊觀測站 當日重大訊息（t05st02）"
TAIPEI = ZoneInfo("Asia/Taipei")
MIN_DATE = date(1992, 12, 29)  # first day with an announcement; the 60 earlier non-Sundays probed all answer 查無
CACHE_ROOT = mopsov_client.CACHE_DIR / "material_info" / "v2"  # v2: time `0` is null
TODAY_TTL_S = 10 * 60
REQUEST_TIMEOUT_S = 15.0
ATTEMPTS = 2
MARKET_NAMES = {"sii": "上市", "otc": "上櫃", "rotc": "興櫃", "pub": "公開發行"}

_EMPTY = re.compile(r"查無\s*\d+/\d+/\d+\s*之重大訊息資料")
_BLOCKED = re.compile(r"因為安全性考量|FOR SECURITY REASONS|查詢過於頻繁|Overrun", re.I)
_ROW_START = "<form action='/mops/web/ajax_t05st02'"
_MARKET = re.compile(r'TYPEK\.value="(\w+)"')

_today_cache: dict[date, tuple[float, list[dict[str, Any]]]] = {}


def taipei_today() -> date:
    return datetime.now(TAIPEI).date()


# ----------------------------------------------------------------------------- parsing

def _text(value: str) -> str:
    return html.unescape(value).replace("\r\n", "\n").replace("\r", "\n").strip()


def _yyyymmdd(value: str) -> Optional[date]:
    try:
        return datetime.strptime(value.strip(), "%Y%m%d").date()
    except ValueError:
        return None  # `0`: the company left 事實發生日 empty


def _hhmmss(value: str) -> Optional[str]:
    if not value.strip().strip("0"):
        return None  # blank or `0`: time not recorded. 00:00:00 would date it before the open (look-ahead)
    digits = value.strip().zfill(6)
    try:
        return datetime.strptime(digits, "%H%M%S").strftime("%H:%M:%S")
    except ValueError:
        return None


def session_of(spoke_time: Optional[str]) -> Optional[str]:
    """Clock position against today's 09:00–13:30 regular session (it does not know holidays)."""
    if spoke_time is None:
        return None
    if spoke_time < "09:00:00":
        return "before_open"
    return "trading_hours" if spoke_time <= "13:30:00" else "after_close"


def correction_type(subject: str) -> Optional[str]:
    """`更正` / `補充` when the subject says so; a text label, MOPS has no such field."""
    return next((word for word in ("更正", "補充") if word in subject), None)


def _fields(chunk: str, i: int) -> list[str]:
    values = []
    for k in range(9):
        closing = rf"<input type='hidden' name='h{i}{k + 1}'" if k < 8 else r"<input type='button'"
        match = re.search(rf"name='h{i}{k}' value='(.*?)'>\s*{closing}", chunk, re.S)
        if match is None:
            raise UpstreamFetchError(f"layout changed, row {i} has no field h{i}{k}")
        values.append(match.group(1))
    return values


def parse_day(page: str, day: date) -> list[dict[str, Any]]:
    """All announcements whose 發言日期 is `day`, in time order. Raises on anything but a valid page."""
    chunks = page.split(_ROW_START)[1:]
    if not chunks:
        if _EMPTY.search(page):
            return []
        reason = "blocked" if _BLOCKED.search(page) else "unexpected page without rows"
        raise UpstreamFetchError(f"{reason}: {page[:120]!r}")
    if "</html>" not in page[-200:]:
        raise UpstreamFetchError(f"truncated page ({len(page)} chars)")
    items = []
    for i, chunk in enumerate(chunks):
        name, stock_id, spoke_date, spoke_time, subject, seq_no, clause, event_date, description = _fields(chunk, i)
        market = _MARKET.search(chunk)
        spoke = _yyyymmdd(spoke_date)
        if spoke not in (day, day - timedelta(days=1)):
            raise UpstreamFetchError(f"row {i} has 發言日期 {spoke_date!r}")
        if spoke != day:
            continue  # (D-1) 17:30 or later: belongs to D-1
        clock = _hhmmss(spoke_time)
        event = _yyyymmdd(event_date)
        subject = _text(subject)
        market_code = market.group(1) if market else None
        items.append({
            "stock_id": _text(stock_id),
            "company_name": _text(name),
            "market": market_code,
            "market_name": MARKET_NAMES.get(market_code or ""),
            "spoke_date": day.isoformat(),
            "spoke_time": clock,
            "announced_at": f"{day.isoformat()}T{clock}+08:00" if clock else None,
            "session": session_of(clock),
            "seq_no": int(seq_no) if seq_no.strip().isdigit() else None,
            "subject": subject,
            "correction_type": correction_type(subject),
            "clause": (int(clause) or None) if clause.strip().isdigit() else None,  # 0 = not given (1990s rows)
            "event_date": event.isoformat() if event else None,
            "description": _text(description),
        })
    items.sort(key=lambda r: (r["spoke_time"] or "", r["stock_id"], r["seq_no"] or 0))
    return items


# ----------------------------------------------------------------------------- fetching

def _cache_path(day: date) -> Path:
    return CACHE_ROOT / str(day.year) / f"{day.isoformat()}.json.gz"


def _cache_read(day: date) -> Optional[list[dict[str, Any]]]:
    try:
        with gzip.open(_cache_path(day), "rt", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, EOFError, json.JSONDecodeError):
        return None


def _cache_write(day: date, items: list[dict[str, Any]]) -> None:
    path = _cache_path(day)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8") as handle:
        json.dump(items, handle, ensure_ascii=False)
    temporary.replace(path)


async def _post_day(day: date) -> str:
    form = {"encodeURIComponent": "1", "step": "1", "step00": "0", "firstin": "1", "off": "1", "TYPEK": "all",
            "year": str(day.year - 1911), "month": f"{day.month:02d}", "day": f"{day.day:02d}"}
    headers = {"User-Agent": "Mozilla/5.0 twstock_api"}
    async with mopsov_client.new_client(timeout=REQUEST_TIMEOUT_S, headers=headers) as client:
        response = await mopsov_client.send(client, "POST", T05ST02_URL, data=form)
        response.raise_for_status()
        return response.content.decode("utf-8", errors="replace")


async def _fetch_day(day: date) -> list[dict[str, Any]]:
    for attempt in range(1, ATTEMPTS + 1):
        status: Optional[int] = None
        limited = False
        try:
            return parse_day(await _post_day(day), day)
        except mopsov_client.MopsovStop:
            raise
        except httpx.HTTPError as exc:
            status, message, limited = _classify_http_exc(exc, T05ST02_URL)
            # 4xx / redirects (blocked) are not retried: asking again only prolongs a block.
            if attempt < ATTEMPTS and (status is None or status >= 500):
                continue
            error: Exception = exc
        except UpstreamFetchError as exc:
            message, error = str(exc), exc
        _record_source_error(SourceError(
            source="MOPS", url=T05ST02_URL, status_code=status, message=message, is_rate_limited=limited))
        raise UpstreamFetchError(f"MOPS t05st02 {day}: {message}") from error
    raise AssertionError("unreachable")


async def load_day(day: date) -> tuple[list[dict[str, Any]], bool]:
    """(announcements of `day`, is_complete). Finished days are cached on disk and never refetched, so a later
    change on MOPS does not overwrite what was first read; today is cached for TODAY_TTL_S only."""
    async with mopsov_client.page_lock("material_info", day):
        cached = _cache_read(day)
        if cached is not None:
            return cached, True
        hit = _today_cache.get(day)
        if hit and time.monotonic() - hit[0] < TODAY_TTL_S and day == taipei_today():
            return hit[1], False
        complete = day < taipei_today()  # decided before the request: a page read at 23:59 is not final
        items = await _fetch_day(day)
        if complete:
            _cache_write(day, items)
        else:
            _today_cache.clear()
            _today_cache[day] = (time.monotonic(), items)
        return items, complete


async def _load_for_api(day: date) -> tuple[list[dict[str, Any]], bool]:
    try:
        return await run_within_budget(load_day(day))
    except UpstreamBudgetExceeded as exc:
        raise UpstreamFetchError(f"MOPS t05st02 {day}: {exc}") from None


async def get_market_day(day: date) -> dict[str, Any]:
    items, complete = await _load_for_api(day)
    return {
        "date": day.isoformat(), "found": bool(items), "data_date": day.isoformat() if items else None,
        "is_complete": complete, "count": len(items), "items": items, "source": SOURCE,
    }


async def get_company_day(stock_id: str, day: date) -> dict[str, Any]:
    items, complete = await _load_for_api(day)
    stock_id = stock_id.strip().upper()
    own = [item for item in items if item["stock_id"].upper() == stock_id]
    return {
        "stock_id": stock_id, "as_of": day.isoformat(), "found": bool(own),
        "data_date": day.isoformat() if own else None,
        "is_complete": complete, "count": len(own), "items": own, "source": SOURCE,
    }
