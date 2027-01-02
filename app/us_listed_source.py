"""Every ticker that the SEC links to a registrant (CIK), kept as one snapshot a day.

Upstream: `sec_edgar_source.TICKERS_URL`, one JSON file (about 0.5 MB, 9,390 tickers on 2027-01-02) with cik, name, ticker and
exchange. It is overwritten in place and the SEC keeps no old versions, so a day that is missed stays missing. The SEC does not
promise accuracy or scope, names no update times, and the file carries no date. It does not say which tickers are ETFs or test
symbols, nor the financial status or the round lot, and it leaves out securities without a registrant of their own.
Requests go through app/sec_client.py. Only `python tools/us_listed_update.py download` sends one; the API reads what is stored.

Store (STORE_DIR, outside the repo; not a cache):
  lists/<date>.json.gz   the whole list, written only when its content differs from the list before (order does not count)
  checks/<date>.json     one per day on which the file was read: counts, the list that applies, the days missed before it, and
                         what changed. The list is written first: a list without its check was never finished.
  rejected/<time>-<sha>.json.gz  a file that was refused, as it arrived, so that the day can still be imported when a person finds
                         that the drop was real, or after the code has learned a new layout (`import`, oldest first)
A Taipei day has one check; reading the file again on that day changes nothing. Stored files are never changed.

Point in time: `available_date` is the Taipei day on which this system read the file. A question for `as_of` uses the newest check
up to that day; before the first one there is no answer, and a later list is never used instead.

What a change means: `removed` = no longer in this file. That is not proof of a delisting. A ticker is used again by other
companies, so a row is (ticker, CIK): when the CIK changes, one row is removed and another is added.
"""
from __future__ import annotations

import fcntl
import gzip
import hashlib
import json
import re
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional

from . import sec_client
from .errors import UpstreamFetchError
from .factory_registry_source import _write_new
from .local_dirs import STORES, local_dir
from .sec_edgar_source import TICKERS_URL

SOURCE = "SEC company_tickers_exchange.json (sec.gov/files/company_tickers_exchange.json)"
STORE_DIR = local_dir(STORES / "us_listed", "US_LISTED_DIR")
TAIPEI = timezone(timedelta(hours=8))

FIELDS = ("cik", "name", "ticker", "exchange")
MIN_ROWS = 8_000                 # 9,390 on 2027-01-02
MAX_DROP = 0.05                  # of all tickers, against the list before
LARGE_EXCHANGE, MAX_EXCHANGE_DROP = 500, 0.2
MAX_INCOMPLETE = 0.01            # rows without a CIK or ticker

Row = tuple[int, str, str, Optional[str]]      # cik, name, ticker, exchange


class NoData(LookupError):
    """Nothing stored can answer the question (HTTP 404)."""


class IncompleteList(UpstreamFetchError):
    """The file cannot be the whole list. Nothing is stored: missing rows must not look like removals."""


def taipei_now() -> datetime:
    return datetime.now(TAIPEI)


def taipei_today() -> date:
    return taipei_now().date()


# ---------- tickers ----------
def normalize(ticker: str) -> str:
    """The SEC writes share classes with a dash: `BRK.B`, `BRK/B` and `brk b` are `BRK-B`."""
    return re.sub(r"[./ ]", "-", ticker.strip().upper())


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


def check_complete(rows: list[Row], left_out: dict[str, int], before: Optional[list[Row]], accept_drop: bool = False) -> None:
    """`accept_drop`: a person looked at the file and it is right. Only an empty list is still refused."""
    def fail(problem: str) -> None:
        raise IncompleteList(f"SEC {TICKERS_URL}: {problem}; not stored as a list")

    if not rows:
        fail("only 0 tickers")
    if accept_drop:
        return
    bad = left_out["missing_cik"] + left_out["missing_ticker"]
    if len(rows) < MIN_ROWS:
        fail(f"only {len(rows)} tickers (at least {MIN_ROWS} expected)")
    if bad > MAX_INCOMPLETE * len(rows):
        fail(f"{bad} rows have no CIK or no ticker")
    if before:
        if len(rows) < (1 - MAX_DROP) * len(before):
            fail(f"{len(rows)} tickers after {len(before)} the time before")
        now, then = Counter(r[3] for r in rows), Counter(r[3] for r in before)
        for exchange, count in then.items():
            if exchange and count >= LARGE_EXCHANGE and now[exchange] < (1 - MAX_EXCHANGE_DROP) * count:
                fail(f"{now[exchange]} tickers on {exchange} after {count} the time before")


def compare(before: Optional[list[Row]], rows: list[Row]) -> list[dict[str, Any]]:
    """What changed. Without `before` every row is `first`: it was there when the snapshots began, its real start is unknown.
    The kind counts too: it depends on the company's other tickers, so it can change while the row itself does not."""
    def item(kind: str, row: Row, kinds: dict, old: Optional[Row] = None) -> dict[str, Any]:
        cik, name, ticker, exchange = row
        security_kind, basis = kinds[(ticker, cik)]
        return {"change_type": kind, "ticker": ticker, "cik": cik, "company_name": name or None, "exchange": exchange,
                "security_kind": security_kind, "kind_basis": basis,
                "previous_company_name": (old[1] or None) if old else None, "previous_exchange": old[3] if old else None,
                "previous_security_kind": old_kinds[(ticker, cik)][0] if old else None, "related_ticker": None}

    kinds, old_kinds = classify(rows), classify(before or [])
    if before is None:
        return [item("first", r, kinds) for r in rows]
    was, now = {(r[2], r[0]): r for r in before}, {(r[2], r[0]): r for r in rows}
    added = [item("added", now[k], kinds) for k in now if k not in was]
    removed = [item("removed", was[k], old_kinds) for k in was if k not in now]
    changed = [item("changed", now[k], kinds, was[k]) for k in now if k in was and (now[k], kinds[k]) != (was[k], old_kinds[k])]
    for new in added:                     # one ticker gone and one new for the same company and kind: probably renamed
        gone = [r for r in removed if (r["cik"], r["security_kind"]) == (new["cik"], new["security_kind"])]
        same = [a for a in added if (a["cik"], a["security_kind"]) == (new["cik"], new["security_kind"])]
        if len(gone) == len(same) == 1:
            new["related_ticker"], gone[0]["related_ticker"] = gone[0]["ticker"], new["ticker"]
    return sorted(added + removed + changed, key=lambda c: (c["ticker"], c["cik"], c["change_type"]))


# ---------- store ----------
def check_dates() -> list[date]:
    return sorted(date.fromisoformat(p.stem) for p in (STORE_DIR / "checks").glob("????-??-??.json"))


@lru_cache(maxsize=4000)
def _check(path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def _list(path) -> list[Row]:
    return [tuple(r) for r in json.loads(gzip.decompress(path.read_bytes()))]


def read_check(day: date) -> dict[str, Any]:
    return _check(STORE_DIR / "checks" / f"{day.isoformat()}.json")


def read_list(check: dict[str, Any]) -> list[Row]:
    return _list(STORE_DIR / "lists" / f"{check['list_date']}.json.gz")


@contextmanager
def _locked():
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    with open(STORE_DIR / "store.lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def rejected_files() -> list[Path]:
    return sorted((STORE_DIR / "rejected").glob("*.json.gz"))


def _keep_rejected(content: bytes, obtained_at: datetime) -> Path:
    """The same file is kept once a day."""
    at, sha = obtained_at.astimezone(TAIPEI), hashlib.sha256(content).hexdigest()[:12]
    for path in rejected_files():
        if path.name.startswith(at.date().isoformat()) and path.name.endswith(f"-{sha}.json.gz"):
            return path
    path = STORE_DIR / "rejected" / f"{at:%Y-%m-%dT%H%M%S}-{sha}.json.gz"
    _write_new(path, gzip.compress(content))
    return path


def store(content: bytes, obtained_at: datetime, accept_drop: bool = False) -> tuple[dict[str, Any], bool]:
    """(the check of that day, whether it is new)."""
    day = obtained_at.astimezone(TAIPEI).date()
    with _locked():
        days = check_dates()
        if day in days:
            return read_check(day), False
        if days and day < days[-1]:
            raise ValueError(f"{day} is before the newest check {days[-1]}: the changes stored since would be wrong")
        last = read_check(days[-1]) if days else None
        before = read_list(last) if last else None
        try:
            rows, left_out = parse(content)
            check_complete(rows, left_out, before, accept_drop)
        except IncompleteList as exc:
            raise IncompleteList(f"{exc}; the file is kept as {_keep_rejected(content, obtained_at)}") from exc
        changes = compare(before, rows)
        new_list = bool(changes)
        kinds = Counter(c["change_type"] for c in changes)
        check = {
            "obtained_date": day.isoformat(), "available_date": day.isoformat(),
            "obtained_at": obtained_at.astimezone(TAIPEI).isoformat(timespec="seconds"),
            "list_date": day.isoformat() if new_list else last["list_date"], "is_new_list": new_list,
            "list_sha256": hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest(),
            "previous_date": last["obtained_date"] if last else None,
            "missed_days": (day - days[-1]).days - 1 if days else 0,
            "ticker_count": len(rows), "company_count": len({r[0] for r in rows}), **left_out,
            "missing_name": sum(not r[1] for r in rows), "missing_exchange": sum(r[3] is None for r in rows),
            "exchanges": dict(sorted(Counter(r[3] or "none" for r in rows).items())),
            **{f"{k}_count": kinds[k] for k in ("added", "changed", "removed")},
            "changes": [] if last is None else changes,       # the first list is its own list of changes
        }
        if new_list:
            packed = gzip.compress(json.dumps(rows, ensure_ascii=False).encode())
            _write_new(STORE_DIR / "lists" / f"{day.isoformat()}.json.gz", packed, replace=True)
        _write_new(STORE_DIR / "checks" / f"{day.isoformat()}.json", json.dumps(check, ensure_ascii=False).encode())
        return read_check(day), True


async def download(accept_drop: bool = False) -> tuple[dict[str, Any], bool]:
    """Read the file once, unless today has been done."""
    if taipei_today() in check_dates():
        return read_check(taipei_today()), False
    content = await sec_client.fetch(TICKERS_URL)
    return store(content, taipei_now(), accept_drop)


# ---------- queries ----------
def _info(check: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in check.items() if k != "changes"}


def _changes(check: dict[str, Any]) -> list[dict[str, Any]]:
    return check["changes"] if check["previous_date"] else compare(None, read_list(check))


def list_checks() -> dict[str, Any]:
    rows = [_info(read_check(d)) for d in check_dates()]
    return {"count": len(rows), "checks": rows, "source": SOURCE}


def get_check(day: date) -> dict[str, Any]:
    """One day's check and what changed on it; the first one has every row."""
    if day not in check_dates():
        raise NoData(f"the SEC ticker list was not read on {day}")
    check = read_check(day)
    changes = _changes(check)
    return {**_info(check), "change_count": len(changes), "source": SOURCE,
            # the dates are repeated in every item so that the SQL view unpacks this answer only once per row
            "changes": [{**c, "available_date": check["available_date"]} for c in changes]}


def _at(as_of: date) -> dict[str, Any]:
    days = check_dates()
    usable = [d for d in days if d <= as_of]
    if not usable:
        raise NoData(f"no SEC ticker list as of {as_of}: " +
                     (f"the first one was obtained on {days[0]}, and the SEC keeps no old versions" if days else "none has been obtained yet"))
    return read_check(usable[-1])


def _head(check: dict[str, Any], as_of: date) -> dict[str, Any]:
    return {"as_of": as_of, "available_date": check["available_date"], "list_date": check["list_date"],
            "days_old": (as_of - date.fromisoformat(check["available_date"])).days, "source": SOURCE}


def _items(rows: list[Row]) -> dict[tuple[str, int], dict[str, Any]]:
    kinds = classify(rows)
    return {(t, c): {"ticker": t, "cik": c, "company_name": n or None, "exchange": e, "security_kind": kinds[(t, c)][0],
                     "kind_basis": kinds[(t, c)][1]} for c, n, t, e in rows}


def get_list(as_of: date, exchange: Optional[str] = None) -> dict[str, Any]:
    check = _at(as_of)
    items = [i for i in _items(read_list(check)).values() if exchange is None or (i["exchange"] or "none").lower() == exchange.lower()]
    return {**_head(check, as_of), "count": len(items), "items": items}


def get_ticker(ticker: str, as_of: date) -> dict[str, Any]:
    """The company or companies that the SEC links to the ticker on that day, and what the snapshots saw happen to the ticker."""
    wanted, check = normalize(ticker), _at(as_of)
    rows = read_list(check)
    ciks = {r[0] for r in rows if r[2] == wanted}
    found = [i for (t, _), i in _items([r for r in rows if r[0] in ciks]).items() if t == wanted]
    history = [{**c, "available_date": d.isoformat()} for d in check_dates() if d <= as_of
               for c in read_check(d)["changes"] if c["ticker"] == wanted]
    reason = None if found else "removed" if any(c["change_type"] == "removed" for c in history) else "never_in_list"
    return {**_head(check, as_of), "ticker": wanted, "found": bool(found), "reason": reason, "count": len(found), "items": found,
            "history": history}
