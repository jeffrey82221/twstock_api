"""重大訊息 (material information) of listed (上市) and OTC (上櫃) companies: TWSE / TPEx OpenAPI, collected daily.

Upstream (open data, free, no key; data.gov.tw datasets 18415 / 18418, 政府資料開放授權條款第1版):

    sii  https://openapi.twse.com.tw/v1/opendata/t187ap04_L
    otc  https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O

Neither has a date parameter. A response holds one 發言日期 D and 出表日期 = D + 1; the file is replaced early in
the morning (TWSE about 05:24 Taipei time), also on weekends (seen: Sunday 2025-04-13). So day D can be read for about
24 hours and is then gone. 興櫃 and 公開發行 have no such open data set and are out of scope.

**Archive**: `collect()` is the only code that calls the OpenAPI. It stores the official rows unchanged, one file per
(market, 發言日期, snapshot number), create-only. A rerun without new announcements writes nothing; a response with
additional or changed announcements becomes the next snapshot and the earlier files stay. The archive is the only copy
of the history, so it lives outside the repository and outside /tmp (`MATERIAL_INFO_ARCHIVE_DIR`).
The day comes from 發言日期 in the response, never from the clock.

**Three different answers**: "no announcement" needs a stored snapshot of that market and day; a day without one is
`NotCollectedError`, with the reason; a failed collection is `UpstreamFetchError`. An empty response carries no date, so
it is a failed collection, not a day without announcements.

**Point in time**: an announcement is known at 發言日期 + 發言時間 (`announced_at`, Asia/Taipei); `fetched_at` is when
this system first stored it. 事實發生日 (`event_date`) is only the date of the event. A 更正 / 補充 announcement is a
separate row, the original stays. Name and market are as published that day.

Days that were not collected are answered from the MOPS history page only when `MOPS_MATERIAL_INFO_ENABLED=1`
(app/mops_material_info_source.py, off by default); those rows never enter the archive or the database.
"""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import os
import tempfile
from datetime import date, datetime, time as clock_time, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import httpx

from . import mops_material_info_source as mops
from .mops_material_info_source import TAIPEI, correction_type, session_of
from .sources import SourceError, UpstreamFetchError, _classify_http_exc, _record_source_error

URLS = {
    "sii": "https://openapi.twse.com.tw/v1/opendata/t187ap04_L",
    "otc": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O",
}
SOURCES = {
    "sii": "TWSE OpenAPI 上市公司每日重大訊息（t187ap04_L）",
    "otc": "TPEx OpenAPI 上櫃公司每日重大訊息（mopsfin_t187ap04_O）",
}
MARKET_NAMES = {"sii": "上市", "otc": "上櫃"}
# TPEx uses English names for three fields; TWSE's 主旨 has a trailing space (keys are stripped before the lookup).
ALIASES = {"Date": "出表日期", "SecuritiesCompanyCode": "公司代號", "CompanyName": "公司名稱"}
FIELDS = ("出表日期", "發言日期", "發言時間", "公司代號", "公司名稱", "主旨", "符合條款", "事實發生日", "說明")
_IDENTITY = ("發言日期", "發言時間", "公司代號", "主旨", "符合條款", "事實發生日", "說明")

ARCHIVE_ENV = "MATERIAL_INFO_ARCHIVE_DIR"
DEFAULT_ARCHIVE = Path("~/.local/share/twstock_api/material_info")
PUBLISHED_BY = clock_time(6, 0)  # Taipei time by which the previous day's file is expected
REQUEST_TIMEOUT_S = 30.0
ATTEMPTS = 3
RETRY_WAIT_S = 5.0


class NotCollectedError(Exception):
    """This system has no snapshot for the day. It says nothing about whether there were announcements."""

    def __init__(self, day: date, markets: list[str], reason: str):
        self.day, self.markets, self.reason = day, markets, reason
        names = "、".join(MARKET_NAMES[m] for m in markets)
        super().__init__(f"{names} {day.isoformat()} 沒有收錄（{REASONS[reason]}），不代表當天沒有公告")


REASONS = {
    "nothing_collected": "尚未開始累積",
    "before_start": "早於開始累積的日期",
    "missed": "漏抓，OpenAPI 已不再提供",
    "pending": "還沒抓，OpenAPI 目前仍提供",
    "not_published": "OpenAPI 尚未出表",
    "no_such_snapshot": "沒有這個快照編號",
}


def now_taipei() -> datetime:
    return datetime.now(TAIPEI)


def archive_dir() -> Path:
    return Path(os.environ.get(ARCHIVE_ENV) or DEFAULT_ARCHIVE).expanduser()


# ----------------------------------------------------------------------------- parsing

def _roc_date(value: str) -> Optional[date]:
    """'1151222' -> 2026-12-22; None when blank or not a date."""
    try:
        return datetime.strptime(str(int(value) + 19110000), "%Y%m%d").date()
    except ValueError:
        return None


def _normalize(row: dict[str, Any]) -> dict[str, str]:
    named = {ALIASES.get(k.strip(), k.strip()): v for k, v in row.items()}
    missing = [f for f in FIELDS if f not in named]
    if missing:
        raise UpstreamFetchError(f"layout changed, missing {missing}; got {sorted(named)}")
    return {f: str(named[f] if named[f] is not None else "").replace("\r\n", "\n").replace("\r", "\n").strip()
            for f in FIELDS}


def _announcement_id(market: str, row: dict[str, str]) -> str:
    """OpenAPI has no 序號, so the content is the identity; the company name is not part of it."""
    text = json.dumps([market, *(row[f] for f in _IDENTITY)], ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def snapshot_dates(rows: Any, today: date) -> tuple[date, date]:
    """(發言日期, 出表日期) of a response. Raises unless it is a complete-looking snapshot of exactly one day."""
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise UpstreamFetchError("response is not a list of rows")
    if not rows:
        raise UpstreamFetchError("empty response: it has no 發言日期, so the day is unknown")
    named = [_normalize(r) for r in rows]
    spoken, published = {r["發言日期"] for r in named}, {r["出表日期"] for r in named}
    if len(spoken) != 1 or len(published) != 1:
        raise UpstreamFetchError(f"expected one day, got 發言日期 {sorted(spoken)} 出表日期 {sorted(published)}")
    day, issued = _roc_date(spoken.pop()), _roc_date(published.pop())
    if day is None or issued is None or not day < issued <= today:
        raise UpstreamFetchError(f"implausible dates: 發言日期 {day}, 出表日期 {issued}, today {today}")
    bad = [r["公司代號"] for r in named if not r["公司代號"] or mops._hhmmss(r["發言時間"]) is None]
    if bad:
        raise UpstreamFetchError(f"rows without a stock id or a valid 發言時間: {bad[:5]}")
    return day, issued


def _item(market: str, row: dict[str, str], snapshot_no: int, fetched_at: str) -> dict[str, Any]:
    day, clock = _roc_date(row["發言日期"]), mops._hhmmss(row["發言時間"])
    event = _roc_date(row["事實發生日"])
    clause = "".join(ch for ch in row["符合條款"] if ch.isdigit())
    return {
        "announcement_id": _announcement_id(market, row),
        "stock_id": row["公司代號"], "company_name": row["公司名稱"],
        "market": market, "market_name": MARKET_NAMES[market],
        "spoke_date": day.isoformat(), "spoke_time": clock, "announced_at": f"{day.isoformat()}T{clock}+08:00",
        "session": session_of(clock), "subject": row["主旨"], "correction_type": correction_type(row["主旨"]),
        "clause": int(clause) if clause else None, "event_date": event.isoformat() if event else None,
        "description": row["說明"], "snapshot_no": snapshot_no, "fetched_at": fetched_at,
    }


# ----------------------------------------------------------------------------- archive (create-only files)

def _day_dir(market: str, day: date) -> Path:
    return archive_dir() / market / str(day.year)


def _snapshot_paths(market: str, day: date) -> list[Path]:
    return sorted(_day_dir(market, day).glob(f"{day.isoformat()}.[0-9][0-9][0-9].json.gz"))


def _snapshot_no(path: Path) -> int:
    return int(path.name.split(".")[1])


@lru_cache(maxsize=64)
def _read(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


@lru_cache(maxsize=None)
def _new_ids(path: Path) -> frozenset[str]:
    """Announcements first seen in this snapshot. Files never change, so this is cached for good."""
    market, day = path.parent.parent.name, date.fromisoformat(path.name.split(".")[0])
    earlier = [p for p in _snapshot_paths(market, day) if _snapshot_no(p) < _snapshot_no(path)]
    ids = {_announcement_id(market, _normalize(r)) for r in _read(path)["rows"]}
    return frozenset(ids.difference(*(_new_ids(p) for p in earlier)))


@lru_cache(maxsize=None)
def _header(path: Path) -> dict[str, Any]:
    data = _read(path)
    return {"market": data["market"], "spoke_date": data["spoke_date"], "snapshot_no": _snapshot_no(path),
            "published_date": data["published_date"], "fetched_at": data["fetched_at"], "count": len(_new_ids(path))}


def _snapshot_items(path: Path) -> list[dict[str, Any]]:
    data, wanted, items = _read(path), set(_new_ids(path)), []
    for row in data["rows"]:
        item = _item(data["market"], _normalize(row), _snapshot_no(path), data["fetched_at"])
        if item["announcement_id"] in wanted:
            wanted.discard(item["announcement_id"])  # an exact duplicate row is one announcement
            items.append(item)
    return items


def store(market: str, rows: list[dict[str, Any]], fetched_at: datetime) -> dict[str, Any]:
    """Add a response to the archive. Never changes an existing file."""
    day, issued = snapshot_dates(rows, fetched_at.astimezone(TAIPEI).date())
    result = {"market": market, "spoke_date": day.isoformat(), "published_date": issued.isoformat()}
    ids = {_announcement_id(market, _normalize(r)) for r in rows}
    folder = _day_dir(market, day)
    folder.mkdir(parents=True, exist_ok=True)
    while True:
        existing = _snapshot_paths(market, day)
        fresh = ids.difference(*(_new_ids(p) for p in existing))
        if not fresh:
            return {**result, "status": "already_collected", "new": 0, "snapshot_no": _snapshot_no(existing[-1])}
        number = _snapshot_no(existing[-1]) + 1 if existing else 1
        document = {**result, "fetched_at": fetched_at.astimezone(TAIPEI).isoformat(timespec="seconds"),
                    "url": URLS[market], "rows": rows}
        handle, temporary = tempfile.mkstemp(dir=folder, suffix=".tmp")
        try:
            with os.fdopen(handle, "wb") as raw, gzip.open(raw, "wt", encoding="utf-8") as out:
                json.dump(document, out, ensure_ascii=False)
            os.link(temporary, folder / f"{day.isoformat()}.{number:03d}.json.gz")  # fails if the file exists
            return {**result, "status": "collected", "new": len(fresh), "snapshot_no": number}
        except FileExistsError:
            continue  # another collector stored this number first: compare again
        finally:
            os.unlink(temporary)


def _log_attempt(entry: dict[str, Any]) -> None:
    root = archive_dir()
    root.mkdir(parents=True, exist_ok=True)
    with open(root / "attempts.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


# ----------------------------------------------------------------------------- collecting

async def fetch_rows(market: str) -> list[dict[str, Any]]:
    """The current OpenAPI response. Transport errors, 5xx and unusable bodies are retried; 4xx is not."""
    url = URLS[market]
    for attempt in range(1, ATTEMPTS + 1):
        status, limited = None, False
        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S, follow_redirects=True) as client:
                response = await client.get(url, headers={"User-Agent": "Mozilla/5.0 twstock_api"})
                response.raise_for_status()
            rows = response.json()
            snapshot_dates(rows, now_taipei().date())
            return rows
        except httpx.HTTPError as exc:
            status, message, limited = _classify_http_exc(exc, url)
            message = f"HTTP {status} {message}" if status else message
            error: Exception = exc
        except ValueError as exc:  # not JSON: truncated body or a block page
            message, error = f"response is not JSON: {exc}", exc
        except UpstreamFetchError as exc:
            message, error = str(exc), exc
        if attempt < ATTEMPTS and (status is None or status >= 500):
            await asyncio.sleep(RETRY_WAIT_S)
            continue
        _record_source_error(SourceError(
            source=SOURCES[market].split(" ")[0], url=url, status_code=status, message=message, is_rate_limited=limited))
        raise UpstreamFetchError(f"{url}: {message}") from error
    raise AssertionError("unreachable")


async def collect(market: str) -> dict[str, Any]:
    """Read one market's current file and archive it. Every attempt, failed ones too, is logged in attempts.jsonl."""
    entry: dict[str, Any] = {"attempted_at": now_taipei().isoformat(timespec="seconds"), "market": market}
    try:
        result = store(market, await fetch_rows(market), now_taipei())
    except UpstreamFetchError as exc:
        result = {"market": market, "status": "failed", "error": str(exc)}
    _log_attempt({**entry, **result})
    return result


# ----------------------------------------------------------------------------- coverage

def _served_day(now: datetime) -> date:
    """The latest 發言日期 the OpenAPI should be serving at `now`."""
    return now.date() - timedelta(days=1 if now.time() >= PUBLISHED_BY else 2)


def _collected() -> dict[str, dict[date, list[Path]]]:
    found: dict[str, dict[date, list[Path]]] = {}
    for market in URLS:
        days: dict[date, list[Path]] = {}
        for path in sorted((archive_dir() / market).glob("*/*.json.gz")):
            days.setdefault(date.fromisoformat(path.name.split(".")[0]), []).append(path)
        found[market] = days
    return found


def _reason(day: date, start: Optional[date], now: datetime) -> str:
    if start is None:
        return "nothing_collected"
    served = _served_day(now)
    if day > served:
        return "not_published"
    if day == served:
        return "pending"
    return "before_start" if day < start else "missed"


def _start(collected: dict[str, dict[date, list[Path]]]) -> Optional[date]:
    return min((d for days in collected.values() for d in days), default=None)


def coverage() -> dict[str, Any]:
    """Which days are stored and which are not. Both markets are measured from the first day of either."""
    now, collected = now_taipei(), _collected()
    start, served = _start(collected), _served_day(now)
    markets = []
    for market, days in collected.items():
        expected = [start + timedelta(days=i) for i in range((served - start).days + 1)] if start else []
        absent = [d for d in expected if d not in days]
        markets.append({
            "market": market, "market_name": MARKET_NAMES[market], "source": SOURCES[market],
            "first_date": min(days, default=None), "last_date": max(days, default=None), "collected_days": len(days),
            "missed_dates": [d for d in absent if d < served], "pending_dates": [d for d in absent if d == served],
        })
    return {"start_date": start, "expected_through": served, "checked_at": now.isoformat(timespec="seconds"),
            "markets": markets,
            "snapshots": [_header(p) for days in collected.values() for d in sorted(days) for p in days[d]]}


# ----------------------------------------------------------------------------- reading

async def _mops_day(day: date) -> Optional[tuple[list[dict[str, Any]], str]]:
    """The MOPS history page, only when it is switched on and the day is over."""
    if not mops.enabled() or not mops.MIN_DATE <= day < now_taipei().date():
        return None
    items, _ = await mops.load_day(day)
    fetched_at = mops.cached_at(day)
    return [{**{k: v for k, v in item.items() if k != "seq_no"}, "snapshot_no": None, "fetched_at": fetched_at,
             "announcement_id": hashlib.sha256(
                 json.dumps(["mops", item["stock_id"], item["announced_at"], item["seq_no"]]).encode()).hexdigest()[:16]}
            for item in items], mops.SOURCE


def _sorted(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(items, key=lambda r: (r["spoke_time"] or "", r["stock_id"], r["snapshot_no"] or 0, r["announcement_id"]))


async def get_market_day(market: str, day: date, snapshot_no: Optional[int] = None) -> dict[str, Any]:
    """All announcements of one market and day, or only those first seen in snapshot `snapshot_no`."""
    paths, source = _snapshot_paths(market, day), SOURCES[market]
    if paths:
        chosen = [p for p in paths if snapshot_no in (None, _snapshot_no(p))]
        if not chosen:
            raise NotCollectedError(day, [market], "no_such_snapshot")
        items = [item for p in chosen for item in _snapshot_items(p)]
    else:
        history = await _mops_day(day) if snapshot_no is None else None
        if history is None:
            raise NotCollectedError(day, [market], _reason(day, _start(_collected()), now_taipei()))
        items, source = [i for i in history[0] if i["market"] == market], history[1]
    return {"market": market, "date": day.isoformat(), "snapshot_no": snapshot_no, "found": bool(items),
            "data_date": day.isoformat() if items else None, "count": len(items), "items": _sorted(items),
            "source": source}


async def get_company_day(stock_id: str, day: date) -> dict[str, Any]:
    """One company's announcements. "None" is only answered when both markets of that day are stored."""
    stock_id = stock_id.strip().upper()
    own: list[dict[str, Any]] = []
    sources, absent, reason = [], [], None
    for market in URLS:
        try:
            result = await get_market_day(market, day)
        except NotCollectedError as exc:
            absent.append(market)
            reason = reason or exc.reason
            continue
        sources.append(result["source"])
        own += [i for i in result["items"] if i["stock_id"].upper() == stock_id]
    if not own and absent:
        raise NotCollectedError(day, absent, reason)
    return {"stock_id": stock_id, "as_of": day.isoformat(), "found": bool(own),
            "data_date": day.isoformat() if own else None, "count": len(own), "items": _sorted(own),
            "source": "；".join(dict.fromkeys(sources))}
