"""The only way this repo sends a request to mopsov.twse.com.tw.

The site's robots.txt is "Disallow: /" and it is read only when research needs it (verify_questions/README.md §8.4),
so every request, from any module or process on this machine, goes through `send()`:

* **One shared interval.** One request at a time, each starting at least MIN_REQUEST_INTERVAL_S after the previous one
  finished. The API and tools/mopsov_prefetch.py are separate processes, so the time of the last request is a file in
  STATE_DIR guarded by `flock` (the lock goes away with the process). Redirects and retries count as requests.
  mops.twse.com.tw is included: its `redirectToOld` only hands out mopsov links, as the first step of the same lookup.
* **A block stops everything.** A "too many queries" / security / CAPTCHA page, or HTTP 403 / 429, raises
  `MopsovBlocked` and is remembered in STATE_DIR: nothing is sent again until a person has looked and run
  `tools/mopsov_prefetch.py clear-block`. There is no automatic retry after a block.
* **API requests have a deadline** (`start_deadline`, set by `sources.run_within_budget`). A request that cannot finish
  before it is not sent (`MopsovNotReady`), also not by the task that keeps running after the caller got its answer.

Pages are kept in CACHE_DIR, outside the repo and outside /tmp (macOS deletes old files there).
"""
from __future__ import annotations

import asyncio
import contextvars
import fcntl
import gzip
import json
import logging
import os
import re
import time
import weakref
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx

from .errors import UpstreamFetchError
from .mops_tls import MOPS_SSL_CONTEXT

logger = logging.getLogger("twstock_api.mopsov")

MIN_REQUEST_INTERVAL_S = 3.0
EST_PAGE_S = 1.0             # typical download time (0.2–0.6 s per page on 2026-12-25), for estimates only
CACHE_DIR = Path(os.environ.get("MOPSOV_CACHE_DIR") or Path.home() / ".cache" / "twstock_api" / "mopsov")
STATE_DIR = CACHE_DIR / "state"
RECENT_TTL_S = 6 * 3600      # pages of a period that is not final yet are read again after this long
HOSTS = frozenset({"mopsov.twse.com.tw", "mops.twse.com.tw"})
MAX_REDIRECTS = 3
PREFETCH = "tools/mopsov_prefetch.py"

_LOCK_POLL_S = 0.1
_now = time.time             # wall clock: comparable between processes
_deadline: contextvars.ContextVar[Optional[float]] = contextvars.ContextVar("mopsov_deadline", default=None)
_queues: "weakref.WeakKeyDictionary[Any, asyncio.Lock]" = weakref.WeakKeyDictionary()
_page_locks: "weakref.WeakValueDictionary[tuple, asyncio.Lock]" = weakref.WeakValueDictionary()


class MopsovStop(UpstreamFetchError):
    """No request was or will be sent. Adapters must let it through, never turn it into "no data"."""


class MopsovBlocked(MopsovStop):
    """The site refused us; every request stops until a person clears the block."""


class MopsovNotReady(MopsovStop):
    """The pages are not on disk and cannot be downloaded within the API time limit."""


# ----------------------------------------------------------------------------- state shared by all processes

def _read_state() -> dict[str, Any]:
    try:
        return json.loads((STATE_DIR / "state.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise MopsovStop(f"cannot read {STATE_DIR / 'state.json'} ({exc}); delete it after checking") from exc


def _update_state(**changes: Any) -> None:
    """Callers hold the file lock."""
    state = {k: v for k, v in {**_read_state(), **changes}.items() if v is not None}
    temporary = STATE_DIR / "state.json.tmp"
    temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    temporary.replace(STATE_DIR / "state.json")


def _try_lock() -> Optional[int]:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fd = os.open(STATE_DIR / "gate.lock", os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return fd


def block_status() -> Optional[dict[str, Any]]:
    """{"at", "reason", "url"} of the block in force, or None."""
    return _read_state().get("blocked")


def clear_block() -> None:
    fd = None
    while fd is None:
        fd = _try_lock()
        if fd is None:
            time.sleep(_LOCK_POLL_S)
    try:
        _update_state(blocked=None)
    finally:
        os.close(fd)


def _raise_if_blocked(state: dict[str, Any]) -> None:
    blocked = state.get("blocked")
    if blocked:
        raise MopsovBlocked(
            f"mopsov requests are stopped since {blocked['at']}: {blocked['reason']}. Report it; after checking, "
            f"run `python {PREFETCH} clear-block` to allow requests again")


# ----------------------------------------------------------------------------- deadline of one API request

def start_deadline(seconds: float) -> contextvars.Token:
    return _deadline.set(_now() + seconds)


def reset_deadline(token: contextvars.Token) -> None:
    _deadline.reset(token)


def estimate_seconds(requests: int) -> float:
    return requests * (MIN_REQUEST_INTERVAL_S + EST_PAGE_S)


def ensure_affordable(requests: int, what: str, prefetch_args: str) -> None:
    """Refuse at once, before any request, when the missing pages cannot be read within the API deadline."""
    deadline = _deadline.get()
    if deadline is None or requests == 0 or _now() + estimate_seconds(requests) <= deadline:
        return
    _raise_if_blocked(_read_state())
    raise MopsovNotReady(
        f"{what}: {requests} mopsov pages are not downloaded yet, about {estimate_seconds(requests):.0f} s at one "
        f"request per {MIN_REQUEST_INTERVAL_S:.0f} s, longer than one API request may take. Download them first: "
        f"`python {PREFETCH} {prefetch_args} --download`")


def _check_deadline(wait: float) -> None:
    deadline = _deadline.get()
    if deadline is not None and _now() + wait + EST_PAGE_S > deadline:
        raise MopsovNotReady(
            "the API time limit was reached before every mopsov page was read (one request per "
            f"{MIN_REQUEST_INTERVAL_S:.0f} s, shared with any running download). Pages read so far are kept: retry, "
            f"or download them first with `python {PREFETCH}`")


# ----------------------------------------------------------------------------- sending

@asynccontextmanager
async def _turn():
    """Hold the right to send one request."""
    queue = _queues.setdefault(asyncio.get_running_loop(), asyncio.Lock())
    async with queue:                         # first come, first served within this process
        waited_for = None
        while True:
            _check_deadline(0)
            fd = _try_lock()
            if fd is None:                    # another process is sending
                await asyncio.sleep(_LOCK_POLL_S)
                continue
            try:
                state = _read_state()
                _raise_if_blocked(state)
                last = state.get("last_finished_at", 0)
                wait = last + MIN_REQUEST_INTERVAL_S - _now()
                if wait > MIN_REQUEST_INTERVAL_S:         # the clock was set back: one full interval is enough
                    wait = 0 if waited_for == last else MIN_REQUEST_INTERVAL_S
                    waited_for = last
                if wait <= 0:
                    try:
                        yield
                    finally:
                        _update_state(last_finished_at=_now())
                    return
                _check_deadline(wait)
            finally:
                os.close(fd)
            await asyncio.sleep(wait)         # not holding the lock, so other processes get their turn


_BLOCK_TEXT = ("查詢過於頻繁", "因為安全性考量", "FOR SECURITY REASONS", "Too many query requests")
_BLOCK_WORDS = ("Overrun", "驗證碼", "captcha")     # ordinary words in a filing: only counted on a page without data
_DAY_PAGE_ROW = b"<form action='/mops/web/ajax_t05st02'"   # rows quote company announcements, which may say anything
_NO_DATA = re.compile(r"查詢?無(所需)?資料")


def _contains(body: bytes, words: tuple[str, ...]) -> Optional[str]:
    # Case is folded for ASCII words only: lower() on Big5 bytes would change the second byte of Chinese characters.
    lower = body.lower()
    return next((w for w in words if (w.lower().encode() in lower if w.isascii()
                                      else any(w.encode(e) in body for e in ("utf-8", "big5")))), None)


def _block_reason(response: Any) -> Optional[str]:
    status = getattr(response, "status_code", 200)
    if status in (403, 429) or 300 <= status < 400:
        return f"HTTP {status}"
    body = getattr(response, "content", None)
    if body is None:
        body = response.text.encode("utf-8")
    if _DAY_PAGE_ROW in body:
        return None
    word = _contains(body, _BLOCK_TEXT)
    if word is None and len(body) < 20_000 and b"hasborder" not in body.lower():
        word = _contains(body, _BLOCK_WORDS)
    return f"the page says {word!r}" if word else None


def new_client(**kwargs: Any) -> httpx.AsyncClient:
    """Client for `send()`: verified TLS for the old host; redirects are followed by `send`, not by httpx."""
    return httpx.AsyncClient(verify=MOPS_SSL_CONTEXT, follow_redirects=False, **kwargs)


async def send(client: Any, method: str, url: str, **kwargs: Any) -> Any:
    """One GET or POST under the shared interval. Raises MopsovStop, or httpx errors for the caller to handle."""
    for _ in range(MAX_REDIRECTS + 1):
        async with _turn():
            response = await getattr(client, method.lower())(url, **kwargs)
            location = response.headers.get("location") if getattr(response, "is_redirect", False) else None
            target = httpx.URL(url).join(location) if location else None
            follow = target is not None and target.host in HOSTS
            reason = None if follow else _block_reason(response)
            if reason:
                _update_state(blocked={
                    "at": datetime.now(ZoneInfo("Asia/Taipei")).isoformat(timespec="seconds"),
                    "reason": reason, "url": url.split("?")[0]})
        if reason:
            logger.error("mopsov block: %s %s", reason, url.split("?")[0])
            _raise_if_blocked(_read_state())
        if not follow:
            return response
        url = str(target)
        if response.status_code in (301, 302, 303):
            method, kwargs = "GET", {k: v for k, v in kwargs.items() if k not in ("data", "json")}
    raise UpstreamFetchError(f"mopsov: more than {MAX_REDIRECTS} redirects")


def page_lock(*key: Any) -> asyncio.Lock:
    """One lock per page, so that concurrent lookups of the same page download it once."""
    full = (id(asyncio.get_running_loop()), *key)
    lock = _page_locks.get(full)
    if lock is None:
        lock = _page_locks[full] = asyncio.Lock()
    return lock


def check_table_page(text: str, has_rows: bool) -> None:
    """Raise unless a full-market table page is complete and either has rows or says it has none."""
    if not text.rstrip().lower().endswith("</html>"):
        raise UpstreamFetchError(f"truncated page ({len(text)} chars, no closing </html>)")
    if not has_rows and not says_no_data(text):
        raise UpstreamFetchError(f"page without rows and without a no-data message ({len(text)} chars)")


def says_no_data(text: str) -> bool:
    return bool(_NO_DATA.search(text))


# ----------------------------------------------------------------------------- page cache

def is_stale(path: Path, final_on: date) -> bool:
    """True when `path` has to be read (again). A page saved on or after `final_on` is kept for good; one saved
    earlier may still miss late filers and is used for RECENT_TTL_S only."""
    try:
        saved = path.stat().st_mtime
    except OSError:
        return True
    return datetime.fromtimestamp(saved).date() < final_on and time.time() - saved > RECENT_TTL_S


def fiscal_final_on(period_end: date) -> date:
    """Financial statements: every deadline and nearly all late filings are within 180 days of the period end."""
    return period_end + timedelta(days=180)


def read_page(path: Path, final_on: date) -> Optional[Any]:
    if is_stale(path, final_on):
        return None
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, EOFError, ValueError):
        return None


def write_page(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    temporary.replace(path)
