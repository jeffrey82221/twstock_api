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
                     no_names                   the exhibit was read, but no list was recognised
                     no_document, download_failed
"""
from __future__ import annotations

import re
from typing import Optional

from . import sec_annual_report as report
from . import sec_client
from .errors import UpstreamFetchError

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
    folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}"
    key = f"annual/{accession}"
    out: dict = {"main": None, "main_url": None, "main_problem": None, "exhibits": [], "exhibit_problem": None}
    try:
        documents = report.filing_documents(await _document(f"{folder}/{accession}-index.htm", f"{key}/index"))
    except Unreadable as exc:
        return {**out, "main_problem": exc.args[0], "exhibit_problem": exc.args[0]}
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
