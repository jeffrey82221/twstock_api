"""UN Comtrade: merchandise trade between countries by HS code, for what other countries buy from Taiwan and for
Taiwanese goods that reach the United States through a third country.

Upstream: https://comtradeapi.un.org (free key: 500 calls a day, one per second, 100,000 records a call).
Terms: internal use only, no re-dissemination of the data, cite "Source: UN Comtrade".

* **Two halves.** `download()` (run by hand with tools/comtrade_fetch.py) is the only code that calls upstream. The API
  reads the local store, so no request to this service can use up the quota, and only `download()` needs the key.
* **The key** is read from COMTRADE_API_KEY or envs/.env, sent as a header, and removed from every error message.
* **Taiwan** is code 490, "Other Asia, nes". It reports annual data only, so a monthly series of Taiwan's trade is
  what its partners report. In principle 490 can hold other unspecified Asian territories.
* **Totals.** Only partner2 = 0, customs procedure C00 and transport mode 0 are requested: the totals of those
  dimensions. HS 6-digit codes are part of their 4-digit heading, and re-exports (RX) are part of exports (X).

Missing is not zero (`status` of a value):
  reported              upstream has a record
  not_listed            the country's dataset is out, but has no record for this partner and code. Upstream never lists
                        a zero, so this is no trade, or trade the country did not break out. `value_usd` stays null.
  code_not_in_edition   the country reported in an HS edition that does not have this code
A dataset (country and period) that is not out is `not_reported` in the dataset table and has no values; one that is
listed as released while the data API returns nothing for it is `no_data_returned` and is asked for again next time.

Point in time: upstream keeps one version of a dataset, with the time it was first and last released.
  * `available_date` is the day after the last release: the version we hold was public by then.
  * `available_basis`: `official_release` the first release is the version we hold; `official_revision` it was released
    again later, and what stood there before cannot be seen; `obtained` changed without a new release time.
  * Stored rows are never changed. A revision adds a row with a later `available_date`.
  * Release times are read once at the start of a download; a release during it would be dated one version too early.
STORE_DIR is outside the repo and is not a cache: old versions cannot be downloaded again.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import sqlite3
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Optional

import httpx

from .errors import UpstreamFetchError, UpstreamQuotaError
from .pit import comtrade_available_date

logger = logging.getLogger(__name__)

API_URL = "https://comtradeapi.un.org/data/v1/get"
AVAILABILITY_URL = "https://comtradeapi.un.org/data/v1/getDa"
AREAS_URL = "https://comtradeapi.un.org/files/v1/app/reference/partnerAreas.json"
CREDIT = "Source: UN Comtrade"
STORE_DIR = Path(os.environ.get("COMTRADE_DIR") or Path.home() / ".local" / "share" / "twstock_api" / "comtrade")
KEY_NAME = "COMTRADE_API_KEY"
REPO = Path(__file__).resolve().parents[1]

DAILY_LIMIT = 450                  # of 500; the rest is left for looking things up by hand
MIN_INTERVAL_S = 1.2
MAX_RECORDS = 100_000
MAX_PERIODS = 12
REQUEST_TIMEOUT_S = 180.0          # 12 months of every country took 26 s
ATTEMPTS = 3

TAIWAN, USA, WORLD = 490, 842, 0
# Where Taiwanese goods are assembled or pass through on the way to the US, and Taiwan's other large buyers.
HUBS = {484: "墨西哥", 704: "越南", 764: "泰國", 458: "馬來西亞", 156: "中國", 344: "香港", 702: "新加坡", 410: "韓國",
        392: "日本", 608: "菲律賓", 699: "印度", 360: "印尼", 124: "加拿大", 528: "荷蘭", 276: "德國", 203: "捷克",
        348: "匈牙利", 372: "愛爾蘭"}
GROUPS = frozenset({97, 975})      # EU and ASEAN: sums of countries that also report themselves
FIRST_PERIOD = {"A": "1997", "M": "201001"}   # Taiwan's first year; the first month most countries (and the US) report
EARLIEST_AS_OF = {"A": date(2002, 9, 2), "M": date(2010, 7, 17)}

# code -> (name, first HS edition that has it)
COMMODITIES = {
    "TOTAL": ("全部商品", 0),
    "8471": ("自動資料處理機（電腦、伺服器、儲存設備）", 0),
    "847130": ("可攜式電腦（10 公斤以下）", 1),
    "847150": ("處理單元（多數伺服器在這裡）", 1),
    "847170": ("儲存單元", 1),
    "847180": ("其他單元（含部分加速卡）", 1),
    "8473": ("8470–8472 機器的零件", 0),
    "847330": ("8471 的零件（主機板、伺服器模組等）", 0),
    "8517": ("電話與網路通訊設備（含智慧型手機）", 0),
    "851762": ("收發、轉換資料的設備（交換器、路由器等）", 3),
    "8542": ("積體電路", 0),
    "854231": ("處理器與控制器", 3),
    "854232": ("記憶體", 3),
    "854239": ("其他積體電路", 3),
}
FLOWS = {"M": "進口", "X": "出口（含再出口）", "RX": "再出口"}


@dataclass(frozen=True)
class Slice:
    """One request shape. None = every country."""
    name: str
    reporters: Optional[frozenset]
    flows: tuple
    partners: Optional[frozenset]

    def holds(self, reporter: int, flow: str, partner: int) -> bool:
        return ((self.reporters is None or reporter in self.reporters) and flow in self.flows
                and (self.partners is None or partner in self.partners))


SLICES = (
    Slice("buyers", None, ("M",), frozenset({TAIWAN, WORLD})),                      # who buys what from Taiwan
    Slice("us_sources", frozenset({USA}), ("M",), None),                            # where US imports come from
    Slice("hub_exports", frozenset(HUBS), ("X", "RX"), frozenset({USA, WORLD})),    # the same, seen by the third country
    Slice("taiwan_exports", frozenset({TAIWAN}), ("X",), None),                     # Taiwan's own figures (annual)
)
SCOPE = json.dumps([sorted(COMMODITIES), [[s.name, sorted(s.reporters or []), s.flows, sorted(s.partners or [])] for s in SLICES]])


class NoData(LookupError):
    """Nothing was public on the requested day (HTTP 404)."""


class NotCollected(ValueError):
    """This combination is not downloaded by this service (HTTP 400)."""


class NotDownloaded(UpstreamFetchError):
    """The local store is empty (HTTP 503)."""


def _now() -> datetime:
    return datetime.now(timezone(timedelta(hours=8)))


def taipei_today() -> date:
    return _now().date()


# ---------- key ----------
def _env_files() -> list[Path]:
    """envs/.env of this checkout and, in a git worktree, of the main checkout."""
    found = [REPO / "envs" / ".env"]
    if (REPO / ".git").is_file():
        git_dir = Path((REPO / ".git").read_text().split("gitdir:", 1)[-1].strip())     # <main>/.git/worktrees/<name>
        found.append(git_dir.parents[2] / "envs" / ".env")
    return found


def api_key() -> Optional[str]:
    if os.environ.get(KEY_NAME, "").strip():
        return os.environ[KEY_NAME].strip()
    for path in _env_files():
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                name, _, value = line.partition("=")
                if name.replace("export ", "").strip() == KEY_NAME and value.strip():
                    return value.strip().strip("'\"")
    return None


# ---------- store ----------
_SCHEMA = """
CREATE TABLE IF NOT EXISTS dataset (
    frequency TEXT, period TEXT, reporter INTEGER, obtained_date TEXT, status TEXT NOT NULL, reporter_name TEXT,
    hs_edition TEXT, first_released TEXT, last_released TEXT, checksum INTEGER, available_date TEXT NOT NULL,
    available_basis TEXT, PRIMARY KEY (frequency, period, reporter, obtained_date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS trade (
    frequency TEXT, reporter INTEGER, partner INTEGER, commodity TEXT, flow TEXT, period TEXT, obtained_date TEXT,
    status TEXT NOT NULL, value_usd REAL, cif_usd REAL, fob_usd REAL, is_reported INTEGER, is_aggregate INTEGER,
    hs_edition TEXT, available_date TEXT NOT NULL, available_basis TEXT NOT NULL,
    PRIMARY KEY (frequency, reporter, partner, commodity, flow, period, obtained_date)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS trade_change ON trade (frequency, period, obtained_date);
CREATE TABLE IF NOT EXISTS fetched (frequency TEXT, period TEXT, reporter INTEGER, last_released TEXT, checksum INTEGER,
    scope TEXT, PRIMARY KEY (frequency, period, reporter)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS area (code INTEGER PRIMARY KEY, name TEXT, iso3 TEXT);
CREATE TABLE IF NOT EXISTS request (at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, value TEXT);
"""


def _path() -> Path:
    return STORE_DIR / "comtrade.sqlite3"


@contextmanager
def _database(write: bool = False) -> Iterator[sqlite3.Connection]:
    """One transaction. Reading an empty store raises NotDownloaded."""
    if write:
        STORE_DIR.mkdir(parents=True, exist_ok=True)
    elif not _path().exists():
        raise NotDownloaded(
            "UN Comtrade data has not been downloaded on this machine; run tools/comtrade_fetch.py --download"
            + ("" if api_key() else f" (it needs {KEY_NAME} in the environment or in envs/.env, which is not set)"))
    db = sqlite3.connect(_path(), timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        if write:
            db.execute("PRAGMA journal_mode = WAL")          # the API can read while a download is written
            db.executescript(_SCHEMA)
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.close()


def _state(db: sqlite3.Connection, name: str) -> Optional[str]:
    row = db.execute("SELECT value FROM state WHERE name = ?", (name,)).fetchone()
    return row and row[0]


def _set_state(db: sqlite3.Connection, name: str, value: str) -> None:
    db.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (name, value))


# ---------- upstream ----------
def requests_left() -> int:
    if not _path().exists():
        return DAILY_LIMIT
    with _database() as db:
        return DAILY_LIMIT - db.execute("SELECT count(*) FROM request WHERE at > ?", (time.time() - 86400,)).fetchone()[0]


def _take_slot() -> None:
    """Wait for this request's turn; the turns and the 24-hour count are shared by every process on this machine."""
    with _database(write=True) as db:
        now = time.time()
        blocked = float(_state(db, "quota_until") or 0)
        used, last = db.execute("SELECT count(*), max(at) FROM request WHERE at > ?", (now - 86400,)).fetchone()
        if blocked > now or used >= DAILY_LIMIT:
            until = blocked if blocked > now else db.execute(
                "SELECT at FROM request WHERE at > ? ORDER BY at LIMIT 1", (now - 86400,)).fetchone()[0] + 86400
            raise UpstreamQuotaError("UN Comtrade: the daily request quota is used up; nothing was stored for the rest. "
                                     f"Run again after {datetime.fromtimestamp(until, _now().tzinfo):%Y-%m-%d %H:%M} (Taipei)")
        at = max(now, (last or 0) + MIN_INTERVAL_S)
        db.execute("INSERT INTO request VALUES (?)", (at,))
    time.sleep(max(0.0, at - now))


def _quota_reset_s(text: str) -> Optional[int]:
    """Seconds until the quota is back, from "Out of call volume quota. Quota will be replenished in 05:12:33."."""
    if "call volume quota" not in text.lower():
        return None
    match = re.search(r"(?:(\d+)\.)?(\d{1,2}):(\d{2}):(\d{2})", text)
    if not match:
        return 3600
    days, hours, minutes, seconds = (int(g or 0) for g in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds + 60


def _get(url: str, **params: Any) -> dict:
    """One answer of the API. The key goes in a header, and no message made here can contain it."""
    key = api_key()
    if not key:
        raise UpstreamFetchError(f"UN Comtrade: {KEY_NAME} is not set (environment, or envs/.env)")
    what = f"UN Comtrade {url.rsplit('/v1/', 1)[-1]}"
    for attempt in range(1, ATTEMPTS + 1):
        _take_slot()
        problem = ""
        try:
            response = httpx.get(url, params=params, headers={"Ocp-Apim-Subscription-Key": key}, timeout=REQUEST_TIMEOUT_S)
        except httpx.HTTPError as exc:
            problem = type(exc).__name__
        else:
            text = response.text[:300].replace(key, "***") if response.status_code != 200 else ""
            if response.status_code in (403, 429) and (wait := _quota_reset_s(text)):
                with _database(write=True) as db:
                    _set_state(db, "quota_until", str(time.time() + wait))
                raise UpstreamQuotaError(f"{what}: HTTP {response.status_code}, the daily quota is used up, back in about {math.ceil(wait / 60)} minutes")
            if response.status_code == 200:
                try:
                    body = response.json()
                except ValueError:
                    problem = "the answer is not JSON"
                else:
                    if body.get("error"):
                        raise UpstreamFetchError(f"{what}: {str(body['error'])[:200].replace(key, '***')}")
                    if not isinstance(body.get("data"), list) or body.get("count") != len(body["data"]):
                        raise UpstreamFetchError(f"{what}: the answer is incomplete (count {body.get('count')})")
                    return body
            elif response.status_code != 429 and response.status_code < 500:
                raise UpstreamFetchError(f"{what}: HTTP {response.status_code} {text}")
            else:
                problem = f"HTTP {response.status_code} {text}"
        logger.warning("%s attempt %d/%d: %s", what, attempt, ATTEMPTS, problem)
        if attempt < ATTEMPTS:
            time.sleep(5 * attempt)
    raise UpstreamFetchError(f"{what}: {problem}")


@dataclass(frozen=True)
class Release:
    frequency: str
    period: str
    reporter: int
    name: str
    edition: str
    first: str                    # ISO times as upstream gives them
    last: str
    checksum: int


def get_releases(frequency: str) -> dict[tuple[str, int], Release]:
    """(period, reporter) -> its one current dataset. Groups of countries are left out."""
    out: dict[tuple[str, int], Release] = {}
    today = taipei_today()
    for row in _get(f"{AVAILABILITY_URL}/C/{frequency}/HS")["data"]:
        release = Release(frequency, str(row["period"]), int(row["reporterCode"]), row["reporterDesc"],
                          row["classificationCode"], row["firstReleased"], row["lastReleased"], int(row["datasetChecksum"]))
        key = (release.period, release.reporter)
        if release.period < FIRST_PERIOD[frequency] or release.reporter in GROUPS:
            continue
        if key in out:
            raise UpstreamFetchError(f"UN Comtrade: two datasets for {key}")
        if not re.fullmatch(r"H\d", release.edition):
            raise UpstreamFetchError(f"UN Comtrade: unknown HS edition {release.edition!r} for {key}")
        first, last = (datetime.fromisoformat(t[:19]).date() for t in (release.first, release.last))
        if not period_end(release.period) <= first <= last <= today:
            raise UpstreamFetchError(f"UN Comtrade: impossible release dates for {key}: {release.first}, {release.last}")
        out[key] = release
    if not out:
        raise UpstreamFetchError(f"UN Comtrade: no dataset is listed for frequency {frequency}")
    return out


def period_end(period: str) -> date:
    year, month = int(period[:4]), int(period[4:] or 12)
    return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def period_range(frequency: str, start: str, end: str) -> list[str]:
    if frequency == "A":
        return [str(y) for y in range(int(start), int(end) + 1)]
    first, last = (int(p[:4]) * 12 + int(p[4:]) - 1 for p in (start, end))
    return [f"{m // 12}{m % 12 + 1:02d}" for m in range(first, last + 1)]


def _download_rows(frequency: str, periods: list[str], needed: dict[tuple[str, int], Release]) -> dict[tuple, dict]:
    """(period, reporter, flow, partner, commodity) -> upstream record, for the needed datasets of these periods."""
    rows: dict[tuple, dict] = {}
    for part in SLICES:
        reporters = sorted({r for _, r in needed if part.reporters is None or r in part.reporters})
        if not reporters:
            continue
        params = {"period": ",".join(periods), "cmdCode": ",".join(COMMODITIES), "flowCode": ",".join(part.flows),
                  "partner2Code": 0, "customsCode": "C00", "motCode": 0, "maxRecords": MAX_RECORDS}
        if part.reporters is not None or len(reporters) <= 60:
            params["reporterCode"] = ",".join(map(str, reporters))
        if part.partners is not None:
            params["partnerCode"] = ",".join(map(str, sorted(part.partners)))
        data = _get(f"{API_URL}/C/{frequency}/HS", **params)["data"]
        if len(data) >= MAX_RECORDS:                      # cut off
            if len(periods) == 1:
                raise UpstreamFetchError(f"UN Comtrade: {part.name} {periods[0]} has more than {MAX_RECORDS} records")
            half = len(periods) // 2
            return {**_download_rows(frequency, periods[:half], {k: v for k, v in needed.items() if k[0] in periods[:half]}),
                    **_download_rows(frequency, periods[half:], {k: v for k, v in needed.items() if k[0] in periods[half:]})}
        seen = set()
        for row in data:
            key = (str(row["period"]), row["reporterCode"], row["flowCode"], row["partnerCode"], row["cmdCode"])
            release = needed.get(key[:2])
            if release is None and key[0] in periods:
                continue                                  # a dataset that did not change
            value = row["primaryValue"]
            if (release is None or key in seen or not part.holds(*key[1:4]) or key[4] not in COMMODITIES
                    or (row["partner2Code"], row["customsCode"], row["motCode"]) != (0, "C00", 0)
                    or row["classificationCode"] != release.edition):
                raise UpstreamFetchError(f"UN Comtrade: unexpected record {key} in {part.name}")
            if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise UpstreamFetchError(f"UN Comtrade: {key} has an impossible value")
            seen.add(key)
            rows[key] = row
    return rows


# ---------- download ----------
def _expected(reporter: int) -> list[tuple[str, int]]:
    """(flow, partner) pairs for which the absence of a record is written down."""
    pairs = {("X", p) for p in (WORLD, USA, *HUBS)} if reporter == TAIWAN else {("M", TAIWAN), ("M", WORLD)}
    if reporter == USA:
        pairs |= {("M", p) for p in HUBS}
    if reporter in HUBS:
        pairs |= {("X", USA), ("X", WORLD)}
    return sorted(pairs)


def _new_rows(release: Release, rows: dict[tuple, dict]) -> dict[tuple, dict]:
    """(partner, commodity, flow) -> what this dataset says, with the expected but absent records."""
    out = {}
    for flow, partner in _expected(release.reporter):
        for code, (_, since) in COMMODITIES.items():
            missing = "code_not_in_edition" if int(release.edition[1]) < since else "not_listed"
            out[partner, code, flow] = {"status": missing, "value_usd": None}
    for (_, _, flow, partner, code), row in rows.items():
        # upstream writes 0 as well as null for a valuation the country did not give
        cif, fob = ((v if v or not row["primaryValue"] else None) for v in (row.get("cifvalue"), row.get("fobvalue")))
        out[partner, code, flow] = {
            "status": "reported", "value_usd": row["primaryValue"], "cif_usd": cif, "fob_usd": fob, "is_reported": row["isReported"], "is_aggregate": row["isAggregate"]}
    return out


_LATEST = "SELECT * FROM {table} WHERE {where} ORDER BY obtained_date"      # later rows replace earlier ones


def _store_dataset(db: sqlite3.Connection, release: Release, rows: dict[tuple, dict], today: date) -> int:
    where = (release.frequency, release.period, release.reporter)
    versions = db.execute(_LATEST.format(table="dataset", where="frequency = ? AND period = ? AND reporter = ?"), where).fetchall()
    before = next((v for v in reversed(versions) if v["status"] == "released"), None)
    silent = bool(versions) and versions[-1]["status"] == "no_data_returned" and versions[-1]["last_released"] == release.last
    if silent and not rows:
        return 0
    available = min(comtrade_available_date(datetime.fromisoformat(release.last[:19]).date()), today).isoformat()
    basis = "official_revision" if release.last[:10] > release.first[:10] else "official_release"
    same_release = before is not None and before["last_released"] == release.last
    same_version = same_release and before["checksum"] == release.checksum
    if same_version:
        available, basis = before["available_date"], before["available_basis"]
    elif same_release or silent:                            # the release time does not tell when this became readable
        available, basis = today.isoformat(), "obtained"
    if not same_version:
        db.execute("INSERT INTO dataset VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (
            *where, today.isoformat(), "released" if rows else "no_data_returned", release.name, release.edition,
            release.first, release.last, release.checksum, available, basis))
    if not rows:
        return 0
    known: dict[tuple, sqlite3.Row] = {}
    for old in db.execute(_LATEST.format(table="trade", where="frequency = ? AND period = ? AND reporter = ?"), where):
        known[old["partner"], old["commodity"], old["flow"]] = old
    new = _new_rows(release, rows)
    for key, old in known.items():                          # withdrawn records
        if key not in new and key[1] in COMMODITIES:
            new[key] = {"status": "not_listed", "value_usd": None}
    written = 0
    for (partner, code, flow), row in sorted(new.items()):
        old = known.get((partner, code, flow))
        if old is not None and (old["status"], old["value_usd"]) == (row["status"], row["value_usd"]):
            continue
        dates = (today.isoformat(), "obtained") if old is not None and same_version else (available, basis)
        db.execute("INSERT INTO trade VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            release.frequency, release.reporter, partner, code, flow, release.period, today.isoformat(), row["status"],
            row["value_usd"], row.get("cif_usd"), row.get("fob_usd"), row.get("is_reported"), row.get("is_aggregate"),
            release.edition, *dates))
        written += 1
    db.execute("INSERT OR REPLACE INTO fetched VALUES (?,?,?,?,?,?)", (*where, release.last, release.checksum, SCOPE))
    return written


def _mark_missing(db: sqlite3.Connection, frequency: str, period: str, names: dict[int, str], today: date) -> None:
    """Countries that report at this frequency, but not (or no longer) for this period."""
    latest = {r["reporter"]: r["status"] for r in db.execute(
        _LATEST.format(table="dataset", where="frequency = ? AND period = ?"), (frequency, period))}
    for reporter, name in names.items():
        if latest.get(reporter) != "not_reported":
            db.execute("INSERT INTO dataset VALUES (?,?,?,?,'not_reported',?,NULL,NULL,NULL,NULL,?,'obtained')",
                       (frequency, period, reporter, today.isoformat(), name, today.isoformat()))


@dataclass
class Plan:
    frequency: str
    releases: dict[tuple[str, int], Release]
    needed: dict[tuple[str, int], Release]
    waiting: list[str]                   # changed again on a day they were already stored: next run on a later day
    chunks: list[list[str]]
    complete: bool                       # every period was looked at

    @property
    def requests(self) -> int:
        return sum(1 for chunk in self.chunks for part in SLICES
                   if any(p in chunk and (part.reporters is None or r in part.reporters) for p, r in self.needed))


def make_plan(frequency: str, start: Optional[str] = None, end: Optional[str] = None) -> Plan:
    """What changed upstream since the last download (one request)."""
    releases = get_releases(frequency)
    today = taipei_today().isoformat()
    with _database(write=True) as db:
        have = {(r["period"], r["reporter"]): (r["last_released"], r["checksum"], r["scope"])
                for r in db.execute("SELECT * FROM fetched WHERE frequency = ?", (frequency,))}
        stored_today = {r[0] for r in db.execute(
            "SELECT period FROM dataset WHERE frequency = ? AND obtained_date = ? UNION "
            "SELECT period FROM trade WHERE frequency = ? AND obtained_date = ?", (frequency, today) * 2)}
        latest = {(r["period"], r["reporter"]): r["status"] for r in db.execute(
            "SELECT period, reporter, status FROM dataset WHERE frequency = ? ORDER BY obtained_date", (frequency,))}
    gone = {k[0] for k, status in latest.items() if status == "released" and k not in releases}
    inside = lambda p: (start or "") <= p <= (end or "999999")
    changed = {k: r for k, r in releases.items() if inside(k[0]) and have.get(k) != (r.last, r.checksum, SCOPE)}
    periods = sorted({p for p, _ in changed} | {p for p in gone if inside(p)})
    todo = [p for p in periods if p not in stored_today]
    return Plan(frequency, releases, {k: r for k, r in changed.items() if k[0] in todo},
                [p for p in periods if p in stored_today], [todo[i:i + MAX_PERIODS] for i in range(0, len(todo), MAX_PERIODS)],
                not start and not end)


def _refresh_areas() -> None:
    response = httpx.get(AREAS_URL, timeout=60.0)
    response.raise_for_status()
    rows = sorted(response.json()["results"], key=lambda r: r.get("entryExpiredDate") is None)      # current ones last
    with _database(write=True) as db:
        db.executemany("INSERT OR REPLACE INTO area VALUES (?, ?, ?)",
                       [(int(r["PartnerCode"]), r["PartnerDesc"], (r.get("PartnerCodeIsoAlpha3") or "").strip()) for r in rows])


def download(plan: Plan, report: Callable[[str], None] = logger.info) -> dict:
    """Carry out the plan. Each chunk of periods is stored whole or not at all, so it can be stopped and run again."""
    with _database(write=True) as db:
        named = db.execute("SELECT count(*) FROM area").fetchone()[0]
    if not named:
        _refresh_areas()
    names = {r.reporter: r.name for r in plan.releases.values()}
    today, written, silent = taipei_today(), 0, []
    for chunk in plan.chunks:
        needed = {k: r for k, r in plan.needed.items() if k[0] in chunk}
        per_dataset: dict[tuple[str, int], dict] = defaultdict(dict)
        for key, row in (_download_rows(plan.frequency, chunk, needed) if needed else {}).items():
            per_dataset[key[:2]][key] = row
        with _database(write=True) as db:
            for key, release in sorted(needed.items()):
                rows = per_dataset.get(key, {})
                written += _store_dataset(db, release, rows, today)
                if not rows:
                    silent.append(f"{release.name} {release.period}")
            for period in chunk:
                missing = {r: n for r, n in names.items() if (period, r) not in plan.releases}
                _mark_missing(db, plan.frequency, period, missing, today)
        report(f"{plan.frequency} {chunk[0]}–{chunk[-1]}: {len(needed)} datasets, {written} new values so far")
    if plan.complete and not plan.waiting:
        with _database(write=True) as db:
            _set_state(db, f"checked_{plan.frequency}", today.isoformat())
    return {"written": written, "no_data_returned": silent, "waiting": plan.waiting}


# ---------- queries (local store only) ----------
def last_checked(db: sqlite3.Connection) -> dict[str, Optional[str]]:
    return {f: _state(db, f"checked_{f}") for f in FIRST_PERIOD}


def list_changes() -> dict:
    """Every (frequency, period, day stored)."""
    with _database() as db:
        rows = db.execute("SELECT frequency, period, obtained_date FROM dataset UNION "
                          "SELECT frequency, period, obtained_date FROM trade ORDER BY 1, 2, 3").fetchall()
        return {"source": CREDIT, "changes": [dict(r) for r in rows], "last_checked": last_checked(db)}


def _areas(db: sqlite3.Connection) -> dict[int, str]:
    return {r["code"]: r["name"] for r in db.execute("SELECT * FROM area")}


def _dataset_out(row: sqlite3.Row) -> dict:
    out = {k: row[k] for k in ("period", "status", "reporter_name", "hs_edition", "available_date", "available_basis", "obtained_date")}
    first = row["first_released"] and row["first_released"][:10]
    return {**out, "reporter_code": row["reporter"], "period_end": period_end(row["period"]).isoformat(),
            "first_released_date": first, "last_released_date": row["last_released"] and row["last_released"][:10],
            "first_available_date": first and comtrade_available_date(date.fromisoformat(first)).isoformat()}


def _flag(value: Optional[int]) -> Optional[bool]:
    return None if value is None else bool(value)


def _trade_out(row: sqlite3.Row) -> dict:
    out = {k: row[k] for k in ("period", "flow", "commodity", "status", "value_usd", "cif_usd", "fob_usd", "hs_edition",
                               "available_date", "available_basis", "obtained_date")}
    return {**out, "is_reported": _flag(row["is_reported"]), "is_aggregate": _flag(row["is_aggregate"])}


def get_changes(frequency: str, period: str, obtained_date: date) -> dict:
    """What was stored on one day about one period: datasets, and new, revised or withdrawn values."""
    where = (frequency, period, obtained_date.isoformat())
    with _database() as db:
        areas = _areas(db)
        datasets = [_dataset_out(r) for r in db.execute(
            "SELECT * FROM dataset WHERE frequency = ? AND period = ? AND obtained_date = ? ORDER BY reporter", where)]
        # thousands of items: the fields that are the same for all of them are left out
        items = [{**{k: v for k, v in _trade_out(r).items() if k not in ("period", "obtained_date")},
                  "reporter_code": r["reporter"], "partner_code": r["partner"], "partner_name": areas.get(r["partner"])}
                 for r in db.execute(
            "SELECT * FROM trade WHERE frequency = ? AND period = ? AND obtained_date = ?", where)]
    if not datasets and not items:
        raise NoData(f"nothing was stored for {frequency} {period} on {obtained_date.isoformat()}")
    return {"source": CREDIT, "frequency": frequency, "period": period, "obtained_date": obtained_date,
            "datasets": datasets, "items": items}


def find_area(db: sqlite3.Connection, text: str) -> int:
    """UN code or ISO 3166 alpha-3. TWN and WLD are accepted for 490 and 0."""
    text = text.strip().upper()
    special = {"TWN": TAIWAN, "WLD": WORLD, "USA": USA}
    if text in special:
        return special[text]
    column = "code" if text.isdigit() else "iso3"
    rows = db.execute(f"SELECT code FROM area WHERE {column} = ? ORDER BY code DESC", (text,)).fetchall()
    known = [r[0] for r in rows if column == "code" or db.execute(
        "SELECT 1 FROM dataset WHERE reporter = ? LIMIT 1", (r[0],)).fetchone()] or [r[0] for r in rows]
    if not known:
        raise NotCollected(f"unknown country {text!r}: use a UN code (842) or ISO 3166 alpha-3 (USA)")
    return known[0]


def get_trade(frequency: str, reporter: str, partner: str, commodity: str, flow: str, as_of: date,
              start: Optional[str] = None, end: Optional[str] = None) -> dict:
    """One series as it was known on `as_of`, with every period of the range, also those without a value."""
    with _database() as db:
        who, other = find_area(db, reporter), find_area(db, partner)
        if not any(s.holds(who, flow, other) for s in SLICES) or who == other:
            raise NotCollected(f"{flow} of reporter {who} with partner {other} is not collected. Collected: imports of every "
                               "country from Taiwan (490) and the world (0); US imports from every country; exports of the "
                               "third countries to the US and the world; Taiwan's exports (annual)")
        areas, checked = _areas(db), last_checked(db)
        day = as_of.isoformat()
        datasets = {r["period"]: r for r in db.execute(
            _LATEST.format(table="dataset", where="frequency = ? AND reporter = ? AND available_date <= ?"), (frequency, who, day))}
        values = {r["period"]: r for r in db.execute(_LATEST.format(
            table="trade", where="frequency = ? AND reporter = ? AND partner = ? AND commodity = ? AND flow = ? AND available_date <= ?"),
            (frequency, who, other, commodity, flow, day))}
    released = {p: r for p, r in datasets.items() if r["status"] == "released"}
    reported = sorted(p for p, r in values.items() if r["status"] == "reported" and p in released)
    if not released:
        raise NoData(f"no {'annual' if frequency == 'A' else 'monthly'} dataset of reporter {who} was public on {day}")
    last = f"{as_of.year}{as_of.month:02d}" if frequency == "M" else str(as_of.year)
    end = min(end or max(released), last)
    if start is None:
        start = max(FIRST_PERIOD[frequency], str(int(end[:4]) - 2) + end[4:] if frequency == "M" else str(int(end) - 10))
    items = []
    for period in period_range(frequency, start, end):
        value, dataset = values.get(period), released.get(period)
        if value is not None and dataset is not None:
            item = _trade_out(value)
        else:                       # partners outside `_expected` have no row for "not listed"
            item = {"period": period, "status": "not_listed" if dataset is not None else "not_reported", "value_usd": None}
            if dataset is not None:
                if int(dataset["hs_edition"][1]) < COMMODITIES[commodity][1]:
                    item["status"] = "code_not_in_edition"
                item.update({k: dataset[k] for k in ("hs_edition", "available_date", "available_basis", "obtained_date")})
        first = dataset is not None and dataset["first_released"]
        items.append({**item, "period_end": period_end(period),
                      "first_available_date": comtrade_available_date(date.fromisoformat(first[:10])) if first else None})
    latest = values[reported[-1]] if reported else None
    return {"source": CREDIT, "as_of": as_of, "frequency": frequency, "reporter_code": who, "partner_code": other,
            "reporter_name": areas.get(who), "partner_name": areas.get(other), "flow": flow, "commodity": commodity,
            "commodity_name": COMMODITIES[commodity][0], "unit": "USD", "data_period": latest and latest["period"],
            "value_usd": latest and latest["value_usd"], "available_date": latest and latest["available_date"],
            "last_checked": checked[frequency], "count": len(items), "items": items}
