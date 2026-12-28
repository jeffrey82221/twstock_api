"""The main numbers of an annual report whose XBRL numbers are missing upstream, from the statement pages the SEC renders.

`companyfacts` has no numbers of some reports for months, or never (TSMC's and UMC's 20-F of 2026-04). `python
tools/sec_update.py covers` reads the first pages (R2.htm to R8.htm) of such 20-F and 40-F and keeps the numbers of the
year of the report in STORE_DIR/<cik>/statements.json.gz: {accession: [{metric, unit, start, end, value, concept}]}.
Used by us_valuation.py only (`sec_edgar_source.valuation_facts`), and only while upstream still has none.
"""
from __future__ import annotations

import html
import re
from datetime import date, timedelta
from typing import Optional

from . import sec_client
from . import sec_edgar_source as edgar
from .sec_cover_pages import FIRST_FILED, _day

FORM = re.compile(r"(?:20-F|40-F)(?:/A)?")
PAGES = range(2, 9)
WANTED = ("revenue", "net_income", "equity", "diluted_shares", "eps_diluted")
_SCALES = {"thousands": 1e3, "millions": 1e6, "billions": 1e9}


def _text(cell: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", cell))).strip()


def _number(text: str) -> Optional[float]:
    found = re.fullmatch(r"(\()?\D{0,4}?(\()?([\d,]+(?:\.\d+)?)\)?", text.replace(" ", ""))
    return (-1 if found[1] or found[2] else 1) * float(found[3].replace(",", "")) if found else None


def parse(page: str) -> list[dict]:
    """The rows of the newest year of a balance sheet or income statement; nothing for any other page.

    A column has a day and a currency ("Dec. 31, 2025 TWD ($)"). A concept can have several rows (EPS per share, then
    per depositary share): the first one counts."""
    title = re.search(r'<th class="tl".*?</th>', page, re.S)
    if not title:
        return []
    title = _text(title[0])
    money = re.search(r"(?<!shares )in (Thousands|Millions|Billions)", title)
    shares = re.search(r"shares in (Thousands|Millions|Billions)", title)
    scale, share_scale = (_SCALES[m[1].lower()] if m else 1.0 for m in (money, shares))
    months = [_text(cell) for cell in re.findall(r'<th class="th"[^>]*>(.*?)</th>', page, re.S)]
    is_year = any(cell == "12 Months Ended" for cell in months)
    columns = [(_day(cell), (re.search(r"\b([A-Z]{3}) \(", cell) or re.search(r"\b([A-Z]{3}) \(", title) or [None, None])[1]) for cell in months]
    columns = [(day, unit) for day, unit in columns if day]
    if not columns:
        return []
    newest, seen, out = max(day for day, _ in columns), set(), []
    of_concept = {concept.replace(":", "_"): (metric, concept) for metric in WANTED for concept in edgar.METRICS[metric]}
    for row in re.findall(r"<tr.*?</tr>", page, re.S):
        concept = re.search(r"defref_([\w-]+)'", row)
        if not concept or concept[1] not in of_concept or concept[1] in seen:
            continue
        metric, name = of_concept[concept[1]]
        if (metric == "equity") == is_year:
            continue
        for (day, currency), cell in zip(columns, re.findall(r'<td class="(?!fn").*?</td>', row, re.S)[1:]):
            value = _number(_text(cell))
            if day != newest or value is None or not currency:
                continue
            seen.add(concept[1])
            end = date.fromisoformat(day)
            start = None if metric == "equity" else (end + timedelta(days=1)).replace(year=(end + timedelta(days=1)).year - 1).isoformat()
            out.append({"metric": metric, "concept": name, "start": start, "end": day,
                        "unit": "shares" if metric == "diluted_shares" else f"{currency}/shares" if metric == "eps_diluted" else currency,
                        "value": value * (share_scale if metric == "diluted_shares" else 1 if metric == "eps_diluted" else scale)})
    return out


def _with_numbers(cik: int) -> set[str]:
    facts = edgar._load(cik, "facts.json.gz")
    return {row[3] for metric in ("net_income", "equity", "eps_diluted") for concept in edgar.METRICS[metric]
            for rows in facts.get(concept, {}).values() for row in rows}


def stored(cik: int) -> dict[str, list[dict]]:
    """Without the reports that upstream has numbers of by now."""
    try:
        found = edgar._load(cik, "statements.json.gz")
    except edgar.NoData:
        return {}
    done = _with_numbers(cik)
    return {accession: rows for accession, rows in found.items() if accession not in done}


def plan(cik: int) -> list[str]:
    known = set(stored(cik)) | _with_numbers(cik)
    xbrl = {f["accession_number"] for f in edgar._load(cik, "filings.json.gz") if f["is_xbrl"]}
    return [f["accession_number"] for f in edgar.stored_filings(cik)
            if FORM.fullmatch(f["form"]) and f["filing_date"] >= FIRST_FILED and f["accession_number"] in xbrl - known]


async def read(cik: int, accession: str) -> list[dict]:
    """At most seven requests; one metric comes from the first page that has it."""
    out: list[dict] = []
    for n in PAGES:
        name = f"R{n}.htm"
        try:
            page = await sec_client.fetch(f"{edgar.ARCHIVES_URL}/{cik}/{accession.replace('-', '')}/{name}", cache_key=f"cover/{accession}/{name}")
        except sec_client.SecNotFound:
            break
        have = {row["metric"] for row in out}
        out += [row for row in parse(page.decode("utf-8", "replace")) if row["metric"] not in have]
        if {"net_income", "revenue", "equity"} <= {row["metric"] for row in out}:
            break
    return out


def store(cik: int, entries: dict[str, list[dict]]) -> None:
    edgar._write(edgar._folder(cik) / "statements.json.gz", {**stored(cik), **entries})
