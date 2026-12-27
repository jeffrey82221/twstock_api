"""Item 1 and Exhibit 21 of every 10-K of the companies in sec_companies.csv: download, store and query.

`python tools/sec_update.py annual` reads the index page, the main document and Exhibit 21 of each filing; the routes only
read what it stored in STORE_DIR/<cik>/annual.json.gz. The documents stay in the cache of sec_client, outside the repo, so
a change of the rules (RULES_VERSION) reads them again without a request.

One entry per filing, a 10-K/A included: an amendment never replaces the original. Nothing found always has a reason:

business_status      extracted, combined        there is text
                     refers_elsewhere, index_only, not_found      see sec_annual_report.py
                     no_document, download_failed                 the document could not be read
subsidiaries_status  extracted                  there is a list, perhaps of the significant subsidiaries only (`partial_list`)
                     no_exhibit                 the filing has no Exhibit 21; this does not mean that there are no subsidiaries
                     no_subsidiaries            the exhibit says that there are none
                     partly_read, names_omitted see sec_annual_report.py
                     no_names                   the exhibit was read, but no list was recognised
                     no_document, download_failed
"""
from __future__ import annotations

import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Optional

from . import sec_annual_report as report
from . import sec_client
from . import sec_edgar_source as edgar
from .errors import UpstreamFetchError
from .sec_edgar_source import NoData, _folder, _read, _write, scope, stored_filings

FORM = re.compile(r"10-K(?:405|T|T405)?(?:/A)?")
READABLE = (".htm", ".html", ".txt")
RULES_VERSION = 1


class Unreadable(Exception):
    """A document that is not there, or could not be downloaded; `args[0]` is the status."""


async def _document(url: str, key: str) -> bytes:
    try:
        return await sec_client.fetch(url, cache_key=key)
    except (sec_client.SecBlocked, sec_client.SecNotConfigured, sec_client.SecRequestLimit):
        raise
    except sec_client.SecNotFound:
        raise Unreadable("no_document") from None
    except UpstreamFetchError:
        raise Unreadable("download_failed") from None


async def read_filing(cik: int, accession: str) -> dict:
    """{main, main_url, exhibits: [(document, url, content)], problem...} of one filing."""
    folder = f"{edgar.ARCHIVES_URL}/{cik}/{accession.replace('-', '')}"
    key = f"annual/{accession}"
    out: dict = {"main": None, "main_url": None, "main_problem": None, "exhibits": [], "exhibit_problem": None}
    try:
        documents = report.filing_documents(await _document(f"{folder}/{accession}-index.htm", f"{key}/index"))
    except Unreadable as exc:
        return {**out, "main_problem": exc.args[0], "exhibit_problem": exc.args[0]}
    except ValueError:
        return {**out, "main_problem": "download_failed", "exhibit_problem": "download_failed"}
    readable = [d for d in documents if d["document"].lower().endswith(READABLE)]
    main = next((d for d in readable if FORM.fullmatch(d["type"].upper())), None)
    whole = next((d for d in readable if d["document"] == f"{accession}.txt"), None)
    if main is None and whole is not None and not any(d["type"] for d in readable):         # before 2001
        out["main_url"] = whole["url"]
        try:
            parts = report.split_submission(await _document(whole["url"], f"{key}/main"))
        except Unreadable as exc:
            return {**out, "main_problem": exc.args[0], "exhibit_problem": exc.args[0]}
        out["main"] = next((content for kind, content in parts if FORM.fullmatch(kind.upper())), None)
        out["main_problem"] = None if out["main"] else "no_document"
        out["exhibits"] = [(None, whole["url"], content) for kind, content in parts if report.SUBSIDIARY_EXHIBIT.fullmatch(kind)]
        return out
    if main is None:
        out["main_problem"] = "no_document"
    else:
        out["main_url"] = main["url"]
        try:
            out["main"] = await _document(main["url"], f"{key}/main")
        except Unreadable as exc:
            out["main_problem"] = exc.args[0]
    listed = [d for d in documents if report.SUBSIDIARY_EXHIBIT.fullmatch(d["type"])]
    usable = [d for d in listed if d["document"].lower().endswith(READABLE)]
    if listed and not usable:
        out["exhibit_problem"] = "no_document"
    for number, d in enumerate(usable):
        try:
            out["exhibits"].append((d["document"], d["url"], await _document(d["url"], f"{key}/ex21_{number}")))
        except Unreadable as exc:
            out["exhibit_problem"] = exc.args[0]
    return out


NO_BUSINESS = {"text": None, "text_length": 0, "heading": None, "next_heading": None}


def read_parts(files: dict) -> dict:
    """The entry to store for what read_filing() returned."""
    if files["main"] is None:
        business = {"status": files["main_problem"], **NO_BUSINESS}
    else:
        try:
            business = report.business_section(files["main"])
        except ValueError:
            business = {"status": "not_found", **NO_BUSINESS}
    lists, items = [], []
    for document, url, content in files["exhibits"]:
        try:
            found = report.subsidiaries(content)
        except ValueError:
            found = {"status": "no_names", "partial_list": False, "items": []}
        lists.append({**found, "url": url})
        items += [{**item, "number": len(items) + n, "document": document} for n, item in enumerate(found["items"], 1)]
    status = ("download_failed" if files["exhibit_problem"] == "download_failed" else ("partly_read" if any(e["status"] == "partly_read" for e in lists) else "extracted") if items
              else lists[0]["status"] if lists else files["exhibit_problem"] or "no_exhibit")
    return {"rules": RULES_VERSION,
            "business": {**business, "url": files["main_url"]},
            "subsidiaries": {"status": status, "count": len(items), "without_place": sum(i["place"] is None for i in items),
                             "partial_list": any(e["partial_list"] for e in lists), "url": lists[0]["url"] if lists else None, "items": items}}


# ---------- store ----------
def _stored(cik: int) -> dict:
    path = _folder(cik) / "annual.json.gz"
    try:
        return _cached(path, path.stat().st_mtime_ns)
    except FileNotFoundError:
        return {}


@lru_cache(maxsize=8)
def _cached(path: Path, _mtime: int) -> dict:
    return _read(path)


def _failed(entry: dict) -> bool:
    return "download_failed" in (entry["business"]["status"], entry["subsidiaries"]["status"])


def plan() -> list[tuple[int, str]]:
    """Every 10-K that has not been read with the present rules, or could not be."""
    todo = []
    for cik in scope():
        if (_folder(cik) / "filings.json.gz").exists():
            done = _stored(cik)
            todo += [(cik, f["accession_number"]) for f in stored_filings(cik) if FORM.fullmatch(f["form"])
                     and (f["accession_number"] not in done or done[f["accession_number"]]["rules"] != RULES_VERSION or _failed(done[f["accession_number"]]))]
    return todo


def store(cik: int, entries: dict[str, dict], today: date) -> None:
    """Merge what was read. An entry that says the same as before keeps the day on which it was obtained."""
    kept = dict(_stored(cik))
    for accession, entry in entries.items():
        old = kept.get(accession, {})
        same = old and all(old[part] == entry[part] for part in ("business", "subsidiaries"))
        kept[accession] = {**entry, "obtained_date": old["obtained_date"] if same else today.isoformat()}
    _write(_folder(cik) / "annual.json.gz", kept)


# ---------- queries ----------
def _filing_fields(filing: dict) -> dict:
    return {k: filing[k] for k in ("accession_number", "form", "filing_date", "report_date", "available_at", "available_date", "available_basis")}


def _rows(cik: int, part: str) -> list[dict]:
    """One row per filing that was read, oldest first."""
    entries = _stored(cik)
    return [{"cik": cik, **_filing_fields(f), "obtained_date": entries[f["accession_number"]]["obtained_date"], **entries[f["accession_number"]][part]}
            for f in stored_filings(cik) if f["accession_number"] in entries]


PARTS = ("business", "subsidiaries")


def list_updates() -> dict:
    """Every (company, day on which a report was read). Never reads upstream."""
    updates, unread, none = [], [], []
    for cik, row in scope().items():
        try:
            reports = [f for f in stored_filings(cik) if FORM.fullmatch(f["form"])]
        except NoData:
            unread.append(row.ticker)
            continue
        entries = _stored(cik)
        if not reports:
            none.append(row.ticker)
        elif not entries:
            unread.append(row.ticker)
        updates += [{"cik": cik, "obtained_date": day} for day in sorted({e["obtained_date"] for e in entries.values()})]
    return {"count": len(updates), "updates": updates, "companies_in_scope": len(scope()), "not_read": unread, "no_10k": none}


def get_update(cik: int, obtained_date: date, part: str) -> dict:
    day = obtained_date.isoformat()
    rows = [r for r in _rows(cik, part) if r["obtained_date"] == day]
    if not rows:
        raise NoData(f"no annual report of CIK {cik} was read on {day}")
    return {"cik": cik, "obtained_date": day, "count": len(rows), "items": rows, "source": edgar.SOURCE}


def get_report(cik: int, as_of: date, part: str, accession: Optional[str] = None) -> dict:
    """One part of the latest 10-K public on `as_of`. An amendment is only listed (`amendments`), it never takes the place
    of the original; ask for it by its accession number."""
    rows = [r for r in _rows(cik, part) if r["available_date"] <= as_of.isoformat()]
    rows.sort(key=lambda r: (r["available_at"], r["accession_number"]))
    if accession:
        chosen = next((r for r in rows if r["accession_number"] == accession), None)
    else:
        chosen = next((r for r in reversed(rows) if not r["form"].endswith("/A")), None)
    if chosen is None:
        raise NoData("no annual report (10-K) that was read was public then; only companies of sec_companies.csv are read, and foreign ones "
                     "file 20-F instead (GET /api/sec/annual-updates)")
    amendments = [{**{k: r[k] for k in ("accession_number", "form", "filing_date", "available_date", "status")}} for r in rows
                  if r["form"].endswith("/A") and r["available_at"] >= chosen["available_at"] and r is not chosen]
    return {"as_of": as_of, "report": chosen, "amendments": amendments, "source": edgar.SOURCE}
