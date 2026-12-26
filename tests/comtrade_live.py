"""The live UN Comtrade tests: a few real requests with the key, and nothing of the answer in the output.

* **Small.** Annual 2022 only: at most three countries, 5 requests for the contract test and 3 for the views. The 500
  requests a day are shared with the owner's own downloads, so `MAX_REQUESTS` stops a run that needs more (it fails).
* **Private.** The data may not be redistributed, and CI logs of this repository are public. So a failure names the
  check that failed, or the line in app/comtrade_source.py and the HTTP status: never a value, a row or an answer.
  The data stays in a temporary folder of the job; do not upload or cache it.
* **NOT VERIFIED** only without a key or when upstream says that the daily quota is used up. Anything else fails.
"""
from __future__ import annotations

import re
import sqlite3
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

import pytest

from app import comtrade_source as src
from app.errors import UpstreamQuotaError
from tests.upstream_block import NOT_VERIFIED, skip_without_comtrade

YEAR = "2022"
MEXICO = 484
MAX_REQUESTS = {"contract": 7, "views": 5}         # 5 and 3 when nothing has to be tried again
# The daily quota of the gateway (Azure API Management). Not 429, which is the limit per second and is tried again.
_QUOTA_USED_UP = re.compile(r"HTTP 403, the daily quota is used up")

HEADINGS = tuple(c for c in src.COMMODITIES if len(c) == 4)


def reason(exc: BaseException) -> str:
    """What went wrong, without the message: it could quote the data."""
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if Path(f.filename).name == "comtrade_source.py"]
    where = f" at app/comtrade_source.py:{frames[-1].lineno} ({frames[-1].name})" if frames else ""
    status = re.search(r"HTTP (\d{3})\b", str(exc)) if isinstance(exc, src.UpstreamFetchError) else None
    return f"{type(exc).__name__}{where}{f', HTTP {status[1]}' if status else ''}"


@contextmanager
def private() -> Iterator[None]:
    """Turn every error into a skip or a failure that shows no data."""
    logging_was_off, src.logger.disabled = src.logger.disabled, True       # pytest prints the log of a failed test
    problem: Optional[Exception] = None
    try:
        yield
    except Exception as exc:  # noqa: BLE001 - reported below, without its message
        problem = exc
    finally:
        src.logger.disabled = logging_was_off
    if problem is None:
        return
    if isinstance(problem, UpstreamQuotaError) and _QUOTA_USED_UP.search(str(problem)):
        raise pytest.skip.Exception(f"{NOT_VERIFIED}: UN Comtrade answered HTTP 403, the daily quota of the key is used up") from None
    raise pytest.fail.Exception(f"UN Comtrade: {reason(problem)}", pytrace=False) from None


def check(ok: bool, what: str) -> None:
    if not ok:
        pytest.fail(f"UN Comtrade: {what}", pytrace=False)


def fetch_small(folder: Path, monkeypatch, reporters: frozenset, limit: int) -> int:
    """Download `YEAR` of these countries into `folder`. Returns the number of requests."""
    skip_without_comtrade("key")
    monkeypatch.setattr(src, "STORE_DIR", folder)            # the real store and its quota log stay as they are
    monkeypatch.setattr(src, "DAILY_LIMIT", limit)
    with private():
        plan = src.make_plan("A", YEAR, YEAR)
        plan.needed = {k: r for k, r in plan.needed.items() if k[1] in reporters}
        silent = src.download(plan)["no_data_returned"]
        used = limit - src.requests_left()
    check(len(plan.needed) == len(reporters), f"{len(plan.needed)} of {len(reporters)} datasets are listed")
    check(not silent, f"{len(silent)} listed datasets have no data")
    return used


def check_values(folder: Path) -> int:
    """Relations that hold in every correct answer. Returns the number of values."""
    with sqlite3.connect(folder / "comtrade.sqlite3") as db:
        v = {row[:4]: row[4] for row in db.execute(
            "SELECT reporter, partner, commodity, flow, value_usd FROM trade WHERE status = 'reported'")}
    check(len(v) > 1000, f"only {len(v)} values")
    more = lambda part, whole: part > whole * 1.000001 + 1       # rounding of the upstream's sums
    total = lambda r, p, codes, f: sum(v.get((r, p, c, f), 0) for c in codes)
    bad = {
        "values of a partner above the world total": sum(more(x, v.get((r, src.WORLD, c, f), 0)) for (r, _, c, f), x in v.items()),
        "sums of headings above the total": sum(more(total(r, p, HEADINGS, f), x) for (r, p, c, f), x in v.items() if c == "TOTAL"),
        "sums of 6-digit codes above their heading": sum(
            more(total(r, p, [s for s in src.COMMODITIES if len(s) == 6 and s[:4] == c], f), x)
            for (r, p, c, f), x in v.items() if c in HEADINGS),
        "re-exports above the exports": sum(more(x, v.get((r, p, c, "X"), 0)) for (r, p, c, f), x in v.items() if f == "RX"),
    }
    for what, count in bad.items():
        check(count == 0, f"{count} {what} (of {len(v)} values)")
    return len(v)


# ---------- views ----------
_VIEW_COUNTS = {                                     # rows, and rows whose content came through
    "comtrade_change_list": "count(*), count(obtained_date)",
    "raw_comtrade": "count(*), count(comtrade)",
    "comtrade_dataset": "count(*), count(available_date) FILTER (WHERE status = 'released')",
    "comtrade_trade": "count(*), count(value_usd)",
}


def expected_counts(folder: Path) -> dict[str, tuple[int, int]]:
    with sqlite3.connect(folder / "comtrade.sqlite3") as db:
        one = lambda sql: db.execute(sql).fetchone()
        return {"comtrade_change_list": (1, 1), "raw_comtrade": (1, 1),
                "comtrade_dataset": one("SELECT count(*), sum(status = 'released') FROM dataset"),
                "comtrade_trade": one("SELECT count(*), count(value_usd) FROM trade")}


def check_view(select_one, view: str, expected: dict[str, tuple[int, int]]) -> tuple[int, int]:
    """Every downloaded row arrives in the view. `select_one(sql)` returns the row."""
    with private():                                   # a database error can quote the row
        found = tuple(select_one(f"SELECT {_VIEW_COUNTS[view]} FROM poc.{view}"))
    check(found == tuple(expected[view]), f"poc.{view} has {found} (rows, rows with content), the download {tuple(expected[view])}")
    return found
