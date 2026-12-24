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
