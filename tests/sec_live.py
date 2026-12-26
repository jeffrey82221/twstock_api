"""A small real scan for CI: one search in the filings of one company (NVDA), two documents, two agreements: 5 requests.

It shows that the search, the documents and the views fit together; how accurate the names and relations are is measured by hand
(verify_questions/README.md). It marks the filings as searched although it looked for two names in one year only, so it only
runs on a store without any names, never on a real one.
"""
import asyncio
from datetime import date

TICKER, CIK = "NVDA", 1045810
NAMES = ['"TSMC"', '"Taiwan Semiconductor Manufacturing"']


def scan_one_company() -> None:
    from app import sec_aliases, sec_edgar_source as edgar, sec_filing_text as text

    if sec_aliases.snapshot_days(text.alias_folder()):
        return
    today = edgar.taipei_today()
    sec_aliases.save(text.alias_folder(), today.isoformat(), [])

    async def read_some():
        matcher = text.Matcher(text.aliases())
        found = await text.find_documents(NAMES, date(2023, 1, 1), date(2023, 12, 31), [CIK])
        tenk = [r for r in found.values() if r["document_type"] == "10-K"][:1]
        rows = tenk + [r for r in found.values() if r not in tenk and r["document"].endswith(".htm")][:1]
        entries = [await text.read_mentions({**row, "ciks": [CIK]}, matcher) for row in rows]
        reports = [(f, await text.fetch_agreement(f)) for _, f in text.plan_agreements()[-2:]]
        return entries, reports

    entries, reports = asyncio.run(read_some())
    assert entries and not [e["problem"] for e in entries if e["problem"]]
    assert [m for e in entries for m in e["mentions"] if m["stock_id"] == "2330"]
    assert reports and all(row["status"] != "download_failed" for _, row in reports)
    text.store_mentions(entries, today)
    text.finish_mentions({"through": today.isoformat(), "phrases": [], "ciks": [CIK]}, today)
    text.store_agreements(CIK, {f["accession_number"]: row for f, row in reports}, today)
