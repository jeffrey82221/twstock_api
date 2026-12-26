"""臺指 VIX 試算值: an ESTIMATE of 30-day TAIEX option volatility, calculated here. It is not TAIFEX's official
TAIWAN VIX and differs from it (see "Differences").

Method: the Cboe VIX formula TAIFEX also uses, on TXO monthly contracts. The TAIFEX rules below come from search
engine extracts of its documents (VIX_book.pdf, 波動率指數問答; 2026-12-26); the site itself refuses programs.

- Terms: near month and next month, no weekly contracts. From two trading days before the near month's final settlement
  day the pair moves one month on; when the Lunar New Year closure lies in between, on the first trading day after it.
- Forward F: the TX contract of the same month (regular-session close). Without one, or when it is out of line with the
  options (`MAX_FORWARD_GAP`: a futures price held at its daily limit), put-call parity at the strike where call and
  put are closest, which is Cboe's own rule and TAIFEX's for limit days.
- K0 is the highest strike not above F. Puts below, calls above, the mean of both at K0.
- sigma^2 = 2/T * sum(dK/K^2 * e^(RT) * Q) - (F/K0 - 1)^2 / T, interpolated to 30 days. When both months lie
  on the same side of 30 days (after a roll) the one closest to 30 is used alone; extrapolating instead was 0.4 to 1.2
  points above the published values of 2026-12-14, 16 and 17, the single month 0.01 to 0.06.

Differences from the official index, all of them because free history has one row per contract and day:
- Q is the daily settlement price, not the mid quote at 13:45, so there is no filter for missing bids;
- one value per day; none of TAIFEX's smoothing of 15-second values;
- R is `RATE` for every day, TAIFEX interpolates TAIBOR. 1 percentage point of R moves the result by about 0.1%
  of its value (tests/source/test_taiwan_vix_estimate.py);
- T counts calendar days.

A day that cannot be calculated has `vix_estimate` None and a `reason`; nothing is filled in.

Point in time: settlement prices come out some time after the 13:45 close, and the free sources give no publication
time, so a day's value counts as available from the next calendar day (`available_date`) and today is never served.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Any, Optional

from . import taifex_source as tx

RATE = 0.015
TARGET_DAYS = 30
MIN_STRIKES = 5              # strikes with both a call and a put price; fewer is no market to read
MAX_FORWARD_GAP = 0.01       # futures vs. parity forward
TRUNCATED_EDGE_RATIO = 0.25  # see edge_ratio(); above it the answer says `strikes_truncated`
MIN_DATE = tx.OPTIONS_MIN_DATE
METHOD = "Cboe VIX 公式；TXO 近月與次近月每日結算價；本服務試算，非期交所官方 TAIWAN VIX"

# (final settlement day, day the pair moves on) of the months where holidays known in advance change "third Wednesday"
# or "the Monday before it". 2002-2026: checked against the last trading day of every TX contract. 2027: TWSE holiday
# schedule. Typhoon closures (2005-07-18, 2007-09-18, 2013-08-21) are left out: nobody knew them beforehand.
SCHEDULE = {
    "200401": (date(2004, 1, 27), date(2004, 1, 27)), "200702": (date(2007, 2, 26), date(2007, 2, 26)),
    "200706": (date(2007, 6, 20), date(2007, 6, 14)), "201002": (date(2010, 2, 22), date(2010, 2, 22)),
    "201006": (date(2010, 6, 17), date(2010, 6, 14)), "201502": (date(2015, 2, 24), date(2015, 2, 24)),
    "201802": (date(2018, 2, 21), date(2018, 2, 21)), "201806": (date(2018, 6, 20), date(2018, 6, 15)),
    "202102": (date(2021, 2, 17), date(2021, 2, 17)), "202106": (date(2021, 6, 16), date(2021, 6, 11)),
    "202301": (date(2023, 1, 30), date(2023, 1, 30)), "202409": (date(2024, 9, 18), date(2024, 9, 13)),
    "202602": (date(2026, 2, 23), date(2026, 2, 23)), "202709": (date(2027, 9, 16), date(2027, 9, 13)),
}
SCHEDULE_CHECKED_UNTIL = "202712"

Prices = dict[float, dict[str, float]]       # strike -> {"call": price, "put": price}


class NotComputable(Exception):
    """The day's prices do not allow an estimate; the text is the `reason` of the answer."""


def schedule(month: str) -> tuple[date, date]:
    """(final settlement day, first day on which `month` is no longer the near month)."""
    if month in SCHEDULE:
        return SCHEDULE[month]
    final = tx.nominal_final_day(month)
    assert final is not None, month
    return final, final - timedelta(days=2)


def pick_months(day: date, months: list[str]) -> list[str]:
    """Near and next month of `day` among the listed monthly contracts."""
    open_months = [m for m in sorted(months) if re.fullmatch(r"\d{6}", m) and schedule(m)[1] > day]
    if len(open_months) < 2:
        raise NotComputable(f"近月、次近月不足兩個（有結算價的月份：{'、'.join(open_months) or '無'}）")
    first, second = open_months[:2]
    after = f"{int(first[:4]) + int(first[4:]) // 12}{int(first[4:]) % 12 + 1:02d}"
    if second != after:
        raise NotComputable(f"次近月 {after} 沒有結算價")
    return [first, second]


def parity_forward(prices: Prices, years: float, rate: float = RATE) -> float:
    both = [k for k, p in prices.items() if len(p) == 2]
    if len(both) < MIN_STRIKES:
        raise NotComputable(f"買權與賣權都有結算價的履約價只有 {len(both)} 個，少於 {MIN_STRIKES} 個")
    strike = min(both, key=lambda k: (abs(prices[k]["call"] - prices[k]["put"]), k))
    return strike + math.exp(rate * years) * (prices[strike]["call"] - prices[strike]["put"])


def forward(prices: Prices, years: float, futures: Optional[float], rate: float = RATE) -> tuple[float, str]:
    parity = parity_forward(prices, years, rate)
    if not futures:
        return parity, "put_call_parity"
    if abs(futures / parity - 1) > MAX_FORWARD_GAP:
        return parity, "put_call_parity_futures_out_of_line"
    return futures, "tx_close"


def edge_ratio(prices: Prices, fwd: float) -> float:
    """How abruptly the listed strikes end: price of the outermost put or call over the at-the-money price. Near 0 the
    list reaches far enough. After a fast move it does not, and the missing options make the result too low: cutting
    complete lists of 122 days in 2023-2025 at 0.25 lowered it by 9% on average, at 0.5 by 16%, at 0.8 by 26%. The
    official index reads the same listed strikes and stays close to this one on such days (2020-03-19: 51.14 published,
    51.61 here), so the value is given and marked."""
    at_money = min((k for k, p in prices.items() if len(p) == 2), key=lambda k: abs(k - fwd))
    puts, calls = ([k for k, p in prices.items() if side in p] for side in ("put", "call"))
    return max(prices[min(puts)]["put"], prices[max(calls)]["call"]) / (sum(prices[at_money].values()) / 2)


def variance(prices: Prices, years: float, fwd: float, rate: float = RATE) -> tuple[float, int]:
    """(annual variance, strikes used) of one contract month."""
    below = [k for k, p in prices.items() if len(p) == 2 and k <= fwd]
    if not below or max(prices) <= fwd:
        raise NotComputable(f"遠期價格 {fwd:.0f} 超出有結算價的履約價範圍")
    k0 = max(below)
    used = []
    for strike in sorted(prices):
        p = prices[strike]
        price = (p["call"] + p["put"]) / 2 if strike == k0 else p.get("put" if strike < k0 else "call")
        if price:
            used.append((strike, price))
    total = 0.0
    for i, (strike, price) in enumerate(used):
        low, high = used[max(i - 1, 0)][0], used[min(i + 1, len(used) - 1)][0]
        width = (high - low) / (2 if 0 < i < len(used) - 1 else 1)
        total += width / strike ** 2 * math.exp(rate * years) * price
    result = 2 / years * total - (fwd / k0 - 1) ** 2 / years
    if result <= 0:
        raise NotComputable("變異數不是正數")
    return result, len(used)


def interpolate(near: tuple[int, float], far: tuple[int, float]) -> float:
    """Volatility index at 30 days from two (days, annual variance)."""
    (n1, v1), (n2, v2) = near, far
    if n1 >= TARGET_DAYS or n2 <= TARGET_DAYS:
        return 100 * math.sqrt(v1 if n1 >= TARGET_DAYS else v2)
    total = (n1 * v1 * (n2 - TARGET_DAYS) + n2 * v2 * (TARGET_DAYS - n1)) / (n2 - n1) / TARGET_DAYS
    if total <= 0:
        raise NotComputable("內插到 30 天的變異數不是正數")
    return 100 * math.sqrt(total)


def estimate(day: date, options: dict[str, Prices], futures: dict[str, float], rate: float = RATE) -> dict[str, Any]:
    """`options`: month -> prices, `futures`: month -> TX close. What could be worked out stays in the answer even
    when the estimate could not."""
    out: dict[str, Any] = {"vix_estimate": None, "reason": None, "near": None, "next": None}
    try:
        for slot, month in zip(("near", "next"), pick_months(day, list(options))):
            final = schedule(month)[0]
            days = (final - day).days
            term = out[slot] = {"contract_month": month, "final_settlement_date": final.isoformat(), "days": days,
                                "schedule_checked": month <= SCHEDULE_CHECKED_UNTIL, "strikes": None, "forward": None,
                                "forward_source": None, "edge_ratio": None, "volatility": None}
            fwd, term["forward_source"] = forward(options[month], days / 365, futures.get(month), rate)
            term["forward"] = round(fwd, 2)
            var, term["strikes"] = variance(options[month], days / 365, fwd, rate)
            term["edge_ratio"] = round(edge_ratio(options[month], fwd), 4)
            term["volatility"], term["_variance"] = round(100 * math.sqrt(var), 4), var
        near, far = out["near"], out["next"]
        out["vix_estimate"] = round(interpolate((near["days"], near["_variance"]), (far["days"], far["_variance"])), 2)
    except NotComputable as exc:
        month = next((t["contract_month"] for t in (out["next"], out["near"]) if t and t["volatility"] is None), None)
        out["reason"] = f"{month}：{exc}" if month else str(exc)
    terms = [t for t in (out["near"], out["next"]) if t]
    for term in terms:
        term.pop("_variance", None)
    out["strikes_truncated"] = any((t["edge_ratio"] or 0) > TRUNCATED_EDGE_RATIO for t in terms) if out["vix_estimate"] else None
    return out


async def _day(day: date, now: datetime) -> Optional[dict[str, Any]]:
    """The answer for one day, None when it was no trading day. Raises when a source is late or could not be asked."""
    today = now.date()
    futures, futures_source = await tx.day_record("tx_closes", day, today)
    if futures is None:
        if not await tx._is_closed(day, now):
            raise tx._not_yet("futures quotes", day)
        return None
    options, options_source = await tx.day_record("txo_settlements", day, today)
    if options is None and (today - day).days <= tx.RECENT_DAYS:
        raise tx._not_yet("option quotes", day)
    prices = {month: {float(k): {side: p for side, p in zip(("call", "put"), pair) if p} for k, pair in strikes.items()}
              for month, strikes in (options or {}).items() if strikes}
    return {**estimate(day, prices, futures), "sources": {"tx": futures_source, "txo": options_source}}


async def get_estimate(d: date, max_lookback_days: int = tx.MAX_LOOKBACK_DAYS, now: Optional[datetime] = None) -> dict[str, Any]:
    """Estimate of the latest trading day on or before `d` that was over before today (Taipei)."""
    now = now or datetime.now(tx.TAIPEI)
    floor = max(MIN_DATE, d - timedelta(days=max(max_lookback_days, 0)))
    day = min(d, now.date() - timedelta(days=1))
    while day >= floor:
        answer = await _day(day, now)
        if answer is not None:
            return {"found": True, "date": d.isoformat(), "data_date": day.isoformat(),
                    "available_date": (day + timedelta(days=1)).isoformat(), "is_official": False, "method": METHOD,
                    "price_basis": "daily_settlement", "rate": RATE, **answer}
        day -= timedelta(days=1)
    return {"found": False}
