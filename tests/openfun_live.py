"""Checks of the live OpenFun tests (tests/upstream, tests/live_sql).

The CI log of this public repo is public, so a failure says only which check failed, with counts: no token, no
announcement text, no name, no traceback and no API log. Without OPENFUN_TOKEN (a fork's PR never has it) nothing can
be checked and the test is skipped as NOT VERIFIED; a token that is rejected, an upstream error or a wrong answer fails.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from datetime import date
from typing import Any, Callable, Optional

import pytest

from app import openfun_client
from tests.upstream_block import NOT_VERIFIED

# A Saturday with 6 announcements, 5 of them material information, 2 of these with the full text: one small answer.
DAY = date(2018, 6, 16)
ALL_TYPES, ROWS, WITH_TEXT = 6, 5, 2
KEYS_SHA256 = "0fff59ce311d2b50"      # of (company, time, seq_no, subject): the values themselves stay out of the repo
WINDOW_LIMIT = 10_000                 # rows per search; more is refused with HTTP 400, not cut short

# The registry history of one large listed company. Its log only grows, so the versions up to 2025 stay as they are.
COMPANY, TAX_ID = "2330", "22099131"
VERSIONS_UNTIL = "2025-12-31"
VERSIONS, VERSIONS_SHA256 = 57, "f91a0ca061f5f2c6"     # of (version_no, detected_at, approval_date)

# Counts only: whatever a failure prints cannot contain an announcement.
VIEW_SQL = {
    "openfun_material_info_day_list": f"SELECT count(*) AS days FROM poc.openfun_material_info_day_list WHERE spoke_date = DATE '{DAY}'",
    "raw_openfun_material_info": (
        "SELECT count(*) AS days, count(material_info) AS loaded, sum((material_info->>'count')::INT) AS items "
        f"FROM poc.raw_openfun_material_info WHERE spoke_date = DATE '{DAY}'"),
    "openfun_material_info": (
        "SELECT count(*) AS items, count(DISTINCT (stk_code, spoke_time, seq_no)) AS keys, count(announced_at) AS timed, "
        "count(*) FILTER (WHERE has_detail) AS with_text, count(description) AS texts, count(event_date) AS event_dates "
        f"FROM poc.openfun_material_info WHERE as_of = DATE '{DAY}'"),
    "openfun_material_info_day": (
        "SELECT count(*) AS days, count(*) FILTER (WHERE is_loaded) AS loaded, sum(item_count + excluded_count) AS items, "
        "count(*) FILTER (WHERE coverage_status = 'no_gap_found') AS without_gap, "
        f"count(*) FILTER (WHERE all_types_count >= {ALL_TYPES}) AS all_types_counted "
        f"FROM poc.openfun_material_info_day WHERE spoke_date = DATE '{DAY}'"),
    "openfun_company_list": f"SELECT count(*) AS companies FROM poc.openfun_company_list WHERE stk_code = '{COMPANY}'",
    "raw_openfun_company": (
        "SELECT count(*) AS companies, count(openfun_company) AS loaded "
        f"FROM poc.raw_openfun_company WHERE stk_code = '{COMPANY}'"),
    "openfun_company": (
        "SELECT count(*) FILTER (WHERE is_loaded AND found) AS found, sum(chain_breaks) AS breaks, "
        f"count(*) FILTER (WHERE tax_id = '{TAX_ID}') AS tax_ids, count(*) FILTER (WHERE version_count >= {VERSIONS}) AS complete "
        f"FROM poc.openfun_company WHERE stk_code = '{COMPANY}'"),
    "openfun_company_version": (
        "SELECT count(*) AS versions, count(DISTINCT version_no) AS keys, count(available_date) AS dated, "
        "count(paid_in_capital) AS with_capital, count(*) FILTER (WHERE approval_date > available_date) AS too_early "
        f"FROM poc.openfun_company_version WHERE stk_code = '{COMPANY}' AND available_date <= DATE '{VERSIONS_UNTIL}'"),
    "openfun_company_board_seat": (
        "SELECT count(*) > 0 AS any_seat, count(*) - count(DISTINCT (version_no, seat_no)) AS repeated, "
        "count(*) - count(title) AS untitled "
        f"FROM poc.openfun_company_board_seat WHERE stk_code = '{COMPANY}'"),
}


def view_problems(view: str, row: dict[str, Any]) -> list[str]:
    expected = {
        "openfun_material_info_day_list": {"days": 1},
        "raw_openfun_material_info": {"days": 1, "loaded": 1, "items": ROWS},
        "openfun_material_info": {"items": ROWS, "keys": ROWS, "timed": ROWS},
        "openfun_material_info_day": {"days": 1, "loaded": 1, "items": ROWS, "without_gap": 1, "all_types_counted": 1},
        "openfun_company_list": {"companies": 1},
        "raw_openfun_company": {"companies": 1, "loaded": 1},
        "openfun_company": {"found": 1, "breaks": 0, "tax_ids": 1, "complete": 1},
        "openfun_company_version": {"versions": VERSIONS, "keys": VERSIONS, "dated": VERSIONS, "with_capital": VERSIONS, "too_early": 0},
        "openfun_company_board_seat": {"any_seat": True, "repeated": 0, "untitled": 0},
    }[view]
    problems = [f"{name}={row.get(name)}, expected {value}" for name, value in expected.items() if row.get(name) != value]
    if view == "openfun_material_info":     # OpenFun may still add texts, never fewer
        texts = {row.get(name) for name in ("with_text", "texts", "event_dates")}
        if len(texts) != 1 or (row.get("with_text") or 0) < WITH_TEXT:
            problems.append(f"rows with text / text / event date: {row.get('with_text')} / {row.get('texts')} / {row.get('event_dates')}")
    return problems


def day_problems(payload: dict[str, Any]) -> list[str]:
    items = payload["items"]
    keys = sorted([i["stock_id"], i["spoke_time"], i["seq_no"], i["subject"]] for i in items)
    with_text = [i for i in items if i["has_detail"]]
    checks = {
        f"{len(items)} rows, expected {ROWS}": len(items) == ROWS,
        f"{sum(payload['bins'])} announcements of all types, expected at least {ALL_TYPES}": sum(payload["bins"]) >= ALL_TYPES,
        "company, time, seq_no or subject differ from the known day": digest(keys) == KEYS_SHA256,
        "a row is not dated on the day asked for": all(i["spoke_date"] == DAY.isoformat() for i in items),
        f"{len(with_text)} rows with the full text, expected at least {WITH_TEXT}": len(with_text) >= WITH_TEXT,
        "a row with the full text lacks its text, event date or clause":
            all(i["description"] and i["event_date"] and i["clause"] for i in with_text),
    }
    return [text for text, ok in checks.items() if not ok]


def company_problems(payload: dict[str, Any]) -> list[str]:
    settled = [v for v in payload["versions"] if (v["available_date"] or "") <= VERSIONS_UNTIL]
    checks = {
        f"{len(settled)} versions until {VERSIONS_UNTIL}, expected {VERSIONS}": len(settled) == VERSIONS,
        "the times or approval dates of the known versions differ":
            digest([[v["version_no"], v["detected_at"], v["approval_date"]] for v in settled]) == VERSIONS_SHA256,
        f"{payload['chain_breaks']} breaks in the change log": payload["chain_breaks"] == 0,
        "a version lacks its name, capital or board":
            all(v["company_name"] and v["paid_in_capital"] and v["board"] for v in payload["versions"]),
        "a version was seen before it was approved":
            all(not v["approval_date"] or v["approval_date"] <= v["available_date"] for v in payload["versions"]),
    }
    return [text for text, ok in checks.items() if not ok]


def digest(keys: list) -> str:
    return hashlib.sha256(json.dumps(keys, ensure_ascii=False).encode()).hexdigest()[:16]


def skip_without_token() -> None:
    try:
        openfun_client.token()
    except openfun_client.OpenFunTokenMissing:
        pytest.skip(f"{NOT_VERIFIED}: no {openfun_client.TOKEN_NAME}, nothing was checked")


def error_label(exc: BaseException) -> str:
    """The kind of error, without its text, which may quote the upstream or the database."""
    status = re.search(r"OpenFun:? HTTP (\d{3})|OpenFun: HTTP (\d{3})", str(exc))
    code = (status and next(filter(None, status.groups()))) or getattr(exc, "sqlstate", None)
    return type(exc).__name__ + (f" ({code})" if code else "")


def call(fetch: Callable[[], Any]) -> Any:
    """The result of the coroutine function `fetch`; any error fails the test with its kind only."""
    skip_without_token()
    label: Optional[str] = None
    try:
        return asyncio.run(fetch())
    except Exception as exc:  # noqa: BLE001 - every error is a failure, none may print its text
        label = error_label(exc)
    pytest.fail(f"OpenFun request failed: {label}", pytrace=False)


def report(problems: list[str]) -> None:
    if problems:
        pytest.fail("OpenFun answer is not as expected: " + "; ".join(problems), pytrace=False)


def check_view(view: str, select: Callable[[str], tuple]) -> None:
    """`select(sql)` returns (columns, type_oids, row)."""
    skip_without_token()
    label, columns, row = None, [], None
    try:
        columns, _, row = select(VIEW_SQL[view])
    except Exception as exc:  # noqa: BLE001
        label = error_label(exc)
    if label or row is None:
        pytest.fail(f"poc.{view}: SELECT failed: {label or 'no row'}", pytrace=False)
    problems = view_problems(view, dict(zip(columns, row)))
    if problems:
        pytest.fail(f"poc.{view}: " + "; ".join(problems), pytrace=False)
