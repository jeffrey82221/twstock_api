"""A small real scan for CI: one search in the filings of one company (NVDA), two documents, one agreement: 4 requests.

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
        reports = [(f, await text.fetch_agreement(f)) for _, f in text.plan_agreements()[-1:]]
        return entries, reports

    entries, reports = asyncio.run(read_some())
    assert entries and not [e["problem"] for e in entries if e["problem"]]
    assert [m for e in entries for m in e["mentions"] if m["stock_id"] == "2330"]
    assert reports and all(row["status"] != "download_failed" for _, row in reports)
    text.store_mentions(entries, today)
    text.finish_mentions({"through": today.isoformat(), "phrases": [], "ciks": [CIK]}, today)
    text.store_agreements(CIK, {f["accession_number"]: row for f, row in reports}, today)


# Public facts of one filing, so that no list has to be downloaded: Apple's 10-K for fiscal 2023.
AAPL = 320193
AAPL_10K = {"accession_number": "0000320193-23-000106", "form": "10-K", "filing_date": "2023-11-03", "report_date": "2023-09-30",
            "accepted_at": "2023-11-02T22:08:27+00:00", "items": [], "primary_document": "aapl-20230930.htm", "is_xbrl": True}


def read_one_annual_report() -> None:
    """The index page, the main document and Exhibit 21 of that filing: 3 requests. Only on a store without this company."""
    from app import sec_annual_filings as annual, sec_edgar_source as edgar

    if edgar.profile_dates(AAPL):
        return
    entry = annual.read_parts(asyncio.run(annual.read_filing(AAPL, AAPL_10K["accession_number"])))
    assert entry["business"]["status"] == entry["subsidiaries"]["status"] == "extracted"
    assert "iPhone" in entry["business"]["text"] and "Risk Factors" in entry["business"]["next_heading"]
    assert "Ireland" in {item["country"] for item in entry["subsidiaries"]["items"]}
    profile = {"name": "Apple Inc.", "tickers": [], "former_names": []}
    edgar._store(AAPL, profile, [AAPL_10K], {})
    annual.store(AAPL, {AAPL_10K["accession_number"]: entry}, edgar.taipei_today())
