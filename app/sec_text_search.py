"""EDGAR full-text search (https://efts.sec.gov/LATEST/search-index): which documents contain a phrase, since 2001.

What upstream does (checked 2026-12-26):
* 100 documents a page. Beyond 10,000 it stops counting (`relation` = "gte") and refuses the next page.
* Matching ignores case and punctuation; words are not stemmed ("Compal Electronic" does not find "Compal Electronics").
* Some queries fail with HTTP 500, and an answer can cover only part of the index (`timed_out`, failed shards).
  None of these is "no results": every one raises UpstreamFetchError here. Zero means that upstream searched all of it.
* A result has the filing date only, no acceptance time, so its availability is the end of that day's dissemination.
"""
from __future__ import annotations

import asyncio
import re
from datetime import date
from typing import Iterable, Optional
from urllib.parse import urlencode

from . import sec_client
from .errors import UpstreamFetchError
from .pit import sec_available_at

SEARCH_URL = "https://efts.sec.gov/LATEST/search-index"
ARCHIVES_URL = "https://www.sec.gov/Archives/edgar/data"
MIN_DATE = date(2001, 1, 1)
PAGE = 100
MAX_RESULTS = 10_000
RETRY_PAUSES_S = (0.0, 3.0)           # an HTTP 500 that outlasts the client's own three attempts is often gone seconds later
_ID = re.compile(r"(\d{10}-\d{2}-\d{6}):([^/\\:]+)")


class BadQuery(ValueError):
    """Upstream does not accept the search text (HTTP 400)."""


def _parse(body: dict, url: str) -> tuple[int, bool, list[dict]]:
    try:
        shards = body["_shards"]
        if body["timed_out"] or shards["failed"] or shards["successful"] != shards["total"]:
            raise UpstreamFetchError(f"SEC full-text search answered from part of its index only: {url}")
        total, relation, rows = body["hits"]["total"]["value"], body["hits"]["total"]["relation"], []
        for hit in body["hits"]["hits"]:
            accession, document = _ID.fullmatch(hit["_id"]).groups()
            source = hit["_source"]
            available, basis = sec_available_at(None, date.fromisoformat(source["file_date"]))
            ciks = [int(c) for c in source["ciks"]]
            rows.append({
                "accession_number": accession, "document": document, "document_type": source["file_type"],
                "form": source["form"], "filing_date": source["file_date"], "period_ending": source.get("period_ending"),
                "ciks": ciks, "companies": list(source["display_names"]), "items": list(source.get("items") or []),
                "available_at": available.replace(tzinfo=None).isoformat(), "available_date": available.date().isoformat(),
                "available_basis": basis,
                "url": f"{ARCHIVES_URL}/{ciks[0]}/{accession.replace('-', '')}/{document}"})
        if relation not in ("eq", "gte"):
            raise ValueError(f"unknown relation {relation!r}")
        return total, relation == "gte", rows
    except (KeyError, TypeError, AttributeError, ValueError, IndexError) as exc:
        raise UpstreamFetchError(f"SEC full-text search: unexpected answer: {type(exc).__name__}: {url}") from exc


async def search_page(q: str, start: date, end: date, forms: Iterable[str] = (), ciks: Iterable[int] = (),
                      offset: int = 0) -> tuple[int, bool, list[dict]]:
    """(how many documents match, whether that is only a lower bound, the documents from `offset` on)."""
    query = {"q": q, "dateRange": "custom", "startdt": start.isoformat(), "enddt": end.isoformat(), "from": offset}
    if forms := list(forms):
        query["forms"] = ",".join(forms)
    if ciks := list(ciks):
        query["ciks"] = ",".join(f"{c:010d}" for c in ciks)
    for attempt, pause in enumerate(RETRY_PAUSES_S):
        await asyncio.sleep(pause)
        try:
            body = await sec_client.fetch_json(f"{SEARCH_URL}?{urlencode(query)}")
            break
        except sec_client.SecBadRequest as exc:
            raise BadQuery("the SEC search does not accept this text") from exc
        except (sec_client.SecBlocked, sec_client.SecNotConfigured):
            raise
        except UpstreamFetchError:
            if attempt == len(RETRY_PAUSES_S) - 1:
                raise
    return _parse(body, f"{start} to {end}, from {offset}")


async def search(q: str, start: date, end: date, forms: Iterable[str] = (), cik: Optional[int] = None,
                 limit: int = PAGE) -> dict:
    """The first `limit` documents, by upstream's relevance. `is_truncated`: more match than are returned."""
    rows: dict[tuple, dict] = {}
    total, capped, offset = 0, False, 0
    while True:
        total, capped, page = await search_page(q, start, end, forms, [cik] if cik else [], offset)
        rows |= {(r["accession_number"], r["document"]): r for r in page}
        offset += PAGE
        if not page or offset >= min(limit, total, MAX_RESULTS):
            break
    items = list(rows.values())[:limit]
    return {"total": total, "total_is_lower_bound": capped, "count": len(items),
            "is_truncated": capped or len(items) < total, "items": items}


async def search_all(q: str, start: date, end: date, forms: Iterable[str], ciks: Iterable[int]) -> list[dict]:
    """Every matching document, or an error. The dates are halved when there are too many documents, and when pages came
    up short: upstream orders equal scores differently from page to page, so a deep page can repeat some and miss others."""
    forms, ciks = list(forms), list(ciks)
    total, capped, page = await search_page(q, start, end, forms, ciks)
    if not capped and total <= MAX_RESULTS:
        rows = {(r["accession_number"], r["document"]): r for r in page}
        for offset in range(PAGE, total, PAGE):
            rows |= {(r["accession_number"], r["document"]): r
                     for r in (await search_page(q, start, end, forms, ciks, offset))[2]}
        if len(rows) == total:
            return list(rows.values())
        if start == end:
            raise UpstreamFetchError(f"SEC full-text search: {len(rows)} of {total} documents received for {start}")
    elif start == end:
        raise UpstreamFetchError(f"SEC full-text search: more than {MAX_RESULTS} documents on {start}")
    middle = date.fromordinal((start.toordinal() + end.toordinal()) // 2)
    return (await search_all(q, start, middle, forms, ciks)
            + await search_all(q, date.fromordinal(middle.toordinal() + 1), end, forms, ciks))
