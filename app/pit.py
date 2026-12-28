"""Point-in-time (PIT) availability rules for periodic financial data.

`as_of` in this API means "what was public on that date". A period's numbers become
public on its *available date*; a period is selectable for `as_of` only when
`available_date <= as_of`. Without this, a backtest on `as_of = 2024-04-01` would
read March revenue (published by 2024-04-10) or Q1 financials (published by 05-15).

Available date = the statutory filing deadline (證交法 §36 and its implementing rules),
not the actual filing date, which these sources do not provide. Companies that file
early are therefore seen a few days late; nothing is ever seen early. Late filers
(past the deadline) are the one exception and are rare.

Rules:
  * Monthly revenue: the 10th of the following month.
  * Quarterly financial reports (IFRS, 2013 onward):
      Q1 / Q3: 45 days after quarter end (05-15, 11-14); listed financial holding
               companies (FINANCIAL_HOLDING_CODES) have 60 days (05-30, 11-29) —
               TWSE deadline notices, e.g. 114Q3: 金控以外 11-14、13 家金控 11-29 (I019)
      Q2:      45 days (08-14); banks, insurers, securities firms and financial
               holding companies have two months (08-31)
      Q4:      the annual report, three months after year end (03-31 next year)

Weekend / holiday postponement is not modelled (deadlines are never moved earlier).

US daily data (app/us_macro_source.py) has no filing deadline; `h15_available_date` and `eia_spot_available_date`
turn the publishers' release schedules into the Taipei date a value could first be read.
UN Comtrade (app/comtrade_source.py) publishes the release time of every dataset; see `comtrade_available_date`.
SEC filings (app/sec_edgar_source.py) carry their own acceptance time; `sec_available_at` turns it into Taipei time.
Finnhub news (app/finnhub_news_source.py) carries a wrong clock for some media; see `finnhub_published_at`.
US share prices (app/us_price_source.py) are known after the US close, the next day in Taipei; see `us_close_available_date`.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

REVENUE_DEADLINE_DAY = 10

# Listed financial holding companies (上市金控). 2888 新光金 merged into 2887 in 2025 but keeps
# the rule for its own history. Keep in sync with db/poc/mops_quarterly_financials_quarter_list.sql
# (tests/sql/test_pit_holding_codes_in_sync.py).
FINANCIAL_HOLDING_CODES = frozenset({
    "2880", "2881", "2882", "2883", "2884", "2885", "2886", "2887", "2888",
    "2889", "2890", "2891", "2892", "5880",
})
HOLDING_Q1_Q3_DAYS = 60
GENERAL_Q1_Q3_DAYS = 45


def is_financial_holding(stock_id: str) -> bool:
    return str(stock_id).strip() in FINANCIAL_HOLDING_CODES


def month_end(year: int, month: int) -> date:
    first_next = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
    return first_next - timedelta(days=1)


def quarter_end(year: int, quarter: int) -> date:
    return month_end(year, quarter * 3)


def revenue_available_date(year: int, month: int) -> date:
    """Monthly revenue for (year, month) is public by the 10th of the next month."""
    return date(year + (month == 12), 1 if month == 12 else month + 1, REVENUE_DEADLINE_DAY)


def latest_available_revenue_month(as_of: date) -> tuple[int, int]:
    """The most recent revenue month whose deadline is on or before `as_of`."""
    year, month = as_of.year, as_of.month - 1          # last month
    if as_of.day < REVENUE_DEADLINE_DAY:
        month -= 1                                     # last month is not due yet
    while month < 1:
        year, month = year - 1, month + 12
    return year, month


def quarterly_available_date(year: int, quarter: int, financial: bool = True, holding: bool = False) -> date:
    """Filing deadline of the (year, quarter) report.

    `financial=True` applies the longer Q2 deadline of financial companies. It is
    the default because it is the safe bound when the company type is unknown.
    `holding=True` (a financial holding company, see `is_financial_holding`) applies the
    60-day Q1 / Q3 deadline; it implies `financial`.
    """
    if quarter == 4:
        return date(year + 1, 3, 31)
    if quarter == 2:
        return date(year, 8, 31) if (financial or holding) else date(year, 8, 14)
    return quarter_end(year, quarter) + timedelta(days=HOLDING_Q1_Q3_DAYS if holding else GENERAL_Q1_Q3_DAYS)


def quarter_of(period_end: date) -> tuple[int, int]:
    return period_end.year, (period_end.month - 1) // 3 + 1


def quarter_available_on(period_end: date, as_of: date, financial: bool = True, holding: bool = False) -> bool:
    """True when the quarter ending `period_end` was public on `as_of` (`holding`: 60-day Q1 / Q3)."""
    year, quarter = quarter_of(period_end)
    return quarterly_available_date(year, quarter, financial, holding) <= as_of


def previous_quarter(year: int, quarter: int) -> tuple[int, int]:
    return (year - 1, 4) if quarter == 1 else (year, quarter - 1)


def latest_available_quarter(as_of: date, financial: bool = False, holding: bool = False) -> tuple[int, int]:
    """The most recent quarter whose filing deadline is on or before `as_of`."""
    year, quarter = quarter_of(as_of)
    while quarterly_available_date(year, quarter, financial, holding) > as_of:
        year, quarter = previous_quarter(year, quarter)
    return year, quarter


# ---- US daily data: publisher's release schedule -> Taipei date ----
# Evidence: archived release pages (web.archive.org), read 2026-12-26.
H15_DAILY_SINCE = date(1997, 10, 15)       # the 1997-10-16 "H.15 Daily Update" is the oldest archived one (data to 10-15)
EIA_WEEKLY_PAGE_SINCE = date(2005, 11, 9)  # the oldest archived daily spot price page (2005-11-14) ends on this day


def h15_available_date(observed: date, next_observed: date | None) -> date | None:
    """Taipei date on which the Federal Reserve H.15 value for `observed` was public. None = not known yet.

    Daily era: posted at 16:15 US Eastern on the next business day, which is already the following day in Taipei.
    `next_observed` (the next day with a value) stands for that business day: bond holidays only make it later.
    Before H15_DAILY_SINCE only the weekly release is assumed: Monday of the next week, Tuesday after a holiday,
    so Wednesday in Taipei, or later when both days were holidays (Christmas 1973).
    """
    daily = next_observed + timedelta(days=1) if next_observed else None
    if observed < H15_DAILY_SINCE:
        weekly = observed - timedelta(days=observed.weekday()) + timedelta(days=9)
        return max(weekly, daily) if daily else weekly
    return daily


def h10_available_date(observed: date) -> date:
    """Taipei date on which the Federal Reserve H.10 rate for `observed` was public: H.10 comes out on Monday afternoon
    (US) for the week before, on Tuesday after a holiday, so on Wednesday in Taipei at the latest."""
    return observed - timedelta(days=observed.weekday()) + timedelta(days=9)


def eia_spot_available_date(observed: date) -> date:
    """Taipei date on which EIA's daily spot price for `observed` was public, by the weekly page.

    The page comes out on Wednesday. Some releases (2015-06-10, 2023-07-12) end on Monday, so a value counts from the
    first Wednesday at least two days later. A holiday can move the release to Thursday or Friday (US), which is
    Saturday in Taipei at the latest.
    """
    earliest = observed + timedelta(days=2)
    return earliest + timedelta(days=(2 - earliest.weekday()) % 7 + 3)


def comtrade_available_date(released: date) -> date:
    """Taipei date on which a UN Comtrade dataset released on `released` could be read for certain.

    The release time carries no time zone. Even 23:59 in New York is still the next day in Taipei.
    """
    return released + timedelta(days=1)


# ---- SEC EDGAR filings: when a filing could first be read, as a Taipei time ----
# Evidence, read 2026-12-26: sec.gov "Accessing EDGAR Data". Filings are disseminated on business days from 06:00 to
# 22:00 US Eastern; some that arrive after 17:30 go out on the next business day, which is then their filing date.
_US_EASTERN = ZoneInfo("America/New_York")
_TAIPEI = ZoneInfo("Asia/Taipei")


def sec_available_at(accepted_at: datetime | None, filing_date: date) -> tuple[datetime, str]:
    """(Taipei time, basis). `accepted_at` is EDGAR's acceptance time with its time zone.

    acceptance     accepted on its filing date: public at once
    dissemination  accepted earlier than its filing date: public when that day's dissemination starts, 06:00 Eastern
    filing_date    no acceptance time: the end of the filing date, 22:00 Eastern, the latest it can be
    """
    if accepted_at is None:
        moment, basis = datetime.combine(filing_date, time(22), _US_EASTERN), "filing_date"
    else:
        moment, basis = accepted_at, "acceptance"
        opening = datetime.combine(filing_date, time(6), _US_EASTERN)
        if accepted_at < opening and accepted_at.astimezone(_US_EASTERN).date() < filing_date:
            moment, basis = opening, "dissemination"
    return moment.astimezone(_TAIPEI), basis


# ---- Finnhub company news: `datetime` is not UTC for every medium ----
# Evidence, checked 2026-12-26 against the original pages of 2025-12 to 2026-12 (numbers: db/poc/README.md, `finnhub_news`).
# Finnhub documents `datetime` as a UNIX time. For some media it is a local wall clock read as if it were UTC, which
# dates the article hours too early: a look-ahead error in a backtest.
#   utc                    as documented (Yahoo and the media it carries, ChartMill; Fintel by the order of the ids)
#   us_eastern             the New York wall clock, with daylight saving time (CNBC)
#   utc_minus_4            a fixed UTC-4 clock, winter and summer (Benzinga)
#   us_eastern_estimated   SeekingAlpha refuses readers without an account; the order of Finnhub's ids fits New York time
#   unverified             any other medium: 5 hours later, the largest error seen, so it is never dated too early
FINNHUB_CLOCKS = {"Yahoo": "utc", "ChartMill": "utc", "Fintel": "utc", "CNBC": "us_eastern", "Benzinga": "utc_minus_4",
                  "SeekingAlpha": "us_eastern_estimated"}


def finnhub_published_at(medium: str, stamp: int) -> tuple[datetime, str]:
    """(publication time with a time zone, how it was read) of an article that Finnhub dates `stamp`."""
    basis = FINNHUB_CLOCKS.get(medium, "unverified")
    as_utc = datetime.fromtimestamp(stamp, timezone.utc)
    if basis.startswith("us_eastern"):
        moment = as_utc.replace(tzinfo=_US_EASTERN, fold=1)     # the hour that occurs twice: the later one
        return moment.astimezone(timezone.utc), basis
    return as_utc + timedelta(hours={"utc": 0, "utc_minus_4": 4}.get(basis, 5)), basis


# ---- US share prices ----
def us_close_available_date(trade_date: date) -> date:
    """Taipei date from which the prices of a US trading day may be used.

    The close, 16:00 in New York, is 04:00 (summer) or 05:00 (winter) of the next day in Taipei.
    """
    return trade_date + timedelta(days=1)
