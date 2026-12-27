"""The live Finnhub tests: a few real requests with the key, and nothing of the news in the output.

* **Small.** 2 requests for the contract test and 1 for the views; `MAX_REQUESTS` fails a run that needs more.
* **Private.** Neither the news nor anything derived from it may be shared, and CI logs of this repository are public. A
  failure names the check, or the kind of error and the HTTP status: never a headline, a link or a row. The data stays in
  a temporary folder of the job; do not upload or cache it.
* **NOT VERIFIED** only without a key, and not in a PR from this repository, where that fails. A key that is refused, an upstream error or a changed layout fails.
"""
from __future__ import annotations

import asyncio
import re
import sqlite3
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable, Optional

import pytest

from app import finnhub_client as client, finnhub_news_source as src
from tests.upstream_block import NOT_VERIFIED, key_missing

SYMBOL, BUSY = "TSM", "NVDA"
MAX_REQUESTS = 6              # with every retry


def skip_without_key() -> None:
    if not client.is_configured():
        key_missing(client.KEY_NAME)


def error_label(exc: BaseException) -> str:
    status = re.search(r"HTTP (\d{3})\b", str(exc)) if isinstance(exc, src.UpstreamFetchError) else None
    code = (status and status[1]) or getattr(exc, "sqlstate", None)
    return type(exc).__name__ + (f" ({code})" if code else "")


def call(run: Callable[[], Any]) -> Any:
    """The result of `run()`; any error fails the test with its kind only."""
    label: Optional[str] = None
    try:
        return run()
    except Exception as exc:  # noqa: BLE001 - every error is a failure, none may print its text
        label = error_label(exc)
    pytest.fail(f"Finnhub: {label}", pytrace=False)


def check(ok: bool, what: str) -> None:
    if not ok:
        pytest.fail(f"Finnhub: {what}", pytrace=False)


def fetch_small(folder: Path, monkeypatch) -> dict[str, tuple]:
    """Download the last settled week of SYMBOL into `folder`. Returns the expected rows of each view."""
    skip_without_key()
    monkeypatch.setattr(src, "STORE_DIR", folder)
    end = src._now().date() - timedelta(days=4)
    result = call(lambda: asyncio.run(src.download(SYMBOL, end - timedelta(days=6), end)))
    check(result["requests"] <= MAX_REQUESTS, f"{result['requests']} requests for one week")
    with sqlite3.connect(src._path()) as db:
        articles, = db.execute("SELECT count(*) FROM article").fetchone()
        days, months = db.execute("SELECT count(*), count(DISTINCT substr(news_day, 1, 7)) FROM day").fetchone()
    check(days == 7 and articles > 0, f"{days} days and {articles} articles in one week")
    return {"finnhub_news_update_list": (months, months), "raw_finnhub_news": (months, months),
            "finnhub_news": (articles, articles), "finnhub_news_day": (days, days)}


# rows, and rows whose content came through: counts only
VIEW_COUNTS = {
    "finnhub_news_update_list": "count(*), count(obtained_date)",
    "raw_finnhub_news": "count(*), count(finnhub_news)",
    "finnhub_news": "count(DISTINCT (symbol, article_id, obtained_date)), count(*) FILTER (WHERE headline <> '' AND available_at >= finnhub_datetime)",
    "finnhub_news_day": "count(DISTINCT (symbol, news_day, obtained_date)), count(*) FILTER (WHERE is_settled)",
}


def check_view(select_one: Callable[[str], tuple], view: str, expected: dict[str, tuple]) -> None:
    found = tuple(call(lambda: select_one(f"SELECT {VIEW_COUNTS[view]} FROM poc.{view}")))
    check(found == expected[view], f"poc.{view} has {found} (rows, rows with content), the download {expected[view]}")
