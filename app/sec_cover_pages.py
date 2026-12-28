"""The share count on the cover page of a report, one number per share class, from the page that the SEC renders (R1.htm).

`companyfacts` leaves out every number that belongs to a share class, so a company that counts each class on its own has no
count there. `python tools/sec_update.py covers` reads the cover page of those reports (`plan`) and keeps the numbers in
STORE_DIR/<cik>/covers.json.gz: {accession: {"date": day of the count, "counts": [one per class]}}. A page that does not
exist or has no count has an empty list and is not asked for again. The pages stay in the cache of sec_client.

A count is public with its report, so nothing here has a date of its own.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from typing import Optional

from . import sec_client
from . import sec_edgar_source as edgar

FORM = re.compile(r"(?:10-[KQ]T?|20-F|40-F)(?:/A)?")
FIRST_FILED = "2009-06-01"              # the first XBRL reports
# Upstream has a count, but of the listed class only, in reports whose cover page has every class.
READ_ALWAYS = frozenset({"VSH"})

_DATE = re.compile(r"([A-Z][a-z]{2})[a-z]*\.? (\d{1,2}), (\d{4})")
_CONCEPT = "dei_EntityCommonStockSharesOutstanding"


def _day(text: str) -> Optional[str]:
    """`Aug. 31, 2010`, or `8/31/2010` in the oldest pages."""
    found, numbers = _DATE.search(text), re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", text)
    try:
        if found:
            return datetime.strptime(" ".join(found.groups()), "%b %d %Y").date().isoformat()
        return date(int(numbers[3]), int(numbers[1]), int(numbers[2])).isoformat() if numbers else None
    except ValueError:
        return None


def _text(cell: str) -> str:
    """The number of a cell without the hidden definition behind it."""
    cell = re.sub(r'<span style="display:\s*none.*', "", cell, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", cell))).strip()


def _html_counts(page: str) -> list[tuple[Optional[str], float]]:
    page = re.sub(r'<div style="display: none.*', "", page, flags=re.S)              # the definitions below the table
    title = re.search(r'<th class="tl".*?</th>', page, re.S)
    unit = re.search(r"shares in (thousands|millions|billions)", title[0], re.I) if title else None
    scale = {"thousands": 1e3, "millions": 1e6, "billions": 1e9}[unit[1].lower()] if unit else 1.0
    days = [_day(_text(cell)) for cell in re.findall(r'<th class="th"[^>]*>(.*?)</th>', page, re.S)]
    days = [d for d in days if d]                                                    # the row above has "9 Months Ended"
    only = _day(_text(title[0])) if title and not days else None                     # one date for the whole page
    out = []
    for row in re.findall(r"<tr.*?</tr>", page, re.S):
        if f"defref_{_CONCEPT}'" not in row:
            continue
        for n, cell in enumerate(re.findall(r'<td class="(?!fn").*?</td>', row, re.S)[1:]):     # not the footnotes
            number = _text(cell).replace(",", "")
            if re.fullmatch(r"\d+(\.\d+)?", number) and float(number):
                out.append((days[n] if n < len(days) else only, float(number) * scale))
    return out


def _xml_counts(page: str) -> list[tuple[Optional[str], float]]:
    """The layout until the middle of 2011: a column for every class."""
    days = [next((d for d in map(_day, re.findall(r'<Label Id="\d+" Label="([^"]*)"', column)) if d), None)
            for column in re.findall(r"<Column\b.*?</Column>", page, re.S)]
    out = []
    for row in re.findall(r"<Row\b.*?</Row>", page, re.S):
        if f"<ElementName>{_CONCEPT}</ElementName>" not in row:
            continue
        for n, cell in enumerate(re.findall(r"<Cell\b.*?</Cell>", row, re.S)):
            number = re.search(r"<NumericAmount>([\d.]+)</NumericAmount>", cell)
            if number and float(number[1]):
                out.append((days[n] if n < len(days) else None, float(number[1])))
    return out


def parse(page: str) -> dict:
    """{"date", "counts"}: the classes counted on the same day; of several days the one with the most classes, then the
    newest. A number that is the sum of the others is their total and left out (Nike 2013 to 2015)."""
    by_day: dict[str, list[float]] = {}
    for day, count in (_xml_counts if page.lstrip("\ufeff \r\n").startswith("<?xml") else _html_counts)(page):
        if day:
            by_day.setdefault(day, []).append(count)
    if not by_day:
        return {"date": None, "counts": []}
    day = max(by_day, key=lambda d: (len(by_day[d]), d))
    counts = by_day[day]
    total = max(counts)
    if len(counts) > 2 and abs(sum(counts) - 2 * total) <= 1e-6 * total:
        counts.remove(total)
    return {"date": day, "counts": counts}


def stored(cik: int) -> dict[str, dict]:
    try:
        return edgar._load(cik, "covers.json.gz")
    except edgar.NoData:
        return {}


def plan(cik: int) -> list[str]:
    """The reports with XBRL numbers but no share count upstream whose cover page has not been read."""
    facts, known = edgar._load(cik, "facts.json.gz"), stored(cik)
    accessions = lambda units: {row[3] for rows in units.values() for row in rows}      # noqa: E731
    with_numbers = {a for units in facts.values() for a in accessions(units)}
    row = edgar.scope().get(cik)
    counted = set() if row and row.ticker in READ_ALWAYS else accessions(facts.get(edgar.COVER_SHARES, {}))
    return [f["accession_number"] for f in edgar.stored_filings(cik) if FORM.fullmatch(f["form"]) and f["filing_date"] >= FIRST_FILED
            and f["accession_number"] in with_numbers - counted - set(known)]


async def read(cik: int, accession: str) -> dict:
    """One request; two for a report before the middle of 2011."""
    for name in ("R1.htm", "R1.xml"):
        try:
            page = await sec_client.fetch(f"{edgar.ARCHIVES_URL}/{cik}/{accession.replace('-', '')}/{name}", cache_key=f"cover/{accession}/{name}")
        except sec_client.SecNotFound:
            continue
        return parse(page.decode("utf-8", "replace"))
    return {"date": None, "counts": []}


def store(cik: int, entries: dict[str, dict]) -> None:
    edgar._write(edgar._folder(cik) / "covers.json.gz", {**stored(cik), **entries})
