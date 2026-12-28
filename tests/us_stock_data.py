"""Invented prices and reports in the shape that Yahoo (yfinance) and sec_edgar_source.versions() give. The ticker AAPL is
only used because the code accepts the tickers of its list: every number here is made up. No Yahoo data is in this repository."""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta, timezone

import pandas as pd

SYMBOL, ETF = "AAPL", "SPY"
START = date(2020, 1, 2)


def weekdays(start, count):
    out, day = [], start
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def paid(start=START, count=120, price=100.0, seed=1):
    """[(day, open, high, low, close, volume)] as traded, in whole cents."""
    rng, out = random.Random(seed), []
    for day in weekdays(start, count):
        opened = round(price * rng.uniform(0.98, 1.02), 2)
        price = round(opened * rng.uniform(0.98, 1.02), 2)
        out.append((day, opened, round(max(opened, price) + 0.37, 2), round(min(opened, price) - 0.41, 2), price, rng.randrange(1000, 9000) * 100))
    return out


def yahoo(rows, splits=None, dividends=None, hidden=None, unapplied=()):
    """Yahoo's answer: prices, volume and dividends moved by every later split. `hidden`: adjustments that are not listed as
    events; `unapplied`: listed ones that the prices do not have."""
    splits, dividends, hidden = splits or {}, dividends or {}, hidden or {}
    out = []
    for day, o, h, low, c, v in rows:
        f = 1.0
        for when, ratio in [*splits.items(), *hidden.items()]:
            if when > day and when not in unapplied:
                f *= ratio
        out.append((o / f, h / f, low / f, c / f, v * f, dividends.get(day, 0.0) / f, splits.get(day, 0.0)))
    index = pd.DatetimeIndex([pd.Timestamp(r[0], tz="America/New_York") for r in rows], name="Date")
    return pd.DataFrame(out, index=index, columns=["Open", "High", "Low", "Close", "Volume", "Dividends", "Stock Splits"])


META = {"currency": "USD", "symbol": SYMBOL, "longName": "Example Devices Inc", "instrumentType": "EQUITY", "fullExchangeName": "Example"}

_KINDS = {90: "quarter", 181: "ytd_6m", 273: "ytd_9m", 365: "annual"}


def report(number, filed, period, form="10-Q", available=None, **values):
    """The versions of one report. period: (start, end). values: metric=number or metric=(number, previous)."""
    start, end = (date.fromisoformat(x) for x in period)
    kind = _KINDS[min(_KINDS, key=lambda n: abs(n - (end - start).days))]
    available = available or (date.fromisoformat(filed) + timedelta(days=1)).isoformat()    # filed after noon in New York
    out = []
    for metric, value in values.items():
        value, previous = value if isinstance(value, tuple) else (value, None)
        instant = metric in ("equity", "equity_from_total", "cover_shares", "balance_shares")
        out.append({"metric": metric, "unit": "shares" if metric.endswith("_shares") else "USD/shares" if metric == "eps_diluted" else "USD",
                    "period_start": None if instant else period[0], "period_end": period[1], "period_type": "instant" if instant else kind,
                    "value": value, "previous_value": previous, "is_derived": False, "scale_suspect": False, "form": form,
                    "accession_number": f"0009999999-20-{number:06d}", "filing_date": filed, "available_date": available,
                    "available_at": f"{available}T05:00:00"})
    return out


def year(first=2019, **values):
    """An annual report with four quarters of 10 million in net income, 100 million in revenue and 1 million shares."""
    numbers = {"net_income": 10e6, "revenue": 100e6, "diluted_shares": 1e6, **values}
    quarters = [("01-01", "03-31", "05-01"), ("04-01", "06-30", "08-01"), ("07-01", "09-30", "11-01")]
    out = []
    for n, (a, b, filed) in enumerate(quarters, 1):
        out += report(n, f"{first}-{filed}", (f"{first}-{a}", f"{first}-{b}"), equity=200e6, **numbers)
    return out + report(4, f"{first + 1}-02-10", (f"{first}-01-01", f"{first}-12-31"), "10-K", equity=200e6,
                        **{k: v * (1 if k.endswith("_shares") else 4) for k, v in numbers.items()})


def counts(**values):
    """Only these share counts (or equity) for the four reports of `year`, as sec_edgar_source.valuation_facts gives them."""
    return [v for v in year(**values) if v["metric"] in values]


def fill_store(patch):
    """A store with one company and one ETF, through the real code. `patch`: a MonkeyPatch; STORE_DIR is already set.
    Returns the rows each database view must have."""
    from app import sec_edgar_source, us_price_source as prices, us_valuation

    rows, split = paid(date(2018, 12, 3), 380), date(2020, 3, 26)
    frames = {SYMBOL: (yahoo([r if r[0] < split else (r[0], *(round(x / 4, 2) for x in r[1:5]), r[5]) for r in rows], {split: 4.0}, {date(2019, 6, 3): 0.5}), META),
              ETF: (yahoo(paid(date(2018, 12, 3), 380, price=300, seed=2)), {**META, "symbol": ETF, "instrumentType": "ETF"})}
    patch.setattr(prices, "_fetch", lambda symbol: frames[symbol])
    patch.setattr(sec_edgar_source, "versions", lambda cik: tuple(year()))
    patch.setattr(sec_edgar_source, "valuation_facts", lambda cik: counts(basic_shares=0.98e6, balance_shares=0.99e6))
    patch.setattr(sec_edgar_source, "last_checked", lambda cik: datetime(2026, 1, 1, tzinfo=timezone.utc))
    for symbol in frames:
        prices.download(symbol)
    result = us_valuation.compute(SYMBOL)
    return {"us_stock_update_list": 2, "raw_us_stock_price": 2, "raw_us_stock_valuation": 2, "us_stock_daily": 2 * len(rows),
            "us_stock_coverage": 2, "us_stock_valuation_daily": result["days"], "us_stock_valuation_basis": result["basis"]}
