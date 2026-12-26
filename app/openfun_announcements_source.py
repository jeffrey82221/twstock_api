"""OpenFun (歐噴) announcement archive: material information of listed companies since 2013, with full text.

    POST https://elastic-mopsov.api.openfun.app/mopsov_announcements/_search   (Elasticsearch, read only)

It is a second copy of what MOPS publishes, kept apart from `mops_material_info_source` (the official page, which wins
when both have a row). Only material information is read: `hyperlink` contains `ajax_t05sr01_1`; the other types
(financial statements, annual reports, meeting documents …, about three quarters of the index) carry no text, only a link.
Checked 2026-12-26 against the official day pages of 56 days in 2013–2026 (numbers: db/poc/README.md,
`openfun_material_info`). `detail` is not indexed there, so searching the text needs the local database.

**Point in time**: `announced_at` = 發言日期＋發言時間, as in the official source. 事實發生日 is only the event's date.
更正 / 補充 announcements are separate rows with their own time.

**What is not in it** (each is reported, never silently "no announcement"):
* delisted companies (survivorship bias): all 161 that left TWSE / TPEx from 2013 to 2025 have no row at all. The ten
  that left in 2026 do, but four of them (3426, 3454, 4987, 6806) stop in 2025-11 or 2025-12, months before they left:
  OpenFun filled its 2025-12-10 – 2026-07-19 hole after they were gone (`SCOPE_NOTE`);
* the time before a company was listed on TWSE / TPEx (`SCOPE_NOTE`);
* a stretch of a day the crawler lost: `coverage_status` / `coverage_gaps`, found by `find_gaps` from the
  ten-minute counts of all announcement types, or confirmed against the official page (`CONFIRMED_GAPS`);
* most announcements after 23:50 since 2022-07 (`late_night_incomplete`);
* the text of about 5% of the rows: `has_detail=false`, `description=null`.

**Who counts as listed**: OpenFun's `market` is empty for nearly every row since 2026-07-27, when emerging-market
companies also started to appear. `_listing_basis` decides from the official lists (listing dates, delisted companies,
transfers from TPEx to TWSE) whether the company was listed on the day it spoke; the others are left out and counted
in `excluded_count`.
"""
from __future__ import annotations

import gzip
import json
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

from . import delisted_source, openfun_client
from .mops_material_info_source import correction_type, session_of, taipei_today
from .sources import (
    SourceError, UpstreamBudgetExceeded, UpstreamFetchError, _record_source_error, load_basic_table, run_within_budget,
)

SEARCH_URL = "https://elastic-mopsov.api.openfun.app/mopsov_announcements/_search"
SOURCE = f"{openfun_client.ATTRIBUTION}公告快易查歷史庫；原始來源：公開資訊觀測站（MOPS）重大訊息"
SCOPE_NOTE = ("不含 2025 年底以前下市、下櫃的公司（直接回測有存活者偏誤），2026 年才下市的公司可能缺最後幾個月，"
              "也不含公司上市櫃前（例如興櫃時期）的公告")
MIN_DATE = date(2013, 1, 1)
SETTLE_DAYS = 3              # the full text is added after the announcement; younger days are not kept on disk
CACHE_ROOT = Path.home() / ".cache" / "twstock_api" / "openfun" / "material_info" / "v1"
RECENT_TTL_S = 10 * 60
PAGE_SIZE = 1000             # the busiest day so far has 1,634 rows

# Days compared with the official page: rows are missing in the window …
CONFIRMED_GAPS = {
    date(2022, 11, 10): ("17:10", "17:30"),
    date(2026, 11, 12): ("10:20", "16:00"),     # nothing until 15:10, then about 40% missing
}
# … or nothing is: MOPS itself was quiet.
CHECKED_COMPLETE = frozenset({
    date(2014, 6, 8), date(2015, 4, 5), date(2016, 3, 21), date(2016, 5, 24), date(2020, 2, 21), date(2020, 2, 29),
    date(2021, 4, 25), date(2026, 7, 8),
})
LATE_NIGHT_INCOMPLETE_FROM = date(2022, 7, 1)
GAP_MIN_EXPECTED = 50        # announcements of all types that the neighbouring half hours lead one to expect
_BINS = 144                  # ten-minute bins

_FIELDS = ["company_id", "company_name", "market", "subject", "hyperlink", "spoke_at", "has_detail",
           "detail.說明", "detail.事實發生日", "detail.符合條款"]   # not the spokesperson's name and phone number
_LISTED_LABELS = {"上市", "上櫃"}
_recent: dict[date, tuple[float, dict[str, Any]]] = {}


# ----------------------------------------------------------------------------- parsing

def _roc_date(value: Any) -> Optional[str]:
    match = re.match(r"\s*(\d{2,3})/(\d{1,2})/(\d{1,2})", str(value or ""))
    if not match:
        return None
    try:
        return date(int(match[1]) + 1911, int(match[2]), int(match[3])).isoformat()
    except ValueError:
        return None


def _text(value: Any) -> str:
    return str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def parse_hit(hit: dict[str, Any], day: date) -> dict[str, Any]:
    """One announcement. The identity (company, time, sequence number) is in the link to the MOPS page."""
    source = hit.get("_source") or {}
    query = {k.upper(): v[0] for k, v in parse_qs(urlsplit(source.get("hyperlink") or "").query).items()}
    try:
        stock_id, seq_no = query["COMPANY_ID"].strip(), int(query["SEQ_NO"])
        spoke = datetime.strptime(query["SPOKE_DATE"] + query["SPOKE_TIME"].zfill(6), "%Y%m%d%H%M%S")
        indexed = datetime.fromisoformat(source["spoke_at"])
    except (KeyError, ValueError, TypeError) as exc:
        raise UpstreamFetchError(f"OpenFun: row without a usable MOPS link or time ({type(exc).__name__})") from None
    if spoke.date() != day or indexed.replace(tzinfo=None) != spoke or stock_id != source.get("company_id"):
        raise UpstreamFetchError(f"OpenFun: link and fields disagree for {stock_id} {spoke.isoformat()}")
    detail = source.get("detail") or {}
    has_detail = bool(source.get("has_detail")) and bool(_text(detail.get("說明")))
    clause = re.search(r"\d+", str(detail.get("符合條款") or ""))
    subject, clock = _text(source.get("subject")), spoke.strftime("%H:%M:%S")
    return {
        "stock_id": stock_id,
        "company_name": _text(source.get("company_name")),
        "openfun_market": source.get("market") or None,
        "spoke_date": day.isoformat(),
        "spoke_time": clock,
        "announced_at": f"{day.isoformat()}T{clock}+08:00",
        "session": session_of(clock),
        "seq_no": seq_no,
        "subject": subject,
        "correction_type": correction_type(subject),
        "clause": (int(clause[0]) or None) if clause else None,
        "event_date": _roc_date(detail.get("事實發生日")),
        "has_detail": has_detail,
        "description": _text(detail.get("說明")) if has_detail else None,
    }


def merge_copies(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per (company, time, sequence number); the copy with the text wins, then the one with a market."""
    best: dict[tuple, dict[str, Any]] = {}
    for item in items:
        key = (item["spoke_time"], item["stock_id"], item["seq_no"])
        rank = (item["has_detail"], item["openfun_market"] is not None)
        if key not in best or rank > (best[key]["has_detail"], best[key]["openfun_market"] is not None):
            best[key] = item
    return [best[key] for key in sorted(best)]


def find_gaps(bins: list[int]) -> list[dict[str, Any]]:
    """Empty stretches between 08:00 and 23:00 that are too long for how busy the half hours around them are.

    `bins`: announcements of all types per ten minutes. The expected number is the lower of the two neighbouring
    rates times the length. GAP_MIN_EXPECTED is above every ordinary lunch break or quiet evening of 2013–2026.
    """
    gaps, i = [], 48
    while i < 138:
        if bins[i]:
            i += 1
            continue
        end = next((j for j in range(i, _BINS) if bins[j]), _BINS)
        expected = min(sum(bins[i - 3:i]), sum(bins[end:end + 3])) / 3 * (end - i)
        if expected >= GAP_MIN_EXPECTED:
            gaps.append({"from": _clock(i), "to": _clock(end)})
        i = end
    return gaps


def _clock(index: int) -> str:
    return f"{index // 6:02d}:{index % 6}0"


def coverage(day: date, bins: list[int]) -> tuple[str, list[dict[str, Any]]]:
    if day in CONFIRMED_GAPS:
        start, end = CONFIRMED_GAPS[day]
        return "gap_confirmed", [{"from": start, "to": end}]
    gaps = [] if day in CHECKED_COMPLETE else find_gaps(bins)
    return ("gap_suspected" if gaps else "no_gap_found"), gaps


# ----------------------------------------------------------------------------- listed on that day?

async def _listing_basis(stock_id: str, day: date, label: Optional[str]) -> Optional[str]:
    """`official_list` / `openfun_market`, or None when nothing says the company was listed on `day`."""
    current = (await load_basic_table()).get(stock_id)
    if current:
        listed_on = str(current.get("listing_date") or "")
        if listed_on and listed_on <= day.strftime("%Y%m%d"):
            return "official_list"
        moved = await delisted_source.left_tpex_on(stock_id)
        if moved and day.isoformat() < moved:
            return "official_list"           # on TPEx before it moved to TWSE
    elif await delisted_source.delisted_on(stock_id, day):
        return "official_list"
    return "openfun_market" if label in _LISTED_LABELS else None


# ----------------------------------------------------------------------------- fetching

def _query(day: date, after: Optional[list]) -> dict[str, Any]:
    body: dict[str, Any] = {
        "size": PAGE_SIZE, "track_total_hits": True, "_source": _FIELDS,
        "query": {"range": {"spoke_at": {"gte": f"{day}T00:00:00+08:00", "lt": f"{day + timedelta(days=1)}T00:00:00+08:00"}}},
        "sort": [{"spoke_at": "asc"}, {"hyperlink": "asc"}],
    }
    material = {"wildcard": {"hyperlink": "*ajax_t05sr01_1*"}}
    # post_filter: the rows are material information only, the counts cover every type
    body["post_filter"] = material
    if after:
        body["search_after"] = after
    else:
        body["aggs"] = {
            "material": {"filter": material},
            "bins": {"date_histogram": {"field": "spoke_at", "fixed_interval": "10m", "time_zone": "+08:00",
                                        "format": "HH:mm", "min_doc_count": 1}},
        }
    return body


async def _fetch_day(day: date) -> dict[str, Any]:
    hits: list[dict] = []
    bins, expected, total, after = [0] * _BINS, 0, 0, None
    while True:
        answer = await openfun_client.request_json("POST", SEARCH_URL, json=_query(day, after))
        try:
            if answer["timed_out"] or answer["_shards"]["failed"]:
                raise UpstreamFetchError("OpenFun: partial answer (timeout or failed shard)")
            page = answer["hits"]["hits"]
            if after is None:
                expected = answer["aggregations"]["material"]["doc_count"]
                total = answer["hits"]["total"]["value"]
                for bucket in answer["aggregations"]["bins"]["buckets"]:
                    hour, minute = bucket["key_as_string"].split(":")
                    bins[int(hour) * 6 + int(minute) // 10] = bucket["doc_count"]
            after = page[-1]["sort"] if page else None
        except (KeyError, TypeError, ValueError):
            raise UpstreamFetchError("OpenFun: unexpected answer layout") from None
        hits += page
        if len(hits) >= expected or not page:
            break
    if len(hits) != expected:
        raise UpstreamFetchError(f"OpenFun: {len(hits)} rows, {expected} announced")
    return {"items": merge_copies([parse_hit(hit, day) for hit in hits]), "all_types_count": total, "bins": bins}


def _cache_path(day: date) -> Path:
    return CACHE_ROOT / str(day.year) / f"{day.isoformat()}.json.gz"


async def load_day(day: date) -> dict[str, Any]:
    """{items, all_types_count, bins} as OpenFun has it, all companies. Kept on disk once SETTLE_DAYS have passed;
    delete the file to read a day again after OpenFun has filled a gap."""
    path = _cache_path(day)
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, EOFError, ValueError):
        pass
    hit = _recent.get(day)
    if hit and time.monotonic() - hit[0] < RECENT_TTL_S:
        return hit[1]
    settled = day <= taipei_today() - timedelta(days=SETTLE_DAYS)
    try:
        payload = await _fetch_day(day)
    except openfun_client.OpenFunTokenMissing:
        raise
    except UpstreamFetchError as exc:
        _record_source_error(SourceError(source="OpenFun", url=SEARCH_URL, status_code=None, message=str(exc),
                                         is_rate_limited=isinstance(exc, openfun_client.OpenFunRefused)))
        raise
    if settled:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        with gzip.open(temporary, "wt", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
        temporary.replace(path)
    else:
        _recent.clear()
        _recent[day] = (time.monotonic(), payload)
    return payload


async def _market_day(day: date) -> dict[str, Any]:
    payload = await load_day(day)
    items, excluded = [], 0
    for item in payload["items"]:
        basis = await _listing_basis(item["stock_id"], day, item["openfun_market"])
        if basis is None:
            excluded += 1
        else:
            items.append({**item, "listing_basis": basis})
    status, gaps = coverage(day, payload["bins"])
    return {
        "date": day.isoformat(), "found": bool(items), "data_date": day.isoformat() if items else None,
        "is_settled": day <= taipei_today() - timedelta(days=SETTLE_DAYS),
        "coverage_status": status, "coverage_gaps": gaps,
        "late_night_incomplete": day >= LATE_NIGHT_INCOMPLETE_FROM,
        "count": len(items), "no_detail_count": sum(not item["has_detail"] for item in items),
        "excluded_count": excluded, "all_types_count": payload["all_types_count"],
        "items": items, "scope": SCOPE_NOTE, "source": SOURCE,
    }


async def get_market_day(day: date) -> dict[str, Any]:
    try:
        return await run_within_budget(_market_day(day))
    except UpstreamBudgetExceeded as exc:
        raise UpstreamFetchError(f"OpenFun {day}: {exc}") from None


async def get_company_day(stock_id: str, day: date) -> dict[str, Any]:
    market = await get_market_day(day)
    stock_id = stock_id.strip().upper()
    own = [item for item in market["items"] if item["stock_id"].upper() == stock_id]
    keep = ("is_settled", "coverage_status", "coverage_gaps", "late_night_incomplete", "scope", "source")
    return {
        "stock_id": stock_id, "as_of": day.isoformat(), "found": bool(own),
        "data_date": day.isoformat() if own else None, "count": len(own), "items": own, **{k: market[k] for k in keep},
    }
