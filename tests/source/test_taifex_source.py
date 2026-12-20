"""TAIFEX 臺股期貨 / 臺指選擇權 adapter（app/taifex_source.py）。

Fixtures are real TAIFEX downloads probed on 2026-12-20 (MS950 bytes, unchanged): futDataDown TX
2024-12-02..03, pcRatioDown 2024-12-02..06, 三大法人 TXF / TXO 2024-12-02, the first 25 TXO quote rows of
2024-12-02 and the `alert("日期時間錯誤")` page TAIFEX returns for a range longer than one month.
No test touches the network.
"""
import asyncio
from datetime import date
from pathlib import Path

import httpx
import pytest

import app.taifex_source as tx
from app.sources import UpstreamFetchError

FIXTURES = Path(__file__).parent / "fixtures" / "taifex"


def _bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _csv(header: str, *rows: str) -> bytes:
    return ("\n".join((header,) + rows) + "\n").encode("cp950")


FUT_HEADER = ("交易日期,契約,到期月份(週別),開盤價,最高價,最低價,收盤價,漲跌價,漲跌%,成交量,結算價,未沖銷契約數,"
              "最後最佳買價,最後最佳賣價,歷史最高價,歷史最低價,是否因訊息面暫停交易,交易時段,價差對單式委託成交量")
PCR_HEADER = "日期,賣權成交量,買權成交量,買賣權成交量比率%,賣權未平倉量,買權未平倉量,買賣權未平倉量比率%"


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(tx, "CACHE_ROOT", tmp_path / "taifex_cache")
    monkeypatch.setattr(tx, "MIN_REQUEST_INTERVAL_S", 0)
    tx._memory_cache.clear()
    yield
    tx._memory_cache.clear()


# ----------------------------------------------------------------------------- parsing

def test_parse_futures_front_month_totals_and_after_hours():
    days = tx.parse_futures(tx.decode_csv(_bytes("futDataDown_TX_20241202_20241203.csv"), "futures"))
    assert sorted(days) == ["2024-12-02", "2024-12-03"]
    d = days["2024-12-02"]
    # official TAIFEX 期貨每日交易行情 2024/12/02 TX 202412 一般: 22530 / 22828 / 22498 / 22827, 結算 22822, OI 78718
    assert (d["contract_month"], d["open"], d["high"], d["low"], d["close"]) == ("202412", 22530, 22828, 22498, 22827)
    assert (d["change"], d["settlement_price"], d["volume"], d["open_interest"]) == (520, 22822, 61921, 78718)
    assert d["after_hours"] == {"open": 22297, "high": 22579, "low": 22160, "close": 22548, "volume": 55241}
    # six single months; spread rows (202501/202509) are excluded from the totals
    assert d["contract_months"] == 6
    assert d["total_open_interest"] == 78718 + 2668 + 71 + 480 + 450 + 190
    assert d["regular_volume"] == 61921 + 500 + 42 + 17 + 13 + 9
    assert d["total_volume"] == d["regular_volume"] + d["after_hours_volume"]
    assert isinstance(d["volume"], int) and isinstance(d["open"], float)


def test_parse_futures_skips_day_with_only_the_night_session():
    """Today before the close: futDataDown already lists the 盤後 rows (night session) but no 一般 rows."""
    content = _csv(FUT_HEADER, "2026/12/21,TX,202701  ,38500,38700,38400,38650,100,0.26%,30000,-,-,38640,38650,47604,33839,,盤後,,")
    assert tx.parse_futures(tx.decode_csv(content, "futures")) == {}


def test_parse_futures_dash_values_become_none_not_zero():
    content = _csv(FUT_HEADER, "1998/07/31,TX,199906,-,-,-,-,-,-,0,7969,0,-,-,-,-,,一般,,")
    d = tx.parse_futures(tx.decode_csv(content, "futures"))["1998-07-31"]
    assert d["open"] is None and d["close"] is None and d["change"] is None
    assert d["settlement_price"] == 7969 and d["volume"] == 0 and d["open_interest"] == 0
    assert d["after_hours"] is None


def test_parse_futures_ignores_other_contracts_and_bad_dates():
    content = _csv(FUT_HEADER,
                   "2024/12/02,MTX,202412  ,1,1,1,1,0,0%,5,1,5,1,1,1,1,,一般,,",
                   "bad-date,TX,202412  ,1,1,1,1,0,0%,5,1,5,1,1,1,1,,一般,,")
    assert tx.parse_futures(tx.decode_csv(content, "futures")) == {}


def test_parse_options_keeps_totals_per_expiry():
    rows = tx.decode_csv(_bytes("optDataDown_TXO_20241202_head.csv"), "options")
    d = tx.parse_options(rows)["2024-12-02"]
    assert set(d["by_expiry"]) == {"202412W1"}
    call_vol, put_vol, call_oi, put_oi = d["by_expiry"]["202412W1"]
    assert put_vol == sum(int(r["成交量"]) for r in rows if r["買賣權"] == "賣權")
    assert put_oi == sum(int(r["未沖銷契約數"]) for r in rows if r["買賣權"] == "賣權" and r["交易時段"] == "一般")
    # "-" (no quote) counts as 0, never as an error
    assert call_oi == sum(tx._int(r["未沖銷契約數"]) or 0 for r in rows if r["買賣權"] == "買權" and r["交易時段"] == "一般")
    assert d["regular_rows"] == sum(1 for r in rows if r["交易時段"] == "一般")


@pytest.mark.parametrize(("code", "nominal"), [
    ("202412", date(2024, 12, 18)),      # third Wednesday
    ("202612", date(2026, 12, 16)),
    ("202412W1", date(2024, 12, 4)),     # first Wednesday
    ("202612W5", date(2026, 12, 30)),
    ("202612F3", date(2026, 12, 18)),    # third Friday (Friday weeklies, 2025-)
    ("200201", date(2002, 1, 16)),
])
def test_nominal_final_day(code, nominal):
    assert tx.nominal_final_day(code) == nominal


def test_unknown_or_impossible_codes_never_expire():
    assert tx.nominal_final_day("202412X1") is None
    assert tx.nominal_final_day("202602W5") is None       # February 2026 has four Wednesdays
    assert tx.expires_on("bogus", date(2024, 12, 18), {"2024-12-18"}) is False


def test_expires_on_postpones_holiday_without_look_ahead():
    # scheduled Wed 2025-01-29 (Lunar New Year) → first trading day after it
    calendar = {"2025-01-22", "2025-02-03"}
    assert tx.expires_on("202501W5", date(2025, 2, 3), calendar) is True
    assert tx.expires_on("202501W5", date(2025, 1, 22), calendar) is False
    # an earlier trading day on/after the scheduled date means it already settled
    assert tx.expires_on("202412", date(2024, 12, 19), {"2024-12-18", "2024-12-19"}) is False
    assert tx.expires_on("202412", date(2024, 12, 18), {"2024-12-18"}) is True


def test_summarize_options_excludes_expiring_open_interest_like_taifex():
    """Real 2026-12-18 regular-session OI by expiry (optDataDown): TAIFEX pcRatioDown reports put 30645 /
    call 80626 — the totals without 202612F3, which had its final settlement that day."""
    by_expiry = {
        "202612F3": [0, 0, 108556, 75521], "202612F4": [0, 0, 10161, 8279], "202612W4": [0, 0, 40553, 10400],
        "202612W5": [0, 0, 402, 405], "202701": [0, 0, 15961, 8555], "202701F1": [0, 0, 127, 46],
        "202702": [0, 0, 929, 874], "202703": [0, 0, 9951, 1108], "202706": [0, 0, 2506, 929],
        "202709": [0, 0, 36, 49],
    }
    s = tx.summarize_options({"by_expiry": by_expiry, "regular_rows": 1}, date(2026, 12, 18),
                             {"2026-12-16", "2026-12-17", "2026-12-18"})
    assert (s["call_open_interest"], s["put_open_interest"]) == (80626, 30645)
    assert s["expiring"] == ["202612F3"]
    assert (s["expiring_call_open_interest"], s["expiring_put_open_interest"]) == (108556, 75521)
    assert s["expiries"] == 10


def test_parse_pcr_official_ratios():
    days = tx.parse_pcr(tx.decode_csv(_bytes("pcRatioDown_20241202_20241206.csv"), "pcr"))
    assert len(days) == 5
    assert days["2024-12-02"] == {
        "put_volume": 369290, "call_volume": 304499, "put_call_volume_ratio_pct": 121.28,
        "put_open_interest": 174156, "call_open_interest": 163310, "put_call_oi_ratio_pct": 106.64,
    }


def test_parse_institutional_futures_and_options():
    fut = tx.parse_inst_futures(tx.decode_csv(_bytes("futContractsDateDown_TXF_20241202_20241203.csv"), "inst_futures"))
    foreign = next(r for r in fut["2024-12-02"] if r["identity_en"] == "foreign")
    assert foreign["identity"] == "外資及陸資"
    assert (foreign["long_open_interest"], foreign["short_open_interest"], foreign["net_open_interest"]) == (15865, 53374, -37509)
    assert foreign["net_open_interest"] == foreign["long_open_interest"] - foreign["short_open_interest"]
    assert len(fut["2024-12-03"]) == 3
    opt = tx.parse_inst_options(tx.decode_csv(_bytes("callsAndPutsDateDown_TXO_20241202.csv"), "inst_options"))
    rows = opt["2024-12-02"]
    assert {(r["call_put"], r["identity_en"]) for r in rows} == {
        (cp, who) for cp in ("CALL", "PUT") for who in ("dealer", "investment_trust", "foreign")}
    dealer_call = next(r for r in rows if r["call_put"] == "CALL" and r["identity_en"] == "dealer")
    assert dealer_call["net_open_interest"] == 13273


def test_alert_page_is_rejected_not_parsed():
    with pytest.raises(tx.Rejected):
        tx.decode_csv(_bytes("alert_datetime_error.html"), "futures")


@pytest.mark.parametrize("content", [
    b"error code: 520",
    b"<html><body>Attention Required! | Cloudflare</body></html>",
    "<html><script>alert(\"系統忙碌\")</script></html>".encode("utf-8"),
    b"",
])
def test_block_pages_and_empty_bodies_are_upstream_errors(content):
    with pytest.raises(UpstreamFetchError):
        tx.decode_csv(content, "futures")


def test_layout_change_is_upstream_error():
    content = _csv("日期,賣權成交量,買權成交量", "2024/12/02,1,2")
    with pytest.raises(UpstreamFetchError, match="layout changed"):
        tx.decode_csv(content, "pcr")


def test_header_only_csv_is_a_day_without_trading():
    assert tx.parse_pcr(tx.decode_csv(_csv(PCR_HEADER), "pcr")) == {}


def test_number_parsing_edge_cases():
    assert tx._number("1,234") == 1234.0
    assert tx._number("2.33%") == 2.33
    assert tx._number("-0.6") == -0.6
    for empty in (None, "", "-", "--", "NULL", "abc"):
        assert tx._number(empty) is None
    assert tx._int("20000.0000") == 20000


# ----------------------------------------------------------------------------- windows

def test_institutional_floor_is_three_years_and_handles_leap_day():
    assert tx.institutional_floor(date(2026, 12, 20)) == date(2023, 12, 20)
    assert tx.institutional_floor(date(2028, 2, 29)) == date(2025, 2, 28)


def test_month_window_respects_dataset_coverage_and_today():
    today = date(2026, 12, 20)
    assert tx.month_window("futures", 1998, 7, today) == (date(1998, 7, 21), date(1998, 7, 31))
    assert tx.month_window("options", 2001, 11, today) is None
    assert tx.month_window("pcr", 2001, 12, today) == (date(2001, 12, 24), date(2001, 12, 31))
    assert tx.month_window("futures", 2026, 12, today) == (date(2026, 12, 1), date(2026, 12, 20))
    assert tx.month_window("inst_futures", 2023, 12, today) == (date(2023, 12, 20), date(2023, 12, 31))
    assert tx.month_window("inst_futures", 2023, 11, today) is None


# ----------------------------------------------------------------------------- fetch + cache

def _fake_post(monkeypatch, payloads):
    calls = []

    async def fake(dataset, start, end):
        calls.append((dataset, start, end))
        value = payloads[dataset]
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(tx, "_post", fake)
    return calls


def test_completed_month_is_cached_on_disk(monkeypatch):
    calls = _fake_post(monkeypatch, {"pcr": _bytes("pcRatioDown_20241202_20241206.csv")})
    today = date(2026, 12, 20)
    first = asyncio.run(tx.fetch_month("pcr", 2024, 12, today))
    second = asyncio.run(tx.fetch_month("pcr", 2024, 12, today))
    assert first == second and "2024-12-06" in first
    assert calls == [("pcr", date(2024, 12, 1), date(2024, 12, 31))]
    assert list((tx.CACHE_ROOT / "pcr").glob("*.json.gz"))


def test_current_month_is_not_written_to_disk(monkeypatch):
    calls = _fake_post(monkeypatch, {"pcr": _csv(PCR_HEADER)})
    asyncio.run(tx.fetch_month("pcr", 2026, 12, date(2026, 12, 20)))
    asyncio.run(tx.fetch_month("pcr", 2026, 12, date(2026, 12, 20)))
    assert len(calls) == 1                     # memory TTL
    assert not (tx.CACHE_ROOT / "pcr").exists()


def test_upstream_failure_is_raised_and_not_cached(monkeypatch):
    _fake_post(monkeypatch, {"pcr": b"error code: 520"})
    with pytest.raises(UpstreamFetchError):
        asyncio.run(tx.fetch_month("pcr", 2024, 12, date(2026, 12, 20)))
    assert not (tx.CACHE_ROOT / "pcr").exists()


def test_quotes_alert_inside_coverage_is_an_error_but_institutional_alert_is_empty(monkeypatch):
    alert = _bytes("alert_datetime_error.html")
    _fake_post(monkeypatch, {"futures": alert, "inst_futures": alert})
    with pytest.raises(UpstreamFetchError, match="rejected"):
        asyncio.run(tx.fetch_month("futures", 2024, 12, date(2026, 12, 20)))
    assert asyncio.run(tx.fetch_month("inst_futures", 2024, 12, date(2026, 12, 20))) == {}


def test_end_cap_limits_current_month_institutional_window(monkeypatch):
    calls = _fake_post(monkeypatch, {"inst_futures": _bytes("futContractsDateDown_TXF_20241202_20241203.csv")})
    asyncio.run(tx.fetch_month("inst_futures", 2026, 12, date(2026, 12, 20), end_cap=date(2026, 12, 18)))
    assert calls == [("inst_futures", date(2026, 12, 1), date(2026, 12, 18))]


def test_post_retries_5xx_then_raises(monkeypatch):
    attempts = []

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, data):
            attempts.append(data)
            request = httpx.Request("POST", url)
            raise httpx.HTTPStatusError("boom", request=request, response=httpx.Response(520, request=request))

    async def no_sleep(_):
        return None

    monkeypatch.setattr(tx.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(tx.asyncio, "sleep", no_sleep)
    with pytest.raises(UpstreamFetchError):
        asyncio.run(tx._post("pcr", date(2024, 12, 1), date(2024, 12, 31)))
    assert len(attempts) == tx.RETRIES
    assert attempts[0]["queryStartDate"] == "2024/12/01" and attempts[0]["queryEndDate"] == "2024/12/31"


def test_post_does_not_retry_4xx(monkeypatch):
    attempts = []

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, data):
            attempts.append(1)
            request = httpx.Request("POST", url)
            raise httpx.HTTPStatusError("x", request=request, response=httpx.Response(403, request=request))

    async def no_sleep(_):
        return None

    monkeypatch.setattr(tx.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(tx.asyncio, "sleep", no_sleep)
    with pytest.raises(UpstreamFetchError):
        asyncio.run(tx._post("futures", date(2024, 12, 1), date(2024, 12, 31)))
    assert len(attempts) == 1


# ----------------------------------------------------------------------------- summary / as_of

def _month_data(monkeypatch, data, calls=None):
    """data: {dataset: {iso_day: summary}}; fetch_month returns the dataset's days."""
    async def fake(dataset, year, month, today=None, end_cap=None):
        if calls is not None:
            calls.append((dataset, year, month, end_cap))
        return {k: v for k, v in data.get(dataset, {}).items() if k.startswith(f"{year:04d}-{month:02d}")}

    monkeypatch.setattr(tx, "fetch_month", fake)


FUT = {"contract_month": "202412", "close": 22827.0}
PCR = {"put_volume": 369290, "call_volume": 304499, "put_call_volume_ratio_pct": 121.28,
       "put_open_interest": 174156, "call_open_interest": 163310, "put_call_oi_ratio_pct": 106.64}
QUOTES = {"by_expiry": {"202412W1": [100000, 200000, 63310, 74156], "202412": [204499, 169290, 100000, 100000]},
          "regular_rows": 1086}


def test_trading_day_returns_all_sections(monkeypatch):
    day = "2024-12-02"
    _month_data(monkeypatch, {"futures": {day: FUT}, "pcr": {day: PCR}, "options": {day: QUOTES},
                              "inst_futures": {day: [{"identity_en": "foreign", "net_open_interest": -37509}]},
                              "inst_options": {day: [{"call_put": "PUT", "identity_en": "foreign", "net_open_interest": -5869}]}})
    r = asyncio.run(tx.get_market_derivatives_summary(date(2024, 12, 2), today=date(2026, 12, 20)))
    assert r["found"] and r["date"] == r["data_date"] == day
    assert r["options"]["pcr_oi"] == round(174156 / 163310, 4) and r["options"]["pcr_volume"] == 1.2128
    assert r["options"]["put_call_oi_ratio_pct"] == 106.64
    assert r["options"]["quotes_expiring"] == [] and r["options"]["quotes_expiries"] == 2
    inst = r["institutional"]
    assert inst["futures_by_identity"]["foreign"]["net_open_interest"] == -37509
    assert inst["options_by_identity"]["PUT"]["foreign"]["net_open_interest"] == -5869
    assert inst["options_by_identity"]["CALL"] == {}
    assert r["institutional_status"] == "ok" and r["missing"] == []


def test_weekend_interpolates_to_last_trading_day(monkeypatch):
    _month_data(monkeypatch, {"futures": {"2024-12-06": FUT}, "pcr": {"2024-12-06": PCR},
                              "options": {"2024-12-06": QUOTES}})
    r = asyncio.run(tx.get_market_derivatives_summary(date(2024, 12, 8), today=date(2026, 12, 20)))
    assert r["date"] == "2024-12-08" and r["data_date"] == "2024-12-06"


def test_lookback_crosses_month_boundary(monkeypatch):
    calls = []
    _month_data(monkeypatch, {"futures": {"2025-01-22": FUT}, "pcr": {"2025-01-22": PCR},
                              "options": {"2025-01-22": QUOTES}}, calls)
    r = asyncio.run(tx.get_market_derivatives_summary(date(2025, 2, 2), today=date(2026, 12, 20)))
    assert r["data_date"] == "2025-01-22"           # Lunar New Year 2025-01-23 .. 2025-02-02
    assert ("futures", 2025, 2, None) in calls and ("futures", 2025, 1, None) in calls


def test_no_trading_day_within_lookback_is_not_found(monkeypatch):
    _month_data(monkeypatch, {})
    r = asyncio.run(tx.get_market_derivatives_summary(date(2025, 1, 29), max_lookback_days=3, today=date(2026, 12, 20)))
    assert r == {"found": False, "date": "2025-01-29", "data_date": None, "reason": "no_market_data", "source": tx.SOURCE}


def test_lookback_never_goes_before_first_trading_day(monkeypatch):
    calls = []
    _month_data(monkeypatch, {}, calls)
    asyncio.run(tx.get_market_derivatives_summary(date(1998, 7, 22), today=date(2026, 12, 20)))
    assert {c[1:3] for c in calls} == {(1998, 7)}


def test_today_without_put_call_row_falls_back_to_previous_day(monkeypatch):
    """PIT: on 2026-12-21 at noon futDataDown may list today, pcRatioDown not yet → use 12-18."""
    _month_data(monkeypatch, {"futures": {"2026-12-21": FUT, "2026-12-18": FUT},
                              "pcr": {"2026-12-18": PCR}, "options": {"2026-12-18": QUOTES}})
    r = asyncio.run(tx.get_market_derivatives_summary(date(2026, 12, 21), today=date(2026, 12, 21)))
    assert r["data_date"] == "2026-12-18"


def test_past_day_missing_pcr_is_reported_not_hidden(monkeypatch):
    _month_data(monkeypatch, {"futures": {"2024-12-02": FUT}, "options": {"2024-12-02": QUOTES}})
    r = asyncio.run(tx.get_market_derivatives_summary(date(2024, 12, 2), today=date(2026, 12, 20)))
    assert r["data_date"] == "2024-12-02"
    assert "pcr" in r["missing"] and r["options"]["put_call_oi_ratio_pct"] is None
    assert r["options"]["pcr_oi"] is not None


def test_before_options_listing_has_no_options_section(monkeypatch):
    _month_data(monkeypatch, {"futures": {"1999-06-01": FUT}})
    r = asyncio.run(tx.get_market_derivatives_summary(date(1999, 6, 1), today=date(2026, 12, 20)))
    assert r["options"] is None and r["institutional_status"] == "outside_window" and r["institutional"] is None


def test_institutional_outside_three_year_window(monkeypatch):
    calls = []
    _month_data(monkeypatch, {"futures": {"2023-12-19": FUT}, "pcr": {"2023-12-19": PCR},
                              "options": {"2023-12-19": QUOTES}}, calls)
    r = asyncio.run(tx.get_market_derivatives_summary(date(2023, 12, 19), today=date(2026, 12, 20)))
    assert r["institutional_status"] == "outside_window" and r["institutional_window_start"] == "2023-12-20"
    assert not any(c[0].startswith("inst_") for c in calls)


def test_institutional_missing_inside_window_is_flagged(monkeypatch):
    _month_data(monkeypatch, {"futures": {"2024-12-02": FUT}, "pcr": {"2024-12-02": PCR},
                              "options": {"2024-12-02": QUOTES}})
    r = asyncio.run(tx.get_market_derivatives_summary(date(2024, 12, 2), today=date(2026, 12, 20)))
    assert r["institutional_status"] == "missing" and "institutional" in r["missing"]


def test_current_month_institutional_is_capped_at_data_date(monkeypatch):
    calls = []
    day = "2026-12-18"
    _month_data(monkeypatch, {"futures": {day: FUT}, "pcr": {day: PCR}, "options": {day: QUOTES},
                              "inst_futures": {day: []}, "inst_options": {day: []}}, calls)
    asyncio.run(tx.get_market_derivatives_summary(date(2026, 12, 20), today=date(2026, 12, 20)))
    assert ("inst_futures", 2026, 12, date(2026, 12, 18)) in calls


def test_upstream_error_propagates(monkeypatch):
    async def boom(*a, **k):
        raise UpstreamFetchError("TAIFEX futDataDown: error code: 520")

    monkeypatch.setattr(tx, "fetch_month", boom)
    with pytest.raises(UpstreamFetchError):
        asyncio.run(tx.get_market_derivatives_summary(date(2024, 12, 2), today=date(2026, 12, 20)))


def test_ratio_handles_zero_and_none():
    assert tx._ratio(1, 0) is None and tx._ratio(None, 5) is None and tx._ratio(3, 4) == 0.75


def test_min_dates():
    assert tx.FUTURES_MIN_DATE.isoformat() == "1998-07-21"
    assert tx.OPTIONS_MIN_DATE.isoformat() == "2001-12-24"


# I052：最後結算日 TAIFEX 把到期契約的結算價寫 0；0 不是價格，回 None
def test_parse_futures_zero_settlement_on_final_day_becomes_none():
    rows = [
        {"交易日期": "2024/12/18", "契約": "TX", "到期月份(週別)": "202412", "開盤價": "22937", "最高價": "23200",
         "最低價": "22902", "收盤價": "23105", "漲跌價": "0", "成交量": "44222", "結算價": "0",
         "未沖銷契約數": "12952", "交易時段": "一般"},
        {"交易日期": "2024/12/18", "契約": "TX", "到期月份(週別)": "202501", "開盤價": "23010", "最高價": "23270",
         "最低價": "22980", "收盤價": "23183", "漲跌價": "70", "成交量": "60000", "結算價": "23179",
         "未沖銷契約數": "69637", "交易時段": "一般"},
    ]
    d = tx.parse_futures(rows)["2024-12-18"]
    assert d["contract_month"] == "202412"
    assert d["settlement_price"] is None
    assert d["change"] == 0          # 漲跌 0 是合法值，不轉 None
    assert d["close"] == 23105


def test_drop_zero_prices_cleans_cached_days():
    cached = {"contract_month": "202412", "open": 22937.0, "close": 23105.0, "settlement_price": 0.0, "change": 0.0,
              "volume": 0, "after_hours": {"close": 0.0, "volume": 0}}
    out = tx.drop_zero_prices(cached)
    assert out["settlement_price"] is None and out["after_hours"]["close"] is None
    assert out["change"] == 0.0 and out["volume"] == 0 and out["close"] == 23105.0
    assert cached["settlement_price"] == 0.0          # 不改快取裡的原物件
