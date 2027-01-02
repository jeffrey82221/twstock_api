"""US daily prices that include companies which no longer trade, and the members of the S&P 500 since 1996.

For research without survivorship bias. It stands beside `us_price_source` (Yahoo, 231 symbols) and changes nothing there. The files
come from `us_history_files` (licences are named there); `build()` turns them into a local store, the API only reads it.

**A symbol is not a company.** Facebook traded as FB and META; COHR, IR and CZR belonged to one company and then to another.
Every price therefore has a `security_id` (one company's shares, across changes of symbol) and the `symbol` it had on that day.
`us_history_renames.csv` lists the changes.

What the price file does, measured 2026-12-31 against 231 symbols of `us_price_source` and across the whole market:
* `close` is what was paid on that day, not adjusted.
* On four days since 2018 most closes are those of the day before (`STALE`: found in the file itself, because on a normal day
  under 4% of all closes repeat). `price_check` marks the rows. Eight trading days are missing altogether.
* Part of the file was filled in later, under the symbols of that later time: on 2018-11-02 the row IR is Gardner Denver
  and Trane, then IR, is under TT. `_company_rows` follows the price of the company instead of trusting the symbol.
* A new symbol often starts a few days late, and some companies start only in 2018. Those days are missing, not filled.

What the split and dividend tables do:
* The day of a split is often the record or the announcement day. A split counts on the day the price shows it, and one that no price
  confirms is not used (`rejected_splits`). A few are missing or wrong: `us_history_events.csv`.
* Spin-offs are not listed. That file names those we know; their value is not known here and is not estimated (`value_missing`).
* About 2% of the dividends are missing, a few are listed twice, on the day they were declared, on a day without trading, or per share of
  the other side of a split. `dividend` is what we use, `dividend_listed` what the file says and `dividend_basis` why they differ
  (`settle_dividends`). Where `us_price_source` has the company its dividends decide; they are only on this machine, so a build
  without them corrects less. Every other dividend is `listed`: nobody has checked it.
* Where a regular payer that cannot be checked skips up to three payments and goes on, the expected days are marked `dividend_gap`;
  nothing is filled in.

Point in time: as `us_price_source`: a trading day counts from the next day in Taipei. Membership counts from the day it takes effect.
"""
from __future__ import annotations

import csv
import json
import math
import sqlite3
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from operator import mul
from pathlib import Path
from statistics import median
from typing import Any, Callable, Iterable, Iterator, Optional

from . import us_history_files as files, us_price_source
from .pit import us_close_available_date

SOURCE = ("DoltHub post-no-preference/stocks (CC BY-SA 4.0), prices through the copy siddharthmb/stocks-ohlcv on Hugging Face; "
          "index members: github.com/fja05680/sp500 (MIT)")
RENAMES_FILE = Path(__file__).with_name("us_history_renames.csv")
EVENTS_FILE = Path(__file__).with_name("us_history_events.csv")
ENDINGS_FILE = Path(__file__).with_name("us_history_endings.csv")
LOAD_SINCE = date(2018, 1, 1)
END_STATUSES = ("trading", "acquired", "bankruptcy", "symbol_changed", "ended_unknown", "removed")
GAP_DAYS = 30                   # trading days without a price: what comes after is another security unless a rename joins them
MIN_ROWS = 21                   # a shorter part is a leftover of the days filled in later
STALE_SHARE = 0.08              # of the closes of `LIQUID` symbols equal to the day before: the file repeats the old closes
LIQUID = 200_000                # shares on that day; thinly traded ones often close where they were
JUMP = 1.67                     # from one close to the next open; more needs a split, or is another company
SPLIT_FIT, WIDE_FIT = 0.12, 0.40        # how near the price move must be to the ratio; wide for 1-for-8 and beyond
SPLIT_BEFORE, SPLIT_AFTER = 3, 28       # trading days around the listed day in which the price may show the split
EVENT_KINDS = ("share_split", "spin_off", "different_security")          # of two on one day the later in this list is kept: it makes the return unusable
SPLIT_LEAD = 42                 # the same after the listed day in calendar days, for a split listed before the first price
FILLED_LATER = ("2018-11-02", "2018-11-05", "2019-06-13", "2022-08-15")
FILLED_UNTIL = "2018-09-07"     # before this day a symbol may be one the company took only later
NEAR = 10                       # calendar days: two entries that close are one event; prices that close are of the holder of the symbol
TWICE = 12                      # calendar days: the same amount again so soon is the same dividend
SAME_CASH = 0.01                # amounts that differ less are equal
ROUNDED, ROUNDED_SHARE = 0.0005 + 1e-9, 0.02        # the other source has 0.038 for 0.0375: the file is right
BASIS_DAYS = 60                 # calendar days around a split in which a dividend may be listed per share of the other side
BASIS_RATIO = 1.4               # a smaller split cannot be told from a raised dividend
BASIS_FIT = 0.35                # how far (in logarithms) it may be from the payments before and after when read per share of that side
PAY_PERIODS = ((80, 110, 91.3), (170, 200, 182.6), (350, 380, 365.25))           # median days between payments: from, to, period
MAX_SKIPPED = 3                 # a longer pause was a suspension for 9 of the 10 companies that came back (their filings, 2018-2025)
LONG_GAPS = ("CBOE",)           # the tenth: its 10-K show dividends in every year from 2021 to 2024
DIVIDEND_BASES = ("listed", "confirmed", "second_source", "split_basis", "duplicate", "not_paid")
WIDE_RANGE = 2                  # a low under half of open and close, or a high over twice: none of the large companies had such a day
NYSE_EXTRA_CLOSED = ("2018-12-05", "2025-01-09")

_TAIPEI = timezone(timedelta(hours=8))
Bar = tuple                     # (day, open, high, low, close, volume)


class NoData(LookupError):
    """Nothing is known for this question (not an error of the source)."""


class NotBuilt(LookupError):
    """The files have not been downloaded, or not been turned into the store."""


def taipei_today() -> date:
    return datetime.now(_TAIPEI).date()


# ---------- calendar ----------
def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    return date(year, (h + k - 7 * m + 114) // 31, (h + k - 7 * m + 114) % 31 + 1)


@lru_cache(maxsize=None)
def nyse_holidays(year: int) -> frozenset[date]:
    def nth(month: int, weekday: int, n: int) -> date:
        first = date(year, month, 1)
        return first + timedelta((weekday - first.weekday()) % 7 + 7 * (n - 1))

    def observed(day: date) -> date:
        return day + timedelta({5: -1, 6: 1}.get(day.weekday(), 0))

    memorial = date(year, 5, 31) - timedelta(date(year, 5, 31).weekday())
    days = {nth(1, 0, 3), nth(2, 0, 3), _easter(year) - timedelta(2), memorial, observed(date(year, 7, 4)), nth(9, 0, 1),
            nth(11, 3, 4), observed(date(year, 12, 25))}
    if date(year, 1, 1).weekday() != 5:             # a Saturday is not made up for on the Friday, which is another year
        days.add(observed(date(year, 1, 1)))
    if year >= 2022:
        days.add(observed(date(year, 6, 19)))
    return frozenset(days | {date.fromisoformat(d) for d in NYSE_EXTRA_CLOSED if d.startswith(str(year))})


def trading_days(first: date, last: date) -> list[str]:
    span = (first + timedelta(n) for n in range((last - first).days + 1))
    return [d.isoformat() for d in span if d.weekday() < 5 and d not in nyse_holidays(d.year)]


# ---------- the files ----------
def _rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        raise NotBuilt(f"{path.name} is not on this machine; run tools/us_history_update.py download")
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def renames() -> list[dict[str, str]]:
    return _rows(RENAMES_FILE)


def member_intervals() -> list[dict[str, str]]:
    return _rows(files.member_file(files.MEMBER_FILES[1]))


def index_changes() -> list[dict[str, str]]:
    return _rows(files.member_file(files.MEMBER_FILES[2]))


def scope(extra: Iterable[str] = ()) -> set[str]:
    """Symbols of every member since LOAD_SINCE, of what they were called before and after, and `extra`."""
    since = LOAD_SINCE.isoformat()
    wanted = {r["ticker"] for r in member_intervals() if not r["end_date"] or r["end_date"] >= since} | set(extra)
    pairs = [(r["old_symbol"], r["new_symbol"]) for r in renames()]
    while more := {x for pair in pairs if wanted & set(pair) for x in pair} - wanted:
        wanted |= more
    return wanted


def read_prices(wanted: set[str]) -> tuple[dict[str, list[Bar]], set[str]]:
    """(bars of the symbols wanted since LOAD_SINCE, days on which the file repeats the closes of the day before)."""
    path = files.prices_file()
    if not path.exists():
        raise NotBuilt("ohlcv.csv is not on this machine; run tools/us_history_update.py download")
    bars: dict[str, list[Bar]] = defaultdict(list)
    since, before, today, day = LOAD_SINCE.isoformat(), {}, {}, ""
    closes, seen = Counter(), Counter()
    closed = {d.isoformat() for y in range(LOAD_SINCE.year, taipei_today().year + 1) for d in nyse_holidays(y)}
    with open(path, encoding="utf-8", newline="") as handle:
        next(handle)
        for line in handle:
            if line < since:
                continue
            d, symbol, rest = line.rstrip("\r\n").split(",", 2)
            if d in closed:                 # the file has a copy of the day before on one holiday
                continue
            if d != day:
                before, today, day = today, {}, d
            o, h, low, c, v = rest.split(",")
            today[symbol] = c
            if symbol in before and float(v or 0) >= LIQUID:
                seen[d] += 1
                closes[d] += c == before[symbol]
            if symbol in wanted:
                bars[symbol].append((d, float(o), float(h), float(low), float(c), int(float(v or 0))))
    return dict(bars), {d for d, n in seen.items() if closes[d] >= STALE_SHARE * n}


def read_splits() -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = defaultdict(dict)
    for r in _rows(files.dolt_file("split")):
        to, per = float(r["to_factor"] or 0), float(r["for_factor"] or 0)
        if to and per and to != per:
            out[r["act_symbol"]][r["ex_date"]] = to / per
    return out


def read_dividends() -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = defaultdict(dict)
    for r in _rows(files.dolt_file("dividend")):
        if float(r["amount"] or 0) > 0:
            out[r["act_symbol"]][r["ex_date"]] = float(r["amount"])
    return out


# ---------- which rows belong to which company ----------
def chains() -> list[list[tuple[str, str, str]]]:
    """Every company that changed its symbol: [(symbol, first day, day after the last)], open ends are '' and '9999'."""
    out: list[list[tuple[str, str, str]]] = []
    for r in sorted(renames(), key=lambda r: r["change_date"]):
        old, new, day = r["old_symbol"], r["new_symbol"], r["change_date"]
        chain = next((c for c in out if c[-1][0] == old and c[-1][1] < day), None)
        if chain is None:
            chain = [(old, "", "9999")]
            out.append(chain)
        chain[-1] = (old, chain[-1][1], day)
        chain.append((new, day, "9999"))
    return out


def _joined(price: float, other: float, ratios: Iterable[float] = ()) -> bool:
    """Can `other` follow `price`, directly or after one of the splits?"""
    if price <= 0 or other <= 0:
        return False
    q = price / other
    return 1 / JUMP < q < JUMP or any(abs(q / k - 1) < (WIDE_FIT if max(k, 1 / k) >= 8 else SPLIT_FIT) for k in ratios)


def _company_rows(chain: list[tuple[str, str, str]], bars: dict[str, list[Bar]], ratios: list[float]) -> list[tuple[str, str, Bar]]:
    """[(symbol in the file, symbol on that day, bar)]. Starts from a day on which the symbol is certainly the company's and goes
    both ways. A row under another symbol of the chain is used only on the days that were filled in later."""
    by_day: dict[str, dict[str, Bar]] = defaultdict(dict)
    for symbol, _, _ in chain:
        for bar in bars.get(symbol, ()):
            by_day[bar[0]][symbol] = bar

    def owner(day: str) -> str:
        return next(s for s, a, b in chain if a <= day < b)

    days = sorted(by_day)
    start = next((i for i, d in enumerate(days) if d >= FILLED_UNTIL and d not in FILLED_LATER and owner(d) in by_day[d]), None)
    if start is None:
        start = next((i for i in range(len(days) - 1, -1, -1) if owner(days[i]) in by_day[days[i]]), None)
    if start is None:
        return []
    picked: dict[str, tuple[str, str, Bar]] = {}

    def walk(order: Iterable[int], back: bool) -> None:
        near: Optional[Bar] = picked[days[start]][2] if days[start] in picked else None
        for i in order:
            day, traded = days[i], owner(days[i])
            later = day in FILLED_LATER or day < FILLED_UNTIL
            names = [traded] + ([s for s, _, _ in reversed(chain) if s != traded] if later else [])
            found = [(s, by_day[day][s]) for s in names if s in by_day[day]]
            if near:
                def move(b: Bar) -> tuple[float, float]:
                    return (b[4], near[1]) if back else (near[4], b[1])

                fits = [(s, b) for s, b in found if _joined(*move(b), ratios)]
                if later and len(fits) > 1:         # two companies can cost about the same: the nearest price wins
                    fits.sort(key=lambda x: abs(move(x[1])[0] / move(x[1])[1] - 1))
                found = fits or ([] if later else found)
            if found:
                picked[day] = (found[0][0], traded, found[0][1])
                near = found[0][1]

    walk([start], False)
    walk(range(start + 1, len(days)), False)
    walk(range(start - 1, -1, -1), True)
    return [picked[d] for d in sorted(picked)]


def _parts(rows: list[tuple[str, str, Bar]], position: dict[str, int]) -> list[list[tuple[str, str, Bar]]]:
    """Cut at long gaps; the short leftovers of the days filled in later are dropped."""
    out: list[list[tuple[str, str, Bar]]] = []
    for row in rows:
        if out and position[row[2][0]] - position[out[-1][-1][2][0]] <= GAP_DAYS:
            out[-1].append(row)
        else:
            out.append([row])
    return [p for p in out if len(p) >= MIN_ROWS]


def _periods(chain: list[tuple[str, str, str]], rows: list[tuple[str, str, Bar]], is_first: bool, is_last: bool) -> list[list[str]]:
    """[[symbol, first day on which it means this company]] for the part `rows`. The day of a change counts even if the first price
    under the new symbol comes later, or never."""
    first, last = rows[0][2][0], rows[-1][2][0]
    return [[s, a if a and (is_first or a > first) else first] for s, a, b in chain if b > first and (is_last or a <= last)]


def securities(bars: dict[str, list[Bar]], splits: dict[str, dict[str, float]], position: dict[str, int],
               extra: Iterable[str] = (), same: Iterable[str] = ("SMCI",)) -> list[dict[str, Any]]:
    """The companies that were members since LOAD_SINCE or had a symbol of `extra`: {"chain", "rows"}. Other companies that once had
    the symbol of a member are left out. `same`: symbols that were off the exchange for long but stayed one company."""
    out, taken = [], defaultdict(set)
    for chain in chains():
        ratios = [k for s, _, _ in chain for k in splits.get(s, {}).values()] + \
                 [e["share_ratio"] for s, _, _ in chain for e in events().get(s, {}).values() if e["share_ratio"]]
        rows = _company_rows(chain, bars, ratios)
        for in_file, _, bar in rows:
            taken[in_file].add(bar[0])
        for symbol, first, end in chain:            # also the rows that were not used: they are no other company's
            taken[symbol] |= {b[0] for b in bars.get(symbol, ()) if first <= b[0] < end}
        parts = _parts(rows, position)
        out += [{"chain": chain, "rows": p, "periods": _periods(chain, p, p is parts[0], p is parts[-1])} for p in parts]
    for symbol in sorted(bars):
        rows = [(symbol, symbol, b) for b in bars[symbol] if b[0] not in taken[symbol]]
        kept: list[tuple[str, str, Bar]] = []
        ratios = [*splits.get(symbol, {}).values(), *(e["share_ratio"] for e in events().get(symbol, {}).values() if e["share_ratio"])]
        for i, row in enumerate(rows):              # on the days filled in later the symbol may be another company's
            if row[2][0] in FILLED_LATER and kept and not _joined(kept[-1][2][4], row[2][1], ratios):
                continue
            kept.append(row)
        # a company that took over the symbol starts a new part on the day of the change
        borders = sorted({d for c in chains() for s, a, b in c if s == symbol for d in (a, b) if d and d != "9999"})
        groups: dict[int, list] = defaultdict(list)
        for row in kept:
            groups[bisect_right(borders, row[2][0])].append(row)
        parts = [p for g in groups.values() for p in _parts(g, position)]
        if symbol in same and len(parts) > 1:
            parts = [[r for p in parts for r in p]]
        out += [{"chain": [(symbol, "", "9999")], "rows": p, "periods": [[symbol, p[0][2][0]]]} for p in parts]
    wanted, since = set(extra), LOAD_SINCE.isoformat()
    spans = [(r["ticker"], r["start_date"], r["end_date"] or "9999") for r in member_intervals() if (r["end_date"] or "9999") >= since]

    def in_scope(s: dict[str, Any]) -> bool:
        first, last = s["rows"][0][2][0], s["rows"][-1][2][0]
        return any(symbol in wanted or any(symbol == t and max(a, first, x) <= min(b, last, y) for t, x, y in spans) for symbol, a, b in s["chain"])

    # before FILLED_UNTIL a symbol that comes back after a gap was written there for somebody else: whose rows they are is not known
    last_day: dict[str, str] = {}
    for s in out:
        for symbol, _, _ in s["chain"]:
            last_day[symbol] = max(last_day.get(symbol, ""), s["rows"][-1][2][0])
    out = [s for s in out if in_scope(s) and not (s["rows"][-1][2][0] < FILLED_UNTIL and last_day[s["chain"][-1][0]] > s["rows"][-1][2][0])]
    for s in out:
        s["security_id"] = f"{s['rows'][0][1]}-{s['rows'][0][2][0].replace('-', '')}"
    return sorted(out, key=lambda s: s["security_id"])


# ---------- events and factors ----------
@lru_cache(maxsize=1)
def events() -> dict[str, dict[str, dict[str, Any]]]:
    out: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in _rows(EVENTS_FILE):
        out[r["symbol"]][r["ex_date"]] = {"kind": r["kind"], "share_ratio": float(r["share_ratio"]) if r["share_ratio"] else None}
    return out


def _for_security(table: dict[str, dict[str, Any]], security: dict[str, Any], bars: Optional[dict[str, list[Bar]]] = None,
                  lead: int = 0) -> dict[str, Any]:
    """What a table says about the company: under each symbol the days on which it had that symbol. With `bars` also what is filed under
    its symbol of a later or earlier time, unless the right symbol has an entry within `NEAR` days (the same event) or another
    company had prices under that symbol around the day (its event). `lead`: also what is listed up to so many days before the first price."""
    first, last = security["rows"][0][2][0], security["rows"][-1][2][0]
    out: dict[str, Any] = {}
    for symbol, a, b in security["chain"]:
        out |= {d: v for d, v in table.get(symbol, {}).items() if a <= d < b and first <= d <= last}
    if bars is None or len(security["chain"]) == 1 and not lead:
        return out

    def close_by(days: list[str], day: str) -> bool:
        i = bisect_left(days, (date.fromisoformat(day) - timedelta(NEAR)).isoformat())
        return i < len(days) and days[i] <= (date.fromisoformat(day) + timedelta(NEAR)).isoformat()

    own = {(r[0], r[2][0]) for r in security["rows"]}
    early = (date.fromisoformat(first) - timedelta(lead)).isoformat()
    for symbol, a, b in security["chain"]:          # without a price of ours on the day, it may be an event of an earlier holder
        before = {d: v for d, v in table.get(symbol, {}).items() if a <= d < b and early <= d < first}
        if before:
            others = [x[0] for x in bars.get(symbol, ()) if (symbol, x[0]) not in own]
            out |= {d: v for d, v in before.items() if not close_by(others, d)}
    for symbol, a, b in security["chain"]:
        elsewhere = {d: v for d, v in table.get(symbol, {}).items() if not a <= d < b and first <= d <= last}
        if elsewhere:
            others, right = [x[0] for x in bars.get(symbol, ()) if (symbol, x[0]) not in own], sorted(out)
            out |= {d: v for d, v in elsewhere.items() if not close_by(others, d) and not close_by(right, d)}
    return out


def place_splits(rows: list[Bar], listed: dict[str, float]) -> tuple[dict[str, float], list[str]]:
    """({day on which the price shows the split: ratio}, listed days that no price confirms). A split listed before the first price
    counts if a price soon after shows it; otherwise it was before our time and is not reported."""
    days = [r[0] for r in rows]
    placed: dict[str, float] = {}
    rejected = []
    for day, k in sorted(listed.items()):
        i = bisect_left(days, day)
        fit = WIDE_FIT if max(k, 1 / k) >= 8 else SPLIT_FIT
        near = [(abs(rows[j - 1][4] / rows[j][1] / k - 1) > SPLIT_FIT, abs(j - i), days[j]) for j in range(max(1, i - SPLIT_BEFORE), min(len(rows), i + SPLIT_AFTER))
                if rows[j][1] > 0 and abs(rows[j - 1][4] / rows[j][1] / k - 1) < fit
                and (day >= days[0] or (date.fromisoformat(days[j]) - date.fromisoformat(day)).days <= SPLIT_LEAD)]
        if near:
            placed[min(near)[2]] = k
        elif day >= days[0]:
            rejected.append(day)
    return placed, rejected


def dividend_gaps(paid: dict[str, float], last: str, longest: int = MAX_SKIPPED) -> list[str]:
    """Days on which a regular payer (four, two or one payment a year) probably went ex but nothing is listed, and the company then paid at
    least as much. A cut is not marked, nor is the change from yearly to quarterly payments. A payer that stopped and came back at
    the old amount is marked too: that cannot be told apart here, so the mark is a doubt, not a finding."""
    days = sorted(paid)
    apart = [(date.fromisoformat(b) - date.fromisoformat(a)).days for a, b in zip(days, days[1:])]
    out = []
    for i, gap in enumerate(apart):
        near = apart[max(0, i - 6):i + 7]
        usual = median(near)
        period = next((p for low, high, p in PAY_PERIODS if low <= usual <= high), None)
        if len(near) < 4 or not period or paid[days[i + 1]] < 0.98 * paid[days[i]]:
            continue
        times = round(gap / period)
        yearly = period < 100 and times in (4, 5) and any(abs(x - 365) <= 20 for x in apart[max(0, i - 1):i] + apart[i + 1:i + 2])
        if 2 <= times <= max(2, round(longest * 91.3 / period) + 1) and abs(gap - times * period) <= 0.4 * 91.3 and not yearly:
            out += [(date.fromisoformat(days[i]) + timedelta(gap * n // times)).isoformat() for n in range(1, times)]
    return [d for d in out if d <= last]


def _other_basis(paid: dict[str, float], ratios: dict[str, float]) -> dict[str, float]:
    """{day: amount per share of that day} for dividends next to a split that are listed per share of its other side. Both readings are
    compared with the payments before and after; the listed one is given up only if the other fits better by more than the split."""
    out, days = {}, sorted(paid)

    def off(a: float, b: float) -> float:
        return abs(math.log(a / b))

    for split, k in ratios.items():
        if max(k, 1 / k) < BASIS_RATIO:
            continue
        i = bisect_left(days, split)
        for n, factor in ((i - 1, k), (i, 1 / k)):              # the last one before the split, the first one after it
            if not 0 < n < len(days) - 1 or abs((date.fromisoformat(days[n]) - date.fromisoformat(split)).days) > BASIS_DAYS:
                continue
            # the smallest of three: a special dividend paid with a regular one is listed as one amount
            old, x, new = min(paid[d] for d in days[max(0, n - 3):n]), paid[days[n]], min(paid[d] for d in days[n + 1:n + 4])
            if n == i:
                old /= k                                        # all three per share of the day of x
            else:
                new *= k
            fits = max(off(x * factor, old), off(x * factor, new)) < BASIS_FIT        # not next to a special dividend
            if fits and off(x, old) + off(x, new) - off(x * factor, old) - off(x * factor, new) > abs(math.log(k)):
                out[days[n]] = x * factor
    return out


def settle_dividends(listed: dict[str, float], ratios: dict[str, float], second: Optional[dict[str, Any]] = None) -> dict[str, dict[str, Any]]:
    """{day: {"cash" used, "listed" in the file, "basis"}}. `second`: {"first", "last", "paid": {day: amount}, "unsure": days} of the other
    source. After its first day and up to its last it decides: `confirmed`, `second_source` (amount or day differ, or the file has
    none) or `not_paid`. Elsewhere only what the file itself shows is corrected: `duplicate` (the later day is kept: where it could be
    checked it was right in 7 of 8) and `split_basis`."""
    out = {d: {"cash": v, "listed": v, "basis": "listed"} for d, v in listed.items()}
    later = None
    for d in sorted(out, reverse=True):
        if later and (date.fromisoformat(later) - date.fromisoformat(d)).days <= TWICE and abs(listed[d] / listed[later] - 1) < SAME_CASH:
            out[d] |= {"cash": 0.0, "basis": "duplicate"}
        later = d
    for d, cash in _other_basis({d: e["cash"] for d, e in out.items() if e["cash"]}, ratios).items():
        out[d] |= {"cash": cash, "basis": "split_basis"}
    if second:
        paid = second["paid"]
        for d in {*out, *paid}:
            if second["first"] < d <= second["last"] and d not in second["unsure"]:
                was, cash = listed.get(d), paid.get(d, 0.0)
                same = was and cash and (abs(was / cash - 1) < SAME_CASH or abs(was - cash) <= ROUNDED and abs(was / cash - 1) < ROUNDED_SHARE)
                out[d] = {"cash": was if same else cash, "listed": was, "basis": "confirmed" if same else "second_source" if cash else "not_paid"}
    return out


def second_source(db: sqlite3.Connection, security: dict[str, Any]) -> Optional[dict[str, Any]]:
    """What `us_price_source` has of this company, for `settle_dividends`. A symbol can be another company's there: nearly all closes must agree."""
    closes = {bar[0]: bar[4] for _, _, bar in security["rows"]}
    for symbol in dict.fromkeys(s for s, _, _ in reversed(security["chain"])):
        rows = {d: r for d, r in us_price_source.latest_rows(db, "bar", "trade_date", symbol).items() if r["close"]}
        common = [d for d in rows if d in closes]
        if len(common) >= MIN_ROWS and sum(abs(closes[d] / rows[d]["close"] - 1) < 0.01 for d in common) >= 0.95 * len(common):
            return {"first": min(common), "last": max(common), "paid": {d: r["dividend"] for d, r in rows.items() if r["dividend"]},
                    "unsure": {d for d, r in rows.items() if r["return_status"] != "ok" or r["event_kind"] == "spin_off"}}
    return None


def compute(security: dict[str, Any], splits: dict[str, dict[str, float]], dividends: dict[str, dict[str, float]],
            stale: set[str], calendar: list[str], bars: Optional[dict[str, list[Bar]]] = None,
            second: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """The rows of `us_history_daily` and the row of `us_history_security`. Factors as in `us_price_source.rebuild`: they start at 1
    on the first day and grow only with events up to the day itself."""
    raw = security["rows"]
    rows = [r[2] for r in raw]
    days = [r[0] for r in rows]
    known = _for_security(events(), security)
    by_hand = {d: e["share_ratio"] for d, e in known.items() if e["kind"] == "share_split"}
    listed = {d: k for d, k in _for_security(splits, security, bars, SPLIT_LEAD).items()
              if not any(abs((date.fromisoformat(d) - date.fromisoformat(h)).days) <= 10 for h in by_hand)}
    placed, rejected = place_splits(rows, listed)
    ratios = placed | by_hand | {d: e["share_ratio"] for d, e in known.items() if e["kind"] == "spin_off" and e["share_ratio"]}

    def on_or_after(table: dict[str, Any], both: Callable[[Any, Any], Any] = lambda a, b: b) -> dict[str, Any]:
        """An event of a day that is missing counts on the next one; `both` joins two that meet there."""
        out: dict[str, Any] = {}
        for d, v in sorted(table.items()):
            i = bisect_left(days, d)
            if i < len(days):
                out[days[i]] = both(out[days[i]], v) if days[i] in out else v
        return out

    ratio_on, event_on = on_or_after(ratios, mul), on_or_after(known, lambda a, b: max(a, b, key=lambda e: EVENT_KINDS.index(e["kind"])))
    settled = settle_dividends(_for_security(dividends, security, bars), placed | by_hand, second)

    def joined(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
        if not a["cash"] or not b["cash"]:      # one of them does not count, such as the copy on a day without trading
            return a if a["cash"] else b
        return {"cash": a["cash"] + b["cash"], "listed": (a["listed"] or 0) + (b["listed"] or 0) or None,
                "basis": "listed" if "listed" in (a["basis"], b["basis"]) else b["basis"]}

    paid_on = on_or_after(settled, joined)
    gaps = dividend_gaps({d: e["cash"] for d, e in settled.items() if e["cash"]}, days[-1],
                         20 if any(s in LONG_GAPS for s, _, _ in security["chain"]) else MAX_SKIPPED)
    gap_on = on_or_after({d: "gap" for d in gaps if not second or not second["first"] < d <= second["last"]})
    at = {d: i for i, d in enumerate(calendar)}
    out, split_factor, return_factor, before = [], 1.0, 1.0, None
    for (_, symbol, bar) in raw:
        day, o, h, low, c, volume = bar
        ratio, event, paid = ratio_on.get(day, 1.0), event_on.get(day), paid_on.get(day, {})
        cash = paid.get("cash", 0.0)
        kind = event["kind"] if event else "share_split" if ratio != 1 else None
        status = "value_missing" if kind == "spin_off" else "unclassified" if kind == "different_security" else \
            "dividend_gap" if day in gap_on else "ok"
        if before:                          # on the first day there is nothing to compare with: events are shown, factors stay 1
            previous = before[4] / ratio
            if cash >= previous:
                status = "dividend_doubtful"
            split_factor *= ratio
            return_factor *= ratio / (1 - (0 if cash >= previous else cash) / previous)
        repeats = before is not None and c == before[4]
        check = "stale_close" if day in stale and (repeats or not low <= c <= h) else \
            "bad_range" if low <= 0 or not low - 1e-6 <= min(o, c) <= max(o, c) <= h + 1e-6 \
            or low * WIDE_RANGE < min(o, c) or h > max(o, c) * WIDE_RANGE else "ok"
        out.append({"symbol": symbol, "trade_date": day, "open": o, "high": h, "low": low if low > 0 else None, "close": c, "volume": volume,
                    "dividend": cash or None, "split_ratio": ratio if ratio != 1 else None, "event_kind": kind,
                    "split_factor": split_factor, "total_return_factor": return_factor, "return_status": status, "price_check": check,
                    "dividend_listed": paid.get("listed"), "dividend_basis": paid.get("basis"), "days_since_previous": at[day] - at[before[0]] if before else None})
        before = bar
    span = calendar[at[days[0]]:at[days[-1]] + 1]
    have = set(days)
    return {"bars": out, "first_date": days[0], "last_date": days[-1], "day_count": len(days), "missing_days": [d for d in span if d not in have],
            "rejected_splits": rejected, "symbols": list(dict.fromkeys(b["symbol"] for b in out)),
            "stale_close_days": sum(b["price_check"] == "stale_close" for b in out),
            "dividend_gap_days": [b["trade_date"] for b in out if b["return_status"] == "dividend_gap"],
            "dividends_checked_after": second and second["first"], "dividends_checked_until": second and second["last"]}


# ---------- how it ended ----------
def ending(security: dict[str, Any], last_date: str, file_end: str, changes: list[dict[str, str]]) -> dict[str, Any]:
    """Why the prices stop. `last_trade_date` is given only where an announcement or the exchange says it (us_history_endings.csv);
    it can be later than the last price (the file misses the end) or earlier (a last row that is no trade on the exchange).
    `ended_unknown`: nothing we have says why, so it may be a delisting or a gap of the source."""
    def answer(status: str, source: Optional[str] = None, index_date: Optional[str] = None, traded: Optional[str] = None) -> dict[str, Any]:
        return {"end_status": status, "end_index_date": index_date, "last_trade_date": traded, "end_source": source or None}

    symbols = {s for s, _, _ in security["chain"]}
    removed = [c for c in changes if c["action"] == "remove" and c["ticker"] in symbols and c["reason"] in ("acquired", "bankruptcy")
               and abs((date.fromisoformat(c["date"]) - date.fromisoformat(last_date)).days) <= 25]
    index_date = removed[-1]["date"] if removed else None
    for r in _rows(ENDINGS_FILE):
        if r["symbol"] in symbols and r["last_price_date"] == last_date:
            return answer(r["status"], r["source"], index_date, r["last_trade_date"] or None)
    # a removal from the index is no proof that a company with a price on the last day of the file had stopped
    if last_date == file_end or not removed and (date.fromisoformat(file_end) - date.fromisoformat(last_date)).days <= 5:
        return answer("trading")
    return answer(removed[-1]["reason"], removed[-1]["source"], index_date) if removed else answer("ended_unknown")


# ---------- members ----------
def membership(securities_: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every interval of an index member. `security_id`: the company that had the symbol then; empty if we have no price of it.
    `price_days`: days of the interval with a price. Where the index list keeps one interval although the symbol went to another company
    (Fox, 2019-03-19), the interval is cut on the first day of the later one."""
    by_symbol: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in securities_:
        for symbol in {x[0] for x in s["chain"]}:
            by_symbol[symbol].append({"id": s["security_id"], "days": [r[2][0] for r in s["rows"]],
                                      "own": [r[2][0] for r in s["rows"] if r[1] == symbol]})

    def within(days: list[str], start: str, end: str) -> int:
        return bisect_left(days, end) - bisect_left(days, start)

    out = []
    for r in member_intervals():
        start, end = r["start_date"], r["end_date"] or "9999"
        known = by_symbol.get(r["ticker"], [])
        holders = sorted((s for s in known if within(s["own"], start, end) >= MIN_ROWS), key=lambda s: s["own"][0])
        if not holders:                 # the index and the exchange may change a symbol some days apart
            holders = sorted((s for s in known if within(s["days"], start, end)), key=lambda s: -within(s["days"], start, end))[:1]
        cuts = [start, *(s["own"][0] for s in holders[1:]), end]
        for n, (a, b) in enumerate(zip(cuts, cuts[1:])):
            holder = holders[n] if holders else None
            out.append({"symbol": r["ticker"], "company": r["company"], "start_date": a, "end_date": None if b == "9999" else b,
                        "security_id": holder["id"] if holder else None, "price_days": within(holder["days"], a, b) if holder else 0,
                        "available_date": a})
    return sorted(out, key=lambda x: (x["start_date"], x["symbol"]))


# ---------- store ----------
_SCHEMA = """
CREATE TABLE IF NOT EXISTS bar (
    security_id TEXT, trade_date TEXT, obtained_date TEXT, change_type TEXT, symbol TEXT, open REAL, high REAL, low REAL, close REAL,
    volume INTEGER, dividend REAL, split_ratio REAL, event_kind TEXT, split_factor REAL, total_return_factor REAL, return_status TEXT,
    price_check TEXT, days_since_previous INTEGER, dividend_listed REAL, dividend_basis TEXT, PRIMARY KEY (security_id, trade_date, obtained_date)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS bar_day ON bar (trade_date, security_id);
CREATE TABLE IF NOT EXISTS run (security_id TEXT, obtained_date TEXT, content TEXT, PRIMARY KEY (security_id, obtained_date)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS members (obtained_date TEXT PRIMARY KEY, membership TEXT, changes TEXT);
"""
BAR_COLUMNS = ("symbol", "open", "high", "low", "close", "volume", "dividend", "split_ratio", "event_kind", "split_factor",
               "total_return_factor", "return_status", "price_check", "days_since_previous", "dividend_listed", "dividend_basis")


def store_path() -> Path:
    return files.STORE_DIR / "history.sqlite3"


@contextmanager
def store(write: bool = False) -> Iterator[sqlite3.Connection]:
    path = store_path()
    if not write and not path.exists():
        raise NotBuilt("no US price history on this machine; run tools/us_history_update.py download, then build")
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=60)
    db.row_factory = sqlite3.Row
    try:
        if write:
            db.executescript(_SCHEMA)
            have = {r["name"] for r in db.execute("PRAGMA table_info(bar)")}
            for name, kind in (("dividend_listed", "REAL"), ("dividend_basis", "TEXT")):       # a store of before 2027-01
                if name not in have:
                    db.execute(f"ALTER TABLE bar ADD COLUMN {name} {kind}")
        with db:
            yield db
    finally:
        db.close()


def _newest_stored(db: sqlite3.Connection, sid: str, before: str) -> dict[str, Any]:
    """{trade date: newest row obtained before that day}, removed days included."""
    return {row["trade_date"]: row for row in
            db.execute("SELECT * FROM bar WHERE security_id = ? AND obtained_date < ? ORDER BY obtained_date", (sid, before))}


def _ever_stored(db: sqlite3.Connection, sid: str) -> dict[str, Any]:
    """{trade date: newest row with values}, also of an earlier build of the same day."""
    return {row["trade_date"]: row for row in
            db.execute("SELECT * FROM bar WHERE security_id = ? AND change_type <> 'removed' ORDER BY obtained_date", (sid,))}


def keep_ids(found: list[dict[str, Any]]) -> None:
    """A company keeps the `security_id` it was first stored with, also when earlier prices or an earlier change of symbol are added later.
    It is the same company if most days agree: the same symbol, or the same close and volume. What an earlier build of today stored
    counts too, and so does a company that was removed and comes back."""
    if not store_path().exists():
        return
    with store(write=True) as db:
        stored = {r["security_id"]: json.loads(r["content"]) for r in db.execute("SELECT * FROM run ORDER BY obtained_date")}
        by_symbol = defaultdict(set)
        for sid, content in stored.items():
            for symbol in content["symbols"]:
                by_symbol[symbol].add(sid)
        cache: dict[str, dict[str, Any]] = {}
        pairs = []
        for n, s in enumerate(found):
            for sid in set().union(*(by_symbol[x] for x in {symbol for symbol, _, _ in s["chain"]})):
                if sid not in cache:
                    cache[sid] = _ever_stored(db, sid)
                old = cache[sid]
                same = sum(1 for _, symbol, b in s["rows"] if (r := old.get(b[0])) and (r["symbol"] == symbol or (r["close"], r["volume"]) == (b[4], b[5])))
                if same * 2 > min(len(old), len(s["rows"])):
                    pairs.append((stored[sid]["end_status"] != "removed", same, sid, n))
    used, done = set(), set()
    for _, _, sid, n in sorted(pairs, reverse=True):       # those still in use first, then the most days
        if sid not in used and n not in done:
            found[n]["security_id"] = sid
            used.add(sid)
            done.add(n)
    for n, s in enumerate(found):                   # a new company must not get the id of a stored one
        if n not in done:
            name, count = s["security_id"], 2
            while s["security_id"] in used or s["security_id"] in stored:
                s["security_id"] = f"{name}-{count}"
                count += 1
            used.add(s["security_id"])


def save(results: list[dict[str, Any]], members: list[dict[str, Any]], changes: list[dict[str, Any]], today: date,
         read: Iterable[str] = ()) -> dict[str, int]:
    """Only what is new or differs from the newest version is stored, as `first` or `revised`. A day that is no longer there gets a version
    `removed` without values, so an earlier `as_of` still sees what it saw. `read`: the symbols that were read; a stored company with one of
    them that was not found again is removed as a whole. A second build on one day replaces the rows of the first, so do not
    build again after the database was filled on that day."""
    day, count = today.isoformat(), Counter()
    with store(write=True) as db:
        db.execute("DELETE FROM bar WHERE obtained_date = ?", (day,))
        db.execute("DELETE FROM run WHERE obtained_date = ?", (day,))
        insert = f"INSERT INTO bar VALUES ({','.join('?' * (4 + len(BAR_COLUMNS)))})"

        def remove(sid: str, stored: dict[str, Any], still: set[str]) -> list[tuple]:
            return [(sid, d, day, "removed", *(row["symbol"] if k == "symbol" else None for k in BAR_COLUMNS))
                    for d, row in stored.items() if d not in still and row["change_type"] != "removed"]

        found, read = {r["security"]["security_id"] for r in results}, set(read)
        newest = {r["security_id"]: json.loads(r["content"]) for r in db.execute("SELECT * FROM run ORDER BY obtained_date")}
        for sid, content in newest.items():
            if sid not in found and content["end_status"] != "removed" and read & set(content["symbols"]):
                gone = remove(sid, _newest_stored(db, sid, day), set())
                db.executemany(insert, gone)
                count["bars"] += len(gone)
                db.execute("INSERT INTO run VALUES (?, ?, ?)", (sid, day, json.dumps(content | {
                    "end_status": "removed", "day_count": 0, "missing_days": [], "stale_close_days": 0, "dividend_gap_days": [], "rejected_splits": [],
                    "last_trade_date": None, "end_index_date": None, "end_source": None, "sp500_member": False})))
                count["removed"] += 1
        for result in results:
            sid = result["security"]["security_id"]
            stored = _newest_stored(db, sid, day)
            old = {d: tuple(row[k] for k in BAR_COLUMNS) for d, row in stored.items()}
            new = remove(sid, stored, {bar["trade_date"] for bar in result["bars"]})
            for bar in result["bars"]:
                values = tuple(bar[k] for k in BAR_COLUMNS)
                before = old.get(bar["trade_date"])
                if before != values:
                    new.append((sid, bar["trade_date"], day, "revised" if before else "first", *values))
            db.executemany(insert, new)
            count["bars"] += len(new)
            content = json.dumps(result["coverage"])
            last = db.execute("SELECT content FROM run WHERE security_id = ? ORDER BY obtained_date DESC LIMIT 1", (sid,)).fetchone()
            if new or not last or last["content"] != content:
                db.execute("INSERT INTO run VALUES (?, ?, ?)", (sid, day, content))
                count["securities"] += 1
        content = json.dumps(members), json.dumps(changes)
        db.execute("DELETE FROM members WHERE obtained_date = ?", (day,))
        last = db.execute("SELECT * FROM members ORDER BY obtained_date DESC LIMIT 1").fetchone()
        if not last or (last["membership"], last["changes"]) != content:
            db.execute("INSERT INTO members VALUES (?, ?, ?)", (day, *content))
            count["members"] = len(members)
    return dict(count)


def build(extra: Iterable[str], today: Optional[date] = None) -> dict[str, Any]:
    """Files to store. `extra`: symbols to include besides the members."""
    extra = set(extra)
    today, read = today or taipei_today(), scope(extra)
    bars, stale = read_prices(read)
    file_end = max(b[-1][0] for b in bars.values())
    calendar = trading_days(LOAD_SINCE, date.fromisoformat(file_end))
    found = securities(bars, read_splits(), {d: i for i, d in enumerate(calendar)}, extra)
    keep_ids(found)
    splits, dividends, changes = read_splits(), read_dividends(), index_changes()
    members = membership(found)
    member_ids = {m["security_id"] for m in members}
    names = {m["security_id"]: m["company"] for m in members}               # the newest interval comes last
    now_named = {r["act_symbol"]: r["security_name"] for r in _rows(files.dolt_file("symbol"))}
    results, checked = [], {}
    if us_price_source.store_path().exists():
        with us_price_source.store() as db:
            checked = {s["security_id"]: second_source(db, s) for s in found}
    for security in found:
        result = compute(security, splits, dividends, stale, calendar, bars, checked.get(security["security_id"]))
        sid = security["security_id"]
        end = ending(security, result["last_date"], file_end, changes)
        # the list of names knows only the company that has the symbol now
        name = names.get(sid) or (now_named.get(result["symbols"][-1]) if end["end_status"] == "trading" else None)
        result["security"] = security
        result["coverage"] = {k: result[k] for k in ("first_date", "last_date", "day_count", "missing_days", "stale_close_days",
                                                     "dividend_gap_days", "dividends_checked_after", "dividends_checked_until", "rejected_splits", "symbols")} | \
            {"name": name, **end, "sp500_member": sid in member_ids, "periods": security["periods"]}
        results.append(result)
    changes = [{"change_date": c["date"], "action": c["action"], "symbol": c["ticker"], "company": c["company"], "reason": c["reason"],
                "related_symbol": c["related"] or None, "note": c["note"] or None, "source_url": c["source"] or None, "available_date": c["date"]}
               for c in changes]
    saved = save(results, members, changes, today, read)
    return {"saved": saved, "results": results, "members": members, "stale": sorted(stale), "calendar": calendar, "file_end": file_end}


# ---------- reading ----------
def _bar(row: Any) -> dict[str, Any]:
    normal = us_close_available_date(date.fromisoformat(row["trade_date"])).isoformat()
    revised = row["change_type"] != "first"
    return {"security_id": row["security_id"], "trade_date": row["trade_date"], **{k: row[k] for k in BAR_COLUMNS},
            "change_type": row["change_type"], "obtained_date": row["obtained_date"],
            "available_date": max(normal, row["obtained_date"]) if revised else normal, "available_basis": "obtained" if revised else "us_close"}


def _coverage(row: Any) -> dict[str, Any]:
    content = {k: v for k, v in json.loads(row["content"]).items() if k != "periods"}          # only `find_security` needs them
    return {"security_id": row["security_id"], "obtained_date": row["obtained_date"], **content}


def list_updates() -> dict[str, Any]:
    try:
        with store() as db:
            rows = [dict(r) for r in db.execute("SELECT security_id, obtained_date FROM run ORDER BY 2, 1")]
            members = [r[0] for r in db.execute("SELECT obtained_date FROM members ORDER BY 1")]
    except NotBuilt:
        rows, members = [], []
    return {"count": len(rows), "updates": rows, "sp500_updates": [{"obtained_date": d} for d in members], "source": SOURCE}


def get_update(security_id: str, obtained_date: date) -> dict[str, Any]:
    key = (security_id, obtained_date.isoformat())
    with store() as db:
        run = db.execute("SELECT * FROM run WHERE security_id = ? AND obtained_date = ?", key).fetchone()
        rows = db.execute("SELECT * FROM bar WHERE security_id = ? AND obtained_date = ? ORDER BY trade_date", key).fetchall()
    if run is None:
        raise NoData(f"nothing was obtained for {security_id} on {obtained_date}")
    return {"security_id": security_id, "obtained_date": key[1], "count": len(rows), "coverage": [_coverage(run)],
            "items": [_bar(r) for r in rows], "source": SOURCE}


def get_sp500_update(obtained_date: date) -> dict[str, Any]:
    with store() as db:
        row = db.execute("SELECT * FROM members WHERE obtained_date = ?", (obtained_date.isoformat(),)).fetchone()
    if row is None:
        raise NoData(f"no index members were obtained on {obtained_date}")
    return {"obtained_date": row["obtained_date"], "membership": json.loads(row["membership"]), "changes": json.loads(row["changes"]), "source": SOURCE}


def _newest(rows: Iterable[Any], as_of: str) -> dict[tuple[str, str], dict[str, Any]]:
    """Of every (security, day) the newest version that was available on `as_of`; days that were removed by then are left out."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        bar = _bar(row)
        if bar["available_date"] <= as_of:
            out[bar["security_id"], bar["trade_date"]] = bar
    return {k: bar for k, bar in out.items() if bar["change_type"] != "removed"}


def find_security(db: sqlite3.Connection, symbol: str, as_of: str) -> str:
    """The company that had the symbol on `as_of`, or the last one that had it before; a security_id is taken as it is. The day of a change
    of symbol decides, not the prices: the first ones under a new symbol may be missing."""
    if db.execute("SELECT 1 FROM run WHERE security_id = ?", (symbol,)).fetchone():
        return symbol
    newest, live = {}, {}
    for r in db.execute("SELECT * FROM run ORDER BY obtained_date"):
        content = json.loads(r["content"])
        live[r["security_id"]] = content["end_status"] != "removed"
        if live[r["security_id"]] or r["obtained_date"] <= as_of:       # a removal counts from the day on which it was known
            newest[r["security_id"]] = content
    held = [(start, live[sid], sid) for sid, content in newest.items() if content["end_status"] != "removed"
            for name, start in content["periods"] if name == symbol and start <= as_of]
    if not held:
        raise NoData(f"no company had the symbol {symbol} by {as_of}")
    return max(held)[2]


def get_prices(symbol: str, as_of: date, days: int = 30) -> dict[str, Any]:
    """The last `days` trading days that were available on `as_of`, adjusted as an observer on `as_of` would have."""
    day = as_of.isoformat()
    with store() as db:
        sid = find_security(db, symbol, day)
        rows = db.execute("SELECT * FROM bar WHERE security_id = ? AND trade_date < ? ORDER BY trade_date, obtained_date", (sid, day)).fetchall()
    bars = list(_newest(rows, day).values())
    if not bars:
        raise NoData(f"no price of {symbol} was available on {as_of}")
    last = bars[-1]
    items = [{**b, "split_adjusted_close": round(b["close"] * b["split_factor"] / last["split_factor"], 6),
              "total_return_close": round(b["close"] * b["total_return_factor"] / last["total_return_factor"], 6)} for b in bars[-days:]]
    return {"security_id": sid, "symbol": last["symbol"], "as_of": day, "data_date": last["trade_date"], "count": len(items),
            "items": items[::-1], "source": SOURCE}


def get_sp500(as_of: date) -> dict[str, Any]:
    """The members on `as_of`, each with its last price that was available then, if it is not older than ten days."""
    day = as_of.isoformat()
    since = (as_of - timedelta(10)).isoformat()
    with store() as db:
        row = db.execute("SELECT * FROM members ORDER BY obtained_date DESC LIMIT 1").fetchone()
        rows = db.execute("SELECT * FROM bar WHERE trade_date >= ? AND trade_date < ? ORDER BY trade_date, obtained_date", (since, day)).fetchall()
    newest = {sid: bar for (sid, _), bar in _newest(rows, day).items()}
    members = [m for m in json.loads(row["membership"]) if m["start_date"] <= day and (m["end_date"] or "9999") > day] if row else []
    if not members:
        raise NoData(f"no index members are known on {as_of}")
    # the end of an interval, and how many prices it has, were not known on that day
    items = [{k: m[k] for k in ("symbol", "company", "start_date", "security_id")} | {"price": newest.get(m["security_id"])} for m in members]
    return {"as_of": day, "count": len(items), "with_price": sum(i["price"] is not None for i in items), "items": items, "source": SOURCE}
