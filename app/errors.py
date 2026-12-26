"""Exceptions shared by the source adapters."""
from __future__ import annotations


class UpstreamFetchError(Exception):
    """An upstream request failed (HTTP error / block page / timeout) and the
    error has already been recorded via `sources._record_source_error`.

    Raised instead of returning an empty result so callers can tell a
    transient upstream failure apart from "no data": endpoints map it to a
    5xx, which `db/setting.sql` does not cache in `job_control.http_cache`,
    and look-back loops stop instead of hammering a blocking upstream.
    """


class UpstreamBlockedError(UpstreamFetchError):
    """The upstream answered with a Cloudflare challenge page instead of data.

    Same handling as `UpstreamFetchError` (5xx, never cached); the separate type lets the live tests tell
    "this host is blocked, nothing was checked" from "the upstream or our code is broken".
    """


# Written in front of the `[source-error]` message, so the API log shows the difference too.
CHALLENGE_MARKER = "[cloudflare-challenge]"


def is_cloudflare_challenge(response) -> bool:
    """True only for Cloudflare's challenge page: HTTP 403, the `cf-mitigated: challenge` header Cloudflare
    documents for detecting it, and the page title. Any other 403 (firewall rule, login, WAF) is False."""
    return (
        response.status_code == 403
        and response.headers.get("cf-mitigated", "").strip().lower() == "challenge"
        and "<title>just a moment...</title>" in response.text[:2000].lower()
    )


class UpstreamQuotaError(UpstreamFetchError):
    """The request quota is used up. Nothing is wrong with the data: ask again later (HTTP 503)."""
