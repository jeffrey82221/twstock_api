"""The only way this repo sends a request to Finnhub (https://finnhub.io/api/v1).

* **Key.** `FINNHUB_API_KEY` from the environment, otherwise from the file named by `TWSTOCK_ENV_FILE`, otherwise from
  `envs/.env` of this checkout or, in a git worktree, of the main checkout. It is sent in the `X-Finnhub-Token` header
  only. Error messages are written here and quote neither httpx nor the answer, so the key and the news stay out of them.
* **Rate.** Every request of every process on this machine takes the next free slot, MIN_INTERVAL_S apart: at most 48 a
  minute (the free plan allows 60). Retries count. The last slot is a file in STATE_DIR guarded by `flock`.
* **A refusal stops everything.** HTTP 401, 403 or 429 raises `FinnhubRefused` and is remembered: nothing is sent again
  until a person has looked and run `python tools/finnhub_update.py clear-block`. Never change the key to get past it.
* **Redirects are not followed**, so the header cannot reach another host.

Terms (https://finnhub.io/terms-of-service, read 2026-12-26): personal use only; neither the data nor anything derived
from it may be shared; all data must be deleted when the subscription ends (`python tools/finnhub_update.py purge`).
"""
from __future__ import annotations

import asyncio
import fcntl
import json
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx

from .errors import UpstreamFetchError
from .factory_registry_source import _write_new
from .sources import SourceError, _record_source_error

SOURCE_NAME = "Finnhub"
KEY_NAME = "FINNHUB_API_KEY"
API_URL = "https://finnhub.io/api/v1"
MIN_INTERVAL_S = 1.25
ATTEMPTS = 3
TIMEOUT_S = 40.0
REPO_ROOT = Path(__file__).resolve().parents[1]
STATE_DIR = Path(os.environ.get("FINNHUB_STATE_DIR") or Path.home() / ".cache" / "twstock_api" / "finnhub")
CLEAR_BLOCK = "python tools/finnhub_update.py clear-block"
REFUSED = (401, 403, 429)

_now = time.time


class FinnhubNotConfigured(UpstreamFetchError):
    """There is no key, so nothing may be sent."""


class FinnhubRefused(UpstreamFetchError):
    """Finnhub refused a request (key, plan or rate limit); every request stops until a person clears the block."""


def _env_files() -> list[Path]:
    named = os.environ.get("TWSTOCK_ENV_FILE")
    if named:
        return [Path(named)]
    files = [REPO_ROOT / "envs" / ".env"]
    try:  # in a worktree `.git` is a file: "gitdir: <main checkout>/.git/worktrees/<name>"
        gitdir = Path((REPO_ROOT / ".git").read_text(encoding="utf-8").removeprefix("gitdir:").strip())
        if gitdir.parent.name == "worktrees":
            files.append(gitdir.parents[2] / "envs" / ".env")
    except OSError:
        pass
    return files


def _key() -> str:
    value = os.environ.get(KEY_NAME, "").strip()
    for path in [] if value else _env_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        found = re.search(rf"^[ \t]*(?:export[ \t]+)?{KEY_NAME}[ \t]*=[ \t]*(['\"]?)([^'\"\s#]+)\1", text, re.M)
        if found:
            value = found[2]
            break
    if not value:
        raise FinnhubNotConfigured(f"{KEY_NAME} is not set (environment variable or envs/.env)")
    if not re.fullmatch(r"[\x21-\x7e]+", value):
        raise FinnhubNotConfigured(f"{KEY_NAME} has characters that a header cannot carry")
    return value


def is_configured() -> bool:
    try:
        return bool(_key())
    except FinnhubNotConfigured:
        return False


# ---------- state shared by all processes ----------
@contextmanager
def _state():
    """The shared state as a dict; changes are written back. Held for microseconds, never during a request."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = STATE_DIR / "state.json"
    with open(STATE_DIR / "gate.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            state = {}
        except ValueError as exc:
            raise FinnhubRefused(f"cannot read {path}; check it, then run `{CLEAR_BLOCK}`") from exc
        before = dict(state)
        yield state
        if state != before:
            _write_new(path, json.dumps(state).encode(), replace=True)


def block_status() -> Optional[dict]:
    with _state() as state:
        return state.get("blocked")


def clear_block() -> None:
    (STATE_DIR / "state.json").unlink(missing_ok=True)


def _reserve_slot() -> float:
    """Seconds to wait before sending."""
    with _state() as state:
        blocked = state.get("blocked")
        if blocked:
            raise FinnhubRefused(f"Finnhub requests are stopped since {blocked['at']}: HTTP {blocked['status']} for "
                                 f"{blocked['path']}. Report it; after checking, run `{CLEAR_BLOCK}`")
        now = _now()
        last = state.get("last_slot", 0.0)
        slot = max(now, last + MIN_INTERVAL_S) if last < now + 600 else now     # further ahead: the clock was set back
        state["last_slot"] = slot
        return slot - now


# ---------- sending ----------
async def _send(url: str, params: dict, headers: dict) -> httpx.Response:
    async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False) as client:
        return await client.get(url, params=params, headers=headers)


def _fail(path: str, status: Optional[int], problem: str, error: type = UpstreamFetchError) -> UpstreamFetchError:
    _record_source_error(SourceError(source=SOURCE_NAME, url=f"{API_URL}/{path}", status_code=status, message=problem,
                                     is_rate_limited=status in REFUSED))
    return error(f"{SOURCE_NAME} {path}: {problem}")


async def fetch_json(path: str, params: dict) -> Any:
    """One answer, parsed. Only a network error or a 5xx is tried again."""
    headers = {"X-Finnhub-Token": _key()}
    status, problem = None, ""
    for attempt in range(1, ATTEMPTS + 1):
        await asyncio.sleep(await asyncio.to_thread(_reserve_slot))
        status = None
        try:
            response = await _send(f"{API_URL}/{path}", params, headers)
        except httpx.HTTPError as exc:
            problem = type(exc).__name__
        else:
            status = response.status_code
            if status == 200:
                try:
                    return response.json()
                except ValueError:
                    raise _fail(path, status, f"not JSON ({len(response.content)} bytes)") from None
            problem = f"HTTP {status}"
            if status in REFUSED:
                with _state() as state:
                    state["blocked"] = {"at": datetime.now(ZoneInfo("Asia/Taipei")).isoformat(timespec="seconds"),
                                        "status": status, "path": path}
                raise _fail(path, status, f"{problem}: refused; no more requests until `{CLEAR_BLOCK}`", FinnhubRefused)
            if status < 500:
                break
        if attempt < ATTEMPTS:
            await asyncio.sleep(0.6 * attempt)
    raise _fail(path, status, problem) from None
