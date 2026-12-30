"""TWSE securities borrowing and lending completion history (SBL t13sa870)."""
from __future__ import annotations

import asyncio
import gzip
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

import httpx

from .delisted_source import delisted_on
from .local_dirs import TMP, local_dir
from .sources import SourceError, UpstreamFetchError, _classify_http_exc, _record_source_error, load_basic_table

SBL_URL = "https://www.twse.com.tw/SBL/t13sa870"
# Verified from 2330's full-range response: this is the earliest completion
# date, not the earliest lending transaction date.
SBL_MIN_DATE = date(2005, 1, 28)
WINDOW_DAYS = 31
# as_of 往前最多回溯幾天（預設 = 1 個 31 日視窗）。PoC seed 每月 5 日取樣一次，相鄰兩次呼叫的
# 31 日視窗首尾相接即可覆蓋全部月份；原本無上限（以 31 日視窗一路回溯到 SBL_MIN_DATE，視窗間
# 不 sleep），沒有還券事件的股票一列可打上百次 t13sa870。
MAX_LOOKBACK_DAYS = WINDOW_DAYS
CACHE_ROOT = local_dir(TMP / "twse_sbl_cache")


def _parse_roc_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    text = str(value).strip().replace("年", "/").replace("月", "/").replace("日", "")
    try:
        year, month, day = (int(part) for part in text.split("/")[:3])
        return date(year + 1911, month, day)
    except (TypeError, ValueError):
        return None


def _parse_number(value: Any) -> Optional[float]:
    if value is None:
        return None
    text = str(value).strip().replace(",", "")
    if text in {"", "-", "--"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_sbl_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    fields = payload.get("fields") or []
    rows = payload.get("data") or []
    positions = {field: index for index, field in enumerate(fields)}
    required = ("借券成交日期", "證券代號", "證券名稱", "交易方式", "成交數量(交易單位)", "成交費率(%)", "完成還券日收盤價", "完成還券日期", "借券天數")
    if any(field not in positions for field in required):
        return []

    result: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) < len(fields):
            continue
        completion_date = _parse_roc_date(row[positions["完成還券日期"]])
        transaction_date = _parse_roc_date(row[positions["借券成交日期"]])
        if completion_date is None:
            continue
        result.append({
            "transaction_date": transaction_date.isoformat() if transaction_date else None,
            "stock_id": str(row[positions["證券代號"]]).strip(),
            "stock_name": str(row[positions["證券名稱"]]).strip(),
            "transaction_type": str(row[positions["交易方式"]]).strip(),
            "quantity_lots": _parse_number(row[positions["成交數量(交易單位)"]]),
            "fee_rate_pct": _parse_number(row[positions["成交費率(%)"]]),
            "completion_close_price": _parse_number(row[positions["完成還券日收盤價"]]),
            "completion_date": completion_date.isoformat(),
            "lending_days": int(row[positions["借券天數"]]) if str(row[positions["借券天數"]]).strip().isdigit() else None,
        })
    return result


def _cache_path(stock_id: str, start: date, end: date) -> Path:
    return CACHE_ROOT / f"{stock_id}_{start:%Y%m%d}_{end:%Y%m%d}.json.gz"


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


async def _fetch_window(stock_id: str, start: date, end: date) -> list[dict[str, Any]]:
    path = _cache_path(stock_id, start, end)
    cached = _cache_read(path)
    if cached is not None:
        return cached.get("rows", [])
    params = {
        "response": "json", "startDate": start.strftime("%Y%m%d"),
        "endDate": end.strftime("%Y%m%d"), "stockNo": stock_id, "dateType": "B",
    }
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (twstock_api)"}) as client:
            response = await client.get(SBL_URL, params=params)
            response.raise_for_status()
            payload = response.json()
        if payload.get("stat") != "OK":
            # 無事件的視窗也回 stat OK（空 data）；其他 stat 是限流 / 錯誤，不可快取成「無還券」（I010）
            raise UpstreamFetchError(f"unexpected SBL stat {str(payload.get('stat'))[:80]!r}")
        rows = parse_sbl_payload(payload)
        if payload.get("data") and not rows:
            # 有資料卻解析不出來 = 欄位名稱變了，不可快取成「無還券」（I010）
            raise UpstreamFetchError(f"unparsed SBL layout fields={payload.get('fields')}")
    except Exception as exc:
        url = str(response.url) if "response" in locals() else SBL_URL
        status, message, rate_limited = _classify_http_exc(exc, url)
        _record_source_error(SourceError(source="TWSE SBL", url=url, status_code=status, message=message, is_rate_limited=rate_limited))
        # 不回 []：空清單代表「視窗內無還券事件」，會被當成 found=False → 404，
        # 而 DB http_cache 會快取 4xx，讓一次 TWSE 封鎖變成長期的「無資料」。
        raise UpstreamFetchError(message) from exc
    _cache_write(path, {"rows": rows})
    return rows


async def get_sbl_history(
    stock_id: str, as_of: date, max_lookback_days: int = MAX_LOOKBACK_DAYS,
) -> dict[str, Any]:
    stock = str(stock_id).strip()
    basic = await load_basic_table()
    if stock not in basic and not await delisted_on(stock, as_of):  # 已下市公司（終止日前，I034）
        return {"found": False, "stock_id": stock, "as_of": as_of.isoformat(), "data_date": None, "records": [], "source": "TWSE SBL t13sa870"}

    floor = max(SBL_MIN_DATE, as_of - timedelta(days=max(max_lookback_days, 1) - 1))
    end = as_of
    while end >= floor:
        start = max(floor, end - timedelta(days=WINDOW_DAYS - 1))
        rows = await _fetch_window(stock, start, end)
        rows = [row for row in rows if row["completion_date"] <= as_of.isoformat()]
        if rows:
            data_date = max(row["completion_date"] for row in rows)
            return {"found": True, "stock_id": stock, "as_of": as_of.isoformat(), "data_date": data_date, "records": rows, "source": "TWSE SBL t13sa870"}
        end = start - timedelta(days=1)
        await asyncio.sleep(0)
    return {"found": False, "stock_id": stock, "as_of": as_of.isoformat(), "data_date": None, "records": [], "source": "TWSE SBL t13sa870"}