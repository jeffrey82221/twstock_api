"""US goods trade with Taiwan and with all countries, by month and 4-digit HS code, from the Census Bureau.

Upstream: Census Data API, International Trade datasets (API_URL). Free, needs a key (`CENSUS_API_KEY`), 2010-01 onward.
One request holds one direction, one year and both partners (about 25,000 rows, 15-20 s). `LAST_UPDATE` is always 0
upstream, so it says nothing about dates. Facts and official links: README "資料來源限制".

The key has to be sent in the URL. It must never leave this module: requests are made only in `_get`, whose errors
are written here instead of taken from httpx (whose messages hold the URL), and `_hide_key` cleans httpx's own log.

Point in time:
  * Upstream only has today's values. What changed is kept in STORE_DIR/<flow>/<year>/<day obtained>.json.gz, never
    altered later. Together the files are every version seen. It is not a cache: old versions cannot be downloaded again.
  * `available_date` is when the month was first public: the release date printed on the FT-900 report
    (us_trade_release_dates.py; the API is updated that morning), or the day obtained when that date is not listed.
    8:30 US Eastern is 20:30 or 21:30 in Taipei on the same date, after the Taiwan market has closed.
  * Values are revised once a year, with the April statistics, for up to five years before. A value first obtained after
    such a revision is not the one first published: `vintage_date` is the release it belongs to and
    `is_revised_history` is true. Revisions seen by this system are new versions with `available_basis = obtained`.
"""
from __future__ import annotations

import asyncio
import gzip
import json
import logging
import os
import re
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Iterator, Optional

import httpx

from .errors import UpstreamFetchError
from .factory_registry_source import _write_new
from .request_deadline import run_with_deadline, shared
from .sources import SourceError, _record_source_error
from .us_trade_release_dates import RELEASE_DATES

logger = logging.getLogger(__name__)

SOURCE_NAME = "USCensus"
API_URL = "https://api.census.gov/data/timeseries/intltrade"
CREDIT = "U.S. Census Bureau, International Trade Datasets"
NOTICE = "This product uses the Census Bureau Data API but is not endorsed or certified by the Census Bureau."
STORE_DIR = Path(os.environ.get("US_TRADE_DIR") or Path.home() / ".local" / "share" / "twstock_api" / "us_trade")
KEY_NAME = "CENSUS_API_KEY"

FIRST_YEAR = 2010
LOAD_FROM_YEAR = int(os.environ.get("US_TRADE_LOAD_FROM_YEAR") or FIRST_YEAR)  # later only in live tests, to send few requests
FLOWS = {"imports": ("I_COMMODITY", ("GEN_VAL_MO", "CON_VAL_MO")), "exports": ("E_COMMODITY", ("ALL_VAL_MO",))}
TAIWAN, ALL_COUNTRIES = "5830", "-"          # "-" is upstream's total; it is not a sum over the country groupings
COUNTRIES = {TAIWAN: "TAIWAN", ALL_COUNTRIES: "TOTAL FOR ALL COUNTRIES"}
REVISED_YEARS = 5                            # years an annual revision reaches back: 3 by the guide, 5 in the notices since 2019

ATTEMPTS = 3
READ_TIMEOUT_S = 60.0
CONCURRENCY = 2
TOTAL_BUDGET_S = 35.0                        # below Postgres' 45 s http.timeout_msec; loading goes on after it
RETRY_AFTER_S = 600.0                        # after a failure, do not ask upstream again for this long
MAX_LOST_SHARE = 0.01                        # more known values gone than this is a broken answer, not a revision

Row = list                                   # [month, country, hs4, value, consumption value or None, HS4 name]
Key = tuple                                  # (month, country, hs4)


class NoData(LookupError):
    """Nothing was public on the requested day (HTTP 404)."""


def _now() -> datetime:
    return datetime.now(timezone(timedelta(hours=8)))


def taipei_today() -> date:
    return _now().date()


# ---------- key ----------
def _api_key() -> str:
    """From the environment, else from the env file (TWSTOCK_ENV_FILE, default envs/.env of this checkout)."""
    key = os.environ.get(KEY_NAME, "").strip()
    if not key:
        path = Path(os.environ.get("TWSTOCK_ENV_FILE") or Path(__file__).resolve().parents[1] / "envs" / ".env")
        try:
            found = re.search(rf"^\s*(?:export\s+)?{KEY_NAME}\s*=\s*(\S+)", path.read_text(encoding="utf-8"), re.M)
        except (OSError, UnicodeDecodeError):
            found = None
        key = found[1].strip("\"'") if found else ""
    if not key:
        raise UpstreamFetchError(f"{SOURCE_NAME}: {KEY_NAME} is not set (environment variable or envs/.env)")
    return key


def _hide_key(record: logging.LogRecord) -> bool:
    """httpx logs every request URL at INFO level."""
    text = record.getMessage()
    if "key=" in text:
        record.msg, record.args = re.sub(r"([?&]key=)[^&\s\"']*", r"\1***", text), ()
    return True


logging.getLogger("httpx").addFilter(_hide_key)


# ---------- upstream ----------
async def _send(url: str, params: dict) -> httpx.Response:
    async with httpx.AsyncClient(timeout=httpx.Timeout(READ_TIMEOUT_S, connect=15.0)) as client:
        return await client.get(url, params=params)


async def _get(flow: str, params: dict) -> list[dict]:
    """Rows as dicts; [] when upstream has nothing (204). Timeouts and 5xx are tried again, a refusal is not."""
    url, key, problem = f"{API_URL}/{flow}/hs", _api_key(), ""
    what = f"{url} {json.dumps(params)}"             # the request without the key
    status, refused = None, False
    for attempt in range(1, ATTEMPTS + 1):
        status, response = None, None
        try:
            response = await _send(url, {**params, "key": key})
        except Exception as exc:                    # any kind: its text or traceback can show the URL, and so the key
            problem = type(exc).__name__
        if response is not None:
            status = response.status_code
            if status == 204:
                return []
            if status == 200:
                try:
                    return _rows(response.json())
                except ValueError as exc:
                    problem = f"unexpected answer: {exc}"
            elif 300 <= status < 400 and "key" in response.headers.get("location", ""):
                problem, refused = f"upstream rejected {KEY_NAME} (missing or invalid)", True
            else:
                problem, refused = f"HTTP {status}", status < 500
        if refused:
            break
        if attempt < ATTEMPTS:
            await asyncio.sleep(2.0 * attempt)
    problem = problem.replace(key, "***")
    _record_source_error(SourceError(source=SOURCE_NAME, url=what, status_code=status, message=problem,
                                     is_rate_limited=status in (403, 429)))
    raise UpstreamFetchError(f"{SOURCE_NAME} {what}: {problem}")


def _rows(body: object) -> list[dict]:
    """The first row is the header. A field that is both requested and filtered on appears twice with the same value."""
    if not isinstance(body, list) or not body or not all(isinstance(r, list) and len(r) == len(body[0]) for r in body):
        raise ValueError(f"not a table: {str(body)[:120]}")
    out = []
    for values in body[1:]:
        row = dict(zip(body[0], values))
        if any(row[name] != value for name, value in zip(body[0], values)):
            raise ValueError(f"a repeated column has two values: {values}")
        out.append(row)
    return out


def _amount(row: dict, field: str) -> int:
    text = row.get(field)
    if not isinstance(text, str) or not re.fullmatch(r"\d+", text):
        raise ValueError(f"{field} is {text!r} in {row}")
    return int(text)


def parse_year(flow: str, year: int, detail: list[dict], totals: list[dict]) -> list[Row]:
    """HS4 rows of one year, checked against upstream's own totals, so that an incomplete answer is never stored."""
    code_field, value_fields = FLOWS[flow]
    rows, sums, seen = [], Counter(), set()
    for r in detail:
        month, country, hs4 = f"{year}-{r.get('MONTH')}", r.get("CTY_CODE"), r.get(code_field)
        if r.get("YEAR") != str(year) or r.get("COMM_LVL") != "HS4" or country not in COUNTRIES \
                or not re.fullmatch(r"\d{4}", hs4 or "") or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
            raise ValueError(f"unexpected row {r}")
        if (month, country, hs4) in seen:
            raise ValueError(f"{month} {country} {hs4} appears twice")
        seen.add((month, country, hs4))
        amounts = [_amount(r, f) for f in value_fields]
        for field, amount in zip(value_fields, amounts):
            sums[month, country, field] += amount
        rows.append([month, country, hs4, amounts[0], amounts[1] if len(amounts) > 1 else None,
                     (r.get(f"{code_field}_SDESC") or "").strip()])
    expected = {(f"{year}-{r.get('MONTH')}", r.get("CTY_CODE"), f): _amount(r, f) for r in totals for f in value_fields}
    if dict(sums) != expected:
        wrong = sorted(k for k in sums.keys() | expected.keys() if sums.get(k) != expected.get(k))
        raise ValueError(f"{flow} {year}: HS4 rows do not add up to the total for {wrong[:3]}")
    months = sorted({r[0] for r in rows})
    if months != [f"{year}-{m:02d}" for m in range(1, len(months) + 1)] or len(sums) != len(months) * 2 * len(value_fields):
        raise ValueError(f"{flow} {year}: a month or a partner is missing, got {months}")
    by_key = {(m, c, h): v for m, c, h, v, _, _ in rows}
    too_big = [k for k, v in by_key.items() if k[1] == TAIWAN and v > by_key.get((k[0], ALL_COUNTRIES, k[2]), 0)]
    if too_big:
        raise ValueError(f"{flow} {year}: Taiwan exceeds all countries for {too_big[:3]}")
    return sorted(rows, key=lambda r: r[:3])


async def _fetch_year(flow: str, year: int) -> list[Row]:
    code_field, value_fields = FLOWS[flow]
    common = {"YEAR": str(year), "CTY_CODE": list(COUNTRIES)}
    values = ",".join(value_fields)
    detail = await _get(flow, {"get": f"{code_field},{code_field}_SDESC,{values},MONTH", "COMM_LVL": "HS4", **common})
    totals = await _get(flow, {"get": f"{values},MONTH", **common})
    return parse_year(flow, year, detail, totals)


async def _newest_month() -> str:
    """The newest month upstream, by one small request (in January and February it can be last year's)."""
    year = taipei_today().year
    for y in (year, year - 1):
        rows = await _get("imports", {"get": "GEN_VAL_MO,MONTH", "YEAR": str(y), "CTY_CODE": TAIWAN})
        if rows:
            return max(f"{y}-{r['MONTH']}" for r in rows)
    raise UpstreamFetchError(f"{SOURCE_NAME}: no data for {year - 1} and {year}")


# ---------- store ----------
def _files(flow: str, year: int) -> list[Path]:
    """Change files of one year, oldest first."""
    return sorted((STORE_DIR / flow / str(year)).glob("????-??-??.json.gz"))


def _obtained(path: Path) -> date:
    return date.fromisoformat(path.name[:10])


@lru_cache(maxsize=4)
def _read(path: Path) -> list[Row]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)["changes"]


@lru_cache(maxsize=512)
def _month_counts(path: Path) -> dict[str, int]:
    return dict(Counter(r[0] for r in _read(path)))


@lru_cache(maxsize=4096)
def _hs4_rows(path: Path, hs4: str) -> tuple[Row, ...]:
    return tuple(r for r in _read(path) if r[2] == hs4)


def find_changes(old: dict[Key, tuple], new: list[Row]) -> list[Row]:
    """New and changed rows, and rows that upstream dropped (value None). A changed HS4 name alone is no change."""
    now = {tuple(r[:3]) for r in new}
    lost = [k for k, v in old.items() if v[0] is not None and k not in now]
    known = [k for k, v in old.items() if v[0]]
    if len([k for k in lost if old[k][0]]) > max(5, len(known) * MAX_LOST_SHARE):
        raise ValueError(f"{len(lost)} of {len(known)} known values are missing upstream")
    rows = [r for r in new if old.get(tuple(r[:3]), ())[:2] != (r[3], r[4])]
    return sorted(rows + [[*k, None, None, old[k][2]] for k in lost], key=lambda r: r[:3])


def _store(flow: str, year: int, rows: list[Row], today: date) -> None:
    old = {tuple(r[:3]): tuple(r[3:]) for path in _files(flow, year) for r in _read(path)}
    changes = find_changes(old, rows)
    if changes:
        body = {"flow": flow, "year": year, "obtained_date": today.isoformat(), "source_url": f"{API_URL}/{flow}/hs",
                "changes": changes}
        _write_new(STORE_DIR / flow / str(year) / f"{today.isoformat()}.json.gz",
                   gzip.compress(json.dumps(body).encode("utf-8")))


def _state() -> dict:
    """checked_on: last day upstream was asked for its newest month; newest: that month;
    years: "<flow>-<year>" -> the newest month when that year was last read."""
    try:
        return json.loads((STORE_DIR / "state.json").read_text())
    except (FileNotFoundError, ValueError):
        return {"checked_on": None, "newest": None, "years": {}}


def _save_state(state: dict) -> None:
    _write_new(STORE_DIR / "state.json", json.dumps(state).encode(), replace=True)


def last_checked() -> Optional[date]:
    checked = _state()["checked_on"]
    return date.fromisoformat(checked) if checked else None


def _due(state: dict, today: date) -> list[tuple[str, int]]:
    """Years never read, and after a new month the years that upstream can still revise. Newest first.
    A change file is never rewritten, so a year already stored today waits until tomorrow."""
    if not state["newest"]:
        return []
    last = int(state["newest"][:4])
    out = []
    for year in range(last, LOAD_FROM_YEAR - 1, -1):
        for flow in FLOWS:
            done = state["years"].get(f"{flow}-{year}")
            if (done is None or (year >= last - REVISED_YEARS and done != state["newest"])) \
                    and f"{today.isoformat()}.json.gz" not in {p.name for p in _files(flow, year)}:
                out.append((flow, year))
    return out


# ---------- refresh ----------
_lock = asyncio.Lock()
_failed: Optional[tuple[float, str]] = None         # (monotonic time, message) of the last failed refresh


async def _load_year(flow: str, year: int, state: dict) -> None:
    today = taipei_today()
    rows = await _fetch_year(flow, year)
    newest, last = state["newest"], max((r[0] for r in rows), default="none")
    if last != (newest if newest.startswith(str(year)) else f"{year}-12"):
        raise ValueError(f"{flow} {year} ends at {last} while upstream's newest month is {newest}")
    await asyncio.to_thread(_store, flow, year, rows, today)
    state["years"][f"{flow}-{year}"] = newest
    _save_state(state)


async def _refresh() -> None:
    global _failed
    async with _lock:
        state, today = _state(), taipei_today()
        errors: list[str] = []
        try:
            if state["checked_on"] != today.isoformat():
                newest = await _newest_month()
                if state["newest"] and newest < state["newest"]:
                    raise ValueError(f"the newest month went back from {state['newest']} to {newest}")
                state.update(checked_on=today.isoformat(), newest=newest)
                _save_state(state)
        except (UpstreamFetchError, ValueError) as exc:
            errors.append(str(exc))
        slots = asyncio.Semaphore(CONCURRENCY)

        async def load(flow: str, year: int) -> None:
            async with slots:
                if errors:                          # one failure stops the rest: they would most likely fail too
                    return
                try:
                    await _load_year(flow, year, state)
                except UpstreamFetchError as exc:
                    errors.append(str(exc))
                except ValueError as exc:
                    errors.append(f"{SOURCE_NAME}: {exc}")
                    _record_source_error(SourceError(source=SOURCE_NAME, url=f"{API_URL}/{flow}/hs", status_code=None,
                                                     message=str(exc)))

        if not errors:
            await asyncio.gather(*(load(flow, year) for flow, year in _due(state, today)))
        _failed = (time.monotonic(), errors[0]) if errors else None
        if errors:
            raise UpstreamFetchError(errors[0])


def _is_fresh() -> bool:
    state, today = _state(), taipei_today()
    return state["checked_on"] == today.isoformat() and not _due(state, today)


async def refresh() -> list[str]:
    """Look for new months within the request budget. Returns what went wrong; loading goes on after the budget."""
    if _is_fresh():
        return []
    if _failed and time.monotonic() - _failed[0] < RETRY_AFTER_S:
        return [_failed[1]]
    try:
        await run_with_deadline(shared(_refresh, "loading new months (goes on in the background)", SOURCE_NAME),
                                TOTAL_BUDGET_S)
    except UpstreamFetchError as exc:
        return [str(exc)]
    return []


# ---------- versions ----------
def _year_vintage(year: int, obtained: date) -> Optional[date]:
    """Release date of the last annual revision that covers `year` and was out when the value was obtained."""
    newest = None
    for y in range(year + 1, year + 1 + REVISED_YEARS):
        released = RELEASE_DATES.get(f"{y}-04")
        if released is None and obtained > date(y, 5, 31):
            released = obtained                     # out by now, but its date is not listed: the safe bound
        if released and released <= obtained:
            newest = released
    return newest


def _versions(paths: list[Path], rows_of) -> Iterator[dict]:
    """Every version of the rows that `rows_of(path)` picks from the change files of one year, oldest file first."""
    seen_months: set[str] = set()
    for path in paths:
        obtained = _obtained(path)
        for month, country, hs4, value, consumption, name in rows_of(path):
            released = RELEASE_DATES.get(month)
            official = month not in seen_months and released is not None and released <= obtained
            available = released if official else obtained
            vintage = max(available, _year_vintage(int(month[:4]), obtained) or available) if official else obtained
            yield {"data_month": date.fromisoformat(f"{month}-01"), "country_code": country,
                   "country_name": COUNTRIES[country], "hs4": hs4, "hs4_name": name,
                   "value_usd": value, "consumption_value_usd": consumption,
                   "available_date": available, "available_basis": "official_release" if official else "obtained",
                   "vintage_date": vintage, "is_revised_history": vintage > available, "obtained_date": obtained}
        seen_months |= _month_counts(path).keys()


# ---------- queries ----------
def _source_info(flow: str) -> dict:
    return {"flow": flow, "value_basis": {"imports": "general_imports_customs_value", "exports": "total_exports_fas_value"}[flow],
            "source": CREDIT, "source_url": f"{API_URL}/{flow}/hs", "notice": NOTICE}


async def list_changes() -> dict:
    """Every (flow, month, day obtained), after looking for new months. Empty store and a failure: raises."""
    errors = await refresh()
    changes = await asyncio.to_thread(lambda: [
        {"flow": flow, "data_month": date.fromisoformat(f"{month}-01"), "obtained_date": _obtained(path), "count": count}
        for flow in FLOWS for year in _stored_years(flow) for path in _files(flow, year)
        for month, count in sorted(_month_counts(path).items())])
    if errors and not changes:
        raise UpstreamFetchError(errors[0])
    state = _state()
    return {"changes": changes, "last_checked": last_checked(), "newest_month": state["newest"],
            "years_to_load": len(_due(state, taipei_today())), "source_errors": errors, "notice": NOTICE}


def _stored_years(flow: str) -> list[int]:
    return sorted(int(p.name) for p in (STORE_DIR / flow).glob("[12]???"))


def get_changes(flow: str, data_month: date, obtained_date: date) -> dict:
    """The rows of one month obtained on one day. Never reads upstream."""
    month = f"{data_month:%Y-%m}"
    paths = [p for p in _files(flow, data_month.year) if _obtained(p) <= obtained_date]
    rows = [v for v in _versions(paths, lambda p: [r for r in _read(p) if r[0] == month] if p == paths[-1] else [])] \
        if paths and _obtained(paths[-1]) == obtained_date else []
    if not rows:
        raise NoData(f"no {flow} of {month} were obtained on {obtained_date.isoformat()}")
    return {**_source_info(flow), "data_month": data_month, "obtained_date": obtained_date, "count": len(rows), "items": rows}


def _known(flow: str, hs4: str, as_of: date) -> dict[date, dict[str, dict]]:
    """month -> country -> the version known on `as_of`."""
    out: dict[date, dict[str, dict]] = defaultdict(dict)
    for year in range(FIRST_YEAR, as_of.year + 1):
        for v in _versions(_files(flow, year), lambda p: _hs4_rows(p, hs4)):
            if v["available_date"] <= as_of:
                out[v["data_month"]][v["country_code"]] = v          # later versions replace earlier ones
    return out


def _month_item(month: date, versions: dict[str, dict]) -> Optional[dict]:
    total, taiwan = versions.get(ALL_COUNTRIES), versions.get(TAIWAN)
    if total is None or total["value_usd"] is None:
        return None
    used = [v for v in (total, taiwan) if v]
    amount = taiwan["value_usd"] if taiwan else None
    return {"data_month": month, "taiwan_value_usd": amount, "all_countries_value_usd": total["value_usd"],
            "taiwan_share_pct": round(100 * amount / total["value_usd"], 4) if amount is not None and total["value_usd"] else None,
            "taiwan_consumption_value_usd": taiwan["consumption_value_usd"] if taiwan else None,
            "all_countries_consumption_value_usd": total["consumption_value_usd"],
            "available_date": max(v["available_date"] for v in used),
            "available_basis": max(used, key=lambda v: v["available_date"])["available_basis"],
            "vintage_date": max(v["vintage_date"] for v in used),
            "is_revised_history": any(v["is_revised_history"] for v in used), "hs4_name": total["hs4_name"]}


async def get_series(flow: str, hs4: str, as_of: date, start: Optional[date] = None, end: Optional[date] = None) -> dict:
    """The newest month public on `as_of`, and with `start` / `end` every month in that range, as known then."""
    checked = last_checked()
    errors = await refresh() if checked is None or as_of >= checked else []
    newest = _state()["newest"]
    # a year that is not loaded yet must not look like months without trade
    missing = [y for y in range(FIRST_YEAR, min(as_of.year, int((newest or "9999")[:4])) + 1) if not _files(flow, y)]
    if missing:
        raise UpstreamFetchError(errors[0] if errors else f"{SOURCE_NAME}: {flow} of {missing[0]} is not loaded yet")
    known = await asyncio.to_thread(_known, flow, hs4, as_of)
    months = [item for item in (_month_item(m, v) for m, v in sorted(known.items())) if item]
    if not months:
        raise NoData(f"no {flow} of HS {hs4} were public on {as_of.isoformat()}")
    items = [m for m in months if (start or date.min) <= m["data_month"] <= (end or date.max)] if start or end else []
    return {**_source_info(flow), "hs4": hs4, "as_of": as_of, "last_checked": last_checked(), "source_errors": errors,
            **months[-1], "count": len(items), "items": items}


def earliest_as_of() -> date:
    return RELEASE_DATES[f"{FIRST_YEAR}-01"]
