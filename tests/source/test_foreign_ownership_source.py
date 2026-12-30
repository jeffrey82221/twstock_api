from __future__ import annotations

import asyncio
from datetime import date, timedelta

import app.foreign_ownership_source as fos


def _csv(*rows: str) -> bytes:
    return ("\n".join(rows) + "\n").encode("big5")


class TestParseMiQfiisCsv:
    def test_parses_rows_and_roc_date(self):
        content = _csv(
            '"115年09月18日 外資及陸資投資持股統計"',
            '"證券代號","證券名稱","國際證券編碼","發行股數","外資及陸資尚可投資股數","全體外資及陸資持有股數","外資及陸資尚可投資比率","全體外資及陸資持股比率","外資及陸資共用法令投資上限比率","陸資法令投資上限比率","與前日異動原因(註)","最近一次上市公司申報外資及陸資持股異動日期"',
            '="2330","台積電","TW0002330008","10,000","7,000","3,000","70.00","30.00","40.00","40.00","","115/09/01"',
            '"說明：本資料僅供參考"',
        )
        result = fos.parse_mi_qfiis_csv(content, date(2026, 9, 18))

        assert set(result) == {"2330"}
        assert result["2330"] == {
            "trade_date": "2026-09-18",
            "stock_id": "2330",
            "stock_name": "台積電",
            "issued_shares": 10000.0,
            "foreign_investment_available_shares": 7000.0,
            "foreign_investment_shares": 3000.0,
            "foreign_investment_available_ratio_pct": 70.0,
            "foreign_investment_ratio_pct": 30.0,
            "foreign_investment_limit_ratio_pct": 40.0,
            "china_investment_limit_ratio_pct": 40.0,
            "change_reason": "",
            "last_change_date": "2026-09-01",
        }

    def test_invalid_payload_returns_empty(self):
        assert fos.parse_mi_qfiis_csv(b"not a csv", date(2026, 9, 18)) == {}


def test_get_foreign_ownership_returns_single_day_row(monkeypatch, tmp_path):
    monkeypatch.setattr(fos, "CACHE_ROOT", tmp_path)
    payload = {"2330": {"trade_date": "2026-09-18", "stock_id": "2330"}, "1101": {"trade_date": "2026-09-18", "stock_id": "1101"}}

    async def fake_fetch(report_date):
        assert report_date == date(2026, 9, 18)
        return payload

    monkeypatch.setattr(fos, "_fetch_day", fake_fetch)
    row = asyncio.run(fos.get_foreign_ownership("2330", date(2026, 9, 18)))

    assert row == payload["2330"]


def test_get_foreign_ownership_falls_back_to_previous_available_day(monkeypatch, tmp_path):
    monkeypatch.setattr(fos, "CACHE_ROOT", tmp_path)
    requested_dates = []
    previous_day = date(2026, 9, 18)

    async def fake_fetch(report_date):
        requested_dates.append(report_date)
        if report_date == previous_day:
            return {"2330": {"trade_date": previous_day.isoformat(), "stock_id": "2330"}}
        return {}

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(fos, "_fetch_day", fake_fetch)
    monkeypatch.setattr(fos.asyncio, "sleep", no_sleep)
    row = asyncio.run(fos.get_foreign_ownership("2330", date(2026, 9, 20)))

    assert requested_dates == [date(2026, 9, 20), date(2026, 9, 19), previous_day]
    assert row["trade_date"] == "2026-09-18"

def _no_sleep_fetch(monkeypatch, tmp_path, responder):
    monkeypatch.setattr(fos, "CACHE_ROOT", tmp_path)
    requested = []

    async def fake_fetch(report_date):
        requested.append(report_date)
        return responder(report_date)

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(fos, "_fetch_day", fake_fetch)
    monkeypatch.setattr(fos.asyncio, "sleep", no_sleep)
    return requested


def test_lookback_is_bounded_by_max_lookback_days(monkeypatch, tmp_path):
    # every day is a non-trading day → must stop after max_lookback_days, not walk to MIN_DATE
    requested = _no_sleep_fetch(monkeypatch, tmp_path, lambda d: {})
    row = asyncio.run(fos.get_foreign_ownership("2330", date(2008, 1, 5)))
    assert row is None
    assert len(requested) == fos.MAX_LOOKBACK_DAYS + 1
    assert min(requested) == date(2008, 1, 5) - timedelta(days=fos.MAX_LOOKBACK_DAYS)


def test_lookback_never_goes_below_min_date(monkeypatch, tmp_path):
    requested = _no_sleep_fetch(monkeypatch, tmp_path, lambda d: {})
    asyncio.run(fos.get_foreign_ownership("2330", fos.MIN_DATE + timedelta(days=3)))
    assert min(requested) == fos.MIN_DATE


def test_trading_day_without_the_stock_stops_immediately(monkeypatch, tmp_path):
    # MI_QFIIS lists every listed stock on a trading day; absence means "not covered" (e.g. 上櫃)
    requested = _no_sleep_fetch(monkeypatch, tmp_path, lambda d: {"1101": {"trade_date": d.isoformat()}})
    row = asyncio.run(fos.get_foreign_ownership("5483", date(2024, 3, 5)))
    assert row is None
    assert requested == [date(2024, 3, 5)]


def test_custom_lookback_can_be_widened(monkeypatch, tmp_path):
    target = date(2024, 1, 1)
    requested = _no_sleep_fetch(
        monkeypatch, tmp_path,
        lambda d: {"2330": {"trade_date": d.isoformat()}} if d == target else {},
    )
    assert asyncio.run(fos.get_foreign_ownership("2330", date(2024, 3, 5))) is None
    requested.clear()
    row = asyncio.run(fos.get_foreign_ownership("2330", date(2024, 3, 5), max_lookback_days=90))
    assert row["trade_date"] == "2024-01-01"


def _blocked_response(url: str):
    import httpx

    request = httpx.Request("GET", url)
    return httpx.Response(307, request=request, text="<html>TWSE block page</html>")


def test_fetch_day_upstream_block_raises_and_is_rate_limited(monkeypatch, tmp_path):
    # TWSE's WAF answers blocked IPs with a 307 + HTML block page (no followable Location).
    # That must surface as an upstream error, not as an empty "non-trading day" payload.
    import httpx
    import pytest

    from app.sources import UpstreamFetchError, _request_source_errors

    monkeypatch.setattr(fos, "CACHE_ROOT", tmp_path)

    async def fake_get(self, url, **kwargs):
        return _blocked_response(url)

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    async def run():
        _request_source_errors.set([])
        with pytest.raises(UpstreamFetchError):
            await fos._fetch_day(date(2026, 8, 28))
        return list(_request_source_errors.get())

    errors = asyncio.run(run())
    assert len(errors) == 1 and errors[0].status_code == 307 and errors[0].is_rate_limited
    assert not list(tmp_path.iterdir())  # failure is not cached


def test_upstream_error_stops_lookback(monkeypatch, tmp_path):
    import pytest

    from app.sources import UpstreamFetchError

    def responder(d):
        raise UpstreamFetchError("blocked")

    requested = _no_sleep_fetch(monkeypatch, tmp_path, responder)
    with pytest.raises(UpstreamFetchError):
        asyncio.run(fos.get_foreign_ownership("2330", date(2026, 8, 31)))
    assert requested == [date(2026, 8, 31)]  # no day-by-day hammering of a blocking upstream


# --- I010: a 200 response without the CSV header is a block page, not a holiday ---

def test_fetch_day_without_header_raises_and_is_not_cached(monkeypatch, tmp_path):
    import httpx
    import pytest

    from app.sources import UpstreamFetchError

    monkeypatch.setattr(fos, "CACHE_ROOT", tmp_path)

    async def fake_get(self, url, **kwargs):
        return httpx.Response(200, request=httpx.Request("GET", url), text="<html>var contactPhone</html>")

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    with pytest.raises(UpstreamFetchError):
        asyncio.run(fos._fetch_day(date(2017, 6, 5)))
    assert not list(tmp_path.rglob("*.json.gz"))


def test_holiday_csv_with_header_only_is_cached_empty(monkeypatch, tmp_path):
    import httpx

    monkeypatch.setattr(fos, "CACHE_ROOT", tmp_path)
    holiday = '"113年04月04日 外資及陸資投資持股統計"\r\n"證券代號","證券名稱","國際證券編碼"\r\n'.encode("big5")

    async def fake_get(self, url, **kwargs):
        return httpx.Response(200, request=httpx.Request("GET", url), content=holiday)

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    assert asyncio.run(fos._fetch_day(date(2024, 4, 4))) == {}
    assert fos._cache_read(date(2024, 4, 4)) == {}


# --- I037: TWSE answers an empty body for *today* when today has no page yet ---

QFIIS_1204 = (
    '"115年12月04日 外資及陸資投資持股統計"\r\n'
    '"證券代號","證券名稱","國際證券編碼","發行股數","外資及陸資尚可投資股數","全體外資及陸資持有股數",'
    '"外資及陸資尚可投資比率","全體外資及陸資持股比率","外資及陸資法令投資上限比率","陸資法令投資上限比率",'
    '"與前日異動原因(註2)","最近一次上櫃公司申報外資持股異動日期"\r\n'
    '"2882","國泰金","TW0002882008","14,668,000,000","12,000,000,000","2,668,000,000",'
    '"81.80","18.19","100.00","1.00","",""\r\n'
).encode("big5")


def _fake_qfiis_by_date(monkeypatch, tmp_path, pages):
    import httpx

    monkeypatch.setattr(fos, "CACHE_ROOT", tmp_path)
    requested: list[str] = []

    async def fake_get(self, url, **kwargs):
        ymd = url.split("date=")[1][:8]
        requested.append(ymd)
        return httpx.Response(200, request=httpx.Request("GET", url), content=pages[ymd])

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(fos.asyncio, "sleep", no_sleep)
    return requested


def test_today_empty_body_falls_back_to_previous_trading_day(monkeypatch, tmp_path):
    """2026-12-05 (Sat, today): MI_QFIIS returned b'\\r\\n' -> 502 -> 2882/2891/2886 frozen NULL."""
    monkeypatch.setattr(fos, "_taipei_today", lambda: date(2026, 12, 5))
    requested = _fake_qfiis_by_date(monkeypatch, tmp_path, {"20261205": b"\r\n", "20261204": QFIIS_1204})
    row = asyncio.run(fos.get_foreign_ownership("2882", date(2026, 12, 5)))
    assert row is not None and row["trade_date"] == "2026-12-04"
    assert row["foreign_investment_ratio_pct"] == 18.19
    assert requested == ["20261205", "20261204"]
    assert fos._cache_read(date(2026, 12, 5)) is None      # today's empty answer is not cached
    assert fos._cache_read(date(2026, 12, 4)) is not None


def test_past_date_empty_body_still_raises(monkeypatch, tmp_path):
    """I010 guard stays for past dates: an empty body is not a holiday page."""
    import pytest

    from app.sources import UpstreamFetchError

    monkeypatch.setattr(fos, "_taipei_today", lambda: date(2026, 12, 6))
    requested = _fake_qfiis_by_date(monkeypatch, tmp_path, {"20261205": b"\r\n", "20261204": QFIIS_1204})
    with pytest.raises(UpstreamFetchError):
        asyncio.run(fos.get_foreign_ownership("2882", date(2026, 12, 5)))
    assert requested == ["20261205"]
    assert not list(tmp_path.rglob("*.json.gz"))


def test_today_block_page_still_raises(monkeypatch, tmp_path):
    """Only an empty body is excused for today; an HTML block page today is still an error."""
    import pytest

    from app.sources import UpstreamFetchError

    monkeypatch.setattr(fos, "_taipei_today", lambda: date(2026, 12, 5))
    _fake_qfiis_by_date(monkeypatch, tmp_path, {"20261205": b"<html>var contactPhone</html>"})
    with pytest.raises(UpstreamFetchError):
        asyncio.run(fos._fetch_day(date(2026, 12, 5)))


# --- I006: OTC stocks use TPEx qfii ---

TPEX_QFII = {
    "stat": "ok", "date": "20240403",
    "tables": [{"date": "113/04/03", "data": [
        ["1", "8455", "大拓-KY", "25,219,056", "3,081,750", "22,137,306", "12.22%", "87.78%", "100%", ""],
        ["5", "6488", "環球晶", "478,450,000", "357,000,000", "121,450,000", "74.62%", "25.38%", "100%", "僑外資持股"],
    ]}],
}


def test_parse_tpex_qfii_payload_maps_to_mi_qfiis_row():
    rows = fos.parse_tpex_qfii_payload(TPEX_QFII, date(2024, 4, 3))
    assert rows["6488"] == {
        "trade_date": "2024-04-03", "stock_id": "6488", "stock_name": "環球晶",
        "issued_shares": 478450000.0, "foreign_investment_available_shares": 357000000.0,
        "foreign_investment_shares": 121450000.0, "foreign_investment_available_ratio_pct": 74.62,
        "foreign_investment_ratio_pct": 25.38, "foreign_investment_limit_ratio_pct": 100.0,
        "china_investment_limit_ratio_pct": None, "change_reason": "僑外資持股", "last_change_date": None,
    }
    assert rows["8455"]["change_reason"] is None


def test_otc_stock_uses_tpex_and_caches_separately(monkeypatch, tmp_path):
    monkeypatch.setattr(fos, "CACHE_ROOT", tmp_path)

    async def fake_http_get(url, **kwargs):
        assert "tpex.org.tw" in url and "2024/04/03" in url
        return TPEX_QFII

    async def twse_must_not_be_called(d):
        raise AssertionError("OTC stock must not use MI_QFIIS")

    monkeypatch.setattr(fos, "_http_get", fake_http_get)
    monkeypatch.setattr(fos, "_fetch_day", twse_must_not_be_called)
    row = asyncio.run(fos.get_foreign_ownership("6488", date(2024, 4, 3), market="上櫃"))
    assert row["foreign_investment_ratio_pct"] == 25.38
    assert fos._cache_read(date(2024, 4, 3), "tpex")["6488"] == row
    assert fos._cache_read(date(2024, 4, 3)) is None          # TWSE cache untouched


def test_tpex_payload_for_another_date_raises(monkeypatch, tmp_path):
    import pytest

    from app.sources import UpstreamFetchError

    monkeypatch.setattr(fos, "CACHE_ROOT", tmp_path)

    async def fake_http_get(url, **kwargs):
        return {**TPEX_QFII, "date": "20261125", "tables": [{"date": "115/11/25", "data": []}]}

    monkeypatch.setattr(fos, "_http_get", fake_http_get)
    with pytest.raises(UpstreamFetchError):
        asyncio.run(fos._fetch_tpex_day(date(2024, 4, 3)))
    assert not list(tmp_path.rglob("*.json.gz"))


def test_parses_pre_2009_layout_by_header_name():
    """I010: the 2004-2009 CSV has 11 columns (no mainland limit). Fixed positions read the
    change-reason code as the mainland limit and the change date as the reason."""
    content = _csv(
        '"93年02月11日 外資投資持股統計"',
        '"證券代號","證券名稱","國際證券編碼","發行股數","外資尚可投資股數","全體外資持有股數","外資尚可投資比率","全體外資持股比率","法令投資上限比率","與前日異動原因(註)","最近一次上市公司申報外資持股異動日期",',
        '"2330","台積電","TW0002330008","20,266,618,984","9,226,391,259","11,040,227,725","45.52","54.47","0.00","1","92/08/18",',
    )
    row = fos.parse_mi_qfiis_csv(content, date(2004, 2, 11))["2330"]
    assert row["foreign_investment_ratio_pct"] == 54.47
    assert row["foreign_investment_limit_ratio_pct"] is None        # I083: 0.00 in the whole column
    assert row["china_investment_limit_ratio_pct"] is None
    assert row["change_reason"] == "1"
    assert row["last_change_date"] == "2003-08-18"


def test_issued_shares_day_rejects_empty_trading_day_and_drops_cache(monkeypatch, tmp_path):
    """A cached empty MI_QFIIS file for a known trading day must not be served forever: the helper
    raises and removes it so the retry fetches again. A non-empty day passes through."""
    import pytest

    from app.sources import UpstreamFetchError

    monkeypatch.setattr(fos, "CACHE_ROOT", tmp_path)
    d = date(2017, 5, 5)
    fos._cache_write(d, {})
    with pytest.raises(UpstreamFetchError, match="no rows for trading day"):
        asyncio.run(fos.fetch_issued_shares_day(d))
    assert fos._cache_read(d) is None

    fos._cache_write(d, {"2330": {"issued_shares": 10.0}})
    assert asyncio.run(fos.fetch_issued_shares_day(d)) == {"2330": {"issued_shares": 10.0}}


HEADER_2010 = ('"證券代號","證券名稱","國際證券編碼","發行股數","外資及陸資尚可投資股數","全體外資及陸資持有股數","外資及陸資尚可投資比率",'
               '"全體外資及陸資持股比率","外資及陸資共用法令投資上限比率","陸資法令投資上限比率","與前日異動原因(註)","最近一次上市公司申報外資持股異動日期",')


def test_a_limit_of_zero_is_kept_when_other_companies_have_one():
    """I083: only a column that is 0.00 for everyone means "not given"."""
    content = _csv('"title"', HEADER_2010,
                   '"1111","甲","TW1","1,000","0","0","0.00","0.00","0.00","0.00","",""," ",',
                   '"2222","乙","TW2","1,000","900","100","90.00","10.00","100.00","100.00","",""," ",')
    rows = fos.parse_mi_qfiis_csv(content, date(2026, 11, 5))
    assert [rows[c]["foreign_investment_limit_ratio_pct"] for c in ("1111", "2222")] == [0.0, 100.0]


def test_names_with_characters_outside_plain_big5():
    """I082: 碁 is only in Microsoft's Big5; the plain codec also ate the character after it."""
    content = "\r\n".join(['"title"', HEADER_2010,
                            '"2353","宏碁","TW","1,000","900","100","90.00","10.00","100.00","100.00","","",',
                            '"6908","宏碁遊戲-創","TW","1,000","900","100","90.00","10.00","100.00","100.00","","",']).encode("cp950")
    rows = fos.parse_mi_qfiis_csv(content, date(2026, 11, 5))
    assert [rows[c]["stock_name"] for c in ("2353", "6908")] == ["宏碁", "宏碁遊戲-創"]


def test_days_stored_with_the_old_decoding_are_not_read(tmp_path, monkeypatch):
    monkeypatch.setattr(fos, "CACHE_ROOT", tmp_path)
    day = date(2023, 10, 5)
    with fos.gzip.open(tmp_path / "20231005.json.gz", "wt", encoding="utf-8") as handle:
        handle.write("{}")
    assert fos._cache_read(day) is None
    fos._cache_write(day, {"2353": {}})
    assert fos._cache_read(day) == {"2353": {}}
