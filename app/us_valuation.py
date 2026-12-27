"""Daily market value and multiples of the US companies, from the prices of us_price_source.py and the SEC numbers of
sec_edgar_source.py (the content of `pop.sec_financial`). Only reads the two local stores.

For a trading day T:
* **Reports.** Only versions with `available_date` <= T, as they were on T; later restatements do not reach back. An
  American date T includes what the SEC published until noon in New York (midnight in Taipei): a report of the same
  evening counts from the next day.
* **Market value** = the close that was paid x the diluted average shares of the newest report. The share count is moved to T by
  the splits after its filing date: a report states its shares for the splits before it was filed (SEC staff, SAB topic
  4.C). Spin-offs do not change the share count (`share_ratio`).
  All share classes are in the diluted average, and all are valued at the price of the listed class. The cover page's
  exact share count is not in `pop.sec_financial`.
* **P/E** = market value / net income of the parent's shareholders over four quarters. This is the price over the diluted
  earnings per share, without adding EPS of different share counts.
* **P/B** = market value / equity of the parent's shareholders; **P/S** = market value / revenue of four quarters.

A multiple that cannot be computed is None and its status says why (STATUSES). Nothing is estimated.
"""
from __future__ import annotations

import json
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Iterable, Optional

from . import sec_edgar_source, us_price_source as prices
from .pit import us_close_available_date

_TAIPEI = timezone(timedelta(hours=8))
SOURCE = f"{prices.SOURCE}; {sec_edgar_source.SOURCE}"
MAX_AGE_DAYS = 200              # from the end of the period: the third quarter lasts until the annual report, 92 + 90 days
MAX_GAP_DAYS = 3                # between the end of a quarter and the start of the next one
YEAR_DAYS = (350, 380)
SHARES_MAX_LAG_DAYS = 100       # the annual report has no fourth-quarter average: the third quarter is the newest one
RESTATED = 0.10
SUMS_DIFFER = 0.05              # between the two ways to add up a year
SHARE_CONFLICT = 0.25
SHARE_SCALE = 50                # some reports give thousands of shares as shares; no split or merger is that large
METRICS = frozenset({"net_income", "revenue", "equity", "diluted_shares", "eps_diluted"})
FOREIGN_FORMS = ("20-F", "40-F", "6-K")

STATUSES = {
    "ok": "有值",
    "loss": "近四季淨利為零或負，不計本益比",
    "negative_equity": "淨值為零或負，不計股價淨值比",
    "no_revenue": "近四季營收為零或負",
    "foreign_filer": "申報 20-F、40-F、6-K：幣別、ADR 換股比率或季報不足，無法可靠換算",
    "not_usd": "財報不是美元",
    "stale": f"最新財報的期末已超過 {MAX_AGE_DAYS} 天",
    "missing_net_income": "湊不出連續四季的歸屬母公司淨利",
    "missing_revenue": "湊不出連續四季的營收",
    "missing_equity": "沒有同一期末的歸屬母公司權益",
    "missing_shares": "沒有近期的稀釋股數",
    "share_count_conflict": "申報的股數和淨利除以 EPS 差 25% 以上，或和其他期差 50 倍以上（單位填錯，或只含一種股別）",
    "share_count_changed": "掛牌、大型合併或重整之後，還沒有整段期間都在那之後的平均股數",
    "restated_basis": "公司重編了去年同期（差 10% 以上）而其餘季度還沒重編，或兩種加總方式差 5% 以上（重編，或申報的標記有錯），不能相加",
    "different_security": "這一天之前的股價屬於另一種證券",
    "price_unverified": "無法確認當天實際成交價",
}


def _day(text: str) -> date:
    return date.fromisoformat(text)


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
    annual = periods.get("annual", {}).get(end)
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


def snapshot(rows: dict[tuple, dict]) -> dict[str, Any]:
    """The inputs of the multiples from the versions known on one day. `status` has the reason of every missing one."""
    newest = max(rows.values(), key=lambda r: r["available_at"])
    out: dict[str, Any] = {k: None for k in (
        "period_end", "net_income_ttm", "net_income_method", "net_income_basis", "revenue_ttm", "revenue_method", "equity",
        "equity_date", "shares", "shares_period_start", "shares_period_end", "shares_filing_date")}
    out["newest_accession"], out["newest_form"] = newest["accession_number"], newest["form"]
    status = dict.fromkeys(("shares", "net_income", "revenue", "equity"), "ok")
    out["status"] = status
    if newest["form"].startswith(FOREIGN_FORMS):
        out["status"] = dict.fromkeys(status, "foreign_filer")
        return out
    flows = [r for (name, unit, _, _), r in rows.items() if name in ("net_income", "revenue", "eps_diluted")
             and unit in ("USD", "USD/shares") and r["period_type"] != "other"]
    if not flows:
        in_dollars = any(unit.startswith("USD") for _, unit, _, _ in rows)
        out["status"] = {k: f"missing_{k}" for k in status} if in_dollars else dict.fromkeys(status, "not_usd")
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
    if equity is None:
        status["equity"] = "missing_equity"
    else:
        out.update(equity=equity["value"], equity_date=equity["period_end"])
        status["equity"] = "ok" if equity["value"] > 0 else "negative_equity"

    shares = _shares(rows, _day(end))
    if shares is None:
        status["shares"] = "missing_shares"
    else:
        out.update(shares=shares["value"], shares_period_start=shares["period_start"], shares_period_end=shares["period_end"], shares_filing_date=shares["filing_date"])
        usual = median(r["value"] for (name, _, _, _), r in rows.items() if name == "diluted_shares" and r["value"] > 0)
        if _conflict(rows, shares) or not 1 / SHARE_SCALE < shares["value"] / usual < SHARE_SCALE:
            status["shares"] = "share_count_conflict"
    return out


def bases(versions: Iterable[dict]) -> list[dict[str, Any]]:
    """One snapshot for every day on which new numbers changed something, oldest first (`basis_date`: Taipei date)."""
    rows: dict[tuple, dict] = {}
    out: list[dict[str, Any]] = []
    batch: list[dict] = []

    def close(day: str) -> None:
        for r in batch:
            rows[r["metric"], r["unit"], r["period_start"], r["period_end"]] = r
        if rows:
            found = snapshot(rows)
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


def valuation_day(bar: dict[str, Any], basis: dict[str, Any], events: list[dict[str, Any]], listed: str = "") -> dict[str, Any]:
    day, status = bar["trade_date"], basis["status"]
    out = {"trade_date": day, "basis_date": basis["basis_date"], "shares": None, "market_cap": None, "pe_ttm": None, "pb": None, "ps_ttm": None}
    reason, factor = status["shares"], None
    if any(e["event_kind"] == "different_security" and day < e["trade_date"] for e in events):
        reason = "different_security"
    elif bar["price_check"] == "failed":
        reason = "price_unverified"
    elif reason == "ok" and (_day(day) - _day(basis["shares_period_end"])).days > MAX_AGE_DAYS + SHARES_MAX_LAG_DAYS:
        reason = "stale"
    elif reason == "ok" and basis["shares_period_start"] < listed:
        reason = "share_count_changed"
    elif reason == "ok":
        factor = _share_factor(events, basis["shares_filing_date"], basis["shares_period_start"], day)
        reason = "ok" if factor else "share_count_changed"
    is_stale = basis["period_end"] is not None and (_day(day) - _day(basis["period_end"])).days > MAX_AGE_DAYS
    if reason == "ok" and is_stale:
        reason = "stale"
    out["market_cap_status"] = reason
    if reason == "ok":
        out["shares"] = round(basis["shares"] * factor)
        out["market_cap"] = round(bar["close"] * out["shares"])
    for name, part, value in (("pe", "net_income", "net_income_ttm"), ("pb", "equity", "equity"), ("ps", "revenue", "revenue_ttm")):
        why = reason if reason != "ok" else status[part]
        out[f"{name}_status"] = why
        if why == "ok":
            out["pb" if name == "pb" else f"{name}_ttm"] = round(out["market_cap"] / basis[value], 4)
    return out


def valuations(bars: list[dict[str, Any]], found: list[dict[str, Any]], until: str,
               share_issues: Iterable[date] = ()) -> list[dict[str, Any]]:
    """One row for every trading day from the first SEC numbers to `until`."""
    starts, events = [b["basis_date"] for b in found], [b for b in bars if b["event_kind"]]
    events += [{"trade_date": d.isoformat(), "event_kind": "share_issue", "share_ratio": None} for d in share_issues]
    # An average that began before the shares were listed has few of the shares sold at the listing.
    listed = (_day(bars[0]["trade_date"]) - timedelta(days=MAX_GAP_DAYS)).isoformat() if bars else ""
    out = []
    for bar in bars:
        n = bisect_right(starts, bar["trade_date"])
        if n and bar["trade_date"] <= until:
            out.append(valuation_day(bar, found[n - 1], events, listed))
    return out


def share_jumps(found: list[dict[str, Any]], bars: list[dict[str, Any]], explained: Iterable[date]) -> list[tuple[str, float]]:
    """(day, ratio) of every report whose share count differs by over 30% from the one before, without a split or an entry
    in EVENTS_FILE: a merger to be added there, or a real change (new shares sold, a convertible bond)."""
    events, known = [b for b in bars if b["share_ratio"]], [d.isoformat() for d in explained]
    out, before = [], None
    for b in (b for b in found if b["shares"] and b["status"]["shares"] == "ok"):
        if before and b["shares_period_end"] != before["shares_period_end"]:
            ratio = b["shares"] / before["shares"]
            for e in events:
                if before["shares_filing_date"] < e["trade_date"] <= b["shares_filing_date"]:
                    ratio /= e["share_ratio"]
            if not 1 / 1.3 <= ratio <= 1.3 and not any(before["shares_period_start"] < d <= b["shares_period_end"] for d in known) \
                    and before["shares_period_start"] >= bars[0]["trade_date"]:
                out.append((b["basis_date"], round(ratio, 2)))
        before = b
    return out


# ---------- store ----------
COLUMNS = ("basis_date", "shares", "market_cap", "pe_ttm", "pb", "ps_ttm", "market_cap_status", "pe_status", "pb_status", "ps_status")


def ciks(symbol: str) -> list[int]:
    return [cik for cik, row in sec_edgar_source.scope().items() if row.ticker == symbol]


def compute(symbol: str) -> dict[str, Any]:
    """Compute and store every day of one company. Days after the last SEC download are left out: a report may be missing."""
    versions, checked = [], None
    for cik in ciks(symbol):
        versions += sec_edgar_source.versions(cik)
        if sec_edgar_source.scope()[cik].note != "predecessor":
            checked = sec_edgar_source.last_checked(cik)
    if not versions or checked is None:
        raise prices.NoData(f"{symbol}: no SEC numbers on this machine")
    until = (checked.astimezone(_TAIPEI).date() - timedelta(days=1)).isoformat()
    found = bases(versions)
    today = prices.taipei_today().isoformat()
    changed = {"basis": 0, "valuation": 0}
    with prices.store(write=True) as db:
        run = prices.newest_run(db, symbol)
        bars = list(prices.latest_rows(db, "bar", "trade_date", symbol).values())
        issues = [d for d, e in prices.known_events(symbol).items() if e.kind == "share_issue"]
        days = valuations(bars, found, until, issues)

        def kind(old: Optional[dict]) -> str:
            return "first" if old is None or (old["obtained_date"] == today and old["change_type"] == "first") else "revised"

        known = prices.latest_rows(db, "basis", "basis_date", symbol)
        for row in found:
            old, content = known.get(row["basis_date"]), json.dumps(row, sort_keys=True)
            if not old or old["content"] != content:
                db.execute("INSERT OR REPLACE INTO basis VALUES (?,?,?,?,?)", (symbol, row["basis_date"], today, kind(old), content))
                changed["basis"] += 1
        known = prices.latest_rows(db, "valuation", "trade_date", symbol)
        for row in days:
            old = known.get(row["trade_date"])
            if old and all(old[c] == row[c] for c in COLUMNS):
                continue
            db.execute(f"INSERT OR REPLACE INTO valuation VALUES ({','.join('?' * 14)})",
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
    content = json.loads(row["content"])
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
