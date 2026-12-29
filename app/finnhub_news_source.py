"""US company news from Finnhub (`/company-news`), for the news of the Taiwan supply chain's customers and peers.

* **Two halves.** `download()` (run by hand with tools/finnhub_update.py) is the only code that calls Finnhub. The API
  reads the local store, so nothing a caller does uses up the rate limit, and only `download()` needs the key.
* **Private.** Personal use only: neither the news nor anything derived from it may leave this machine, and all of it
  must be deleted when the subscription ends (`tools/finnhub_update.py purge`).

What the upstream does, measured 2026-12-26 (none of it is documented except the year of history):
* An answer holds the newest CAP articles of the window and says nothing about the rest. Paging parameters are ignored
  and a day cannot be split, so `download` shrinks the window until it is below the cap, and a single day that still
  reaches it is stored with `is_capped`: only what is newer than `complete_from` is complete.
* Within one answer, articles with the same headline are reduced to one.
* Older than HISTORY_DAYS is an empty list, not an error, so it is never asked for.
* `from` and `to` are days of Finnhub's own clock, which is wrong for some media (`pit.finnhub_published_at`).
  `news_day` is a day of that clock: it says what was asked for, not when the article came out.
* `related` is always the company that was asked for. One article of several companies has one id in all of them.
* Many articles only mention a company or its sector; `mention` says where the company's name appears.

Point in time: an article counts from `available_at` (Taipei). A changed article is a new row that counts from the day
we obtained it. What was deleted or rewritten before the first download cannot be seen: `is_backfilled`.
"""
from __future__ import annotations

import csv
import html
import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from . import finnhub_client
from .errors import UpstreamFetchError
from .pit import finnhub_published_at

SOURCE = "Finnhub (https://finnhub.io), personal use only, not for redistribution"
NEWS_PATH = "company-news"
STORE_DIR = Path(os.environ.get("FINNHUB_NEWS_DIR") or Path.home() / ".local" / "share" / "twstock_api" / "finnhub_news")
SCOPE_FILE = Path(os.environ.get("FINNHUB_COMPANIES_FILE") or Path(__file__).with_name("finnhub_companies.csv"))

CAP = 250                       # articles per answer, before those with the same headline are reduced
CAP_SUSPECT = 225               # the fewest seen in a cut answer is 244
TARGET = 120                    # articles to aim for when choosing the next window
MAX_WINDOW_DAYS = 31
HISTORY_DAYS = 360              # upstream: exactly 360 days back on 2026-12-26; the last of them is left out, it may expire meanwhile
SETTLE = timedelta(days=2)      # Finnhub adds 99% of the articles within 28 hours
BACKFILL = timedelta(days=3)

_TAIPEI = timezone(timedelta(hours=8))
_FIELDS = ("published_stamp", "headline", "medium", "summary", "url")
_TEXTS = ("headline", "medium", "summary")


class NoData(LookupError):
    """Nothing to answer with (HTTP 404)."""


class NotDownloaded(LookupError):
    """The day or the company is not in the local store (HTTP 503): this is not "no news"."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def taipei_today() -> date:
    return _now().astimezone(_TAIPEI).date()


# ---------- companies ----------
@dataclass(frozen=True)
class Company:
    symbol: str
    name: str
    group: str
    keywords: str               # regular expression, matched without case


@lru_cache(maxsize=4)
def _read_scope(path: Path, _mtime: float) -> dict[str, Company]:
    with open(path, encoding="utf-8", newline="") as handle:
        rows = [Company(**row) for row in csv.DictReader(handle)]
    return {row.symbol: row for row in rows}


def scope() -> dict[str, Company]:
    return _read_scope(SCOPE_FILE, SCOPE_FILE.stat().st_mtime)


def mention_of(company: Optional[Company], headline: str, summary: str) -> Optional[str]:
    if company is None:
        return None
    pattern = re.compile(company.keywords, re.I)
    return "headline" if pattern.search(headline) else "summary" if pattern.search(summary) else "none"


# ---------- store ----------
_SCHEMA = """
CREATE TABLE IF NOT EXISTS article (
    symbol TEXT, id INTEGER, obtained_date TEXT, obtained_at INTEGER, news_day TEXT, change_type TEXT,
    published_stamp INTEGER, headline TEXT, medium TEXT, summary TEXT, url TEXT, PRIMARY KEY (symbol, id, obtained_date));
CREATE INDEX IF NOT EXISTS article_day ON article (symbol, news_day);
CREATE TABLE IF NOT EXISTS day (
    symbol TEXT, news_day TEXT, obtained_date TEXT, obtained_at INTEGER, article_count INTEGER, is_capped INTEGER,
    complete_from INTEGER, not_returned_count INTEGER, PRIMARY KEY (symbol, news_day, obtained_date));
"""


def _path() -> Path:
    return STORE_DIR / "news.sqlite3"


@contextmanager
def _db(write: bool = False) -> Iterator[sqlite3.Connection]:
    path = _path()
    if not write and not path.exists():
        raise NotDownloaded("no Finnhub news on this machine; run tools/finnhub_update.py download")
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    try:
        if write:
            db.executescript(_SCHEMA)
        with db:
            yield db
    finally:
        db.close()


# ---------- parsing ----------
def _text(value: str) -> str:
    """Finnhub passes on `&#39;` and `&amp;` of the original page, some escaped twice."""
    return re.sub(r"\s+", " ", html.unescape(html.unescape(value)).replace("\x00", "")).strip()


def parse_item(raw: Any, symbol: str) -> dict[str, Any]:
    try:
        item = {"id": raw["id"], "published_stamp": raw["datetime"], "headline": _text(raw["headline"]),
                "medium": _text(raw["source"]), "summary": _text(raw["summary"]), "url": raw["url"].strip()}
        good = type(item["id"]) is int and item["id"] > 0 and type(item["published_stamp"]) is int
        good = good and item["published_stamp"] > 1_500_000_000 and item["headline"] and item["medium"]
        good = good and raw["related"] == symbol
    except (KeyError, TypeError, AttributeError):
        good = False
    if not good:
        raise UpstreamFetchError("Finnhub company-news: an article does not have the expected fields")
    return item


async def fetch_window(symbol: str, start: date, end: date) -> tuple[list[dict[str, Any]], bool]:
    """(articles, whether older ones may have been cut off) of the days `start` to `end` of Finnhub's clock."""
    answer = await finnhub_client.fetch_json(NEWS_PATH, {"symbol": symbol, "from": start.isoformat(), "to": end.isoformat()})
    if not isinstance(answer, list):
        raise UpstreamFetchError("Finnhub company-news: the answer is not a list")
    if len(answer) > CAP:
        raise UpstreamFetchError(f"Finnhub company-news: {len(answer)} articles in one answer, the known cap is {CAP}")
    items = {i["id"]: i for i in (parse_item(raw, symbol) for raw in answer)}
    after = end + timedelta(days=1)                            # `to` includes the midnight that ends the day
    strange = [i for i in items.values() if not start <= _clock_day(i) <= after]
    if strange:
        raise UpstreamFetchError(f"Finnhub company-news: {len(strange)} articles outside the days asked for")
    return [i for i in items.values() if _clock_day(i) <= end], len(answer) >= CAP_SUSPECT


def _clock_day(item: dict[str, Any]) -> date:
    return datetime.fromtimestamp(item["published_stamp"], timezone.utc).date()


# ---------- download ----------
def earliest_day() -> date:
    return _now().date() - timedelta(days=HISTORY_DAYS - 1)


def _is_settled(news_day: date, obtained_at: int) -> bool:
    ended = datetime.combine(news_day + timedelta(days=1), time(), timezone.utc)
    return datetime.fromtimestamp(obtained_at, timezone.utc) >= ended + SETTLE


def due_days(symbol: str, start: Optional[date] = None, end: Optional[date] = None, recheck: bool = False) -> list[date]:
    """Days that are over and were never read, or only before late articles had arrived. `recheck`: all of them."""
    first = max(start or earliest_day(), earliest_day())
    last = min(end or date.max, _now().date() - timedelta(days=1))
    done: set[str] = set()
    if not recheck and _path().exists():
        with _db() as db:
            done = {r["news_day"] for r in db.execute(
                "SELECT news_day, max(obtained_at) AS at FROM day WHERE symbol = ? GROUP BY 1", (symbol,))
                if _is_settled(date.fromisoformat(r["news_day"]), r["at"])}
    days = (first + timedelta(days=n) for n in range((last - first).days + 1))
    return [d for d in days if d.isoformat() not in done]


def _save(symbol: str, start: date, end: date, items: list[dict[str, Any]], capped: bool) -> int:
    """Store one window whole. Returns the number of new or changed articles."""
    now, changed = _now(), 0
    today, at = now.astimezone(_TAIPEI).date().isoformat(), int(now.timestamp())
    with _db(write=True) as db:
        known: dict[int, sqlite3.Row] = {}
        for row in db.execute("SELECT * FROM article WHERE symbol = ? AND id IN (SELECT id FROM article WHERE symbol = ? "
                              "AND news_day BETWEEN ? AND ?) ORDER BY obtained_date",
                              (symbol, symbol, start.isoformat(), end.isoformat())):
            known[row["id"]] = row
        for item in items:
            old = known.get(item["id"]) or db.execute(
                "SELECT * FROM article WHERE symbol = ? AND id = ? ORDER BY obtained_date DESC LIMIT 1", (symbol, item["id"])).fetchone()
            if old and all((_text(old[f]) if f in _TEXTS else old[f]) == item[f] for f in _FIELDS):
                continue
            # changed twice on one day: the row of that day is replaced, and stays "first" if it was
            kind = "first" if old is None or (old["obtained_date"] == today and old["change_type"] == "first") else "revised"
            db.execute("INSERT OR REPLACE INTO article VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (symbol, item["id"], today, at, _clock_day(item).isoformat(), kind, *(item[f] for f in _FIELDS)))
            changed += 1
        returned, titles = {i["id"] for i in items}, {i["headline"] for i in items}
        for n in range((end - start).days + 1):
            day = start + timedelta(days=n)
            stamps = [i["published_stamp"] for i in items if _clock_day(i) == day]
            gone = 0 if capped else sum(r["news_day"] == day.isoformat() and r["id"] not in returned
                                        and _text(r["headline"]) not in titles for r in known.values())
            db.execute("INSERT OR REPLACE INTO day VALUES (?,?,?,?,?,?,?,?)",
                       (symbol, day.isoformat(), today, at, len(stamps), int(capped), min(stamps) if capped else None, gone))
    return changed


async def download(symbol: str, start: Optional[date] = None, end: Optional[date] = None, recheck: bool = False,
                   progress: Callable[[str], None] = lambda text: None) -> dict[str, int]:
    """Read every due day of one company, oldest first (they are the next to disappear). Each window is stored at once,
    so an interrupted run goes on where it stopped."""
    if symbol not in scope():
        raise ValueError(f"{symbol} is not in {SCOPE_FILE.name}")
    due = due_days(symbol, start, end, recheck)
    result = {"requests": 0, "days": 0, "capped_days": 0, "changed": 0}
    size, position = 7, 0
    while position < len(due):
        first = last = due[position]
        while (last - first).days + 1 < size and position + (last - first).days + 1 < len(due) \
                and due[position + (last - first).days + 1] == last + timedelta(days=1):
            last += timedelta(days=1)
        width = (last - first).days + 1
        items, full = await fetch_window(symbol, first, last)
        result["requests"] += 1
        if full and width > 1:
            size = max(1, width // 3)
            continue
        result["changed"] += _save(symbol, first, last, items, full)
        result["days"] += width
        result["capped_days"] += full
        position += width
        size = min(MAX_WINDOW_DAYS, max(1, min(width * 3, int(TARGET * width / max(1, len(items))))))
        progress(f"{symbol} {first} – {last}: {len(items)} articles{', CUT OFF at the cap' if full else ''}")
    return result


# ---------- reading ----------
def _iso(moment: datetime) -> str:
    return moment.astimezone(_TAIPEI).replace(tzinfo=None).isoformat(timespec="seconds")


def _article(row: sqlite3.Row, company: Optional[Company]) -> dict[str, Any]:
    published, clock = finnhub_published_at(row["medium"], row["published_stamp"])
    obtained = datetime.fromtimestamp(row["obtained_at"], timezone.utc)
    revised = row["change_type"] == "revised"
    headline, summary = _text(row["headline"]), _text(row["summary"])            # rows stored before 2026-12-30 have them
    available = _iso(max(obtained, published) if revised else published)
    return {
        "symbol": row["symbol"], "article_id": row["id"], "change_type": row["change_type"],
        "headline": headline, "summary": summary or None, "medium": row["medium"], "url": row["url"],
        "mention": mention_of(company, headline, summary),
        "finnhub_datetime": datetime.fromtimestamp(row["published_stamp"], timezone.utc).replace(tzinfo=None).isoformat(),
        "published_at": _iso(published), "clock_basis": clock,
        "available_at": available, "available_date": available[:10],
        "available_basis": "obtained" if revised else "published",
        "is_backfilled": obtained - published > BACKFILL,
        "news_day": row["news_day"], "obtained_date": row["obtained_date"],
    }


def _day(row: sqlite3.Row) -> dict[str, Any]:
    start = row["complete_from"]
    return {
        "symbol": row["symbol"], "news_day": row["news_day"], "article_count": row["article_count"],
        "is_capped": bool(row["is_capped"]),
        "complete_from": start and datetime.fromtimestamp(start, timezone.utc).replace(tzinfo=None).isoformat(),
        "is_settled": _is_settled(date.fromisoformat(row["news_day"]), row["obtained_at"]),
        "not_returned_count": row["not_returned_count"], "obtained_date": row["obtained_date"],
    }


def list_updates() -> dict[str, Any]:
    """Which month of which company brought something new on which day."""
    try:
        with _db() as db:
            rows = [dict(r) for r in db.execute(
                "SELECT DISTINCT symbol, substr(news_day, 1, 7) || '-01' AS news_month, obtained_date FROM day ORDER BY 3, 1, 2")]
    except NotDownloaded:
        rows = []
    have = {r["symbol"] for r in rows}
    return {"count": len(rows), "updates": rows, "companies_in_scope": len(scope()),
            "not_downloaded": [s for s in scope() if s not in have]}


def get_update(symbol: str, news_month: date, obtained_date: date) -> dict[str, Any]:
    key = (symbol, news_month.isoformat()[:7], obtained_date.isoformat())
    with _db() as db:
        days = db.execute("SELECT * FROM day WHERE symbol = ? AND substr(news_day, 1, 7) = ? AND obtained_date = ? ORDER BY news_day", key).fetchall()
        rows = db.execute("SELECT * FROM article WHERE symbol = ? AND substr(news_day, 1, 7) = ? AND obtained_date = ? "
                          "ORDER BY published_stamp, id", key).fetchall()
    if not days:
        raise NoData(f"no update of {symbol} {key[1]} on {obtained_date}")
    company = scope().get(symbol)
    return {"symbol": symbol, "news_month": news_month.replace(day=1).isoformat(), "obtained_date": key[2],
            "count": len(rows), "items": [_article(r, company) for r in rows], "days": [_day(r) for r in days], "source": SOURCE}


def get_news(symbol: str, as_of: date, mention: Optional[str] = None) -> dict[str, Any]:
    """What became public on `as_of` (Taipei). A Taipei day lies in two days of Finnhub's clock."""
    clock_days = [as_of - timedelta(days=1), as_of]
    with _db() as db:
        latest = {}
        for row in db.execute("SELECT * FROM day WHERE symbol = ? AND news_day IN (?, ?) ORDER BY obtained_date",
                              (symbol, *(d.isoformat() for d in clock_days))):
            latest[row["news_day"]] = row
        rows = db.execute(
            "SELECT * FROM article WHERE symbol = ? AND (news_day IN (?, ?) OR obtained_date = ?)",
            (symbol, *(d.isoformat() for d in clock_days), as_of.isoformat())).fetchall()
    missing = [d.isoformat() for d in clock_days if d.isoformat() not in latest]
    if missing:
        raise NotDownloaded(f"Finnhub news of {symbol} is not downloaded for {', '.join(missing)} (days of Finnhub's clock)")
    items = [a for a in (_article(r, scope().get(symbol)) for r in rows) if a["available_date"] == as_of.isoformat()]
    items.sort(key=lambda a: (a["available_at"], a["article_id"]), reverse=True)
    # The Taipei day starts at 16:00 UTC of the day before; the media dated up to 5 hours early start at 11:00.
    opens = datetime.combine(clock_days[0], time(11), timezone.utc).timestamp()
    first, second = (latest[d.isoformat()] for d in clock_days)
    cut = bool(second["is_capped"]) or bool(first["is_capped"] and first["complete_from"] > opens)
    settled = all(_is_settled(date.fromisoformat(r["news_day"]), r["obtained_at"]) for r in latest.values())
    if not items:
        raise NoData(f"no Finnhub news of {symbol} on {as_of} (Taipei)" + ("; the day is incomplete" if cut or not settled else ""))
    kept = [a for a in items if mention is None or a["mention"] in {"headline": ("headline",), "any": ("headline", "summary")}[mention]]
    return {"symbol": symbol, "as_of": as_of.isoformat(), "data_date": as_of.isoformat(), "total": len(items), "count": len(kept),
            "is_cut_off": cut, "is_settled": settled, "items": kept, "source": SOURCE}


def purge() -> int:
    """Delete the whole local store. Returns the bytes freed."""
    files = [p for p in STORE_DIR.glob("news.sqlite3*") if p.is_file()]
    size = sum(p.stat().st_size for p in files)
    for path in files:
        path.unlink()
    if STORE_DIR.is_dir() and not any(STORE_DIR.iterdir()):
        STORE_DIR.rmdir()
    return size
