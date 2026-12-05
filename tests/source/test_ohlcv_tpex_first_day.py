"""I042: TPEx tradingStock marks a stock's first trading day as `115/09/03*`.

`_parse_roc_slash` used to split on "/" and `int("03*")` failed, so the first-day row
was silently dropped (3718 中光電投控 daily K started on 09-04 instead of 09-03).
Partial row loss was not recorded either (only "all rows failed" was), and the
truncated completed month was written to the disk cache.
"""
from __future__ import annotations

import asyncio
from datetime import date

import pytest

import app.ohlcv_source as ohlcv

# 2026-12-05 GET tradingStock?code=3718&date=2026/09/01 (first two rows, verbatim)
TPEX_3718_2026_09 = {
    "stat": "ok",
    "tables": [{"data": [
        ["115/09/03*", "3,493", "283,977", "85.00", "86.00", "77.20", "78.30", "-5.20", "3,852"],
        ["115/09/04", "1,200", "95,000", "78.50", "80.00", "78.00", "79.10", "0.80", "1,500"],
    ]}],
}


@pytest.mark.parametrize("raw, expected", [
    ("115/09/03", date(2026, 9, 3)),
    ("115/09/03*", date(2026, 9, 3)),     # TPEx first-day mark
    ("115/11/26*", date(2026, 11, 26)),   # 7869 宏于電機
    (" 99/1/4 ", date(2010, 1, 4)),
    ("115/09/03 ＊", date(2026, 9, 3)),
    ("115/13/01", None),
    ("115/09/031", None),
    ("abc", None),
    ("", None),
    (None, None),
])
def test_parse_roc_slash_ignores_trailing_annotation(raw, expected):
    assert ohlcv._parse_roc_slash(raw) == expected


def test_tpex_first_day_row_is_kept():
    rows = ohlcv._normalize_tpex_trading_stock_rows(TPEX_3718_2026_09["tables"][0]["data"], "3718")
    assert [r["trade_date"] for r in rows] == ["2026-09-03", "2026-09-04"]
    first = rows[0]
    assert first["open"] == 85.0 and first["close"] == 78.3
    assert first["volume"] == 3_493_000 and first["trade_value"] == 283_977_000
    assert first["transaction_count"] == 3852 and first["change"] == -5.2


@pytest.fixture()
def fake_http(monkeypatch, tmp_path):
    monkeypatch.setattr(ohlcv, "CACHE_ROOT", tmp_path)
    calls: list[str] = []
    responses: dict[str, object] = {}
    recorded: list = []

    async def _fake_get(url, **kwargs):
        calls.append(url)
        for key, payload in responses.items():
            if key in url:
                return payload
        return {"stat": "OK", "data": []}

    monkeypatch.setattr(ohlcv, "_http_get", _fake_get)
    monkeypatch.setattr(ohlcv, "_record_source_error", recorded.append)
    return calls, responses, recorded


def test_tpex_completed_month_with_first_day_is_complete_and_cached(fake_http):
    calls, responses, recorded = fake_http
    responses["tradingStock"] = TPEX_3718_2026_09
    first = asyncio.run(ohlcv._fetch_tpex_trading_stock("3718", date(2026, 9, 1)))
    second = asyncio.run(ohlcv._fetch_tpex_trading_stock("3718", date(2026, 9, 1)))
    assert [r["trade_date"] for r in first] == ["2026-09-03", "2026-09-04"]
    assert first == second and len(calls) == 1
    assert recorded == []


def test_partially_unparsed_month_is_recorded_and_not_cached(fake_http):
    calls, responses, recorded = fake_http
    responses["tradingStock"] = {"stat": "ok", "tables": [{"data": [
        ["115/09/03#unknown", "1", "1", "1", "1", "1", "1", "0", "1"],   # still parses (annotation)
        ["not-a-date", "1", "1", "1", "1", "1", "1", "0", "1"],          # dropped
        ["115/09/04", "1", "1", "1", "1", "1", "1", "0", "1"],
    ]}]}
    out = asyncio.run(ohlcv._fetch_tpex_trading_stock("3718", date(2026, 9, 1)))
    assert [r["trade_date"] for r in out] == ["2026-09-03", "2026-09-04"]
    assert len(recorded) == 1 and "3 raw rows but only 2 parsed" in recorded[0].message
    asyncio.run(ohlcv._fetch_tpex_trading_stock("3718", date(2026, 9, 1)))
    assert len(calls) == 2          # truncated month not cached


def test_twse_partially_unparsed_month_is_recorded_and_not_cached(fake_http):
    calls, responses, recorded = fake_http
    responses["STOCK_DAY"] = {"stat": "OK", "data": [
        ["113/01/02", "1,000", "50,000", "50.0", "51.0", "49.0", "50.5", "+0.5", "10", ""],
        ["??", "1,000", "50,000", "50.0", "51.0", "49.0", "50.5", "+0.5", "10", ""],
    ]}
    out = asyncio.run(ohlcv._fetch_twse_stock_day("2330", date(2024, 1, 1)))
    assert len(out) == 1
    assert len(recorded) == 1 and recorded[0].source == "TWSE"
    asyncio.run(ohlcv._fetch_twse_stock_day("2330", date(2024, 1, 1)))
    assert len(calls) == 2
