"""Invented files in the shape of the downloads of app/us_history_files.py. Symbols of the lists in app/us_history_*.csv are used only
because the code knows them: every price, dividend and split here is made up. No downloaded row is in this repository."""
from __future__ import annotations

import csv
import random
from datetime import date

import pytest

from app import us_history_files as files, us_history_source as src, us_price_source

FIRST, LAST = date(2021, 1, 4), date(2023, 6, 30)
GONE = "2022-10-27"                 # the last day of the company that is bought
MISSING = "2021-05-03"              # a trading day that the file does not have
RENAMED = "2022-06-09"              # FB becomes META, as in us_history_renames.csv
SPLIT_LISTED, SPLIT_SEEN = "2021-08-02", "2021-08-12"       # the list has a day that is too early
STALE = "2021-11-01"
MARKET = [f"ZZ{chr(65 + i)}" for i in range(12)]            # companies nobody asks for: they decide what is a normal day


def walk(days, price, seed):
    """[(day, open, high, low, close, volume)] in whole cents."""
    rng, out = random.Random(seed), []
    for day in days:
        opened = round(price * rng.uniform(0.99, 1.01), 2)
        price = round(opened * rng.uniform(0.98, 1.021), 2)
        out.append([day, opened, round(max(opened, price) + 0.21, 2), round(min(opened, price) - 0.23, 2), price, rng.randrange(3, 9) * 100_000])
    return out


def _write(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def make_files():
    """The five kinds of files, in files.STORE_DIR."""
    days = [d for d in src.trading_days(FIRST, LAST) if d != MISSING]
    bars = []
    facebook = walk(days, 200.0, 1)
    for row in facebook:                                    # 4-for-1 on the day on which the price shows it
        if row[0] >= SPLIT_SEEN:
            row[1:5] = [round(x / 4, 2) for x in row[1:5]]
    bars += [("FB" if r[0] < RENAMED else "META", r) for r in facebook]
    bars += [("META", r) for r in walk([d for d in days if "2021-07-06" <= d <= "2022-01-28"], 15.0, 2)]     # another security with the symbol
    bars += [("TWTR", r) for r in walk([d for d in days if d <= GONE], 50.0, 3)]
    bars += [("QQQQ", r) for r in walk([d for d in days if d <= "2022-03-01"], 30.0, 4)]                      # ends, and nobody knows why
    bars += [(s, r) for n, s in enumerate(["PAYS", *MARKET]) for r in walk(days, 80.0 + n, 10 + n)]
    before = {}
    for symbol, row in sorted(bars, key=lambda x: (x[0], x[1][0])):
        if row[0] == STALE:
            row[4] = before[symbol]
        before[symbol] = row[4]
    _write(files.prices_file(), ["date", "act_symbol", "open", "high", "low", "close", "volume"],
           sorted([r[0], s, *r[1:]] for s, r in bars))
    _write(files.dolt_file("split"), ["act_symbol", "ex_date", "to_factor", "for_factor"],
           [["FB", SPLIT_LISTED, 4, 1], ["PAYS", "2022-02-01", 3, 1], ["PAYS", "2022-03-01", 0, 0]])
    paid = ["2021-02-10", "2021-05-12", "2021-08-11", "2021-11-10", "2022-02-09", "2022-08-10", "2022-11-09", "2023-02-08", "2023-05-10"]
    _write(files.dolt_file("dividend"), ["act_symbol", "ex_date", "amount"], [["PAYS", d, 0.5] for d in paid])
    _write(files.dolt_file("symbol"), ["act_symbol", "security_name", "listing_exchange", "is_etf", "last_seen"],
           [["META", "Example Social Inc", "X", 0, "2023-06-30"], ["PAYS", "Example Payer Inc", "X", 0, "2023-06-30"]])
    _write(files.member_file(files.MEMBER_FILES[1]), ["ticker", "company", "start_date", "end_date"],
           [["FB", "Example Social", "2013-12-23", RENAMED], ["META", "Example Social", RENAMED, ""],
            ["TWTR", "Example Birds", "2018-06-07", "2022-11-01"], ["OLDX", "Example Gone Early", "1996-01-02", "2001-05-01"]])
    _write(files.member_file(files.MEMBER_FILES[2]), ["date", "action", "ticker", "company", "reason", "related", "note", "source"],
           [["2001-05-01", "remove", "OLDX", "Example Gone Early", "acquired", "", "", ""],
            [RENAMED, "add", "META", "Example Social", "rename", "FB", "", ""],
            ["2022-11-01", "remove", "TWTR", "Example Birds", "acquired", "", "invented", "https://example.com/x"]])


EXTRA = ("PAYS", "QQQQ", "META")


def fill_store(day=date(2026, 1, 2)):
    """Builds the store; returns the rows every view must have."""
    make_files()
    with pytest.MonkeyPatch.context() as patch:             # never the prices of this machine
        patch.setattr(us_price_source, "STORE_DIR", files.STORE_DIR / "no_second_source")
        found = src.build(EXTRA, day)
    results = found["results"]
    count = len(results)
    return {"us_history_update_list": count, "raw_us_history_price": count, "us_history_security": count,
            "us_history_daily": sum(len(r["bars"]) for r in results), "sp500_update_list": 1, "raw_sp500": 1,
            "sp500_membership": len(found["members"]), "sp500_change": 3}
