"""Daily market value and multiples of the US companies, from the prices of us_price_source.py and the SEC numbers of
sec_edgar_source.py (the content of `pop.sec_financial`). Only reads the two local stores.

For a trading day T:
* **Reports.** Only versions with `available_date` <= T, as they were on T; later restatements do not reach back. An
  American date T includes what the SEC published until noon in New York (midnight in Taipei): a report of the same
  evening counts from the next day.
* **Market value** = the close that was paid x the shares outstanding, the best number of the newest report (`shares_source`):
  `cover`, the count on the cover page a few days before the filing; `balance_sheet`, the count at the end of the period, also
  used when the cover only has a rounded number;
  `basic_average`, the average over the newest period; `diluted_average`, which also has options and convertible bonds. A
  count that does not fit the averages of the same report (`_fits`) has only one of several share classes, or is a slip,
  and is not used. All classes are valued at the
  price of the listed one.
* **Splits.** The count is moved to T by the splits after its filing date: a report states its shares for the splits before
  it was filed (SEC staff, SAB topic 4.C). A cover page that still had the count before
  such a split would not fit the averages. Spin-offs do not change the share count (`share_ratio`).
* **P/E** = the close / diluted earnings per share over four quarters, computed as close x diluted average shares / net income
  of the parent's shareholders, without adding EPS of different share counts. So it is not exactly market value / net income.
* **P/B** = market value / equity of the parent's shareholders; **P/S** = market value / revenue of four quarters.

**Foreign companies** (their newest report is a 20-F, 40-F or 6-K; DEPOSITARY_FILE) have no complete quarters, so everything
comes from the last annual report (`report_frequency` = `annual`), which can be 16 months old:
* The listed security may be a depositary share for several ordinary shares. Share counts are divided by the ratio on the
  filing date; later splits and changes of the ratio are in the prices' events like any other (`shares` = listed units).
* Profit, revenue and equity stay in the currency of the report. The market value is put into it with the newest H.10
  rate published by T (us_fx_source.py): `fx_rate`, units for one dollar. The translations that some companies print next to
  their own currency use the rate at the end of the year, and are not used.

A multiple that cannot be computed is None and its status says why (STATUSES). Nothing is estimated.
"""
from __future__ import annotations

import csv
import json
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from statistics import median
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional

from . import sec_edgar_source, us_fx_source, us_price_source as prices
from .pit import us_close_available_date

_TAIPEI = timezone(timedelta(hours=8))
SOURCE = f"{prices.SOURCE}; {sec_edgar_source.SOURCE}; {us_fx_source.SOURCE}"
# symbol, since, shares_per_unit: ordinary shares in one listed unit, from the cover page of the annual reports.
DEPOSITARY_FILE = Path(__file__).with_name("us_depositary_ratios.csv")
MAX_AGE_DAYS = 200              # from the end of the period: the third quarter lasts until the annual report, 92 + 90 days
# Annual reports filed some days after a split of the shares with the counts from before it. Their counts are dated on the
# last day of the period, so that the split still moves them. Two: Tower 20-F/A of 2012-08-10, Magna 40-F of 2015-03-27.
FILED_WITH_OLD_SHARES = {"0001178913-12-002248", "0001193125-15-109609"}
MAX_AGE_ANNUAL_DAYS = 500       # the same for a company with annual reports only: a year + the four months a 20-F may take
MAX_GAP_DAYS = 3                # between the end of a quarter and the start of the next one
YEAR_DAYS = (350, 380)
SHARES_MAX_LAG_DAYS = 100       # the annual report has no fourth-quarter average: the third quarter is the newest one
RESTATED = 0.10
SUMS_DIFFER = 0.05              # between the two ways to add up a year
SHARE_CONFLICT = 0.25
COUNT_RANGE = (0.85, 4.0)       # exact count / basic average of the same report; 90% of the quarterly reports are within 0.98 and 1.02
COUNT_AGREED = 0.7              # enough when the cover page and the balance sheet agree: a large buyback
COUNT_TO_DILUTED = 0.55         # below, the basic average has one class only too (Nextracker after its listing)
ROUNDED_DIGITS = 3              # a cover page with "2.5 billion" is up to 2% off: the balance sheet is better
COUNT_MAX_LAG_DAYS = 100        # between the day of the count on the cover page and the filing
EPS_MAX_ERROR = 0.02            # rounding of EPS, relative, up to which net income / EPS gives a share count
COUNT_MAX_LAG_ANNUAL_DAYS = 130  # a 20-F often has the count of the end of the year
USUAL_RANGE = (0.7, 1.4)        # a sum of classes / the median of the last three, without any average; / the average at most
# The exact counts of these leave out shares with the same rights, also on the cover page: exchangeable shares (LULU), class B (MBLY).
ONE_CLASS = frozenset({"LULU", "MBLY"})
# Foreign companies whose reports have every quarter in dollars and whose listed share is one ordinary share.
LIKE_DOMESTIC = frozenset({"ARM"})
SHARE_SCALE = 50                # some reports give thousands of shares as shares; no split or merger is that large
EXTRA_METRICS = frozenset({"cover_shares", "balance_shares", "basic_shares", "equity_from_total"})      # sec_edgar_source.valuation_facts
METRICS = EXTRA_METRICS | frozenset({"net_income", "revenue", "equity", "diluted_shares", "eps_diluted"})
FOREIGN_FORMS = ("20-F", "40-F", "6-K")

STATUSES = {
    "ok": "有值",
    "loss": "近四季淨利為零或負，不計本益比",
    "negative_equity": "淨值為零或負，不計股價淨值比",
    "no_revenue": "近四季營收為零或負",
    "foreign_filer": "申報 20-F、40-F、6-K，但換股比率還沒有查證（`app/us_depositary_ratios.csv`）",
    "not_usd": "財報不是美元",
    "missing_exchange_rate": f"財報幣別沒有匯率，或最近的匯率超過 {us_fx_source.MAX_AGE_DAYS} 天（只影響倍數，不影響市值）",
    "stale": f"最新財報的期末已超過 {MAX_AGE_DAYS} 天（只有年報的外國公司是 {MAX_AGE_ANNUAL_DAYS} 天）",
    "missing_net_income": "湊不出連續四季的歸屬母公司淨利",
    "missing_revenue": "湊不出連續四季的營收",
    "missing_equity": "沒有同一期末的歸屬母公司權益",
    "missing_shares": "沒有近期的流通股數或稀釋股數",
    "share_count_conflict": "申報的股數和淨利除以 EPS 差 25% 以上，或和其他期差 50 倍以上（單位填錯，或只含一種股別）",
    "share_count_changed": "掛牌、大型合併或重整之後，還沒有那之後的股數（本益比：還沒有整段期間都在那之後的平均股數）",
    "restated_basis": "公司重編了去年同期（差 10% 以上）而其餘季度還沒重編，或兩種加總方式差 5% 以上（重編，或申報的標記有錯），不能相加",
    "different_security": "這一天之前的股價屬於另一種證券",
    "price_unverified": "無法確認當天實際成交價",
}


def _day(text: str) -> date:
    return date.fromisoformat(text)


# ---------- foreign companies ----------
@lru_cache(maxsize=2)
def _read_ratios(path: Path, _mtime: int) -> dict[str, list[tuple[str, float]]]:
    out: dict[str, list[tuple[str, float]]] = {}
    with open(path, encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            out.setdefault(row["symbol"], []).append((row["since"], float(row["shares_per_unit"])))
    return {symbol: sorted(rows) for symbol, rows in out.items()}


def depositary_ratios(symbol: str) -> list[tuple[str, float]]:
    """[(first day, ordinary shares in one listed unit)], oldest first; empty for a company that is not in the file."""
    return _read_ratios(DEPOSITARY_FILE, DEPOSITARY_FILE.stat().st_mtime_ns).get(symbol, [])


def _ratio_on(ratios: list[tuple[str, float]], day: str) -> float:
    return next(ratio for since, ratio in reversed(ratios) if since <= day)


def _annual(rows: dict[tuple, dict]) -> tuple[dict[tuple, dict], str]:
    """The numbers of the last year in the currency of the report, under the names of dollar rows, and that currency.
    Next to it some companies give a translation into dollars."""
    years = [(end, unit.split("/")[0]) for (name, unit, _, end), r in rows.items() if name in ("net_income", "revenue", "eps_diluted")
             and r["period_type"] == "annual" and unit != "shares"]
    last = max((end for end, _ in years), default="")
    currency = next(iter(sorted({c for end, c in years if end == last and len(c) == 3}, key=lambda c: c == "USD")), "USD")
    names = {currency: "USD", f"{currency}/shares": "USD/shares", "shares": "shares"}
    return _mended({(name, names[unit], start, end): r for (name, unit, start, end), r in rows.items() if unit in names
                    and (r["period_type"] in ("annual", "instant")) and (end <= last or name in EXTRA_METRICS)}), currency


def _mended(rows: dict[tuple, dict]) -> dict[tuple, dict]:
    """Share counts with two faults of foreign reports corrected. Counts that are 1,000 times too small or too large next to
    the cover page (without one, the basic average): Camtek, Nova, GlobalFoundries, Stratasys. Years without a diluted
    average: it is then net income / diluted EPS, or the exact count when EPS has too few digits and agrees; in a year
    with a loss it is the basic average."""
    out = dict(rows)
    known = [[(end, r["value"]) for (name, _, _, end), r in rows.items() if name == wanted and r["value"] > 0] for wanted in ("cover_shares", "basic_shares")]
    known = known[0] or known[1]
    for key, r in rows.items():
        if key[0] in ("basic_shares", "diluted_shares", "balance_shares") and known and r["value"] > 0:
            ratio = r["value"] / min(known, key=lambda e: abs((_day(e[0]) - _day(key[3])).days))[1]
            for scale in (1000, 1 / 1000):
                if 0.2 <= ratio * scale <= 5:
                    out[key] = {**r, "value": r["value"] * scale}
    exact = sorted((end, r["value"]) for (name, _, _, end), r in out.items() if name in ("cover_shares", "balance_shares") and r["value"] > 0)
    for (name, unit, start, end), income in rows.items():
        key = ("diluted_shares", "shares", start, end)
        if name != "net_income" or unit != "USD" or key in out:
            continue
        eps, basic = rows.get(("eps_diluted", "USD/shares", start, end)), out.get(("basic_shares", "shares", start, end))
        value = basic["value"] if basic and income["value"] < 0 else None
        if value is None and eps and eps["value"] * income["value"] > 0 and eps["accession_number"] == income["accession_number"]:
            value, error = income["value"] / eps["value"], 0.005 / abs(eps["value"])
            if error > EPS_MAX_ERROR:
                known = basic["value"] if basic else next((v for e, v in reversed(exact) if abs((_day(e) - _day(end)).days) <= MAX_GAP_DAYS), None)
                value = known if known and abs(value / known - 1) <= error + EPS_MAX_ERROR else None
        if value:
            out[key] = {**income, "metric": "diluted_shares", "unit": "shares", "value": value, "from_eps": True}
    return out


# ---------- four quarters ----------
def _net_income_from_eps(rows: dict[tuple, dict]) -> dict[tuple, dict]:
    """Net income as diluted EPS x diluted shares of the same report, for companies that only tag the whole group's."""
    out = {}
    for (metric, unit, start, end), eps in rows.items():
        shares = rows.get(("diluted_shares", "shares", start, end)) if metric == "eps_diluted" and unit == "USD/shares" else None
        if shares and shares["accession_number"] == eps["accession_number"]:
            out["net_income", "USD", start, end] = {**eps, "metric": "net_income", "unit": "USD", "value": eps["value"] * shares["value"],
                                                    "is_derived": True, "previous_value": None}
    return out


def _periods(rows: dict[tuple, dict], metric: str) -> dict[str, dict[str, dict]]:
    """period type -> end -> row, in dollars. Of two rows with the same end the newer version."""
    out: dict[str, dict[str, dict]] = {}
    for (name, unit, _, end), row in rows.items():
        if name == metric and unit == "USD":
            of_type = out.setdefault(row["period_type"], {})
            if end not in of_type or row["available_at"] >= of_type[end]["available_at"]:
                of_type[end] = row
    return out


def _at(rows: dict[str, dict], end: date) -> Optional[dict]:
    """The row that ends on `end`, a few days more or less."""
    near = [e for e in rows if abs((_day(e) - end).days) <= MAX_GAP_DAYS]
    return rows[min(near, key=lambda e: abs((_day(e) - end).days))] if near else None


def four_quarters(rows: dict[tuple, dict], metric: str, end: str) -> Optional[dict[str, Any]]:
    """{"value", "method", "rows", "agrees"} of the year that ends on `end`: the annual number, else four quarters in a
    row, else the last year + this year so far - the same part of last year. `agrees` is False when the last two can both
    be computed and differ by more than SUMS_DIFFER (1% of the cases: restated, or tagged wrongly like Amazon's 10-K for 2012)."""
    periods = _periods(rows, metric)
    annual = periods.get("annual", {}).get(end) or periods.get("trailing_12m", {}).get(end)
    if annual:
        return {"value": annual["value"], "method": "annual", "rows": [annual], "agrees": True}
    chain, at = [], _day(end)
    for _ in range(4):
        row = _at(periods.get("quarter", {}), at)
        if row is None:
            break
        chain.append(row)
        at = _day(row["period_start"]) - timedelta(days=1)
    found = None
    if len(chain) == 4 and YEAR_DAYS[0] <= (_day(end) - _day(chain[-1]["period_start"])).days + 1 <= YEAR_DAYS[1]:
        found = {"value": sum(r["value"] for r in chain), "method": "quarters", "rows": chain, "agrees": True}
    for kind in ("quarter", "ytd_6m", "ytd_9m"):
        so_far = periods.get(kind, {}).get(end)
        year = so_far and _at(periods.get("annual", {}), _day(so_far["period_start"]) - timedelta(days=1))
        if not year:
            continue
        before = next((r for r in periods[kind].values() if abs((_day(r["period_start"]) - _day(year["period_start"])).days) <= MAX_GAP_DAYS), None)
        if before:
            value = year["value"] + so_far["value"] - before["value"]
            if found is None:
                return {"value": value, "method": "year_to_date", "rows": [so_far, year, before], "agrees": True}
            return {**found, "agrees": abs(found["value"] - value) <= SUMS_DIFFER * max(abs(found["value"]), abs(value))}
    return found


def _restated(found: dict[str, Any], rows: dict[tuple, dict], metric: str) -> bool:
    """Whether the parts of the sum do not belong together: the two sums differ, or the newest report
    restated a year-ago period by more than RESTATED while older parts of the sum still are on the old basis (a business
    sold or spun off, a merger)."""
    if found["method"] == "annual":
        return False
    if not found["agrees"]:
        return True
    newest = found["rows"][0]
    accession, last = newest["accession_number"], _day(newest["period_end"])
    if all(r["accession_number"] == accession for r in found["rows"]):
        return False
    for (name, unit, _, end), row in rows.items():
        if (name == metric and unit == "USD" and row["accession_number"] == accession and row["previous_value"] is not None
                and row["period_type"] == newest["period_type"] and abs((last - _day(end)).days - 365) <= 10):
            size = max(abs(row["previous_value"]), abs(found["value"]) / 4)
            return abs(row["value"] - row["previous_value"]) > RESTATED * size
    return False


# ---------- what was known ----------
def _shares(rows: dict[tuple, dict], end: date) -> Optional[dict]:
    """The average with the most recent middle of its period."""
    found = [r for (name, unit, _, _), r in rows.items() if name == "diluted_shares" and unit == "shares" and r["value"] > 0
             and r["period_type"] in ("quarter", "ytd_6m", "ytd_9m", "annual") and (end - _day(r["period_end"])).days <= SHARES_MAX_LAG_DAYS]
    middle = lambda r: _day(r["period_start"]) + (_day(r["period_end"]) - _day(r["period_start"])) / 2  # noqa: E731
    return max(found, key=lambda r: (middle(r), r["available_at"]), default=None)


def _conflict(rows: dict[tuple, dict], shares: dict) -> bool:
    """Whether the count does not fit net income / EPS of the same report: companies with two classes sometimes give one."""
    key = (shares["period_start"], shares["period_end"])
    eps, income = rows.get(("eps_diluted", "USD/shares", *key)), rows.get(("net_income", "USD", *key))
    if not eps or not income or len({r["accession_number"] for r in (eps, income, shares)}) > 1 or abs(eps["value"]) < 0.1:
        return False
    return abs(income["value"] / eps["value"] / shares["value"] - 1) > SHARE_CONFLICT


def _fits(count: float, basic: Optional[dict], diluted: Optional[dict], other: Optional[float], is_reset: bool, usual: Optional[float] = None) -> bool:
    """Whether an exact count can be the whole company's. `is_reset`: the average began before a merger or the listing, so
    the count may be far larger. `other`: the other exact count of the report, which must agree when there is no average.
    `usual`: for a count added up from the classes, the median of the last three. It is the yardstick for a report
    with neither, and such a sum must be near the average: a cover page may also list the units of a subsidiary (Broadcom 2016)."""
    agreed = bool(other) and abs(count / other - 1) <= 0.05
    if basic is None:
        return agreed or bool(usual) and not other and USUAL_RANGE[0] <= count / usual <= USUAL_RANGE[1]
    ratio = count / basic["value"]
    low, high = COUNT_AGREED if agreed else COUNT_RANGE[0], SHARE_SCALE if is_reset else USUAL_RANGE[1] if usual else COUNT_RANGE[1]
    return low <= ratio <= high and not (diluted and count < COUNT_TO_DILUTED * diluted["value"])


def _digits(count: float) -> int:
    """Significant digits: 2 for "2.5 billion"."""
    return len(str(round(count)).rstrip("0"))


def _outstanding(rows: dict[tuple, dict], end: date, resets: Iterable[str], max_lag: int = COUNT_MAX_LAG_DAYS) -> Optional[dict]:
    """{"value", "date", "source", "filing_date", "to_basic"} of the exact share count of the newest report, which covers
    the period that ends on `end`; None when it has none that can be trusted. `resets`: days of the listing and of mergers."""
    def averages(metric: str) -> list[dict]:
        return [r for (name, unit, start, _), r in rows.items() if name == metric and unit == "shares" and start and r["value"] > 0
                and abs((_day(r["period_end"]) - end).days) <= MAX_GAP_DAYS]

    newest = lambda found: max(found, key=lambda r: (r["available_at"], r["period_start"]), default=None)      # noqa: E731
    last = lambda found: max(found, key=lambda r: (r["period_end"], r["available_at"]), default=None)          # noqa: E731
    diluted = newest(averages("diluted_shares"))
    basic = newest(averages("basic_shares")) or diluted       # some reports only tag the diluted one
    cover = last(r for (name, _, _, _), r in rows.items() if name == "cover_shares" and _day(r["period_end"]) >= end - timedelta(days=MAX_GAP_DAYS)
                 and 0 <= (_day(r["filing_date"]) - _day(r["period_end"])).days <= max_lag)
    balance = last(r for (name, _, _, e), r in rows.items() if name == "balance_shares" and abs((_day(e) - end).days) <= MAX_GAP_DAYS)
    by_class = sorted((r["period_end"], r["value"]) for (name, _, _, _), r in rows.items() if name == "cover_shares" and (r.get("classes") or 0) > 1)
    is_sum = bool(cover) and (cover.get("classes") or 0) > 1
    order = [("cover", cover, balance), ("balance_sheet", balance, cover)]
    if cover and balance and _digits(cover["value"]) <= ROUNDED_DIGITS < _digits(balance["value"]):
        order.reverse()
    if is_sum and balance and cover["value"] > USUAL_RANGE[1] * balance["value"] and not any(balance["period_end"] < d <= cover["period_end"] for d in resets):
        order.reverse()                       # also after a merger, when the average says nothing
    for source, row, other in order:
        usual = median(value for _, value in by_class[-3:]) if row is cover and is_sum else None
        if row and _fits(row["value"], basic, diluted, other and other["value"],
                         any(basic and basic["period_start"] < d <= row["period_end"] for d in resets), usual):
            return {"value": row["value"], "date": row["period_end"], "source": source, "filing_date": row["filing_date"],
                    "to_basic": basic and row["value"] / basic["value"]}
    return None


def _basic(rows: dict[tuple, dict], diluted: dict) -> Optional[dict]:
    """The basic average of the period of `diluted` as an `_outstanding`, dated on the first day of the period: whatever
    changed the share count since then is not fully in it."""
    row = rows.get(("basic_shares", "shares", diluted["period_start"], diluted["period_end"]))
    if not row or not COUNT_TO_DILUTED <= row["value"] / diluted["value"] <= 1.02:
        return None
    return {"value": row["value"], "date": row["period_start"], "source": "basic_average", "filing_date": row["filing_date"], "to_basic": 1.0}


def snapshot(rows: dict[tuple, dict], resets: Iterable[str] = (), one_class: bool = False, like_domestic: bool = False,
             ratios: Iterable[tuple[str, float]] = ()) -> dict[str, Any]:
    """The inputs of the multiples from the versions known on one day. `status` has the reason of every missing one."""
    newest = max((r for r in rows.values() if r["metric"] not in EXTRA_METRICS), key=lambda r: r["available_at"])
    out: dict[str, Any] = {k: None for k in (
        "period_end", "net_income_ttm", "net_income_method", "net_income_basis", "revenue_ttm", "revenue_method", "equity",
        "equity_date", "equity_basis", "diluted_shares", "diluted_period_start", "diluted_period_end", "diluted_filing_date",
        "outstanding_shares", "outstanding_date", "outstanding_source", "outstanding_filing_date", "outstanding_to_basic")}
    out |= {"report_frequency": "quarterly", "currency": "USD", "shares_per_unit": 1.0}
    out["newest_accession"], out["newest_form"] = newest["accession_number"], newest["form"]
    status = dict.fromkeys(("diluted_shares", "net_income", "revenue", "equity"), "ok")
    out["status"] = status
    ratios = list(ratios)
    foreign = newest["form"].startswith(FOREIGN_FORMS) and not like_domestic
    if foreign:
        out["report_frequency"] = "annual"
        if not ratios:
            out["status"] = dict.fromkeys(status, "foreign_filer")
            return out
        rows, out["currency"] = _annual(rows)
    flows = [r for (name, unit, _, _), r in rows.items() if name in ("net_income", "revenue", "eps_diluted")
             and unit in ("USD", "USD/shares") and r["period_type"] != "other"]
    if not flows:
        in_dollars = any(unit.startswith("USD") for _, unit, _, _ in rows)
        out["status"] = {k: f"missing_{k}".replace("diluted_", "") for k in status} if in_dollars else dict.fromkeys(status, "not_usd")
        return out
    end = max(r["period_end"] for r in flows)
    out["period_end"] = end

    income, basis = four_quarters(rows, "net_income", end), "net_income"
    income_rows = rows
    if income is None:
        income_rows = _net_income_from_eps(rows)
        income, basis = four_quarters(income_rows, "net_income", end), "eps_x_shares"
    if income is None:
        status["net_income"] = "missing_net_income"
    elif _restated(income, income_rows, "net_income"):
        status["net_income"] = "restated_basis"
    else:
        if basis == "eps_x_shares":
            income["value"] = float(round(income["value"]))
        out.update(net_income_ttm=income["value"], net_income_method=income["method"], net_income_basis=basis)
        status["net_income"] = "ok" if income["value"] > 0 else "loss"

    revenue = four_quarters(rows, "revenue", end)
    if revenue is None:
        status["revenue"] = "missing_revenue"
    elif _restated(revenue, rows, "revenue"):
        status["revenue"] = "restated_basis"
    else:
        out.update(revenue_ttm=revenue["value"], revenue_method=revenue["method"])
        status["revenue"] = "ok" if revenue["value"] > 0 else "no_revenue"

    equity = _at({e: r for (name, unit, _, e), r in rows.items() if name == "equity" and unit == "USD"}, _day(end))
    basis = "parent"
    if equity is None:
        basis = "from_total"
        equity = _at({e: r for (name, _, _, e), r in rows.items() if name == "equity_from_total"}, _day(end))
    if equity is None:
        status["equity"] = "missing_equity"
    else:
        out.update(equity=equity["value"], equity_date=equity["period_end"], equity_basis=basis)
        status["equity"] = "ok" if equity["value"] > 0 else "negative_equity"

    shares = _shares(rows, _day(end))
    if shares is None:
        status["diluted_shares"] = "missing_shares"
    else:
        out.update(diluted_shares=shares["value"], diluted_period_start=shares["period_start"], diluted_period_end=shares["period_end"], diluted_filing_date=shares["filing_date"])
        usual = median([r["value"] for (name, _, _, _), r in rows.items() if name == "diluted_shares" and r["value"] > 0 and not r.get("from_eps")]
                       or [shares["value"]])
        if _conflict(rows, shares) or not 1 / SHARE_SCALE < shares["value"] / usual < SHARE_SCALE:
            status["diluted_shares"] = "share_count_conflict"
    count = None if one_class else _outstanding(rows, _day(end), resets, COUNT_MAX_LAG_ANNUAL_DAYS if foreign else COUNT_MAX_LAG_DAYS)
    if count is None and status["diluted_shares"] == "ok":
        count = _basic(rows, shares)
    if count:
        out.update({f"outstanding_{k}": count[k] for k in ("date", "source", "filing_date", "to_basic")}, outstanding_shares=count["value"])
    if foreign:                     # from ordinary shares to listed units
        for name in ("diluted", "outstanding"):
            if out[f"{name}_shares"]:
                out["shares_per_unit"] = _ratio_on(ratios, out[f"{name}_filing_date"])
                out[f"{name}_shares"] /= out["shares_per_unit"]
    return out


def bases(versions: Iterable[dict], resets: Iterable[str] = (), one_class: bool = False, like_domestic: bool = False,
          ratios: Iterable[tuple[str, float]] = ()) -> list[dict[str, Any]]:
    """One snapshot for every day on which new numbers changed something, oldest first (`basis_date`: Taipei date)."""
    rows: dict[tuple, dict] = {}
    out: list[dict[str, Any]] = []
    batch: list[dict] = []

    def close(day: str) -> None:
        for r in batch:
            rows[r["metric"], r["unit"], r["period_start"], r["period_end"]] = r
        if any(r["metric"] not in EXTRA_METRICS for r in rows.values()):
            found = snapshot(rows, resets, one_class, like_domestic, ratios)
            if not out or {k: v for k, v in out[-1].items() if k != "basis_date"} != found:
                out.append({"basis_date": day, **found})

    use = sorted((r for r in versions if r["metric"] in METRICS and not r["scale_suspect"]), key=lambda r: (r["available_date"], r["available_at"]))
    for n, row in enumerate(use):
        batch.append(row)
        if n + 1 == len(use) or use[n + 1]["available_date"] != row["available_date"]:
            close(row["available_date"])
            batch = []
    return out


# ---------- every day ----------
def _share_factor(events: list[dict[str, Any]], filed: str, period_start: str, day: str) -> Optional[float]:
    """New shares on `day` for one share of a report filed on `filed`. None: the average has days before an event that
    changed the share count by an unknown ratio (a merger)."""
    factor = 1.0
    for e in events:
        if e["trade_date"] > day:
            continue
        if e["share_ratio"] is None:
            if e["trade_date"] > period_start:
                return None
        elif e["trade_date"] > filed:
            factor *= e["share_ratio"]
    return factor


def _counted(basis: dict[str, Any], events: list[dict[str, Any]], first_day: str, day: str) -> Optional[float]:
    """The exact share count on the day; None when it is from before the listing or a merger."""
    if basis["outstanding_date"] < first_day:
        return None
    factor = _share_factor(events, basis["outstanding_filing_date"], basis["outstanding_date"], day)
    return factor and basis["outstanding_shares"] * factor


def _max_age(basis: dict[str, Any]) -> int:
    return MAX_AGE_ANNUAL_DAYS if basis["report_frequency"] == "annual" else MAX_AGE_DAYS


def _diluted(bar: dict[str, Any], basis: dict[str, Any], events: list[dict[str, Any]], listed: str) -> tuple[Optional[float], str]:
    """(diluted average shares on the day, status)."""
    day, reason = bar["trade_date"], basis["status"]["diluted_shares"]
    if reason != "ok":
        return None, reason
    if (_day(day) - _day(basis["diluted_period_end"])).days > _max_age(basis) + SHARES_MAX_LAG_DAYS:
        return None, "stale"
    if basis["diluted_period_start"] < listed:
        return None, "share_count_changed"
    factor = _share_factor(events, basis["diluted_filing_date"], basis["diluted_period_start"], day)
    return (basis["diluted_shares"] * factor, "ok") if factor else (None, "share_count_changed")


def valuation_day(bar: dict[str, Any], basis: dict[str, Any], events: list[dict[str, Any]], listed: str = "", first_day: str = "") -> dict[str, Any]:
    day, status = bar["trade_date"], basis["status"]
    rate = us_fx_source.rate_known_on(basis["currency"], day) if basis["currency"] != "USD" else None
    out = {"trade_date": day, "basis_date": basis["basis_date"], "report_frequency": basis["report_frequency"],
           "fx_date": rate and rate[0], "fx_rate": rate and rate[1], "shares": None, "shares_source": None, "market_cap": None,
           "pe_ttm": None, "pb": None, "ps_ttm": None}
    diluted, diluted_reason = _diluted(bar, basis, events, listed)
    shares, reason, source = diluted, diluted_reason, "diluted_average"
    if basis["outstanding_shares"]:
        counted = _counted(basis, events, first_day, day)
        shares, reason, source = (counted, "ok", basis["outstanding_source"]) if counted else (None, "share_count_changed", None)
    if status["diluted_shares"] in ("foreign_filer", "not_usd"):
        reason = diluted_reason = status["diluted_shares"]
    elif any(e["event_kind"] == "different_security" and day < e["trade_date"] for e in events):
        reason = diluted_reason = "different_security"
    elif bar["price_check"] == "failed":
        reason = diluted_reason = "price_unverified"
    elif basis["period_end"] is not None and (_day(day) - _day(basis["period_end"])).days > _max_age(basis):
        reason, diluted_reason = (r if r != "ok" else "stale" for r in (reason, diluted_reason))
    out["market_cap_status"] = reason
    if reason == "ok":
        out["shares"], out["shares_source"] = round(shares), source
        out["market_cap"] = round(bar["close"] * out["shares"])
    for name, part, value, why, amount in (
            ("pe", "net_income", "net_income_ttm", diluted_reason, diluted and bar["close"] * round(diluted)),
            ("pb", "equity", "equity", reason, out["market_cap"]), ("ps", "revenue", "revenue_ttm", reason, out["market_cap"])):
        if why == "ok" or name == "pe" and status[part] == "loss" and basis["report_frequency"] == "annual" and why in ("missing_shares", "share_count_conflict"):
            why = status[part]          # a loss gives no P/E whatever the count
        if why == "ok" and basis["currency"] != "USD" and not rate:
            why = "missing_exchange_rate"
        out[f"{name}_status"] = why
        if why == "ok":
            out["pb" if name == "pb" else f"{name}_ttm"] = round(round(amount) * (rate[1] if rate else 1) / basis[value], 4)
    return out


def valuations(bars: list[dict[str, Any]], found: list[dict[str, Any]], until: str,
               share_issues: Iterable[date] = ()) -> list[dict[str, Any]]:
    """One row for every trading day from the first SEC numbers to `until`."""
    starts, events = [b["basis_date"] for b in found], [b for b in bars if b["event_kind"]]
    events += [{"trade_date": d.isoformat(), "event_kind": "share_issue", "share_ratio": None} for d in share_issues]
    # An average that began before the shares were listed has few of the shares sold at the listing.
    listed = (_day(bars[0]["trade_date"]) - timedelta(days=MAX_GAP_DAYS)).isoformat() if bars else ""
    first_day = bars[0]["trade_date"] if bars else ""
    out = []
    for bar in bars:
        n = bisect_right(starts, bar["trade_date"])
        if n and bar["trade_date"] <= until:
            out.append(valuation_day(bar, found[n - 1], events, listed, first_day))
    return out


def share_jumps(found: list[dict[str, Any]], bars: list[dict[str, Any]], explained: Iterable[date]) -> list[tuple[str, float]]:
    """(day, ratio) of every report whose share count differs by over 30% from the one before, without a split or an entry
    in EVENTS_FILE: a merger to be added there, or a real change (new shares sold, a convertible bond)."""
    events, known = [b for b in bars if b["share_ratio"]], [d.isoformat() for d in explained]
    out, before = [], None
    for b in (b for b in found if b["diluted_shares"] and b["status"]["diluted_shares"] == "ok"):
        if before and b["diluted_period_end"] != before["diluted_period_end"]:
            ratio = b["diluted_shares"] / before["diluted_shares"]
            for e in events:
                if before["diluted_filing_date"] < e["trade_date"] <= b["diluted_filing_date"]:
                    ratio /= e["share_ratio"]
            if not 1 / 1.3 <= ratio <= 1.3 and not any(before["diluted_period_start"] < d <= b["diluted_period_end"] for d in known) \
                    and before["diluted_period_start"] >= bars[0]["trade_date"]:
                out.append((b["basis_date"], round(ratio, 2)))
        before = b
    return out


# ---------- store ----------
COLUMNS = ("basis_date", "report_frequency", "fx_date", "fx_rate", "shares", "shares_source", "market_cap", "pe_ttm", "pb", "ps_ttm", "market_cap_status", "pe_status", "pb_status", "ps_status")


def ciks(symbol: str) -> list[int]:
    return [cik for cik, row in sec_edgar_source.scope().items() if row.ticker == symbol]


def _whole_dollars(content: dict[str, Any]) -> dict[str, Any]:
    """Stored before 2026-12-30, EPS x shares kept its floating point noise (14694240.000000002): not a revision."""
    if content.get("net_income_basis") == "eps_x_shares":
        content["net_income_ttm"] = float(round(content["net_income_ttm"]))
    return content


def compute(symbol: str) -> dict[str, Any]:
    """Compute and store every day of one company. Days after the last SEC download are left out: a report may be missing."""
    versions, checked = [], None
    for cik in ciks(symbol):
        versions += [{**r, "filing_date": r["period_end"]} if r["accession_number"] in FILED_WITH_OLD_SHARES and r["unit"] == "shares" else r
                     for r in (*sec_edgar_source.versions(cik), *sec_edgar_source.valuation_facts(cik))]
        if sec_edgar_source.scope()[cik].note != "predecessor":
            checked = sec_edgar_source.last_checked(cik)
    if not versions or checked is None:
        raise prices.NoData(f"{symbol}: no SEC numbers on this machine")
    until = (checked.astimezone(_TAIPEI).date() - timedelta(days=1)).isoformat()
    today = prices.taipei_today().isoformat()
    changed = {"basis": 0, "valuation": 0}
    with prices.store(write=True) as db:
        run = prices.newest_run(db, symbol)
        bars = list(prices.latest_rows(db, "bar", "trade_date", symbol).values())
        issues = [d for d, e in prices.known_events(symbol).items() if e.kind == "share_issue"]
        found = bases(versions, [bars[0]["trade_date"], *(d.isoformat() for d in issues)], symbol in ONE_CLASS, symbol in LIKE_DOMESTIC,
                      depositary_ratios(symbol))
        days = valuations(bars, found, until, issues)

        def kind(old: Optional[dict]) -> str:
            return "first" if old is None or (old["obtained_date"] == today and old["change_type"] == "first") else "revised"

        known = prices.latest_rows(db, "basis", "basis_date", symbol)
        # A corrected number can leave a day without a change. Its stored row must not stay the newest version: from now
        # on it says what the basis before it says.
        for day in sorted(set(known) - {row["basis_date"] for row in found}):
            before = [row for row in found if row["basis_date"] < day]
            if before:
                found.append({**before[-1], "basis_date": day})
        found.sort(key=lambda row: row["basis_date"])
        for row in found:
            old, content = known.get(row["basis_date"]), json.dumps(row, sort_keys=True)
            if not old or json.dumps(_whole_dollars(json.loads(old["content"])), sort_keys=True) != content:
                db.execute("INSERT OR REPLACE INTO basis VALUES (?,?,?,?,?)", (symbol, row["basis_date"], today, kind(old), content))
                changed["basis"] += 1
        known = prices.latest_rows(db, "valuation", "trade_date", symbol)
        for row in days:
            old = known.get(row["trade_date"])
            if old and all(old[c] == row[c] for c in COLUMNS):
                continue
            db.execute(f"INSERT OR REPLACE INTO valuation VALUES ({','.join('?' * (4 + len(COLUMNS)))})",
                       (symbol, row["trade_date"], today, kind(old), *(row[c] for c in COLUMNS)))
            changed["valuation"] += 1
        if any(changed.values()) and run["obtained_date"] != today:     # today's update also has the valuation
            db.execute(f"INSERT OR REPLACE INTO run VALUES ({','.join('?' * 14)})",
                       (symbol, today, int(datetime.now(timezone.utc).timestamp()), *tuple(run)[3:]))
    explained = [d for d, e in prices.known_events(symbol).items() if e.share_ratio is None and e.kind != "stock_dividend"]
    return {**changed, "days": len(days), "until": until, "share_jumps": share_jumps(found, bars, explained)}


# ---------- reading ----------
def _valuation(row: Any) -> dict[str, Any]:
    normal = us_close_available_date(_day(row["trade_date"])).isoformat()
    revised = row["change_type"] == "revised"
    return {**{k: row[k] for k in ("symbol", "trade_date", *COLUMNS, "change_type", "obtained_date")},
            "available_date": max(normal, row["obtained_date"]) if revised else normal,
            "available_basis": "obtained" if revised else "us_close"}


def _basis(row: Any) -> dict[str, Any]:
    content = _whole_dollars(json.loads(row["content"]))
    status = content.pop("status")
    revised = row["change_type"] == "revised"
    return {"symbol": row["symbol"], **content, **{f"{k}_status": v for k, v in status.items()}, "change_type": row["change_type"],
            "available_date": max(row["basis_date"], row["obtained_date"]) if revised else row["basis_date"],
            "obtained_date": row["obtained_date"]}


def get_update(symbol: str, obtained_date: date) -> dict[str, Any]:
    key = (symbol, obtained_date.isoformat())
    with prices.store() as db:
        prices._run(db, symbol, obtained_date)
        days = db.execute("SELECT * FROM valuation WHERE symbol = ? AND obtained_date = ? ORDER BY trade_date", key).fetchall()
        found = db.execute("SELECT * FROM basis WHERE symbol = ? AND obtained_date = ? ORDER BY basis_date", key).fetchall()
    return {"symbol": symbol, "obtained_date": key[1], "count": len(days), "items": [_valuation(r) for r in days],
            "bases": [_basis(r) for r in found], "source": SOURCE}


def get_valuation(symbol: str, as_of: date) -> dict[str, Any]:
    """The newest trading day that was available on `as_of`."""
    if symbol in prices.ETFS:
        raise prices.NoData(f"{symbol} is an ETF: there is no valuation")
    day = as_of.isoformat()
    with prices.store() as db:
        prices.newest_run(db, symbol)
        rows = [_valuation(r) for r in db.execute(
            "SELECT * FROM valuation WHERE symbol = ? AND trade_date < ? ORDER BY trade_date DESC, obtained_date DESC LIMIT 40", (symbol, day))]
        rows = [r for r in rows if r["available_date"] <= day]
        if not rows:
            raise prices.NoData(f"no valuation of {symbol} was available on {as_of}: it starts with the first SEC numbers (2009 at the earliest)")
        item = rows[0]
        found = [_basis(r) for r in db.execute("SELECT * FROM basis WHERE symbol = ? AND basis_date = ? ORDER BY obtained_date DESC",
                                               (symbol, item["basis_date"]))]
        close = db.execute("SELECT close FROM bar WHERE symbol = ? AND trade_date = ? ORDER BY obtained_date DESC LIMIT 1",
                           (symbol, item["trade_date"])).fetchone()
    basis = next((b for b in found if b["available_date"] <= day), found[0])
    return {"symbol": symbol, "as_of": day, "data_date": item["trade_date"], "close": close["close"], "item": item, "basis": basis,
            "status_text": {k: STATUSES[item[k]] for k in ("market_cap_status", "pe_status", "pb_status", "ps_status")}, "source": SOURCE}
