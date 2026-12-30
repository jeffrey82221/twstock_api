"""TAIFEX daily market summary for 臺股期貨 (TX) and 臺指選擇權 (TXO).

Five tables: `futures` / `options` (每日交易行情), `pcr` (Put/Call 比 published by TAIFEX), `inst_futures` /
`inst_options` (三大法人). Each day of each table comes from the first of these that has it, and the answer names it
in `sources`:

1. `taifex_openapi`: the official OpenAPI (`taifex_openapi`), latest day only. Kept for good once fetched.
2. `finmind`: FinMind (`taifex_finmind`), for the other days. It has no Put/Call table.
3. `taifex_download`: the CSV download of www.taifex.com.tw, one month per request. Off unless
   `TAIFEX_DOWNLOAD=1`: since 2026-12-25 the site answers programs with a Cloudflare challenge. After one, nothing is
   sent to it for 6 hours, whatever the table.

Published and computed Put/Call numbers are never mixed: `put_volume` … `put_call_oi_ratio_pct` are TAIFEX's own and
null when its table is not available; `quotes_*`, `pcr_volume` and `pcr_oi` are computed here from the quotes.

FinMind against everything the download had delivered (2026-12-26): the same 7,052 trading days since 1998, no
difference in 122,180 futures values (after the `change` rule of the first day), 63,075 三大法人 values, or the
option sums of 304 days.

三大法人 are served from 2018-06-05, the first day FinMind has (every trading day since, checked 2026-12-26). That start
is fixed; only the TAIFEX download is limited to the last three years, which move on every day.

Point in time: TAIFEX publishes a trading day's quotes after the regular session closes (13:45) and the
三大法人 tables around 15:00. The after-hours session (盤後, since 2017-05-15) that runs from 15:00 on the
previous trading day to 05:00 is reported under the next trading day, as TAIFEX does. A day's data is
therefore known on its `data_date`, after the close. For today (Taipei), a day without the regular
session rows or without the Put/Call row is still incomplete: it is skipped and nothing is cached. A past day that
no source has yet is an error (retry later), not a holiday: see `_is_closed`.
"""
from __future__ import annotations

import asyncio
import csv
import gzip
import io
import json
import os
import re
import time
from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx

from . import taifex_finmind, taifex_openapi, taifex_store
from .errors import CHALLENGE_MARKER, UpstreamBlockedError, is_cloudflare_challenge
from .local_dirs import TMP, local_dir
from .sources import SourceError, UpstreamFetchError, _classify_http_exc, _record_source_error

BASE_URL = "https://www.taifex.com.tw/cht/3/"
HOST = "www.taifex.com.tw"
SOURCE = "TAIFEX 臺灣期貨交易所（實際取得管道見 sources）"
OPENAPI, FINMIND, DOWNLOAD = "taifex_openapi", "finmind", "taifex_download"
TAIPEI = ZoneInfo("Asia/Taipei")

FUTURES_MIN_DATE = date(1998, 7, 21)   # 臺股期貨 TX first trading day (probe: 1998/07 download starts 07/21)
OPTIONS_MIN_DATE = date(2001, 12, 24)  # 臺指選擇權 TXO first trading day; pcRatioDown also starts here
INSTITUTIONAL_MIN_DATE = date(2018, 6, 5)  # first day of 三大法人 in FinMind; nothing free is older
INSTITUTIONAL_WINDOW_YEARS = 3         # 三大法人 of the download only: trading days of the last three years
MAX_LOOKBACK_DAYS = 14                 # longest TAIFEX closure (Lunar New Year) is under two weeks
CACHE_ROOT = local_dir(TMP / "taifex_cache" / "v2")  # v2: options cached per expiry
CURRENT_MONTH_TTL_S = 30 * 60
MIN_REQUEST_INTERVAL_S = 1.0
RETRIES = 3
RECENT_DAYS = 14                       # a day this recent may still be missing because a source is late
CLOSED_AFTER_HOUR = 6                  # next morning: a day the OpenAPI does not have by then was no trading day
TOTAL_BUDGET_S = 40.0                  # below Postgres' 45 s http.timeout_msec

DATASETS: dict[str, dict[str, Any]] = {
    "futures": {
        "path": "futDataDown", "min_date": FUTURES_MIN_DATE,
        "params": {"down_type": "1", "commodity_id": "TX", "commodity_id2": ""},
        "required": ("交易日期", "契約", "到期月份(週別)", "開盤價", "最高價", "最低價", "收盤價", "漲跌價",
                     "成交量", "結算價", "未沖銷契約數", "交易時段"),
    },
    "options": {
        "path": "optDataDown", "min_date": OPTIONS_MIN_DATE,
        "params": {"down_type": "1", "commodity_id": "TXO", "commodity_id2": ""},
        "required": ("交易日期", "契約", "到期月份(週別)", "履約價", "買賣權", "成交量", "未沖銷契約數", "交易時段"),
    },
    "pcr": {
        "path": "pcRatioDown", "min_date": OPTIONS_MIN_DATE, "params": {},
        "required": ("日期", "賣權成交量", "買權成交量", "買賣權成交量比率%", "賣權未平倉量", "買權未平倉量",
                     "買賣權未平倉量比率%"),
    },
    "inst_futures": {
        "path": "futContractsDateDown", "min_date": None, "params": {"commodityId": "TXF"},
        "required": ("日期", "商品名稱", "身份別", "多方交易口數", "空方交易口數", "多空交易口數淨額",
                     "多方未平倉口數", "空方未平倉口數", "多空未平倉口數淨額", "多空未平倉契約金額淨額(千元)"),
    },
    "inst_options": {
        "path": "callsAndPutsDateDown", "min_date": None, "params": {"commodityId": "TXO"},
        "required": ("日期", "商品名稱", "買賣權別", "身份別", "買方交易口數", "賣方交易口數", "交易口數買賣淨額",
                     "買方未平倉口數", "賣方未平倉口數", "未平倉口數買賣淨額", "未平倉契約金額買賣淨額(千元)"),
    },
}

IDENTITY_EN = {"自營商": "dealer", "投信": "investment_trust", "外資及陸資": "foreign", "外資": "foreign"}
# Rejections TAIFEX answers with an HTML alert instead of a CSV: a range it does not serve (before the
# first trading day, more than one month, outside the 三大法人 three-year window, or with no trading day).
_REJECTED = re.compile(r"日期時間錯誤|DateTime error|無法查詢|查無資料")

_memory_cache: dict[tuple[str, date, date], tuple[float, dict[str, Any]]] = {}
_request_lock = asyncio.Lock()
_last_request_at = 0.0


def taipei_today() -> date:
    return datetime.now(TAIPEI).date()


def institutional_floor(today: Optional[date] = None) -> date:
    """First date the 三大法人 *download* still serves: the same calendar day three years ago."""
    today = today or taipei_today()
    try:
        return today.replace(year=today.year - INSTITUTIONAL_WINDOW_YEARS)
    except ValueError:  # 02-29
        return today.replace(year=today.year - INSTITUTIONAL_WINDOW_YEARS, day=28)


# ----------------------------------------------------------------------------- parsing

def _number(value: Any) -> Optional[float]:
    if value is None:
        return None
    text = str(value).strip().replace(",", "").rstrip("%")
    if text in {"", "-", "--", "NULL"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _price(value: Any) -> Optional[float]:
    """A futures price: TAIFEX writes 0 where there is none (I052: the expiring contract's 結算價 on its final
    settlement day, since 2008-12), and no TX price is ever 0, so 0 becomes None like `-`."""
    number = _number(value)
    return number if number else None


_PRICE_FIELDS = ("open", "high", "low", "close", "settlement_price")


def drop_zero_prices(futures: dict[str, Any]) -> dict[str, Any]:
    """Apply the `_price` rule to an already-parsed futures day (month files cached before I052 still hold 0.0)."""
    out = {**futures, **{k: (futures.get(k) or None) for k in _PRICE_FIELDS if k in futures}}
    night = futures.get("after_hours")
    if night:
        out["after_hours"] = {**night, **{k: (night.get(k) or None) for k in _PRICE_FIELDS if k in night}}
    return out


def _int(value: Any) -> Optional[int]:
    number = _number(value)
    return None if number is None else int(round(number))


def _iso(value: Any) -> Optional[str]:
    text = str(value or "").strip()
    try:
        return datetime.strptime(text, "%Y/%m/%d").date().isoformat()
    except ValueError:
        return None


class Rejected(Exception):
    """TAIFEX refused the date range with an HTML alert (no data for that range)."""


def decode_csv(content: bytes, dataset: str) -> list[dict[str, str]]:
    """Decode a TAIFEX download (MS950 CSV) into dict rows.

    Raises `Rejected` for TAIFEX's own "no data for this range" alert page and `UpstreamFetchError` for any
    other non-CSV answer (block page, changed layout): those must not be cached as "no trading day".
    """
    head = content[:4096].lstrip()
    if head[:1] == b"<" or b"<html" in head.lower() or b"<!doctype" in head.lower():
        text = content.decode("utf-8", errors="replace")
        alert = re.search(r'alert\("([^"]*)"', text)
        if alert and _REJECTED.search(alert.group(1)):
            raise Rejected(alert.group(1))
        raise UpstreamFetchError(f"TAIFEX {dataset}: unexpected HTML response {text[:120]!r}")
    if head.startswith(b"error code"):
        raise UpstreamFetchError(f"TAIFEX {dataset}: {head[:40].decode('ascii', 'replace')}")
    text = content.decode("cp950", errors="replace").lstrip("\ufeff")
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header:
        raise UpstreamFetchError(f"TAIFEX {dataset}: empty response")
    header = [h.strip() for h in header]
    missing = [field for field in DATASETS[dataset]["required"] if field not in header]
    if missing:
        raise UpstreamFetchError(f"TAIFEX {dataset}: layout changed, missing {missing}; header={header}")
    rows = []
    for raw in reader:
        if not raw or not any(cell.strip() for cell in raw):
            continue
        rows.append({name: (raw[i].strip() if i < len(raw) else "") for i, name in enumerate(header)})
    return rows


def _single_month(contract_month: str) -> bool:
    """A plain contract month (`202412`), not a calendar spread (`202501/202509`) or weekly (`202412W1`)."""
    return bool(re.fullmatch(r"\d{6}", contract_month))


def parse_futures(rows: list[dict[str, str]]) -> dict[str, dict[str, Any]]:
    by_date: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        day = _iso(row["交易日期"])
        if day and row["契約"] == "TX":
            by_date.setdefault(day, []).append(row)
    result: dict[str, dict[str, Any]] = {}
    for day, day_rows in by_date.items():
        singles = [r for r in day_rows if _single_month(r["到期月份(週別)"])]
        regular = [r for r in singles if r["交易時段"] == "一般"]
        after = [r for r in singles if r["交易時段"] == "盤後"]
        if not regular:
            continue  # only the night session is out yet (today before the close)
        front = min(regular, key=lambda r: r["到期月份(週別)"])
        month = front["到期月份(週別)"]
        night = next((r for r in after if r["到期月份(週別)"] == month), None)
        regular_volume = sum(_int(r["成交量"]) or 0 for r in regular)
        after_volume = sum(_int(r["成交量"]) or 0 for r in after)
        result[day] = {
            "commodity": "TX",
            "contract_month": month,
            "open": _price(front["開盤價"]), "high": _price(front["最高價"]),
            "low": _price(front["最低價"]), "close": _price(front["收盤價"]),
            "change": _number(front["漲跌價"]),
            "settlement_price": _price(front["結算價"]),
            "volume": _int(front["成交量"]),
            "open_interest": _int(front["未沖銷契約數"]),
            "after_hours": None if night is None else {
                "open": _price(night["開盤價"]), "high": _price(night["最高價"]),
                "low": _price(night["最低價"]), "close": _price(night["收盤價"]),
                "volume": _int(night["成交量"]),
            },
            "regular_volume": regular_volume,
            "after_hours_volume": after_volume,
            "total_volume": regular_volume + after_volume,
            "total_open_interest": sum(_int(r["未沖銷契約數"]) or 0 for r in regular),
            "contract_months": len(regular),
        }
    return result


def parse_options(rows: list[dict[str, str]]) -> dict[str, dict[str, Any]]:
    """Sum TXO per-strike quotes per day and expiry: volume over both sessions, regular-session open interest.

    Kept per expiry (`by_expiry[code] = [call_volume, put_volume, call_oi, put_oi]`) because TAIFEX's Put/Call
    table leaves out the open interest of contracts whose final settlement day is that day (their OI goes to
    zero at settlement) while the quote table still lists it; `summarize_options` applies that rule.
    """
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        day = _iso(row["交易日期"])
        if not day or row["契約"] != "TXO":
            continue
        side = {"買權": 0, "賣權": 1}.get(row["買賣權"])
        if side is None:
            continue
        agg = result.setdefault(day, {"by_expiry": {}, "regular_rows": 0})
        cell = agg["by_expiry"].setdefault(row["到期月份(週別)"].strip(), [0, 0, 0, 0])
        cell[side] += _int(row["成交量"]) or 0
        if row["交易時段"] == "一般":
            cell[2 + side] += _int(row["未沖銷契約數"]) or 0
            agg["regular_rows"] += 1
    return {day: agg for day, agg in result.items() if agg["regular_rows"]}


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def nominal_final_day(code: str) -> Optional[date]:
    """Scheduled final settlement day of a TXO expiry code, before holiday postponement.

    `YYYYMM` → third Wednesday; `YYYYMMWn` → n-th Wednesday (weekly, since 2012); `YYYYMMFn` → n-th Friday
    (Friday weekly, since 2025). Unknown codes → None (never treated as expiring).
    """
    match = re.fullmatch(r"(\d{4})(\d{2})(?:([WF])(\d))?", code)
    if not match:
        return None
    year, month = int(match.group(1)), int(match.group(2))
    try:
        if match.group(3) is None:
            return _nth_weekday(year, month, 2, 3)
        nominal = _nth_weekday(year, month, 2 if match.group(3) == "W" else 4, int(match.group(4)))
    except ValueError:
        return None
    return nominal if nominal.month == month else None  # e.g. a fifth Wednesday that the month lacks


def expires_on(code: str, day: date, trading_days: set[str]) -> bool:
    """True when `day` is the final settlement day of `code`: the first trading day on or after its scheduled
    day (TAIFEX postpones a holiday to the next trading day). Uses only trading days up to `day` (no look-ahead)."""
    nominal = nominal_final_day(code)
    if nominal is None or nominal > day:
        return False
    probe = nominal
    while probe < day:
        if probe.isoformat() in trading_days:
            return False  # it already settled on an earlier trading day
        probe += timedelta(days=1)
    return True


def summarize_options(quotes: dict[str, Any], day: date, trading_days: set[str]) -> dict[str, Any]:
    call_vol = put_vol = call_oi = put_oi = exp_call_oi = exp_put_oi = 0
    expiring = []
    for code, (cv, pv, coi, poi) in sorted(quotes["by_expiry"].items()):
        call_vol += cv
        put_vol += pv
        if expires_on(code, day, trading_days):
            expiring.append(code)
            exp_call_oi += coi
            exp_put_oi += poi
        else:
            call_oi += coi
            put_oi += poi
    return {
        "call_volume": call_vol, "put_volume": put_vol, "call_open_interest": call_oi, "put_open_interest": put_oi,
        "expiring": expiring, "expiring_call_open_interest": exp_call_oi, "expiring_put_open_interest": exp_put_oi,
        "regular_rows": quotes["regular_rows"], "expiries": len(quotes["by_expiry"]),
    }


def parse_pcr(rows: list[dict[str, str]]) -> dict[str, dict[str, Any]]:
    result = {}
    for row in rows:
        day = _iso(row["日期"])
        if not day:
            continue
        result[day] = {
            "put_volume": _int(row["賣權成交量"]), "call_volume": _int(row["買權成交量"]),
            "put_call_volume_ratio_pct": _number(row["買賣權成交量比率%"]),
            "put_open_interest": _int(row["賣權未平倉量"]), "call_open_interest": _int(row["買權未平倉量"]),
            "put_call_oi_ratio_pct": _number(row["買賣權未平倉量比率%"]),
        }
    return result


def parse_inst_futures(rows: list[dict[str, str]]) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        day = _iso(row["日期"])
        identity = row["身份別"]
        if not day or identity not in IDENTITY_EN:
            continue
        result.setdefault(day, []).append({
            "identity": identity, "identity_en": IDENTITY_EN[identity],
            "long_trade_volume": _int(row["多方交易口數"]), "short_trade_volume": _int(row["空方交易口數"]),
            "net_trade_volume": _int(row["多空交易口數淨額"]),
            "long_open_interest": _int(row["多方未平倉口數"]), "short_open_interest": _int(row["空方未平倉口數"]),
            "net_open_interest": _int(row["多空未平倉口數淨額"]),
            "net_open_interest_amount_thousand": _int(row["多空未平倉契約金額淨額(千元)"]),
        })
    return result


def parse_inst_options(rows: list[dict[str, str]]) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        day = _iso(row["日期"])
        identity = row["身份別"]
        call_put = row["買賣權別"].upper()
        if not day or identity not in IDENTITY_EN or call_put not in ("CALL", "PUT"):
            continue
        result.setdefault(day, []).append({
            "call_put": call_put, "identity": identity, "identity_en": IDENTITY_EN[identity],
            "buy_trade_volume": _int(row["買方交易口數"]), "sell_trade_volume": _int(row["賣方交易口數"]),
            "net_trade_volume": _int(row["交易口數買賣淨額"]),
            "buy_open_interest": _int(row["買方未平倉口數"]), "sell_open_interest": _int(row["賣方未平倉口數"]),
            "net_open_interest": _int(row["未平倉口數買賣淨額"]),
            "net_open_interest_amount_thousand": _int(row["未平倉契約金額買賣淨額(千元)"]),
        })
    return result


def parse_tx_closes(rows: list[dict[str, str]]) -> dict[str, dict[str, float]]:
    """Regular-session close of every TX contract month that traded: `{day: {"203103": 100.0}}`."""
    result: dict[str, dict[str, float]] = {}
    for row in rows:
        day, month, close = _iso(row["交易日期"]), row["到期月份(週別)"].strip(), _price(row["收盤價"])
        if day and row["契約"] == "TX" and row["交易時段"] == "一般" and _single_month(month):
            result.setdefault(day, {}).update({month: close} if close else {})
    return result


def parse_txo_settlements(rows: list[dict[str, str]]) -> dict[str, dict[str, dict[str, list[Optional[float]]]]]:
    """Settlement prices of the monthly TXO contracts: `{day: {"203103": {"100.0": [call, put]}}}`."""
    result: dict[str, dict[str, dict[str, list[Optional[float]]]]] = {}
    for row in rows:
        day, month, price = _iso(row["交易日期"]), row["到期月份(週別)"].strip(), _price(row["結算價"])
        side = {"買權": 0, "賣權": 1}.get(row["買賣權"])
        if day and side is not None and row["契約"] == "TXO" and row["交易時段"] == "一般" and _single_month(month):
            strikes = result.setdefault(day, {}).setdefault(month, {})
            if price:
                strikes.setdefault(str(_number(row["履約價"])), [None, None])[side] = price
    return result


PARSERS = {
    "futures": parse_futures, "options": parse_options, "pcr": parse_pcr,
    "inst_futures": parse_inst_futures, "inst_options": parse_inst_options,
    "tx_closes": parse_tx_closes, "txo_settlements": parse_txo_settlements,
}
# Second reading of the same table (for `taiwan_vix_estimate`): one FinMind answer is stored under both names. The
# download is not used for these.
TABLE_OF = {"tx_closes": "futures", "txo_settlements": "options"}


# ----------------------------------------------------------------------------- fetching

def _cache_path(dataset: str, start: date, end: date) -> Path:
    return CACHE_ROOT / dataset / f"{start:%Y%m%d}_{end:%Y%m%d}.json.gz"


def _cache_read(path: Path) -> Optional[dict[str, Any]]:
    if not path.exists():
        return None
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None


def _cache_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    temporary.replace(path)


async def _post(dataset: str, start: date, end: date) -> bytes:
    """One polite POST (serialised, ≥ 1 s apart) with retries on 5xx / Cloudflare 520 / timeouts. After a challenge
    page nothing is sent for `taifex_store.COOLDOWN_S`."""
    global _last_request_at
    spec = DATASETS[dataset]
    url = BASE_URL + spec["path"]
    data = dict(spec["params"], queryStartDate=f"{start:%Y/%m/%d}", queryEndDate=f"{end:%Y/%m/%d}")
    last_exc: Optional[Exception] = None
    for attempt in range(RETRIES):
        async with _request_lock:
            until = taifex_store.cooldown_until(HOST)
            if until:
                message = f"{CHALLENGE_MARKER} left alone until {until:%Y-%m-%d %H:%M}Z after a challenge page"
                _record_source_error(SourceError(source="TAIFEX", url=f"{url} {data}", status_code=403,
                                                 message=message, is_rate_limited=True))
                raise UpstreamBlockedError(f"TAIFEX {spec['path']} {start}..{end}: {message}")
            wait = MIN_REQUEST_INTERVAL_S - (time.monotonic() - _last_request_at)
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
                    response = await client.post(url, data=data)
                    response.raise_for_status()
                    return response.content
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if isinstance(exc, httpx.HTTPStatusError) and is_cloudflare_challenge(exc.response):
                    taifex_store.start_cooldown(HOST)
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                if status is not None and status < 500:
                    break
            finally:
                _last_request_at = time.monotonic()
        await asyncio.sleep(2 * (attempt + 1))
    status, message, rate_limited = _classify_http_exc(last_exc, f"{url}?{data}")
    blocked = isinstance(last_exc, httpx.HTTPStatusError) and is_cloudflare_challenge(last_exc.response)
    if blocked:
        message = f"{CHALLENGE_MARKER} {message}"
    _record_source_error(SourceError(source="TAIFEX", url=f"{url} {data}", status_code=status,
                                     message=message, is_rate_limited=rate_limited))
    error = UpstreamBlockedError if blocked else UpstreamFetchError
    raise error(f"TAIFEX {spec['path']} {start}..{end}: {message}")


def month_window(dataset: str, year: int, month: int, today: date) -> Optional[tuple[date, date]]:
    """The part of (year, month) that `dataset` can serve as of `today`, or None."""
    start = date(year, month, 1)
    end = min(date(year, month, monthrange(year, month)[1]), today)
    floor = DATASETS[dataset]["min_date"] or institutional_floor(today)
    start = max(start, floor)
    return (start, end) if start <= end else None


async def fetch_month(
    dataset: str, year: int, month: int, today: Optional[date] = None, end_cap: Optional[date] = None,
) -> dict[str, Any]:
    """Per-day summaries of one dataset for one calendar month of the CSV download (cached).

    Months that ended before today are immutable: cached on disk forever. The current month is kept in
    memory for 30 minutes, because today's rows appear in the afternoon. `end_cap` (current month only)
    ends the window at the latest trading day already known: the 三大法人 downloads reject a range that
    ends after the last published day (`alert("日期時間錯誤")` on a Sunday for 12/01–12/20).
    """
    today = today or taipei_today()
    window = month_window(dataset, year, month, today)
    if window is None:
        return {}
    start, end = window
    complete = date(year, month, monthrange(year, month)[1]) < today
    if not complete and end_cap is not None:
        end = min(end, end_cap)
        if start > end:
            return {}
    path = _cache_path(dataset, start, end)
    if complete:
        cached = _cache_read(path)
        if cached is not None:
            return cached["days"]
    else:
        hit = _memory_cache.get((dataset, start, end))
        if hit and time.monotonic() - hit[0] < CURRENT_MONTH_TTL_S:
            return hit[1]
    content = await _post(dataset, start, end)
    try:
        days = PARSERS[dataset](decode_csv(content, dataset))
    except Rejected as exc:
        if DATASETS[dataset]["min_date"] is not None:
            # Quotes and Put/Call answer a weekend-only window with an empty CSV; an alert for a window
            # inside their coverage is an anomaly, not "no trading day" — do not cache it as empty.
            message = f"TAIFEX {dataset} rejected {start}..{end}: {exc}"
            _record_source_error(SourceError(source="TAIFEX", url=BASE_URL + DATASETS[dataset]["path"],
                                             status_code=None, message=message, is_rate_limited=False))
            raise UpstreamFetchError(message) from exc
        days = {}  # 三大法人: a window without trading days (or past the three-year window) is rejected
    except UpstreamFetchError as exc:
        _record_source_error(SourceError(source="TAIFEX", url=BASE_URL + DATASETS[dataset]["path"],
                                         status_code=None, message=str(exc), is_rate_limited=False))
        raise
    if complete:
        _cache_write(path, {"days": days})
    else:
        _memory_cache[(dataset, start, end)] = (time.monotonic(), days)
    return days


# ----------------------------------------------------------------------------- which source has a day

def download_enabled() -> bool:
    return os.environ.get("TAIFEX_DOWNLOAD") == "1"


def _window(dataset: str, day: date) -> tuple[date, date]:
    """The FinMind request `day` belongs to: its month, or a third of it for options (33 MB per month in 2026)."""
    last = monthrange(day.year, day.month)[1]
    if dataset != "options":
        return day.replace(day=1), day.replace(day=last)
    third = min((day.day - 1) // 10, 2)
    return day.replace(day=third * 10 + 1), day.replace(day=last if third == 2 else third * 10 + 10)


async def finmind_days(dataset: str, day: date, today: date) -> dict[str, Any]:
    """Per-day summaries of the FinMind request `day` belongs to. On disk once every day in it is old enough to be
    final; in memory for 30 minutes before that."""
    table = TABLE_OF.get(dataset, dataset)
    start, end = _window(table, day)
    final = end < today - timedelta(days=RECENT_DAYS)
    end = min(end, today)
    if final:
        cached = _cache_read(_cache_path(f"finmind_{dataset}", start, end))
        if cached is not None:
            return cached["days"]
    key = (f"finmind_{dataset}", start, end)
    hit = _memory_cache.get(key)
    if hit and time.monotonic() - hit[0] < CURRENT_MONTH_TTL_S:
        return hit[1]
    rows = await taifex_finmind.fetch(table, start, end)
    readings = {name: PARSERS[name](rows) for name in (table, *(n for n, of in TABLE_OF.items() if of == table))}
    days = readings[dataset]
    if final and not days and table != "options":  # a third of a month can be one long closure
        message = f"no rows for the whole of {start}..{end}"
        _record_source_error(SourceError(source="FinMind", url=taifex_finmind.FINMIND_URL, status_code=None, message=message))
        raise UpstreamFetchError(f"FinMind {dataset}: {message}")
    for name, reading in readings.items():
        if final and reading:
            _cache_write(_cache_path(f"finmind_{name}", start, end), {"days": reading})
        else:
            _memory_cache[(f"finmind_{name}", start, end)] = (time.monotonic(), reading)
    return days


async def day_record(dataset: str, day: date, today: date) -> tuple[Any, Optional[str]]:
    """(summary of `day`, source name), or (None, None) when no source has it. Raises when a source that should
    know could not be asked."""
    table = TABLE_OF.get(dataset, dataset)

    def kept() -> Any:
        rows = taifex_openapi.kept_rows(table, day)
        return None if rows is None else PARSERS[dataset](rows).get(day.isoformat())

    record = kept()
    reach = taifex_openapi.PCR_LIST_DAYS if dataset == "pcr" else RECENT_DAYS
    failure: Optional[UpstreamFetchError] = None
    if record is None and (today - day).days <= reach:
        try:
            await taifex_openapi.refresh(table)
            record = kept()
        except UpstreamFetchError as exc:
            failure = exc
    if record is not None:
        return record, OPENAPI
    if table in taifex_finmind.DATASETS:
        try:
            record = (await finmind_days(dataset, day, today)).get(day.isoformat())
            failure = None
        except UpstreamFetchError as exc:
            failure = exc
        if record is not None:
            return record, FINMIND
    if download_enabled() and table == dataset and (
            DATASETS[dataset]["min_date"] or day >= institutional_floor(today)):
        try:
            record = (await fetch_month(dataset, day.year, day.month, today,
                                        end_cap=day if dataset.startswith("inst_") else None)).get(day.isoformat())
            failure = None
        except UpstreamFetchError as exc:
            # An old Put/Call row is an extra: only the download has it. Everything else is needed.
            failure = failure or (None if dataset == "pcr" else exc)
        if record is not None:
            return record, DOWNLOAD
    if failure is not None:
        raise failure
    return None, None


async def _is_closed(day: date, now: datetime) -> bool:
    """Whether `day`, for which no source has futures, was certainly no trading day. A late source looks the same as
    a holiday, and the caller stores a holiday for good, so: old enough, a weekend (no Saturday session since 2019),
    inside a Put/Call list that skips it, followed by a day FinMind already has, or absent from the OpenAPI the next
    morning."""
    today = now.date()
    if (today - day).days > RECENT_DAYS or (day.weekday() >= 5 and day.year >= 2019):
        return True
    if taifex_openapi.calendar(day, day) is not None:
        return True
    later = {day, min(today, (day.replace(day=1) + timedelta(days=32)).replace(day=1))}
    for probe in sorted(later):
        if any(known > day.isoformat() for known in await finmind_days("futures", probe, today)):
            return True
    latest = await taifex_openapi.refresh("futures")
    next_morning = datetime.combine(day + timedelta(days=1), datetime.min.time(), TAIPEI) + timedelta(hours=CLOSED_AFTER_HOUR)
    return latest is not None and latest < day and now >= next_morning


async def _trading_days(day: date, today: date) -> set[str]:
    """Trading days before `day`, far enough back for `expires_on` (no holiday closure is longer than two weeks)."""
    known = taifex_openapi.calendar(day - timedelta(days=MAX_LOOKBACK_DAYS), day)
    if known is not None:
        return known
    days = set(await finmind_days("futures", day, today))
    previous = day.replace(day=1) - timedelta(days=1)
    if day.day <= MAX_LOOKBACK_DAYS + 1 and previous >= FUTURES_MIN_DATE:
        days |= set(await finmind_days("futures", previous, today))
    return days


def _not_yet(what: str, day: date) -> UpstreamFetchError:
    message = f"{what} of {day} not available from any source yet"
    _record_source_error(SourceError(source="TAIFEX", url=BASE_URL, status_code=None, message=message))
    return UpstreamFetchError(message)


async def get_market_derivatives_summary(
    d: date, max_lookback_days: int = MAX_LOOKBACK_DAYS, now: Optional[datetime] = None,
) -> dict[str, Any]:
    """TX / TXO market summary of the latest trading day on or before `d` (within `max_lookback_days`)."""
    now = now or datetime.now(TAIPEI)
    today = now.date()
    floor = max(FUTURES_MIN_DATE, d - timedelta(days=max(max_lookback_days, 0)))
    day = min(d, today)
    while day >= floor:
        sources: dict[str, Optional[str]] = {}
        futures, sources["futures"] = await day_record("futures", day, today)
        pcr = None
        if futures is None:
            if day < today and not await _is_closed(day, now):
                raise _not_yet("futures quotes", day)
        elif day >= OPTIONS_MIN_DATE:
            pcr, sources["pcr"] = await day_record("pcr", day, today)
            if pcr is None and day < today and (today - day).days <= RECENT_DAYS and \
                    taifex_openapi.calendar(day, day) is None:
                raise _not_yet("Put/Call ratio", day)
        if futures is None or (day >= OPTIONS_MIN_DATE and pcr is None and day >= today):
            day -= timedelta(days=1)  # holiday, weekend, or today not yet complete
            continue
        return await _assemble(d, day, futures, pcr, today, sources)
    return {"found": False, "date": d.isoformat(), "data_date": None, "reason": "no_market_data", "source": SOURCE}


def institutional_payload(inst_fut: Optional[list], inst_opt: Optional[list]) -> dict[str, Any]:
    """`institutional` of the answer, from one day of the two 三大法人 tables."""
    return {
        "futures": inst_fut or [], "options": inst_opt or [],
        # keyed copies for flat lookups (db/poc reads them with ->'foreign'->>…; no GROUP BY in pg_ivm)
        "futures_by_identity": {r["identity_en"]: r for r in inst_fut or []},
        "options_by_identity": {
            cp: {r["identity_en"]: r for r in inst_opt or [] if r["call_put"] == cp} for cp in ("CALL", "PUT")},
    }


async def _assemble(
    d: date, day: date, futures: dict, pcr: Optional[dict], today: date, sources: dict[str, Optional[str]],
) -> dict[str, Any]:
    key = day.isoformat()
    missing: list[str] = []
    options = None
    late = day < today and (today - day).days <= RECENT_DAYS   # an absent table is late, not absent for good
    sources = {"futures": sources["futures"], "options_quotes": None, "pcr": sources.get("pcr"),
               "institutional_futures": None, "institutional_options": None}
    if day >= OPTIONS_MIN_DATE:
        quotes, sources["options_quotes"] = await day_record("options", day, today)
        if quotes is not None:
            quotes = summarize_options(quotes, day, await _trading_days(day, today))
        elif late:
            raise _not_yet("option quotes", day)
        if pcr is None:
            missing.append("pcr")
        if quotes is None:
            missing.append("options_quotes")
        options = {"commodity": "TXO"}
        options.update(pcr or {k: None for k in (
            "put_volume", "call_volume", "put_call_volume_ratio_pct",
            "put_open_interest", "call_open_interest", "put_call_oi_ratio_pct")})
        q = quotes or {}
        options.update({
            "quotes_call_volume": q.get("call_volume"), "quotes_put_volume": q.get("put_volume"),
            "quotes_call_open_interest": q.get("call_open_interest"),
            "quotes_put_open_interest": q.get("put_open_interest"),
            "quotes_regular_rows": q.get("regular_rows"), "quotes_expiries": q.get("expiries"),
            "quotes_expiring": q.get("expiring"),
            "quotes_expiring_call_open_interest": q.get("expiring_call_open_interest"),
            "quotes_expiring_put_open_interest": q.get("expiring_put_open_interest"),
            # PCR derived here from the per-strike quotes (put ÷ call); compare with TAIFEX's own *_ratio_pct.
            "pcr_volume": _ratio(q.get("put_volume"), q.get("call_volume")),
            "pcr_oi": _ratio(q.get("put_open_interest"), q.get("call_open_interest")),
        })

    institutional = None
    if day < INSTITUTIONAL_MIN_DATE:
        institutional_status = "outside_window"
    else:
        inst_fut, sources["institutional_futures"] = await day_record("inst_futures", day, today)
        inst_opt, sources["institutional_options"] = await day_record("inst_options", day, today)
        if late and (inst_fut is None or inst_opt is None):
            raise _not_yet("三大法人", day)
        if inst_fut is None and inst_opt is None:
            institutional_status = "missing"
            missing.append("institutional")
        else:
            institutional_status = "ok"
            institutional = institutional_payload(inst_fut, inst_opt)

    return {
        "found": True,
        "date": d.isoformat(),
        "data_date": key,
        "source": SOURCE,
        "sources": sources,
        "futures": drop_zero_prices(futures),
        "options": options,
        "institutional": institutional,
        "institutional_status": institutional_status,
        "institutional_window_start": INSTITUTIONAL_MIN_DATE.isoformat(),
        "missing": missing,
    }


def _ratio(numerator: Optional[int], denominator: Optional[int]) -> Optional[float]:
    if numerator is None or not denominator:
        return None
    return round(numerator / denominator, 4)
