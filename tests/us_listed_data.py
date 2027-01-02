"""Invented lists in the shape of the SEC's company_tickers_exchange.json. No company, CIK or ticker here comes from the real file."""
import json
from datetime import datetime

from app import us_listed_source as src

ALFA, BETA, CEDAR, DELTA, GONE, NEXT, EPSI = 9000001, 9000002, 9000003, 9000004, 9000005, 9000006, 9000007
FIRST = [[ALFA, "Alfa Invented Corp", "QALF", "NYSE"], [ALFA, "Alfa Invented Corp", "QALF-PA", "NYSE"],
         [BETA, "Beta Invented Inc.", "QBET-B", "NYSE"], [CEDAR, "Cedar Invented Acquisition", "QCED", "Nasdaq"],
         [CEDAR, "Cedar Invented Acquisition", "QCEDW", "Nasdaq"], [DELTA, "Delta Invented Ltd", "QDELW", "Nasdaq"],
         [GONE, "Gone Invented Co", "QGON", "OTC"], [GONE, "Gone Invented Co", "QGNX", None],
         [EPSI, "Epsilon Invented Acquisition", "QEPSU", "Nasdaq"]]
# Delta has a new ticker, Alfa a new exchange, another company has QGON, QGNX is gone,
# and the shares and warrants of Epsilon trade on their own: only now its QEPSU shows that it is a unit
SECOND = [[NEXT, "Next Invented Co", "QGON", "NYSE"], *[r for r in FIRST if r[0] not in (GONE, DELTA, ALFA)],
          [DELTA, "Delta Invented Ltd", "QDLT", "Nasdaq"], [ALFA, "Alfa Invented Corp", "QALF", "Nasdaq"],
          [ALFA, "Alfa Invented Corp", "QALF-PA", "NYSE"], [EPSI, "Epsilon Invented Acquisition", "QEPS", "Nasdaq"],
          [EPSI, "Epsilon Invented Acquisition", "QEPSW", "Nasdaq"]]
DAYS = {"2026-03-02": FIRST, "2026-03-03": list(reversed(FIRST)), "2026-03-06": SECOND}       # 03-04 and 03-05 were missed


def body(rows, fields=src.FIELDS) -> bytes:
    return json.dumps({"fields": list(fields), "data": rows}).encode()


def at(day: str, clock: str = "08:10") -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}:00+08:00")


def fill_store(monkeypatch) -> dict[str, int]:
    """Store DAYS; returns the rows that every view must have."""
    monkeypatch.setattr(src, "MIN_ROWS", 1)
    monkeypatch.setattr(src, "MAX_DROP", 0.9)
    for day, rows in DAYS.items():
        src.store(body(rows), at(day))
    return {"us_listed_check_list": 3, "raw_us_listed_check": 3, "us_listed_check": 3, "us_listed_change": 9 + 0 + 9}
