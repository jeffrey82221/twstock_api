"""TAIFEX daily tables through FinMind (free, no key needed), for days the TAIFEX OpenAPI no longer serves.

Rows are returned with the column names of the TAIFEX download, so `taifex_source.PARSERS` reads both.
FinMind writes 0 where TAIFEX writes `-` (no trade), and has no Put/Call table: that ratio can only be computed
from the quotes. 三大法人 start on 2018-06-05 (the TAIFEX download: the last three years).

Quota: 300 requests per hour without a token, shared with every other FinMind dataset of this service. This module
stays below `MAX_REQUESTS_PER_HOUR` and stops for a while after FinMind says the quota is used up (402).
Terms (finmind.github.io/Disclaimer, 2026-10-31): raw data must not be redistributed.
"""
from __future__ import annotations

import asyncio
import os
import time
from collections import deque
from datetime import date
from typing import Any, Optional

import httpx

from .errors import UpstreamFetchError, UpstreamQuotaError
from .request_deadline import waiting_on
from .sources import FINMIND_URL, SourceError, _classify_http_exc, _record_source_error

MAX_REQUESTS_PER_HOUR = 120      # leaves 180 of the 300 for the other FinMind datasets
QUOTA_PAUSE_S = 15 * 60          # after a 402
TIMEOUT_S = 30.0

DATASETS: dict[str, tuple[str, str]] = {
    "futures": ("TaiwanFuturesDaily", "TX"),
    "options": ("TaiwanOptionDaily", "TXO"),
    "inst_futures": ("TaiwanFuturesInstitutionalInvestors", "TX"),
    "inst_options": ("TaiwanOptionInstitutionalInvestors", "TXO"),
}
_INST = ("date", "institutional_investors", "long_deal_volume", "short_deal_volume", "long_open_interest_balance_volume",
         "short_open_interest_balance_volume", "long_open_interest_balance_amount", "short_open_interest_balance_amount")
REQUIRED: dict[str, tuple[str, ...]] = {
    "futures": ("date", "futures_id", "contract_date", "open", "max", "min", "close", "spread", "volume",
                "settlement_price", "open_interest", "trading_session"),
    "options": ("date", "option_id", "contract_date", "strike_price", "call_put", "volume", "settlement_price",
                "open_interest", "trading_session"),
    "inst_futures": ("futures_id",) + _INST,
    "inst_options": ("option_id", "call_put") + _INST,
}
_SESSION = {"position": "一般", "after_market": "盤後"}
_CALL_PUT = {"call": "買權", "put": "賣權"}
_INST_CALL_PUT = {"買權": "CALL", "賣權": "PUT"}
# FinMind's name -> the name TAIFEX uses
_IDENTITY = {"自營商": "自營商", "投信": "投信", "外資": "外資及陸資", "外資及陸資": "外資及陸資"}

_lock = asyncio.Lock()
_sent: deque[float] = deque()
_paused_until = 0.0


def _failure(message: str, url: str, status: Optional[int] = None, quota: bool = False) -> UpstreamFetchError:
    _record_source_error(SourceError(source="FinMind", url=url, status_code=status, message=message,
                                     is_rate_limited=quota))
    return (UpstreamQuotaError if quota else UpstreamFetchError)(f"FinMind {url.split('dataset=')[-1]}: {message}")


def _take_request(url: str) -> None:
    now = time.monotonic()
    while _sent and now - _sent[0] >= 3600:
        _sent.popleft()
    if now < _paused_until:
        raise _failure(f"quota used up, asking again in {_paused_until - now:.0f}s", url, 402, quota=True)
    if len(_sent) >= MAX_REQUESTS_PER_HOUR:
        raise _failure(f"this service's share of {MAX_REQUESTS_PER_HOUR} requests per hour is used up", url, quota=True)
    _sent.append(now)


async def fetch(dataset: str, start: date, end: date) -> list[dict[str, str]]:
    """Rows of `start`..`end` in TAIFEX's column names; [] when FinMind has none. One request, never retried here."""
    global _paused_until
    name, data_id = DATASETS[dataset]
    params = {"dataset": name, "data_id": data_id, "start_date": start.isoformat(), "end_date": end.isoformat()}
    url = f"{FINMIND_URL}?dataset={name}&data_id={data_id} {start}..{end}"
    token = os.getenv("FINMIND_TOKEN")
    async with _lock:
        waiting_on("FinMind", f"{name} {start}..{end}")
        _take_request(url)
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_S, headers={"Authorization": f"Bearer {token}"} if token else {}) as client:
                response = await client.get(FINMIND_URL, params=params)
            payload = response.json() if response.status_code in (200, 402) else None
            status = payload.get("status") if isinstance(payload, dict) else None
            if 402 in (response.status_code, status):
                _paused_until = time.monotonic() + QUOTA_PAUSE_S
                raise _failure("quota used up (402)", url, 402, quota=True)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            code, message, _ = _classify_http_exc(exc, url)
            raise _failure(message, url, code) from exc
        except ValueError as exc:
            raise _failure(f"not JSON: {response.text[:100]!r}", url, response.status_code) from exc
    if status != 200 or not isinstance(payload.get("data"), list):
        raise _failure(f"unexpected answer: status={status} msg={str(payload.get('msg') if isinstance(payload, dict) else payload)[:100]!r}", url)
    try:
        return to_taifex_rows(dataset, payload["data"], start, end)
    except ValueError as exc:
        raise _failure(str(exc), url) from exc


def _lookup(table: dict[str, str], value: Any, field: str) -> str:
    if value not in table:
        raise ValueError(f"unknown {field} {value!r}")
    return table[value]


def to_taifex_rows(dataset: str, rows: list[dict[str, Any]], start: date, end: date) -> list[dict[str, str]]:
    """Raises ValueError for a changed layout, another product or a day outside the request."""
    out = []
    data_id = DATASETS[dataset][1]
    for row in rows:
        missing = [c for c in REQUIRED[dataset] if c not in row]
        if missing:
            raise ValueError(f"layout changed, missing {missing}; got {sorted(row)}")
        if row.get("futures_id", row.get("option_id")) != data_id:
            raise ValueError(f"asked for {data_id}, got {row.get('futures_id', row.get('option_id'))!r}")
        day = date.fromisoformat(row["date"])
        if not start <= day <= end:
            raise ValueError(f"asked for {start}..{end}, got {day}")
        slash = f"{day:%Y/%m/%d}"
        if dataset in ("futures", "options"):
            item = {"交易日期": slash, "契約": data_id, "到期月份(週別)": str(row["contract_date"]).strip(),
                    "成交量": str(row["volume"]), "未沖銷契約數": str(row["open_interest"]),
                    "交易時段": _lookup(_SESSION, row["trading_session"], "trading_session")}
            if dataset == "options":
                item |= {"履約價": str(row["strike_price"]), "買賣權": _lookup(_CALL_PUT, row["call_put"], "call_put"),
                         "結算價": str(row["settlement_price"]) if row["settlement_price"] else "-"}
            else:
                price = {"開盤價": "open", "最高價": "max", "最低價": "min", "收盤價": "close", "結算價": "settlement_price"}
                item |= {k: str(row[v]) if row[v] else "-" for k, v in price.items()}
                # TAIFEX writes `-` without a trade and on the first trading day, which has no day before it
                item["漲跌價"] = str(row["spread"]) if row["close"] and day > date(1998, 7, 21) else "-"
        else:
            buy, sell = ("多方", "空方") if dataset == "inst_futures" else ("買方", "賣方")
            net = lambda a, b: str(row[a] - row[b])  # noqa: E731 - TAIFEX publishes the same difference
            deal, oi = net("long_deal_volume", "short_deal_volume"), net(
                "long_open_interest_balance_volume", "short_open_interest_balance_volume")
            amount = net("long_open_interest_balance_amount", "short_open_interest_balance_amount")
            item = {"日期": slash, "身份別": _lookup(_IDENTITY, row["institutional_investors"], "institutional_investors"),
                    f"{buy}交易口數": str(row["long_deal_volume"]), f"{sell}交易口數": str(row["short_deal_volume"]),
                    f"{buy}未平倉口數": str(row["long_open_interest_balance_volume"]),
                    f"{sell}未平倉口數": str(row["short_open_interest_balance_volume"])}
            if dataset == "inst_futures":
                item |= {"多空交易口數淨額": deal, "多空未平倉口數淨額": oi, "多空未平倉契約金額淨額(千元)": amount}
            else:
                item |= {"買賣權別": _lookup(_INST_CALL_PUT, row["call_put"], "call_put"), "交易口數買賣淨額": deal,
                         "未平倉口數買賣淨額": oi, "未平倉契約金額買賣淨額(千元)": amount}
        out.append(item)
    return out
