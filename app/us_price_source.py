"""US daily prices, dividends and splits from Yahoo Finance (through yfinance), for the companies of sec_companies.csv
and the benchmark ETFs.

* **Restricted.** Yahoo's robots.txt is "Disallow: /". The owner of this database agreed (2026-12-27) to use it for their own research
  only: `download()` is run by hand (tools/us_price_update.py), nothing schedules it, CI never calls it, and no price may
  enter the repository, a pull request or a CI log. It reads one symbol at a time and stops when Yahoo refuses.
* **Two halves.** `download()` is the only code that calls Yahoo. The API reads the local store.

What the upstream does, measured 2026-12-27 over 231 symbols:
* `Close` with `auto_adjust=False` is not what was paid: it is divided by every later split. So are the dividends and the
  volume. Yahoo also lists spin-offs as "splits" (IBM 2021), though nobody's share count changed.
* A few adjustments are not in its list of events (ASML 2012, VSH 2010, ASX 2010-2012 and 2018), and one listed event was not
  applied to the prices (MOD 2026). US prices are whole cents since April 2001, which shows whether an undone price is
  right: `rebuild` uses that to choose, and `price_check` says when it could not.
* Some spin-offs are listed as a cash dividend (Rockwell 2001) and some not at all (Aptiv 2026); a few old splits are
  missing (Lowe's 1983). A few dividends have a wrong amount (Eaton 2020) or are missing (Verizon 1997). EVENTS_FILE corrects them. When what was given to the holders has no known value, the return of
  that day is not usable and `return_status` says so: nothing is estimated. `review` lists days that look like more of these.
* One spin-off was applied to the prices but not to the dividends (AT&T 2022). Dividends are parts of a cent at the finest,
  which shows it: `_cash_not_applied`.
* Long stretches without a single trade are filler (HUBB before 1994-10-31): dropped, and named in `excluded_ranges`.
* Delisted companies disappear. A company that is delisted later keeps the history stored here.

Three prices, never to be mixed:
* `open` ... `close`: what was paid on that day. This is the only one that was visible on that day.
* split-adjusted: `close * split_factor`, and total return: `close * total_return_factor`. The factors start at 1 on the
  first day of the history and only grow with events up to the day itself, so a stored row never changes because of a
  later split. A price "as adjusted on day T" is `close * factor / factor(T)` (`get_prices`).

Point in time: the US close is the next morning in Taipei, so a day counts from `pit.us_close_available_date`. A price
that Yahoo corrects later is a new row that counts from the day we obtained it.
"""
from __future__ import annotations

import csv
import json
import math
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterator, Optional
from zoneinfo import ZoneInfo

from . import sec_edgar_source
from .errors import UpstreamFetchError
from .pit import us_close_available_date

SOURCE = "Yahoo Finance (through yfinance), personal research only, not for redistribution"
STORE_DIR = Path(os.environ.get("US_PRICE_DIR") or Path.home() / ".local" / "share" / "twstock_api" / "us_price")
EVENTS_FILE = Path(__file__).with_name("us_price_events.csv")
ETFS = ("SPY", "QQQ", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC", "SMH")
EARLIEST = date(1962, 1, 2)

PAUSE_S = 1.0                   # between two symbols
MAX_FAILURES_IN_A_ROW = 3
SHORT_HISTORY_DAYS = 60         # fewer days than this: upstream has dropped the history (a delisted company)
PLACEHOLDER_DAYS = 20           # so many days in a row without volume and with one price: filler, not a market
CENTS_SINCE = date(2001, 4, 10)  # all US exchanges quote in cents from 2001-04-09
CENTS_ROWS = 250                # rows used to decide on an adjustment
CASH_ROWS = 800                 # rows before a spin-off whose dividends show whether it was applied to them
CENTS_MIN_ROWS = 20
CENTS_SHARE = 0.85              # cheap stocks do trade at fractions of a cent on up to 6% of their days
FIT_RANGE = (1.01, 1.35)
PRICE_TOLERANCE = 1e-4
VOLUME_TOLERANCE = 1e-3

_NEW_YORK = ZoneInfo("America/New_York")
_TAIPEI = timezone(timedelta(hours=8))


class NoData(LookupError):
    """Nothing to answer with (HTTP 404)."""


class NotDownloaded(LookupError):
    """The symbol is not in the local store (HTTP 503)."""


class YahooRefused(UpstreamFetchError):
    """Yahoo limits or blocks this machine: stop, do not retry and do not work around it."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def taipei_today() -> date:
    return _now().astimezone(_TAIPEI).date()


def symbols() -> list[str]:
    return list(dict.fromkeys(row.ticker for row in sec_edgar_source.scope().values())) + list(ETFS)


# ---------- events ----------
@dataclass(frozen=True)
class Event:
    ex_date: date
    kind: str                       # share_split, stock_dividend, spin_off, recapitalization, different_security, unclassified,
                                    # special_dividend, doubtful_dividend (upstream's cash is wrong and the right amount is not known),
                                    # corrected_dividend (upstream's cash is wrong or missing: `dividend` replaces it), share_issue
    share_ratio: Optional[float]    # new shares for one old share; None: not known, or not a plain exchange
    price_ratio: Optional[str] = None   # only for events Yahoo does not list: a number, "fit", or "unadjusted" (nor applied: share_ratio)
    dividend: Optional[float] = None    # corrected_dividend: dollars per share as paid on that day, from a filing or the company


@lru_cache(maxsize=2)
def _read_events(path: Path, _mtime: float) -> dict[str, dict[date, Event]]:
    out: dict[str, dict[date, Event]] = {}
    with open(path, encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            day = date.fromisoformat(row["ex_date"])
            out.setdefault(row["symbol"], {})[day] = Event(
                day, row["kind"], float(row["share_ratio"]) if row["share_ratio"] else None, row["price_ratio"] or None,
                float(row["dividend"]) if row["dividend"] else None)
    return out


def known_events(symbol: str) -> dict[date, Event]:
    return _read_events(EVENTS_FILE, EVENTS_FILE.stat().st_mtime).get(symbol, {})


def _is_plain_split(ratio: float) -> bool:
    """3-for-2, 4-for-1, 1-for-10 ...: a split of the shares unless EVENTS_FILE says otherwise."""
    if ratio < 1:
        return abs(1 / ratio - round(1 / ratio)) < 1e-3
    return ratio >= 1.2 and any(abs(ratio * k - round(ratio * k)) < 1e-3 for k in (1, 2, 3, 4, 5))


def classify(symbol: str, ex_date: date, ratio: float) -> Event:
    known = known_events(symbol).get(ex_date)
    if known:                       # an ordinary stock dividend: the file has no ratio, the listed one is right
        return replace(known, share_ratio=ratio) if known.kind == "stock_dividend" and known.share_ratio is None else known
    return Event(ex_date, "share_split", ratio) if _is_plain_split(ratio) else Event(ex_date, "unclassified", None)


# ---------- from Yahoo's numbers to what was paid ----------
def drop_placeholders(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[list[str]]]:
    """Without the stretches of PLACEHOLDER_DAYS or more in which nothing traded, and [first, last] day of each stretch.
    Events inside a stretch count on the next day; before the first real day they do not matter."""
    kept, ranges, cash, split, i = [], [], 0.0, 1.0, 0
    while i < len(rows):
        end = i
        while end < len(rows) and rows[end]["volume"] == 0 and rows[end]["high"] == rows[end]["low"]:
            end += 1
        if end - i >= PLACEHOLDER_DAYS:
            ranges.append([rows[i]["day"].isoformat(), rows[end - 1]["day"].isoformat()])
            if kept:
                for r in rows[i:end]:
                    cash, split = cash + r["dividend"], split * (r["split"] or 1.0)
            i = end
            continue
        for r in rows[i:max(end, i + 1)]:
            ratio = (r["split"] or 1.0) * split
            kept.append({**r, "dividend": r["dividend"] + cash, "split": ratio if ratio != 1 else 0.0})
            cash, split = 0.0, 1.0
        i = max(end, i + 1)
    return kept, ranges


def parse_history(frame: Any, symbol: str) -> tuple[list[dict[str, Any]], list[str]]:
    """(rows with Yahoo's own numbers, days without a complete price) of a yfinance history, oldest first."""
    needed = {"Open", "High", "Low", "Close", "Volume", "Dividends", "Stock Splits"}
    if not needed <= set(frame.columns):
        raise UpstreamFetchError(f"Yahoo {symbol}: columns are missing: {sorted(needed - set(frame.columns))}")
    gains = frame["Capital Gains"].tolist() if "Capital Gains" in frame.columns else [0.0] * len(frame)
    now = _now().astimezone(_NEW_YORK)
    rows, incomplete, last, late_cash, late_split = [], [], None, 0.0, 1.0
    for stamp, o, h, l, c, v, cash, split, gain in zip(
            frame.index, *(frame[k].tolist() for k in ("Open", "High", "Low", "Close", "Volume", "Dividends", "Stock Splits")), gains):
        day = stamp.date()
        if last is not None and day <= last:
            raise UpstreamFetchError(f"Yahoo {symbol}: days are not in order at {day}")
        last = day
        if day > now.date() or (day == now.date() and now.time() < time(18)):
            continue                                    # the day is not over
        if any(x is None or math.isnan(x) for x in (o, h, l, c, v)):
            incomplete.append(day.isoformat())
            if rows:                                    # its events count on the next day that has a price
                late_cash += 0.0 if not cash or math.isnan(cash) else cash
                late_split *= 1.0 if not split or math.isnan(split) else split
            continue
        if min(o, h, l, c) <= 0 or v < 0 or h < l:
            raise UpstreamFetchError(f"Yahoo {symbol}: impossible price or volume on {day}")
        ratio = (split or 1.0) * late_split
        rows.append({"day": day, "open": o, "high": h, "low": l, "close": c, "volume": v,
                     "dividend": (cash or 0.0) + (0.0 if not gain or math.isnan(gain) else gain) + late_cash,
                     "split": ratio if ratio != 1 else 0.0})
        late_cash, late_split = 0.0, 1.0
    if not rows:
        raise UpstreamFetchError(f"Yahoo {symbol}: no complete day")
    return rows, incomplete


def _cents_share(closes: list[float], ratio: float) -> float:
    """How many of the undone prices are whole cents. 12% are by chance."""
    good = 0
    for close in closes:
        cents = close * ratio * 100
        good += abs(cents - round(cents)) < max(0.06, cents * 1.5e-6)
    return good / len(closes)


def _fit(closes: list[float], base: float) -> Optional[float]:
    """The ratio in FIT_RANGE that turns the prices into whole cents, or None."""
    import numpy as np

    values, best = np.array(closes) * base * 100, (0.0, None)
    for ratios in np.array_split(np.linspace(*FIT_RANGE, 340_001), 200):
        cents = values[None, :] * ratios[:, None]
        share = (np.abs(cents - np.round(cents)) < np.maximum(0.06, cents * 1.5e-6)).mean(axis=1)
        top = share.max()
        if top > best[0]:
            best = (float(top), float(np.median(ratios[share == top])))
    return best[1] if best[0] >= CENTS_SHARE else None


def _is_plain_cash(amount: float) -> bool:
    """A multiple of a quarter of a cent, as dividends are."""
    return abs(amount * 400 - round(amount * 400)) < 0.02


def _cash_not_applied(dividends: list[float], undo: float, ratio: float) -> bool:
    """Whether upstream left these dividends, all before a spin-off, as they were paid: undone with its ratio they are odd
    amounts, without it they are plain."""
    paid = [d * undo for d in dividends if d]
    return len(paid) >= 3 and all(_is_plain_cash(d) for d in paid) and not any(_is_plain_cash(d * ratio) for d in paid)


def rebuild(symbol: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What was paid each day, and the factors. `price_check` of a row:
    cents           undone prices since 2001 are whole cents
    not_testable    before 2001, or too few days: Yahoo's list of events is taken as it is
    failed          they are not whole cents: an adjustment is unknown, do not use the level of these prices"""
    listed = {r["day"]: r["split"] for r in rows if r["split"]}
    first = rows[0]["day"]
    events = {day: classify(symbol, day, ratio) for day, ratio in listed.items()}
    known = {day: e for day, e in known_events(symbol).items() if first < day <= rows[-1]["day"]}
    events |= {day: e for day, e in known.items() if e.price_ratio}
    ratios: dict[date, float] = {}
    undo, checks = [1.0] * len(rows), ["not_testable"] * len(rows)
    total, end = 1.0, len(rows)
    undo_cash, total_cash = [1.0] * len(rows), 1.0
    borders = sorted((d for d in events if d > first), reverse=True)
    index = {r["day"]: i for i, r in enumerate(rows)}

    def sample(stop: int, start: int) -> list[float]:
        closes = [r["close"] for r in rows[start:stop] if r["day"] >= CENTS_SINCE]
        return closes[::-(-len(closes) // CENTS_ROWS) or 1]         # spread over the whole part

    for n, day in enumerate([None, *borders]):
        # the part before `day`, back to the next older event
        if day is not None:
            end = index.get(day) if day in index else next(i for i, r in enumerate(rows) if r["day"] > day)
        start = 0
        if n < len(borders):
            older = borders[n]
            start = index.get(older) if older in index else next(i for i, r in enumerate(rows) if r["day"] > older)
        closes = sample(end, start)
        testable = len(closes) >= CENTS_MIN_ROWS
        if day is not None:
            event = events[day]
            if day in listed:
                ratios[day] = listed[day]
                # an event that Yahoo lists but has not applied to the prices
                skipped = testable and _cents_share(closes, total * listed[day]) < CENTS_SHARE <= _cents_share(closes, total)
                applied = 1.0 if skipped else listed[day]
                total *= applied
                cash = [r["dividend"] for r in rows[max(start, end - CASH_ROWS):end]]
                if event.kind != "spin_off" or not _cash_not_applied(cash, total_cash, applied):
                    total_cash *= applied
            elif event.price_ratio == "unadjusted":
                ratios[day] = event.share_ratio or 1.0      # the prices before it are what was paid
            else:
                ratio = _fit(closes, total) if event.price_ratio == "fit" and testable else \
                    None if event.price_ratio == "fit" else float(event.price_ratio)
                ratios[day] = ratio or 1.0
                total *= ratio or 1.0
                total_cash *= ratio or 1.0
        check = "not_testable" if not testable else "cents" if _cents_share(closes, total) >= CENTS_SHARE else "failed"
        for i in range(start, end):
            undo_cash[i] = total_cash
            undo[i], checks[i] = total, check if check == "failed" or rows[i]["day"] >= CENTS_SINCE else "not_testable"

    # events without a price ratio: what was given stands in the dividends, or its value is not known
    events |= {day: e for day, e in known.items() if day not in events and e.kind in ("spin_off", "special_dividend", "doubtful_dividend", "corrected_dividend")}
    out, split_factor, return_factor, before = [], 1.0, 1.0, None
    for i, r in enumerate(rows):
        f, day = undo[i], r["day"]
        event, ratio = events.get(day), ratios.get(day, 1.0)
        if day in listed and day == first:
            ratio = 1.0                                 # before the history starts
        dividend = event.dividend if event and event.dividend is not None else r["dividend"] * undo_cash[i]
        split_factor *= ratio
        status = "ok"
        if before and event:
            if event.kind == "doubtful_dividend":
                status = "dividend_doubtful"
            elif event.kind == "spin_off" and ratio == 1 and not dividend:
                status = "value_missing"
            elif event.kind == "unclassified":
                status = "unclassified"
        if before:
            previous = before / ratio                   # yesterday's price for what one share is today
            cash = 0.0 if status == "dividend_doubtful" else dividend
            if event and ratio != 1:
                if event.kind == "spin_off" and abs(ratio - (event.share_ratio or 0)) > 1e-6:
                    cash = 0.0                          # Yahoo sometimes gives the spin-off twice: as a ratio and as cash
                elif ratio < 1:
                    cash = dividend / ratio             # paid for each share held before the consolidation
            if cash >= previous:
                raise UpstreamFetchError(f"Yahoo {symbol}: the dividend of {day} is larger than the price")
            return_factor *= ratio / (1 - cash / previous)
        out.append({"trade_date": day.isoformat(), **{k: round(r[k] * f, 4) for k in ("open", "high", "low", "close")},
                    "volume": round(r["volume"] / f), "dividend": round(dividend, 6) if dividend else None,
                    "split_ratio": ratio if ratio != 1 else None, "event_kind": event.kind if event and day != first else None,
                    "share_ratio": event.share_ratio if event and day != first else None,
                    "split_factor": split_factor, "total_return_factor": return_factor, "return_status": status, "price_check": checks[i]})
        before = r["close"] * f
    return out


# ---------- store ----------
_SCHEMA = """
CREATE TABLE IF NOT EXISTS bar (
    symbol TEXT, trade_date TEXT, obtained_date TEXT, change_type TEXT, open REAL, high REAL, low REAL, close REAL,
    volume INTEGER, dividend REAL, split_ratio REAL, event_kind TEXT, share_ratio REAL, split_factor REAL,
    total_return_factor REAL, return_status TEXT, price_check TEXT, PRIMARY KEY (symbol, trade_date, obtained_date)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS bar_update ON bar (symbol, obtained_date);
CREATE TABLE IF NOT EXISTS run (
    symbol TEXT, obtained_date TEXT, obtained_at INTEGER, name TEXT, instrument_type TEXT, exchange TEXT, first_date TEXT,
    last_date TEXT, day_count INTEGER, incomplete_days TEXT, price_check_failed_days INTEGER, unclassified_events TEXT,
    status TEXT, excluded_ranges TEXT, PRIMARY KEY (symbol, obtained_date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS basis (
    symbol TEXT, basis_date TEXT, obtained_date TEXT, change_type TEXT, content TEXT,
    PRIMARY KEY (symbol, basis_date, obtained_date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS valuation (
    symbol TEXT, trade_date TEXT, obtained_date TEXT, change_type TEXT, basis_date TEXT, report_frequency TEXT, fx_date TEXT, fx_rate REAL, shares REAL, shares_source TEXT, market_cap REAL,
    pe_ttm REAL, pb REAL, ps_ttm REAL, market_cap_status TEXT, pe_status TEXT, pb_status TEXT, ps_status TEXT,
    PRIMARY KEY (symbol, trade_date, obtained_date)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS valuation_update ON valuation (symbol, obtained_date);
"""
BAR_COLUMNS = ("open", "high", "low", "close", "volume", "dividend", "split_ratio", "event_kind", "share_ratio",
               "split_factor", "total_return_factor", "return_status", "price_check")


def store_path() -> Path:
    return STORE_DIR / "prices.sqlite3"


@contextmanager
def store(write: bool = False) -> Iterator[sqlite3.Connection]:
    path = store_path()
    if not write and not path.exists():
        raise NotDownloaded("no US prices on this machine; run tools/us_price_update.py download")
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=60)
    db.row_factory = sqlite3.Row
    try:
        if write:
            db.executescript(_SCHEMA)
        with db:
            yield db
    finally:
        db.close()


def latest_rows(db: sqlite3.Connection, table: str, key: str, symbol: str) -> dict[str, dict[str, Any]]:
    """The newest version of every row of a symbol, in the order of `key`."""
    out: dict[str, dict[str, Any]] = {}
    for row in db.execute(f"SELECT * FROM {table} WHERE symbol = ? ORDER BY {key}, obtained_date", (symbol,)):
        out[row[key]] = dict(row)
    return out


def _close_to(a: Optional[float], b: Optional[float], tolerance: float) -> bool:
    if a is None or b is None:
        return a is b
    return abs(a - b) <= tolerance * max(abs(a), abs(b))


def _same_bar(old: dict[str, Any], new: dict[str, Any]) -> bool:
    return (all(_close_to(old[k], new[k], PRICE_TOLERANCE) for k in ("open", "high", "low", "close", "split_ratio",
                                                                     "split_factor", "total_return_factor"))
            and _close_to(old["dividend"], new["dividend"], 0.01) and old["event_kind"] == new["event_kind"]
            and old["return_status"] == new["return_status"]
            and _close_to(old["share_ratio"], new["share_ratio"], 1e-6)
            and (old["price_check"] == "failed") == (new["price_check"] == "failed")      # the rest only depends on the number of days
            and (abs(old["volume"] - new["volume"]) <= 100 or _close_to(old["volume"], new["volume"], VOLUME_TOLERANCE)))


def save(symbol: str, bars: list[dict[str, Any]], incomplete: list[str], meta: dict[str, Any],
         excluded: list[list[str]] | None = None) -> int:
    """Store what is new or different. Returns the number of rows."""
    now = _now()
    today = now.astimezone(_TAIPEI).date().isoformat()
    with store(write=True) as db:
        known = latest_rows(db, "bar", "trade_date", symbol)
        # Yahoo rounds what it adjusts, so the factors of a later download differ in the last digits: new days go on
        # from the stored factors.
        common = next((b for b in reversed(bars) if b["trade_date"] in known), None)
        scale = {k: known[common["trade_date"]][k] / common[k] if common else 1.0 for k in ("split_factor", "total_return_factor")}
        if any(abs(x - 1) > PRICE_TOLERANCE for x in scale.values()):
            scale = dict.fromkeys(scale, 1.0)           # an event was added or corrected: later factors are new versions
        rows = []
        for bar in bars:
            bar = {**bar, **{k: bar[k] * scale[k] for k in scale}}
            old = known.get(bar["trade_date"])
            if old and _same_bar(old, bar):
                continue
            kind = "first" if old is None or (old["obtained_date"] == today and old["change_type"] == "first") else "revised"
            rows.append((symbol, bar["trade_date"], today, kind, *(bar[k] for k in BAR_COLUMNS)))
        db.executemany(f"INSERT OR REPLACE INTO bar VALUES ({','.join('?' * 17)})", rows)
        days = sorted({*known, *(b["trade_date"] for b in bars)})
        failed = sum(b["price_check"] == "failed" for b in bars)
        unknown = [b["trade_date"] for b in bars if b["event_kind"] == "unclassified"]
        db.execute(f"INSERT OR REPLACE INTO run VALUES ({','.join('?' * 14)})",
                   (symbol, today, int(now.timestamp()), meta.get("name"), meta.get("instrument_type"), meta.get("exchange"),
                    days[0], days[-1], len(days), json.dumps(incomplete), failed, json.dumps(unknown),
                    "short_history" if len(days) < SHORT_HISTORY_DAYS else "ok", json.dumps(excluded or [])))
    return len(rows)


# ---------- download ----------
def _block_path() -> Path:
    return STORE_DIR / "blocked.json"


def block_status() -> Optional[dict[str, Any]]:
    try:
        return json.loads(_block_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def clear_block() -> None:
    _block_path().unlink(missing_ok=True)


def _refused(symbol: str, reason: str) -> YahooRefused:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    _block_path().write_text(json.dumps({"at": _now().isoformat(timespec="seconds"), "symbol": symbol, "reason": reason}), encoding="utf-8")
    return YahooRefused(f"Yahoo refused ({reason}) at {symbol}. Nothing more is asked for. A person decides whether to go on: "
                        "tools/us_price_update.py clear-block")


def _fetch(symbol: str) -> tuple[Any, dict[str, Any]]:
    import yfinance

    folder = STORE_DIR / "yfinance_cache"
    folder.mkdir(parents=True, exist_ok=True)
    yfinance.set_tz_cache_location(str(folder))
    ticker = yfinance.Ticker(symbol)
    frame = ticker.history(period="max", interval="1d", auto_adjust=False, actions=True, repair=False, timeout=30, raise_errors=True)
    return frame, ticker.history_metadata or {}


def download(symbol: str) -> int:
    """Read the whole history of one symbol (it is one request, and shows what Yahoo corrected). Returns new or changed rows."""
    if symbol not in symbols():
        raise ValueError(f"{symbol} is not in the list")
    if block_status():
        raise YahooRefused(f"Yahoo refused earlier: {block_status()}. See tools/us_price_update.py clear-block")
    try:
        frame, meta = _fetch(symbol)
    except Exception as exc:  # noqa: BLE001 - yfinance raises many kinds
        text = f"{type(exc).__name__}: {exc}"
        if type(exc).__name__ == "YFRateLimitError" or any(x in text for x in ("401", "403", "429", "Too Many Requests", "Unauthorized", "Forbidden")):
            raise _refused(symbol, type(exc).__name__) from exc
        raise UpstreamFetchError(f"Yahoo {symbol}: {type(exc).__name__}") from exc
    if meta.get("currency") != "USD" or meta.get("symbol", symbol) != symbol:
        raise UpstreamFetchError(f"Yahoo {symbol}: this is not the US listing in dollars")
    rows, incomplete = parse_history(frame, symbol)
    rows, excluded = drop_placeholders(rows)
    if not rows:
        raise UpstreamFetchError(f"Yahoo {symbol}: no day with a trade")
    incomplete = [d for d in incomplete if not any(a <= d <= b for a, b in excluded)]
    return save(symbol, rebuild(symbol, rows), incomplete,
                {"name": meta.get("longName") or meta.get("shortName"), "instrument_type": meta.get("instrumentType"),
                 "exchange": meta.get("fullExchangeName") or meta.get("exchangeName")}, excluded)


def download_all(wanted: list[str], sleep: Callable[[float], None], progress: Callable[[str], None] = lambda text: None) -> dict[str, Any]:
    """One symbol after the other. Stops at once when Yahoo refuses, and after MAX_FAILURES_IN_A_ROW other failures."""
    result: dict[str, Any] = {"changed": 0, "failed": []}
    in_a_row = 0
    for n, symbol in enumerate(wanted):
        if n:
            sleep(PAUSE_S)
        try:
            changed = download(symbol)
        except YahooRefused:
            raise
        except UpstreamFetchError as exc:
            result["failed"].append(symbol)
            in_a_row += 1
            progress(f"{symbol}: FAILED {exc}")
            if in_a_row >= MAX_FAILURES_IN_A_ROW:
                raise _refused(symbol, f"{in_a_row} failures in a row") from exc
            continue
        in_a_row = 0
        result["changed"] += changed
        progress(f"{symbol}: {changed} new or changed days")
    return result


# ---------- reading ----------
def bar_available(row: Any) -> tuple[str, str]:
    """(Taipei date from which the row counts, why)."""
    normal = us_close_available_date(date.fromisoformat(row["trade_date"])).isoformat()
    if row["change_type"] == "revised":
        return max(normal, row["obtained_date"]), "obtained"
    return normal, "us_close"


def _bar(row: Any) -> dict[str, Any]:
    available, basis = bar_available(row)
    return {**{k: row[k] for k in ("symbol", "trade_date", *BAR_COLUMNS, "change_type", "obtained_date")},
            "available_date": available, "available_basis": basis}


def coverage(row: Any) -> dict[str, Any]:
    out = {k: row[k] for k in ("symbol", "obtained_date", "name", "instrument_type", "exchange", "first_date", "last_date",
                               "day_count", "price_check_failed_days", "status")}
    return {**out, "incomplete_days": json.loads(row["incomplete_days"]),
            "excluded_ranges": [{"first_date": a, "last_date": b} for a, b in json.loads(row["excluded_ranges"])], "unclassified_events": json.loads(row["unclassified_events"])}


def list_updates() -> dict[str, Any]:
    """Every (symbol, day on which something was obtained). Never reads upstream."""
    try:
        with store() as db:
            rows = [dict(r) for r in db.execute("SELECT symbol, obtained_date FROM run ORDER BY 2, 1")]
    except NotDownloaded:
        rows = []
    have = {r["symbol"] for r in rows}
    return {"count": len(rows), "updates": rows, "symbols_in_scope": len(symbols()),
            "not_downloaded": [s for s in symbols() if s not in have]}


def _run(db: sqlite3.Connection, symbol: str, obtained_date: date) -> Any:
    row = db.execute("SELECT * FROM run WHERE symbol = ? AND obtained_date = ?", (symbol, obtained_date.isoformat())).fetchone()
    if row is None:
        raise NoData(f"nothing was obtained for {symbol} on {obtained_date}")
    return row


def get_update(symbol: str, obtained_date: date) -> dict[str, Any]:
    with store() as db:
        run = _run(db, symbol, obtained_date)
        rows = db.execute("SELECT * FROM bar WHERE symbol = ? AND obtained_date = ? ORDER BY trade_date", (symbol, obtained_date.isoformat())).fetchall()
    return {"symbol": symbol, "obtained_date": obtained_date.isoformat(), "count": len(rows), "coverage": [coverage(run)],
            "items": [_bar(r) for r in rows], "source": SOURCE}


def known_bars(db: sqlite3.Connection, symbol: str, as_of: date) -> list[dict[str, Any]]:
    """For each day the newest version that was available on `as_of`, oldest first."""
    out: dict[str, dict[str, Any]] = {}
    for row in db.execute("SELECT * FROM bar WHERE symbol = ? AND trade_date < ? ORDER BY trade_date, obtained_date", (symbol, as_of.isoformat())):
        bar = _bar(row)
        if bar["available_date"] <= as_of.isoformat():
            out[bar["trade_date"]] = bar
    return list(out.values())


def newest_run(db: sqlite3.Connection, symbol: str) -> Any:
    row = db.execute("SELECT * FROM run WHERE symbol = ? ORDER BY obtained_date DESC LIMIT 1", (symbol,)).fetchone()
    if row is None:
        raise NotDownloaded(f"{symbol} has not been downloaded (tools/us_price_update.py)")
    return row


REVIEWED_UNTIL = date(2026, 12, 24)     # falls up to here were screened by hand against 10-K texts (2026-12-28)
FALL, GAP = -0.10, -0.08                # against the median of all symbols; the gap is from the last close to the open
CASH_SHARE = 0.08
CASH_LATE = 115                         # days after the last quarterly dividend


def review(since: Optional[date] = None) -> list[dict[str, Any]]:
    """Days that look like an event nobody has classified. A person looks them up and adds a row to EVENTS_FILE, or moves REVIEWED_UNTIL.
    fall            after `since`: the price opened far lower, more than the market, and stayed: a spin-off or split that upstream
                    does not list looks like this, and so does bad news. A spin-off worth less than about 10% is not found.
    distribution    any day: cash worth 8% of the price or more, or cash that did not move the price: may be a spin-off or an error
    cash_late       after `since`: a company that paid every quarter has not paid for CASH_LATE days (`size`: days so far, or until
                    the next one). Upstream leaves out some dividends (Eaton 2018), and companies do suspend them."""
    from collections import deque
    from statistics import median

    since = since or REVIEWED_UNTIL
    out, falls, moves = [], [], {}
    with store() as db:
        for symbol in symbols():
            before, volumes, usual = None, deque(maxlen=5), deque(maxlen=8)
            paid: deque[date] = deque(maxlen=5)
            bars = latest_rows(db, "bar", "trade_date", symbol)
            newest = bars[max(bars)] if bars else None
            for day, bar in bars.items():
                volumes.append(bar["volume"])
                if before:
                    previous = before["close"] * before["split_factor"] / bar["split_factor"]
                    move = bar["close"] / previous - 1
                    if day > since.isoformat():
                        moves.setdefault(day, []).append(move)
                        if not bar["event_kind"] and not bar["dividend"] and bar["volume"] < 10 * median(volumes):
                            falls.append((symbol, day, move, bar["open"] / previous - 1))
                    if bar["dividend"]:
                        share = bar["dividend"] / previous
                        still = share >= 0.035 and share > 3 * median(usual or [0]) and move > 0
                        if not bar["event_kind"] and (share >= CASH_SHARE or still):
                            out.append({"symbol": symbol, "trade_date": day, "reason": "distribution", "size": round(share, 3)})
                        usual.append(share)
                quarterly = len(paid) == 5 and 330 <= (paid[-1] - paid[0]).days <= 400
                regular = bool(bar["dividend"]) and bar["event_kind"] in (None, "corrected_dividend")
                wait = (date.fromisoformat(day) - paid[-1]).days if quarterly else 0
                if wait > CASH_LATE and (regular or bar is newest) and day > since.isoformat():
                    out.append({"symbol": symbol, "trade_date": day, "reason": "cash_late", "size": wait})
                if regular:
                    paid.append(date.fromisoformat(day))
                before = bar
    for symbol, day, move, gap in falls:
        market = median(moves[day])
        if move - market <= FALL and gap - market <= GAP:
            out.append({"symbol": symbol, "trade_date": day, "reason": "fall", "size": round(move, 3)})
    return sorted(out, key=lambda x: (x["trade_date"], x["symbol"]))


def get_prices(symbol: str, as_of: date, days: int = 30) -> dict[str, Any]:
    """The last `days` trading days that were available on `as_of`, adjusted as an observer on `as_of` would have."""
    with store() as db:
        run = newest_run(db, symbol)
        bars = known_bars(db, symbol, as_of)
    if not bars:
        raise NoData(f"no price of {symbol} was available on {as_of}; the history starts on {run['first_date']}")
    last = bars[-1]
    items = [{**b, "split_adjusted_close": round(b["close"] * b["split_factor"] / last["split_factor"], 6),
              "total_return_close": round(b["close"] * b["total_return_factor"] / last["total_return_factor"], 6)} for b in bars[-days:]]
    return {"symbol": symbol, "as_of": as_of.isoformat(), "data_date": last["trade_date"], "count": len(items),
            "coverage": coverage(run), "items": items[::-1], "source": SOURCE}
