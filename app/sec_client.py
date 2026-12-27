"""The only way this repo sends a request to the SEC (www.sec.gov, data.sec.gov, efts.sec.gov).

Rules of the site (read 2026-12-26: sec.gov/about/developer-resources, sec.gov/about/privacy-information):
at most 10 requests per second per user over all machines, a declared User-Agent, no unclassified bots.

* **Rate.** Every request of every process on this machine takes the next free slot, one per MIN_INTERVAL_S (5 a second,
  half the limit). The time of the last slot is a file in STATE_DIR guarded by `flock`. Retries count as requests.
* **A refusal stops everything.** HTTP 403 or 429 raises `SecBlocked` and is remembered: nothing is sent again until a
  person has looked and run `python tools/sec_update.py clear-block`. The identity is never changed to get past it.
* **Contact.** `SEC_USER_AGENT` (environment, else the env file) is the owner's e-mail address. It is put into the
  User-Agent header of requests to sec.gov and nowhere else: not in errors, logs, cached files or answers. Redirects
  are not followed, so it cannot reach another host.
"""
from __future__ import annotations

import asyncio
import fcntl
import gzip
import json
import logging
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from .errors import UpstreamFetchError
from .factory_registry_source import _write_new
from .sources import SourceError, _record_source_error

logger = logging.getLogger("twstock_api.sec")

SOURCE_NAME = "SEC"
CONTACT_NAME = "SEC_USER_AGENT"
GENERIC_NAME = "personal-research"
MIN_INTERVAL_S = 0.2
ATTEMPTS = 3
TIMEOUT_S = 15.0
MAX_BYTES = 200_000_000
REQUEST_LIMIT = "SEC_MAX_REQUESTS"       # optional: the most requests, retries included, that may ever be sent from this CACHE_DIR
CACHE_DIR = Path(os.environ.get("SEC_CACHE_DIR") or Path.home() / ".cache" / "twstock_api" / "sec")
CLEAR_BLOCK = "python tools/sec_update.py clear-block"

_now = time.time


class SecNotConfigured(UpstreamFetchError):
    """There is no contact to declare, so nothing may be sent."""


class SecRequestLimit(UpstreamFetchError):
    """SEC_MAX_REQUESTS is used up; nothing was sent."""


class SecBlocked(UpstreamFetchError):
    """The SEC refused a request; every request stops until a person clears the block."""


class SecNotFound(LookupError):
    """HTTP 404: the document does not exist."""


class SecBadRequest(UpstreamFetchError):
    """HTTP 400: the request itself is wrong; asking again does not help."""


# ---------- contact ----------
def _contact() -> str:
    value = os.environ.get(CONTACT_NAME, "")
    if not value.strip():
        path = Path(os.environ.get("TWSTOCK_ENV_FILE") or Path(__file__).resolve().parents[1] / "envs" / ".env")
        try:
            found = re.search(rf"^[ \t]*(?:export[ \t]+)?{CONTACT_NAME}[ \t]*=(.*)$", path.read_text(encoding="utf-8"), re.M)
        except (OSError, UnicodeDecodeError):
            found = None
        value = found[1] if found else ""
    value = value.strip().strip("\"'").strip()
    if not value:
        raise SecNotConfigured(f"{CONTACT_NAME} is not set (environment variable or envs/.env); the SEC requires a contact")
    if not re.fullmatch(r"[\x20-\x7e]*[^\s@]+@[^\s@]+\.[^\s@]+[\x20-\x7e]*", value):
        raise SecNotConfigured(f"{CONTACT_NAME} has no e-mail address; expected `name email`")
    return value


def _user_agent() -> str:
    contact = _contact()
    return contact if re.search(r"\s", contact) else f"{GENERIC_NAME} {contact}"


def is_configured() -> bool:
    try:
        return bool(_contact())
    except SecNotConfigured:
        return False


# ---------- state shared by all processes ----------
@contextmanager
def _state():
    """The shared state as a dict; changes are written back. Held for microseconds, never during a request."""
    folder = CACHE_DIR / "state"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "state.json"
    with open(folder / "gate.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            state = {}
        except ValueError as exc:
            raise SecBlocked(f"cannot read {path}; check it, then run `{CLEAR_BLOCK}`") from exc
        before = dict(state)
        yield state
        if state != before:
            _write_new(path, json.dumps(state).encode(), replace=True)


def block_status() -> Optional[dict]:
    with _state() as state:
        return state.get("blocked")


def clear_block() -> None:
    (CACHE_DIR / "state" / "state.json").unlink(missing_ok=True)


def _reserve_slot() -> float:
    """Seconds to wait before sending."""
    with _state() as state:
        blocked = state.get("blocked")
        if blocked:
            raise SecBlocked(f"SEC requests are stopped since {blocked['at']}: HTTP {blocked['status']} for "
                             f"{blocked['url']}. Report it; after checking, run `{CLEAR_BLOCK}`")
        limit, sent = os.environ.get(REQUEST_LIMIT), state.get("sent", 0)
        if limit and sent >= int(limit):
            raise SecRequestLimit(f"{sent} requests were sent to the SEC; {REQUEST_LIMIT} allows {limit}")
        state["sent"] = sent + 1
        now = _now()
        last = state.get("last_slot", 0.0)
        slot = max(now, last + MIN_INTERVAL_S) if last < now + 60 else now      # further ahead: the clock was set back
        state["last_slot"] = slot
        return slot - now


# ---------- sending ----------
def _check_url(url: str) -> None:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or not (host == "sec.gov" or host.endswith(".sec.gov")) or parts.username:
        raise ValueError("the SEC client only sends to https://*.sec.gov")


async def _send(url: str, headers: dict) -> httpx.Response:
    async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False) as client:
        return await client.get(url, headers=headers)


def _fail(url: str, status: Optional[int], problem: str, error: type = UpstreamFetchError) -> UpstreamFetchError:
    _record_source_error(SourceError(source=SOURCE_NAME, url=url, status_code=status, message=problem,
                                     is_rate_limited=status in (403, 429)))
    return error(f"{SOURCE_NAME} {url}: {problem}")


async def _download(url: str) -> bytes:
    """Only a network error or a 5xx is tried again. Messages are written here: they never quote httpx or the page."""
    headers = {"User-Agent": _user_agent(), "Accept-Encoding": "gzip, deflate"}
    status, problem = None, ""
    for attempt in range(1, ATTEMPTS + 1):
        await asyncio.sleep(await asyncio.to_thread(_reserve_slot))
        status = None
        try:
            response = await _send(url, headers)
        except httpx.HTTPError as exc:
            problem = type(exc).__name__
        else:
            status = response.status_code
            if status == 200:
                if len(response.content) > MAX_BYTES:
                    raise _fail(url, status, "the answer is too large")
                return response.content
            if status == 404:
                raise SecNotFound(f"{SOURCE_NAME} {url}: HTTP 404")
            problem = f"HTTP {status}"
            if status in (403, 429):
                with _state() as state:
                    state["blocked"] = {"at": datetime.now(ZoneInfo("Asia/Taipei")).isoformat(timespec="seconds"),
                                        "status": status, "url": url.split("?")[0]}
                raise _fail(url, status, f"{problem}: refused; no more requests until `{CLEAR_BLOCK}`", SecBlocked)
            if status == 400:
                raise _fail(url, status, problem, SecBadRequest)
            if status < 500:
                break
        if attempt < ATTEMPTS:
            await asyncio.sleep(0.6 * attempt)
    raise _fail(url, status, problem)


async def fetch(url: str, *, cache_key: Optional[str] = None, max_age_s: Optional[float] = None) -> bytes:
    """The body of `url`. With `cache_key` (a relative path) it is kept in CACHE_DIR: for good, or for `max_age_s`."""
    _check_url(url)
    path = None
    if cache_key:
        path = CACHE_DIR / "files" / f"{cache_key}.gz"
        if ".." in Path(cache_key).parts or Path(cache_key).is_absolute():
            raise ValueError(f"bad cache key {cache_key!r}")
        try:
            if max_age_s is None or _now() - path.stat().st_mtime <= max_age_s:
                return gzip.decompress(path.read_bytes())
        except (OSError, EOFError):
            pass
    body = await _download(url)
    if path:
        _write_new(path, gzip.compress(body), replace=True)
    return body


async def fetch_json(url: str, **kwargs: Any) -> Any:
    body = await fetch(url, **kwargs)
    try:
        return json.loads(body)
    except ValueError as exc:
        raise _fail(url, 200, f"not JSON ({len(body)} bytes)") from exc
