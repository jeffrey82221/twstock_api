"""US Treasury yields (2, 10, 30 years) and the WTI crude oil spot price, daily.

Upstream (public domain, no API key; both files hold the whole history):
  * Yields: Federal Reserve Board H.15, H15_URL, a 4 MB ZIP with one SDMX XML (71 MB). The Board's Data Download Program
    is retired in 2027; this file on the release page stays.
  * WTI: U.S. Energy Information Administration daily spot prices, EIA_URL, one XLSX (inline strings, no formulas).
FRED carries the same series (DGS2, DGS10, DGS30, DCOILWTICO), but its terms forbid storing them in a database, so
nothing is read from FRED.

Point in time:
  * Upstream only has today's values. Each source is read at most once per Taipei day and what changed is kept in
    STORE_DIR as that day's change file, never altered later. Together the files are every version seen.
  * `available_date` (Taipei) is when a value could first be read, `available_basis` says how that is known:
      obtained          this system obtained the value (or the revision) on that day
      release_schedule  derived from the publisher's schedule, for which there is evidence (app/pit.py)
      assumed           the same rule before the oldest evidence of the schedule
    A first value takes the earlier of the rule and the day it was obtained; a revision is always `obtained`.
  * A revision made before the first change file cannot be seen: those days hold the value as it stood then.
STORE_DIR is outside the repo. It is not a cache: old versions cannot be downloaded again.
"""
from __future__ import annotations

import asyncio
import gzip
import io
import json
import logging
import re
import zipfile
import zlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

import httpx
from lxml import etree

from .errors import UpstreamFetchError
from .factory_registry_source import _write_new
from .local_dirs import STORES, local_dir
from .pit import EIA_WEEKLY_PAGE_SINCE, H15_DAILY_SINCE, eia_spot_available_date, h15_available_date
from .request_deadline import run_with_deadline, shared
from .sources import SourceError, _classify_http_exc, _record_source_error

logger = logging.getLogger(__name__)

H15_URL = "https://www.federalreserve.gov/releases/h15/data/FRB_h15_xml.zip"
EIA_URL = "https://www.eia.gov/petroleum/prices/data/excel/12_series/D/PET_PRI_SPT_S1_D.xlsx"
STORE_DIR = local_dir(STORES / "us_macro", "US_MACRO_DIR")

ATTEMPTS = 2
ATTEMPT_TIMEOUT_S = 15.0
TOTAL_BUDGET_S = 35.0                 # below Postgres' 45 s http.timeout_msec
MAX_UNPACKED_BYTES = 300_000_000      # H.15 XML: 71 MB in 2026-12
MAX_LOST_SHARE = 0.01                 # more known values gone than this means a broken file, not a revision

# The Treasury published no 30-year rate in this period; H.15 shows an estimate from the 20-year rate (H.15 footnote 9).
ESTIMATED_30Y = (date(2002, 2, 19), date(2006, 2, 8))


@dataclass(frozen=True)
class Series:
    series_id: str
    name: str
    source_key: str                   # "h15" or "eia"
    source_series_id: str
    unit: str
    first_date: date                  # oldest value upstream
    low: float                        # outside low..high the file is rejected. WTI was negative on 2020-04-20.
    high: float


SERIES = {s.series_id: s for s in (
    Series("US2Y", "美國 2 年期公債殖利率（固定期限）", "h15", "RIFLGFCY02_N.B", "percent_per_year", date(1976, 6, 1), -5, 30),
    Series("US10Y", "美國 10 年期公債殖利率（固定期限）", "h15", "RIFLGFCY10_N.B", "percent_per_year", date(1962, 1, 2), -5, 30),
    Series("US30Y", "美國 30 年期公債殖利率（固定期限）", "h15", "RIFLGFCY30_N.B", "percent_per_year", date(1977, 2, 15), -5, 30),
    Series("WTI", "WTI 原油現貨價（Cushing, OK，FOB）", "eia", "RWTC", "usd_per_barrel", date(1986, 1, 2), -500, 1000),
)}
Values = dict[str, dict[date, Optional[float]]]      # series_id -> day -> value (None = upstream lists the day without one)


class NoData(LookupError):
    """Nothing was public on the requested day (HTTP 404)."""


def _now() -> datetime:
    return datetime.now(timezone(timedelta(hours=8)))


def taipei_today() -> date:
    return _now().date()


# ---------- parsing ----------
def _add(out: dict, series_id: str, day: date, value: Optional[float]) -> None:
    if day in out[series_id]:
        raise ValueError(f"{series_id}: {day} appears twice")
    out[series_id][day] = value


def _open_zip(content: bytes) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as exc:
        raise ValueError(f"not a complete ZIP ({exc}): {content[:80]!r}") from exc
    if sum(i.file_size for i in archive.infolist()) > MAX_UNPACKED_BYTES:
        raise ValueError("the unpacked file is too large")
    return archive


def parse_h15(content: bytes) -> Values:
    """OBS_STATUS A has a value; ND (no data: holidays) is kept as None. Any other status is a change upstream."""
    wanted = {s.source_series_id: s.series_id for s in SERIES.values() if s.source_key == "h15"}
    out: Values = {series_id: {} for series_id in wanted.values()}
    with _open_zip(content) as archive:
        names = [n for n in archive.namelist() if n.lower().endswith("_data.xml")]
        if len(names) != 1:
            raise ValueError(f"expected one *_data.xml, got {archive.namelist()[:8]}")
        current = None
        with archive.open(names[0]) as handle:
            try:
                for event, node in etree.iterparse(handle, events=("start", "end"), resolve_entities=False):
                    tag = etree.QName(node).localname if isinstance(node.tag, str) else ""
                    if tag == "Series" and event == "start":
                        current = wanted.get(node.get("SERIES_NAME"))
                    elif tag == "Obs" and event == "end":
                        if current:
                            status, day = node.get("OBS_STATUS"), date.fromisoformat(node.get("TIME_PERIOD") or "")
                            if status not in ("A", "ND"):
                                raise ValueError(f"{current} {day}: unknown OBS_STATUS {status!r}")
                            _add(out, current, day, float(node.get("OBS_VALUE") or "") if status == "A" else None)
                        node.getparent().remove(node)
            except etree.XMLSyntaxError as exc:
                raise ValueError(f"H.15 XML is damaged: {exc}") from exc
    return out


def _sheet_rows(archive: zipfile.ZipFile, name: str, shared_strings: list[str]):
    """Rows of an XLSX sheet as {column letters: text}."""
    with archive.open(name) as handle:
        for _, row in etree.iterparse(handle, tag="{*}row", resolve_entities=False):
            cells = {}
            for cell in row.iterfind("{*}c"):
                text = "".join(cell.itertext("{*}t")) if cell.get("t") == "inlineStr" else cell.findtext("{*}v")
                if text and cell.get("t") == "s":
                    text = shared_strings[int(text)]
                if text and text.strip():
                    cells[re.match(r"[A-Z]+", cell.get("r"))[0]] = text.strip()
            yield cells
            row.clear()


def parse_eia(content: bytes) -> Values:
    """The sheet whose `Sourcekey` row names RWTC (written rwtc since 2026-12-31); dates are Excel day numbers. A blank price is kept as None."""
    spec = SERIES["WTI"]
    out: Values = {spec.series_id: {}}
    try:
        with _open_zip(content) as archive:
            names, strings = archive.namelist(), []
            if "xl/sharedStrings.xml" in names:
                root = etree.fromstring(archive.read("xl/sharedStrings.xml"), etree.XMLParser(resolve_entities=False))
                strings = ["".join(si.itertext("{*}t")) for si in root.iterfind("{*}si")]
            for name in sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)):
                column = None
                for cells in _sheet_rows(archive, name, strings):
                    if cells.get("A") == "Sourcekey":
                        column = next((c for c, text in cells.items() if text.upper() == spec.source_series_id), None)
                        if column is None:
                            break
                    elif column and re.fullmatch(r"\d+(\.0+)?", cells.get("A", "")):
                        value = cells.get(column)
                        _add(out, spec.series_id, date(1899, 12, 30) + timedelta(days=int(float(cells["A"]))),
                             None if value is None else round(float(value), 4))
                if column:
                    return out
    except etree.XMLSyntaxError as exc:
        raise ValueError(f"EIA workbook is damaged: {exc}") from exc
    raise ValueError(f"no sheet with Sourcekey {spec.source_series_id}")


def check_values(values: Values, today: date) -> None:
    """Reject a file that cannot be right, so that it is never stored."""
    for series_id, days in values.items():
        spec = SERIES[series_id]
        valued = {d: v for d, v in days.items() if v is not None}
        if not valued or min(valued) != spec.first_date:
            raise ValueError(f"{series_id}: history starts on {min(valued, default=None)}, expected {spec.first_date}")
        if max(days) > today:
            raise ValueError(f"{series_id}: {max(days)} is in the future")
        wrong = [(d.isoformat(), v) for d, v in valued.items() if not spec.low <= v <= spec.high]   # NaN fails too
        if wrong:
            raise ValueError(f"{series_id}: outside {spec.low}..{spec.high} {spec.unit}: {wrong[:3]}")


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    url: str
    parse: Callable[[bytes], Values]
    credit: str


SOURCES = {s.key: s for s in (
    Source("h15", "FederalReserveH15", H15_URL, parse_h15,
           "Board of Governors of the Federal Reserve System, H.15 Selected Interest Rates（公有領域）"),
    Source("eia", "EIA", EIA_URL, parse_eia,
           "U.S. Energy Information Administration, Spot Prices for Crude Oil and Petroleum Products（公有領域）"),
)}
_locks = {key: asyncio.Lock() for key in SOURCES}


# ---------- store: one immutable change file per source and day ----------
def change_dates(source_key: str) -> list[date]:
    return sorted(date.fromisoformat(p.name[:10]) for p in (STORE_DIR / source_key).glob("????-??-??.json.gz"))


@lru_cache(maxsize=2048)
def _read(path: Path) -> dict[str, list]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)["changes"]


def current_values(source_key: str) -> Values:
    out: Values = {s.series_id: {} for s in SERIES.values() if s.source_key == source_key}
    for day in change_dates(source_key):
        for series_id, rows in _read(STORE_DIR / source_key / f"{day.isoformat()}.json.gz").items():
            out[series_id].update((date.fromisoformat(d), v) for d, v in rows)
    return out


def find_changes(old: Values, new: Values) -> dict[str, list]:
    """New days, changed values, and days that upstream dropped (stored as None)."""
    changes = {}
    for series_id, days in new.items():
        before = old.get(series_id, {})
        known = [d for d, v in before.items() if v is not None]
        lost = [d for d in known if days.get(d) is None]
        if len(lost) > max(5, len(known) * MAX_LOST_SHARE):
            raise ValueError(f"{series_id}: {len(lost)} of {len(known)} known values are missing upstream")
        rows = [(d, v) for d, v in days.items() if d not in before or before[d] != v]
        rows += [(d, None) for d in lost if d not in days]
        if rows:
            changes[series_id] = [[d.isoformat(), v] for d, v in sorted(rows, key=lambda r: r[0])]
    return changes


@lru_cache(maxsize=16)
def _versions(store: Path, series_id: str, days: tuple[date, ...]) -> tuple[dict, ...]:
    spec = SERIES[series_id]
    state: dict[date, Optional[float]] = {}
    out = []
    for obtained in days:
        rows = [(date.fromisoformat(d), v) for d, v in
                _read(store / spec.source_key / f"{obtained.isoformat()}.json.gz").get(series_id, [])]
        first = {d for d, _ in rows if d not in state}
        state.update(rows)
        following, following_day = None, {}
        for d in sorted(state, reverse=True):
            following_day[d] = following
            if state[d] is not None:
                following = d
        for d, value in rows:
            available, basis = obtained, "obtained"
            if d in first:
                if spec.source_key == "h15":
                    rule, evidence = h15_available_date(d, following_day[d]), d >= H15_DAILY_SINCE
                else:
                    rule, evidence = eia_spot_available_date(d), d >= EIA_WEEKLY_PAGE_SINCE
                if rule and rule < obtained:
                    available, basis = rule, "release_schedule" if evidence else "assumed"
            out.append({"observation_date": d, "value": value, "available_date": available, "available_basis": basis,
                        "is_estimated": series_id == "US30Y" and ESTIMATED_30Y[0] <= d <= ESTIMATED_30Y[1],
                        "obtained_date": obtained})
    return tuple(out)


def versions(series_id: str) -> tuple[dict, ...]:
    """Every stored version of every day, oldest change file first."""
    return _versions(STORE_DIR, series_id, tuple(change_dates(SERIES[series_id].source_key)))


def last_checked(source_key: str) -> Optional[date]:
    try:
        return date.fromisoformat(json.loads((STORE_DIR / source_key / "last_check.json").read_text())["checked_on"])
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return None


# ---------- upstream ----------
async def _download(url: str) -> bytes:
    """Only a network error or a 5xx is tried again: any other answer is the site saying no."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            async with httpx.AsyncClient(timeout=ATTEMPT_TIMEOUT_S, follow_redirects=True) as client:
                response = await client.get(url)
            response.raise_for_status()
            return response.content
        except httpx.HTTPError as exc:
            refused = isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500
            if refused or attempt == ATTEMPTS:
                raise
            await asyncio.sleep(0.6 * attempt)
    raise AssertionError("unreachable")


def _is_fresh(source_key: str) -> bool:
    """Checked today. Before 06:00 yesterday's check still counts: H.15 comes out at 04:15 or 05:15 Taipei time."""
    checked, now = last_checked(source_key), _now()
    return checked is not None and (checked >= now.date() or (now.hour < 6 and checked == now.date() - timedelta(days=1)))


def _store(source: Source, content: bytes, today: date) -> None:
    new = source.parse(content)
    check_values(new, today)
    changes = find_changes(current_values(source.key), new)
    folder = STORE_DIR / source.key
    if changes:
        body = {"obtained_date": today.isoformat(), "source_url": source.url, "changes": changes}
        _write_new(folder / f"{today.isoformat()}.json.gz", gzip.compress(json.dumps(body).encode("utf-8")))
    _write_new(folder / "last_check.json", json.dumps({"checked_on": today.isoformat()}).encode(), replace=True)


async def _refresh(source: Source) -> None:
    async with _locks[source.key]:
        if _is_fresh(source.key):
            return
        try:
            content = await _download(source.url)
            await asyncio.to_thread(_store, source, content, taipei_today())
        except (httpx.HTTPError, ValueError, zipfile.BadZipFile, zlib.error, EOFError) as exc:   # the last three: damaged ZIP
            status, message, limited = _classify_http_exc(exc, source.url)
            _record_source_error(SourceError(
                source=source.name, url=source.url, status_code=status, message=message, is_rate_limited=limited))
            raise UpstreamFetchError(f"{source.name} {source.url}: {message}") from exc


async def refresh(source_key: str) -> None:
    """`_refresh` within the request budget. A caller that gives up leaves the download running for the next one."""
    source = SOURCES[source_key]
    if not _is_fresh(source_key):
        await run_with_deadline(shared(lambda: _refresh(source), f"{source.name} download", lambda: source.name),
                                TOTAL_BUDGET_S)


# ---------- queries ----------
def _series_info(spec: Series) -> dict:
    return {"series_id": spec.series_id, "series_name": spec.name, "source_series_id": spec.source_series_id,
            "unit": spec.unit, "source": SOURCES[spec.source_key].credit}


async def list_changes() -> dict:
    """Every (series, change file), after looking for new values. One failing source does not hide the other."""
    results = await asyncio.gather(*(refresh(key) for key in SOURCES), return_exceptions=True)
    failed = [r for r in results if isinstance(r, BaseException)]
    for error in failed:
        if not isinstance(error, UpstreamFetchError):
            raise error
    if len(failed) == len(SOURCES):
        raise UpstreamFetchError("; ".join(str(e) for e in failed))
    rows = []
    for spec in SERIES.values():
        for day in change_dates(spec.source_key):
            count = len(_read(STORE_DIR / spec.source_key / f"{day.isoformat()}.json.gz").get(spec.series_id, []))
            if count:
                rows.append({"series_id": spec.series_id, "obtained_date": day, "count": count})
    return {"changes": rows, "last_checked": {key: last_checked(key) for key in SOURCES},
            "source_errors": [str(e) for e in failed]}


def get_changes(series_id: str, obtained_date: date) -> dict:
    """One change file of one series. Never reads upstream."""
    spec = SERIES[series_id]
    rows = [v for v in versions(series_id) if v["obtained_date"] == obtained_date]
    if not rows:
        raise NoData(f"no values of {series_id} were obtained on {obtained_date.isoformat()}")
    # the series' own fields are repeated in every item so that the SQL view unpacks this response only once
    constant = {"source_series_id": spec.source_series_id, "unit": spec.unit}
    return {**_series_info(spec), "obtained_date": obtained_date, "count": len(rows),
            "items": [{**row, **constant} for row in rows]}


async def get_series(series_id: str, as_of: date, start: Optional[date] = None, end: Optional[date] = None) -> dict:
    """The newest value public on `as_of`, and with `start` / `end` every day in that range, as it was known then."""
    spec = SERIES[series_id]
    checked = last_checked(spec.source_key)
    if checked is None or as_of >= checked:
        await refresh(spec.source_key)
    known: dict[date, dict] = {}
    for row in versions(series_id):                      # later versions replace earlier ones
        if row["available_date"] <= as_of:
            known[row["observation_date"]] = row
    valued = [row for _, row in sorted(known.items()) if row["value"] is not None]
    if not valued:
        raise NoData(f"no value of {series_id} was public on {as_of.isoformat()}")
    latest = valued[-1]
    items = []
    if start or end:
        low, high = start or date.min, end or date.max
        items = [row for row in valued if low <= row["observation_date"] <= high]
    return {**_series_info(spec), "as_of": as_of, "data_date": latest["observation_date"],
            **{k: latest[k] for k in ("value", "available_date", "available_basis", "is_estimated")},
            "count": len(items), "items": items}


def earliest_as_of(series_id: str) -> date:
    first = SERIES[series_id].first_date
    if SERIES[series_id].source_key == "eia":
        return eia_spot_available_date(first)
    return h15_available_date(first, None)               # every first H.15 day is in the weekly era
