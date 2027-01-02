"""Every ticker that the SEC links to a registrant (CIK), read live: one request to the SEC per call, nothing is kept here.

Upstream: `sec_edgar_source.TICKERS_URL`, one JSON file (about 0.5 MB, 9,390 tickers on 2027-01-02) with cik, name, ticker and
exchange. It is overwritten in place and the SEC keeps no old versions, so a day that is missed stays missing. The SEC does not
promise accuracy or scope, names no update times, and the file carries no date. It does not say which tickers are ETFs or test
symbols, nor the financial status or the round lot, and it leaves out securities without a registrant of their own.

The history is in Postgres: pg_cron adds today's row to `pop.us_listed_check_list`, which makes the database ask for today's list
and store the answer. The list of an earlier day, and what changed between two days, are questions for SQL (db/poc/README.md).

Only today (Taipei) can be asked for. Every other day, and a file that cannot be the whole list, is an error (HTTP 503) and never
a 404: the database stores a 4xx as "there is no data", which would lose a day for good when a table is rebuilt.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from . import sec_client
from .errors import UpstreamFetchError
from .request_deadline import run_with_deadline, waiting_on
from .sec_edgar_source import TICKERS_URL

SOURCE = "SEC company_tickers_exchange.json (sec.gov/files/company_tickers_exchange.json)"
TAIPEI = timezone(timedelta(hours=8))

FIELDS = ("cik", "name", "ticker", "exchange")
MIN_ROWS = 8_000                                     # 9,390 on 2027-01-02
MIN_ON_EXCHANGE = {"Nasdaq": 3_000, "NYSE": 2_200}   # 4,316 and 3,217
TOTAL_BUDGET_S = 35.0                                # below Postgres' 45 s http.timeout_msec
MAX_INCOMPLETE = 0.01                                # rows without a CIK or ticker

Row = tuple[int, str, str, Optional[str]]      # cik, name, ticker, exchange


class NotToday(UpstreamFetchError):
    """The SEC only has the present list."""


class IncompleteList(UpstreamFetchError):
    """The file cannot be the whole list: missing rows must not look like removals."""


def taipei_now() -> datetime:
    return datetime.now(TAIPEI)


def classify(rows: Iterable[Row]) -> dict[tuple[str, int], tuple[Optional[str], Optional[str]]]:
    """(ticker, cik) -> (kind, basis), read from the ticker alone: the file does not say what a security is. None = it does not
    show, which is not the same as common stock. On Nasdaq the fifth letter counts only if the company also has the four letters
    before it, alone or with another of these endings."""
    rows = list(rows)
    roots: dict[int, set[str]] = defaultdict(set)
    fifth = {"W": "warrant", "R": "right", "U": "unit"}
    for cik, _, ticker, _ in rows:
        roots[cik].add(ticker)
    out = {}
    for cik, _, ticker, exchange in rows:
        kind = basis = None
        _, dash, suffix = ticker.partition("-")
        if dash:
            kind = ("preferred" if re.fullmatch(r"P[A-Z]?", suffix) else "warrant" if re.fullmatch(r"WT[A-Z]?|WS[A-Z]?", suffix)
                    else "unit" if suffix in ("U", "UN") else "right" if suffix in ("R", "RI") else "when_issued" if suffix == "WI"
                    else "share_class" if re.fullmatch(r"[A-Z]", suffix) else None)
            basis = "ticker_suffix" if kind else None
        elif exchange == "Nasdaq" and len(ticker) == 5 and ticker[-1] in fifth:
            others = {ticker[:4]} | {ticker[:4] + c for c in fifth if c != ticker[-1]}
            if others & roots[cik]:
                kind, basis = fifth[ticker[-1]], "nasdaq_fifth_letter"
        out[(ticker, cik)] = (kind, basis)
    return out


# ---------- reading the file ----------
def parse(content: bytes) -> tuple[list[Row], dict[str, int]]:
    """(rows sorted by ticker and CIK, counts of what was left out). Rows are kept as written, blanks become None."""
    try:
        table = json.loads(content)
        index = [table["fields"].index(f) for f in FIELDS]
        raw = [[row[i] for i in index] for row in table["data"]]
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise IncompleteList(f"SEC {TICKERS_URL}: not a complete list ({len(content)} bytes, {type(exc).__name__})") from exc
    rows: dict[tuple[str, int], Row] = {}
    left_out = Counter(missing_cik=0, missing_ticker=0, duplicate_rows=0)
    for cik, name, ticker, exchange in sorted(raw, key=lambda r: json.dumps(r)):
        ticker, name = str(ticker or "").strip().upper(), str(name or "").strip()
        number = int(cik) if re.fullmatch(r"\d{1,10}", str(cik)) else 0
        if not ticker:
            left_out["missing_ticker"] += 1
        elif not number:
            left_out["missing_cik"] += 1
        elif (ticker, number) in rows:
            left_out["duplicate_rows"] += 1
        else:
            rows[(ticker, number)] = (number, name, ticker, str(exchange or "").strip() or None)
    return [rows[k] for k in sorted(rows)], dict(left_out)


def check_complete(rows: list[Row], left_out: dict[str, int]) -> None:
    """Fixed limits only: the day before is known to the database, not here (verify_questions Q203 compares the days)."""
    bad = left_out["missing_cik"] + left_out["missing_ticker"]
    on = Counter(r[3] for r in rows)
    short = [f"{on[e]} on {e} (at least {n} expected)" for e, n in MIN_ON_EXCHANGE.items() if on[e] < n]
    problem = (f"only {len(rows)} tickers (at least {MIN_ROWS} expected)" if len(rows) < MIN_ROWS
               else f"{bad} rows have no CIK or no ticker" if bad > MAX_INCOMPLETE * len(rows)
               else f"only {', '.join(short)}" if short else None)
    if problem:
        raise IncompleteList(f"SEC {TICKERS_URL}: {problem}")


def answer(content: bytes, obtained_at: datetime) -> dict[str, Any]:
    rows, left_out = parse(content)
    check_complete(rows, left_out)
    day, kinds = obtained_at.date().isoformat(), classify(rows)
    return {
        "obtained_date": day, "available_date": day, "obtained_at": obtained_at.isoformat(timespec="seconds"),
        "list_sha256": hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest(),
        "ticker_count": len(rows), "company_count": len({r[0] for r in rows}), **left_out,
        "missing_name": sum(not r[1] for r in rows), "missing_exchange": sum(r[3] is None for r in rows),
        "exchanges": dict(sorted(Counter(r[3] or "none" for r in rows).items())), "source": SOURCE,
        "securities": [{"ticker": t, "cik": c, "company_name": n or None, "exchange": e,
                        "security_kind": kinds[(t, c)][0], "kind_basis": kinds[(t, c)][1]} for c, n, t, e in rows]}


async def _read() -> bytes:
    waiting_on(sec_client.SOURCE_NAME, TICKERS_URL)
    return await sec_client.fetch(TICKERS_URL)


async def get_check(day: date) -> dict[str, Any]:
    """Today's list. The date is checked again after the request: an answer that arrives after midnight belongs to the next day."""
    def must_be_today() -> datetime:
        now = taipei_now()
        if now.date() != day:
            raise NotToday(f"SEC {TICKERS_URL}: only the list of today ({now.date()}, Asia/Taipei) can be read, not {day}; "
                           "earlier lists are in pop.us_listed_security")
        return now

    must_be_today()
    content = await run_with_deadline(_read(), TOTAL_BUDGET_S)
    return answer(content, must_be_today())
