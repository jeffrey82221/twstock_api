"""Live tests of a source that blocks this host: "not verified" instead of "failed" (or "passed").

Only Cloudflare's challenge page counts as a block (`app.errors.is_cloudflare_challenge`), and only the TAIFEX
tests use that. The factory registry has its own rule: Cloudflare's block page (`is_cloudflare_block_page`), which that
site has shown GitHub's machines since 2026-12-30. The US trade tests are skipped the same way without CENSUS_API_KEY, the OpenFun tests without
OPENFUN_TOKEN (tests/openfun_live.py), the SEC tests without SEC_USER_AGENT, the Finnhub tests without
FINNHUB_API_KEY (tests/finnhub_live.py), and the UN Comtrade tests without COMTRADE_API_KEY or when its daily quota is used up (tests/comtrade_live.py). A blocked test is skipped
with `NOT VERIFIED` in its reason; every other error still fails. In a PR from this repository a missing key fails too
(`key_missing`).
Nothing here tries to get past the block.

`publish` (called from tests/conftest.py) prints the blocked tests, and on GitHub Actions also writes them to the
job summary, a warning annotation and the step output `<group>=verified|not_verified`, which decides whether the
`<group>-live-verified` job runs. It also prints what the tests recorded with `record_property("live", ...)`.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable, Mapping, Optional

import pytest

from app.errors import BLOCK_PAGE_MARKER, CHALLENGE_MARKER

NOT_VERIFIED = "NOT VERIFIED"
_BLOCKED_ERROR = re.compile(rf"source=TAIFEX status=403 .* :: {re.escape(CHALLENGE_MARKER)}")
_ROUTE_STATUS = re.compile(r'"GET /api/(?:market-derivatives-summary|taiwan-vix-estimate)\S* HTTP/[\d.]+" (\d{3})')


_FACTORY_BLOCKED = re.compile(rf"source=FactoryRegistry status=403 .* :: {re.escape(BLOCK_PAGE_MARKER)}")
_FACTORY_STATUS = re.compile(r'"GET /api/factory-registry/\S* HTTP/[\d.]+" (\d{3})')


def skip_not_verified(detail: str, page: str = "challenge") -> None:
    detail = " ".join(detail.split())[:300]
    pytest.skip(f"{NOT_VERIFIED}: the upstream blocked this host with a Cloudflare {page} page: {detail}")


def key_missing(name: str) -> None:
    """End a live test that has no key: a failure where the secret has to be there (REQUIRE_LIVE_KEYS, set by
    test-all.yml for every PR from this repository), NOT VERIFIED elsewhere (a fork's PR, a machine without the key)."""
    if os.environ.get("REQUIRE_LIVE_KEYS"):
        pytest.fail(f"no {name}: the repository secret is missing or empty, so nothing was checked", pytrace=False)
    pytest.skip(f"{NOT_VERIFIED}: no {name}, nothing was checked")


def skip_without_census_key() -> None:
    """The Census API answers nobody without a key. With a key, every problem must fail."""
    from app.errors import UpstreamFetchError
    from app.us_trade_source import KEY_NAME, _api_key

    try:
        _api_key()
    except UpstreamFetchError:
        key_missing(KEY_NAME)


def has_comtrade_data() -> bool:
    """Has this machine a store that an API on it reads? (In this process the default is a temporary folder.)"""
    from app.local_dirs import STORES

    return (Path(os.environ.get("COMTRADE_DIR") or STORES / "comtrade") / "comtrade.sqlite3").exists()


def skip_without_comtrade(need: str) -> None:
    """`need` is "key" (tests/comtrade_live.py; a fork's PR has none) or "data" (views on a machine without a key)."""
    from app import comtrade_source

    if need == "key" and not comtrade_source.api_key():
        key_missing(comtrade_source.KEY_NAME)
    if need == "data" and not has_comtrade_data():
        pytest.skip(f"{NOT_VERIFIED}: no UN Comtrade data on this machine (tools/comtrade_fetch.py), nothing was checked")


def skip_without_sec_contact() -> None:
    """The SEC wants a contact in the User-Agent."""
    from app import sec_client

    if not sec_client.is_configured():
        key_missing(sec_client.CONTACT_NAME)


def taifex_block_in_api_log(log: str) -> Optional[str]:
    """The first blocked request in `log`, if the challenge explains every failure there: each TAIFEX source error
    is a challenge and each answer of the TAIFEX route is the 502 for it. Otherwise None."""
    return _block_in_api_log(log, "[source-error] source=TAIFEX", _BLOCKED_ERROR, _ROUTE_STATUS, "502")


def factory_block_in_api_log(log: str) -> Optional[str]:
    """The same for the factory registry: every source error of any source is its block page, every answer the 503 for it."""
    return _block_in_api_log(log, "[source-error]", _FACTORY_BLOCKED, _FACTORY_STATUS, "503")


def _block_in_api_log(log: str, prefix: str, blocked: re.Pattern, route: re.Pattern, answer: str) -> Optional[str]:
    errors = [line for line in log.splitlines() if prefix in line]
    statuses = route.findall(log)
    if errors and all(blocked.search(e) for e in errors) and statuses and set(statuses) == {answer}:
        return errors[0]
    return None


def publish(reports: list, exitstatus: int, group: Optional[str], write_line: Callable[[str], None],
            env: Mapping[str, str]) -> None:
    blocked = {
        r.nodeid: r.longrepr[2] for r in reports
        if r.skipped and isinstance(r.longrepr, tuple) and NOT_VERIFIED in r.longrepr[2]
    }
    ran = {r.nodeid for r in reports if r.when == "call" and r.passed}
    if blocked:
        write_line(f"{NOT_VERIFIED}: {len(blocked)} live test(s) checked nothing, {len(ran)} passed")
        for nodeid, reason in blocked.items():
            write_line(f"  {nodeid}: {reason}")
        if env.get("GITHUB_ACTIONS"):
            write_line(f"::warning title={group or 'live tests'} {NOT_VERIFIED}::{len(blocked)} live test(s) checked "
                       "nothing (blocked by the upstream, no contact or API key, or its quota is used up)")
        if env.get("GITHUB_STEP_SUMMARY"):
            with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write(f"## ⚠️ {group or 'live tests'}: {NOT_VERIFIED}\n\nThese tests checked nothing, because "
                        "the upstream blocked this host, needs a contact or an API key, or its quota is used up:\n\n"
                        + "".join(f"- `{nodeid}`\n" for nodeid in blocked) + f"\nPassed: {len(ran)}\n")
    for note in dict.fromkeys(v for r in reports for k, v in getattr(r, "user_properties", ()) if k == "live"):
        write_line(f"live: {note}")
    if env.get("GITHUB_OUTPUT") and group and exitstatus == 0 and (blocked or ran):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"{group}={'not_verified' if blocked else 'verified'}\n")
