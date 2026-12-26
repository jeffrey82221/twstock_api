"""The only way this repo sends a request to OpenFun (歐噴資料庫, https://data.openfun.tw).

* **Token.** Read from the environment variable `OPENFUN_TOKEN`, otherwise from the file named by `OPENFUN_ENV_FILE`,
  otherwise from `envs/.env` of this checkout or, in a git worktree, of the main checkout. It is sent in the
  `Authorization` header only and is never logged, stored, or put in an exception: every text that comes from the
  upstream or from httpx goes through `redact()` first. No token raises `OpenFunTokenMissing` before any request.
* **Redirects are not followed**, so the header cannot reach another host.
* **Rate.** One request at a time, MIN_REQUEST_INTERVAL_S apart. 401 / 402 / 403 / 429 and redirects (login page)
  raise at once and are never retried: the terms forbid working around the usage limits.

Terms (v.2026.6.8, https://data.openfun.tw/terms): CC-BY-4.0 with attribution to OpenFun and the original source; the
token must not be shared. Free until 2027-02-28 (https://data.openfun.tw/pricing).
"""
from __future__ import annotations

import asyncio
import os
import re
import time
import weakref
from pathlib import Path
from typing import Any, Optional

import httpx

from .errors import UpstreamFetchError

TOKEN_NAME = "OPENFUN_TOKEN"
REPO_ROOT = Path(__file__).resolve().parents[1]
MIN_REQUEST_INTERVAL_S = 1.0
REQUEST_TIMEOUT_S = 30.0
ATTEMPTS = 2
REFUSED = {401: "token rejected", 402: "payment required", 403: "no permission for this dataset",
           429: "rate limited"}
ATTRIBUTION = "OpenFun 歐噴資料庫（CC-BY-4.0，https://data.openfun.tw ）"

_locks: "weakref.WeakKeyDictionary[Any, asyncio.Lock]" = weakref.WeakKeyDictionary()
_last_finished = 0.0


class OpenFunTokenMissing(UpstreamFetchError):
    """No token is configured. Only the OpenFun endpoints are affected (HTTP 503)."""


class OpenFunRefused(UpstreamFetchError):
    """OpenFun refused the request (token, plan or rate limit): stop and report, do not retry."""


def _env_files() -> list[Path]:
    named = os.environ.get("OPENFUN_ENV_FILE")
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


def token() -> str:
    value = os.environ.get(TOKEN_NAME, "").strip()
    for path in [] if value else _env_files():
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        match = re.search(rf"^\s*(?:export\s+)?{TOKEN_NAME}\s*=\s*(['\"]?)([^'\"\s#]+)\1", text, re.M)
        if match:
            value = match.group(2)
            break
    if not value:
        raise OpenFunTokenMissing(f"{TOKEN_NAME} is not set: put it in the environment or in envs/.env")
    return value


def redact(text: Any, secret: str) -> str:
    return str(text).replace(secret, "***")


async def request_json(method: str, url: str, *, json: Optional[Any] = None, params: Optional[dict] = None) -> Any:
    """One request, parsed as JSON. Raises OpenFunTokenMissing, OpenFunRefused or UpstreamFetchError."""
    global _last_finished
    secret = token()
    lock = _locks.setdefault(asyncio.get_running_loop(), asyncio.Lock())
    message = ""
    for _ in range(ATTEMPTS):
        async with lock:
            await asyncio.sleep(max(0.0, _last_finished + MIN_REQUEST_INTERVAL_S - time.monotonic()))
            try:
                async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S, follow_redirects=False) as client:
                    response = await client.request(method, url, json=json, params=params,
                                                    headers={"Authorization": f"Bearer {secret}"})
            except httpx.HTTPError as exc:
                message = redact(f"{type(exc).__name__}: {exc}", secret)
                continue
            finally:
                _last_finished = time.monotonic()
        status = response.status_code
        if status in REFUSED or 300 <= status < 400:
            raise OpenFunRefused(f"OpenFun HTTP {status}: {REFUSED.get(status, 'redirected, probably to a login page')}")
        if status >= 500:
            message = f"HTTP {status}"
            continue
        if status != 200:
            raise UpstreamFetchError(f"OpenFun HTTP {status}: {redact(response.text[:200], secret)}")
        try:
            return response.json()
        except ValueError:
            raise UpstreamFetchError("OpenFun answered with something that is not JSON") from None
    raise UpstreamFetchError(f"OpenFun: {message}") from None
