"""Live tests: ask again when the connection to the upstream failed, and only then.

A CI runner now and then cannot reach TWSE or TPEx for a moment (DNS failure, timeout, dropped connection). The API
finishes shared downloads in the background and keeps what it got, so the next try usually succeeds.

Everything else fails at once, as before: a refused request (307, 403, 429; asking again only prolongs a block), a
4xx, an answer with the wrong content, or missing data without a logged reason.
"""
from __future__ import annotations

import re
import time
from typing import Callable, Optional, TypeVar

import httpx

from app.errors import UpstreamFetchError

T = TypeVar("T")

TRIES = 3
WAIT_S = 10

_SOURCE_ERROR = re.compile(r"\[source-error\] source=.*? status=(\S+) rate_limited=(\S+) url=.*? :: (.*)")
_CONNECTION = re.compile(r"^(Connect|Read|Write|Pool|RemoteProtocol)\w*(Timeout|Error)\b"
                         r"|not ready within the \d+s (request )?budget|timed out \d+ times")
# Postgres gave up on the API (http.timeout_msec) before the API answered.
_DB_GAVE_UP = re.compile(r"Operation timed out after \d+ milliseconds")


def connection_failure(api_log: str, db_error: str = "") -> Optional[str]:
    """The first failure, if lost connections explain every source error in `api_log`; otherwise None."""
    errors = _SOURCE_ERROR.findall(api_log)
    for status, limited, message in errors:
        lost = _CONNECTION.search(message) if status == "None" else re.fullmatch(r"5\d\d", status)
        if limited != "False" or not lost:
            return None
    if errors:
        return f"status={errors[0][0]} {errors[0][2]}"[:200]
    gave_up = _DB_GAVE_UP.search(db_error)
    return gave_up.group(0) if gave_up else None


def get(url: str, *, sleep: Callable[[float], None] = time.sleep, **kwargs) -> httpx.Response:
    """`httpx.get` + `raise_for_status`, asked again after a lost connection or a 5xx."""
    for n in range(1, TRIES + 1):
        try:
            response = httpx.get(url, **kwargs)
            response.raise_for_status()
            return response
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            if n == TRIES or isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500:
                raise
            print(f"[live-retry] try {n}/{TRIES}: {type(exc).__name__}")
        sleep(WAIT_S * n)
    raise AssertionError("unreachable")


def call(fetch: Callable[[], T], *, sleep: Callable[[float], None] = time.sleep) -> T:
    """`fetch()`, a source function of the app that sends one request, asked again only after a lost connection."""
    for n in range(1, TRIES + 1):
        try:
            return fetch()
        except UpstreamFetchError as exc:
            if n == TRIES or not isinstance(exc.__cause__, httpx.TransportError):
                raise
            print(f"[live-retry] try {n}/{TRIES}: {type(exc.__cause__).__name__}")
        sleep(WAIT_S * n)
    raise AssertionError("unreachable")
