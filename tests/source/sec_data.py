"""Made-up SEC answers. The layout is upstream's; every company, number and accession number is invented."""


def accession(n):
    return f"0009999999-26-{n:06d}"


def submissions(rows, name="Example Devices Inc", files=(), **extra):
    """rows: (accession number, form, filing date, report date, acceptance time, items)"""
    columns = {"accessionNumber": 0, "form": 1, "filingDate": 2, "reportDate": 3, "acceptanceDateTime": 4, "items": 5}
    recent = {k: [r[i] for r in rows] for k, i in columns.items()}
    recent["primaryDocument"] = ["doc.htm"] * len(rows)
    recent["isXBRL"] = [int(r[1].startswith("10-")) for r in rows]
    return {"cik": "0000000001", "name": name, "tickers": ["EXDV"], "exchanges": ["Nasdaq"], "sic": "3674",
            "sicDescription": "Semiconductors", "fiscalYearEnd": "0131", "stateOfIncorporation": "DE", "category": "x",
            "formerNames": [{"name": "Old Example", "from": "2001-01-01T00:00:00.000Z", "to": "2005-01-01T00:00:00.000Z"}],
            "phone": "555-0100", "ein": "000000000", "addresses": {"business": {"street1": "1 Example St"}},
            "filings": {"recent": recent, "files": list(files)}, **extra}


def fact(start, end, value, accn, filed, form="10-Q"):
    row = {"end": end, "val": value, "accn": accn, "fy": 1999, "fp": "FY", "form": form, "filed": filed}
    return {"start": start, **row} if start else row


def company_facts(**concepts):
    """concepts: Name=[fact, ...] in USD; `Name__shares`-style suffixes give another unit (USD_shares -> USD/shares)."""
    out = {}
    for key, rows in concepts.items():
        name, _, unit = key.partition("__")
        out.setdefault(name, {"units": {}})["units"][unit.replace("_", "/") or "USD"] = rows
    return {"cik": 1, "facts": {"us-gaap": out}}


# A fiscal year of 52 weeks from 2025-01-27 to 2026-01-25, and the first quarter of the next one.
Q1, Q2, Q3, FY, NEXT = (accession(n) for n in range(1, 6))
FILINGS = [
    (Q1, "10-Q", "2025-05-28", "2025-04-27", "2025-05-28T20:30:00.000Z", ""),
    (Q2, "10-Q", "2025-08-27", "2025-07-27", "2025-08-27T20:30:00.000Z", ""),
    (Q3, "10-Q", "2025-11-19", "2025-10-26", "2025-11-19T21:30:00.000Z", ""),
    (FY, "10-K", "2026-02-25", "2026-01-25", "2026-02-25T21:30:00.000Z", ""),
    (NEXT, "10-Q", "2026-05-20", "2026-04-26", "2026-05-20T20:30:00.000Z", ""),
    (accession(6), "8-K", "2026-06-02", "2026-06-01", "2026-06-02T01:00:00.000Z", "1.01,9.01"),
    (accession(7), "4", "2026-06-03", "", "2026-06-03T20:00:00.000Z", ""),
]
S = "2025-01-27"
REVENUE = [
    fact(S, "2025-04-27", 100, Q1, "2025-05-28"),
    fact(S, "2025-07-27", 230, Q2, "2025-08-27"), fact("2025-04-28", "2025-07-27", 130, Q2, "2025-08-27"),
    fact(S, "2025-10-26", 390, Q3, "2025-11-19"), fact("2025-07-28", "2025-10-26", 160, Q3, "2025-11-19"),
    fact(S, "2026-01-25", 600, FY, "2026-02-25", "10-K"),
    fact("2026-01-26", "2026-04-26", 250, NEXT, "2026-05-20"), fact(S, "2025-04-27", 100, NEXT, "2026-05-20"),
]
