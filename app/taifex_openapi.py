"""TAIFEX OpenAPI (openapi.taifex.com.tw, official, free): the latest trading day only, no date parameter.

`PutCallRatio` lists about 19 trading days, every other table exactly one. What is fetched is checked and kept by
`taifex_store` under the day the rows themselves carry; a day is only ever answered from rows of that day.
Rows are returned with the column names of the TAIFEX download, so `taifex_source.PARSERS` reads both.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import date, datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx

from . import taifex_store as store
from .errors import CHALLENGE_MARKER, UpstreamBlockedError, UpstreamFetchError, is_cloudflare_challenge
from .request_deadline import waiting_on
from .sources import SourceError, _classify_http_exc, _record_source_error

HOST = "openapi.taifex.com.tw"
BASE_URL = "https://openapi.taifex.com.tw/v1/"
TIMEOUT_S = 25.0
MIN_REQUEST_INTERVAL_S = 1.0
REFRESH_S = 30 * 60              # ask again for a day that is not kept yet
RETRY_AFTER_FAILURE_S = 60
PCR_LIST_DAYS = 35               # calendar days a PutCallRatio list can reach back (19 trading days)

_INST = {"Item": "身份別", "ContractCode": "商品名稱"}
# dataset -> path, columns {OpenAPI: download}, product column and value
DATASETS: dict[str, dict[str, Any]] = {
    "futures": {
        "path": "DailyMarketReportFut", "product": ("Contract", "TX"),
        "columns": {"Contract": "契約", "ContractMonth(Week)": "到期月份(週別)", "Open": "開盤價", "High": "最高價",
                    "Low": "最低價", "Last": "收盤價", "Change": "漲跌價", "Volume": "成交量", "SettlementPrice": "結算價",
                    "OpenInterest": "未沖銷契約數", "TradingSession": "交易時段"},
    },
    "options": {
        "path": "DailyMarketReportOpt", "product": ("Contract", "TXO"),
        "columns": {"Contract": "契約", "ContractMonth(Week)": "到期月份(週別)", "StrikePrice": "履約價", "CallPut": "買賣權",
                    "Volume": "成交量", "SettlementPrice": "結算價", "OpenInterest": "未沖銷契約數",
                    "TradingSession": "交易時段"},
    },
    "pcr": {
        "path": "PutCallRatio", "product": None,
        "columns": {"PutVolume": "賣權成交量", "CallVolume": "買權成交量", "PutCallVolumeRatio%": "買賣權成交量比率%",
                    "PutOI": "賣權未平倉量", "CallOI": "買權未平倉量", "PutCallOIRatio%": "買賣權未平倉量比率%"},
    },
    "inst_futures": {
        "path": "MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate",
        "product": ("ContractCode", "臺股期貨"),
        "columns": {**_INST, "TradingVolume(Long)": "多方交易口數", "TradingVolume(Short)": "空方交易口數",
                    "TradingVolume(Net)": "多空交易口數淨額", "OpenInterest(Long)": "多方未平倉口數",
                    "OpenInterest(Short)": "空方未平倉口數", "OpenInterest(Net)": "多空未平倉口數淨額",
                    "ContractValueofOpenInterest(Net)(Thousands)": "多空未平倉契約金額淨額(千元)"},
    },
    "inst_options": {
        "path": "MarketDataOfMajorInstitutionalTradersDetailsOfCallsAndPutsBytheDate",
        "product": ("ContractCode", "臺指選擇權"),
        "columns": {**_INST, "CallPut": "買賣權別", "TradingVolume(Long)": "買方交易口數", "TradingVolume(Short)": "賣方交易口數",
                    "TradingVolume(Net)": "交易口數買賣淨額", "OpenInterest(Long)": "買方未平倉口數",
                    "OpenInterest(Short)": "賣方未平倉口數", "OpenInterest(Net)": "未平倉口數買賣淨額",
                    "ContractValueofOpenInterest(Net)(Thousands)": "未平倉契約金額買賣淨額(千元)"},
    },
}

_lock = asyncio.Lock()
_last_request_at = 0.0
_latest: dict[str, tuple[float, date]] = {}                  # dataset -> (asked at, latest day it had)
_failed: dict[str, tuple[float, UpstreamFetchError]] = {}    # dataset -> (failed at, error)


def _today() -> date:
    return datetime.now(ZoneInfo("Asia/Taipei")).date()


def _failure(dataset: str, message: str, status: Optional[int] = None, blocked: bool = False) -> UpstreamFetchError:
    url = BASE_URL + DATASETS[dataset]["path"]
    if blocked:
        message = f"{CHALLENGE_MARKER} {message}"
    _record_source_error(SourceError(source="TAIFEX", url=url, status_code=status, message=message, is_rate_limited=blocked))
    return (UpstreamBlockedError if blocked else UpstreamFetchError)(f"TAIFEX OpenAPI {DATASETS[dataset]['path']}: {message}")


def row_day(row: dict[str, Any]) -> date:
    if not re.fullmatch(r"\d{8}", str(row.get("Date"))):
        raise ValueError(f"unexpected Date {row.get('Date')!r}")
    return datetime.strptime(row["Date"], "%Y%m%d").date()


def check(dataset: str, rows: Any, today: date) -> Optional[date]:
    """The day `rows` are for (`pcr`: the latest one). None while that day is not complete yet. ValueError when the
    layout changed, days are mixed or later than today, or part of the table is missing."""
    spec = DATASETS[dataset]
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise ValueError(f"no rows: {str(rows)[:100]}")
    for row in rows:
        missing = [c for c in ("Date", *spec["columns"]) if c not in row]
        if missing:
            raise ValueError(f"layout changed, missing {missing}; got {sorted(row)}")
    days = [row_day(r) for r in rows]
    latest = max(days)
    if latest > today:
        raise ValueError(f"rows for {latest}, later than today ({today})")
    if dataset == "pcr":
        if len(set(days)) != len(days):
            raise ValueError("a day is listed twice")
        return latest
    if len(set(days)) != 1:
        raise ValueError(f"rows of different days: {sorted(set(days))[:5]}")
    ours = _product_rows(dataset, rows)
    if dataset in ("futures", "options"):
        regular = [r for r in ours if r["TradingSession"] == "一般"]
        if ours and not regular:
            return None                                       # only the night session is out
        sides = {r["CallPut"] for r in regular} if dataset == "options" else {"TX"} if regular else set()
        expected = {"買權", "賣權"} if dataset == "options" else {"TX"}
    else:
        sides = {(r.get("CallPut"), r["Item"]) for r in ours}
        expected = {(cp, who) for cp in (("CALL", "PUT") if dataset == "inst_options" else (None,))
                    for who in ("自營商", "投信", "外資及陸資")}
    if sides != expected:
        raise ValueError(f"incomplete or unknown rows for {latest}: {sorted(map(str, sides))}, expected {sorted(map(str, expected))}")
    return latest


def _product_rows(dataset: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    product = DATASETS[dataset]["product"]
    return rows if product is None else [r for r in rows if r[product[0]] == product[1]]


def to_taifex_rows(dataset: str, rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    day_column = "交易日期" if dataset in ("futures", "options") else "日期"
    columns = DATASETS[dataset]["columns"]
    return [{day_column: f"{row_day(r):%Y/%m/%d}", **{ours: str(r[theirs]).strip() for theirs, ours in columns.items()}}
            for r in _product_rows(dataset, rows)]


async def _download(dataset: str) -> Any:
    global _last_request_at
    url = BASE_URL + DATASETS[dataset]["path"]
    until = store.cooldown_until(HOST)
    if until:
        raise _failure(dataset, f"left alone until {until:%Y-%m-%d %H:%M}Z after a challenge page", 403, blocked=True)
    wait = MIN_REQUEST_INTERVAL_S - (time.monotonic() - _last_request_at)
    if wait > 0:
        await asyncio.sleep(wait)
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            response = await client.get(url)
        if is_cloudflare_challenge(response):
            store.start_cooldown(HOST)
            raise _failure(dataset, "answered with a challenge page", 403, blocked=True)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError as exc:
        status, message, _ = _classify_http_exc(exc, url)
        raise _failure(dataset, message, status) from exc
    except json.JSONDecodeError as exc:
        raise _failure(dataset, f"not JSON: {response.text[:100]!r}", response.status_code) from exc
    finally:
        _last_request_at = time.monotonic()


async def refresh(dataset: str) -> Optional[date]:
    """Fetch and keep the latest table, at most once per `REFRESH_S`. Returns the latest complete day it has."""
    async with _lock:
        now = time.monotonic()
        if dataset in _latest and now - _latest[dataset][0] < REFRESH_S:
            return _latest[dataset][1]
        if dataset in _failed and now - _failed[dataset][0] < RETRY_AFTER_FAILURE_S:
            raise _failed[dataset][1]
        waiting_on("TAIFEX OpenAPI", DATASETS[dataset]["path"])
        try:
            rows = await _download(dataset)
            try:
                day = check(dataset, rows, _today())
            except ValueError as exc:
                raise _failure(dataset, str(exc)) from exc
        except UpstreamFetchError as exc:
            _failed[dataset] = (time.monotonic(), exc)
            raise
        _failed.pop(dataset, None)
        if day is not None:
            store.save(dataset, day, rows, BASE_URL + DATASETS[dataset]["path"])
            _latest[dataset] = (time.monotonic(), day)
        return day


def kept_rows(dataset: str, day: date) -> Optional[list[dict[str, str]]]:
    """Kept rows of `day` in the download's column names, or None."""
    if dataset == "pcr":
        for listed in store.kept_days("pcr", day, day + timedelta(days=PCR_LIST_DAYS)):
            rows = [r for r in store.load("pcr", listed) or [] if row_day(r) == day]
            if rows:
                return to_taifex_rows("pcr", rows)
        return None
    rows = store.load(dataset, day)
    return None if rows is None else to_taifex_rows(dataset, rows)


def calendar(start: date, end: date) -> Optional[set[str]]:
    """Trading days in `start`..`end`, when one kept Put/Call list covers all of it (it has a row per trading day)."""
    for listed in reversed(store.kept_days("pcr", end, end + timedelta(days=PCR_LIST_DAYS))):
        days = {row_day(r) for r in store.load("pcr", listed) or []}
        if min(days) <= start:
            return {d.isoformat() for d in days if start <= d <= end}
    return None
