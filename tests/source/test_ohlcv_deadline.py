"""`/api/ohlcv`：一次請求的總時間必須低於 Postgres 的 45 秒，失敗要指出是哪個上游與日期，
逾時後下載繼續、下一次呼叫沿用同一份。全部是合成資料；模擬時鐘，不會真的等。"""
import asyncio
import logging
from datetime import date

import httpx
import pytest
from fastapi import HTTPException

import app.main as main
import app.ohlcv_source as ohlcv
from fake_clock import POSTGRES_TIMEOUT_S, run

MAX_S = 35.0
CODES = {"上市": "1111", "上櫃": "2222"}
MI_HEADER = ",".join(f'"{c}"' for c in (
    "證券代號,證券名稱,成交股數,成交筆數,成交金額,開盤價,最高價,最低價,收盤價,漲跌(+/-),漲跌價差,"
    "最後揭示買價,最後揭示買量,最後揭示賣價,最後揭示賣量,本益比").split(","))
MI_ROW = '="1111","測試甲","1,000","10","50,000","50.0","51.0","49.0","50.5","+","0.5","1","1","1","1","1"'


def answer(url):
    """上游的正常回應，內容由 URL 決定。"""
    q = httpx.URL(url).params
    if "MI_INDEX" in url:
        return {"content": f"{MI_HEADER}\n{MI_ROW}\n".encode("ms950")}
    if "dailyQuotes" in url:
        return {"json": {"stat": "ok", "date": q["date"].replace("/", ""), "tables": [{"data": [
            ["2222", "測試乙", "50.5", "0.5", "50.0", "51.0", "49.0", "50.0", "1,000", "50,000", "10"]]}]}}
    if "STOCK_DAY" in url:
        y, m = int(q["date"][:4]) - 1911, q["date"][4:6]
        return {"json": {"stat": "OK", "data": [
            [f"{y}/{m}/02", "1,000", "50,000", "50.0", "51.0", "49.0", "50.5", "+0.5", "10", ""]]}}
    y, m, _ = q["date"].split("/")
    return {"json": {"stat": "ok", "tables": [{"data": [
        [f"{int(y) - 1911}/{m}/02", "1", "50", "50.0", "51.0", "49.0", "50.5", "0.5", "10"]]}]}}


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    async def basic():
        return {code: {"market": market} for market, code in CODES.items()}

    monkeypatch.setattr(ohlcv, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(ohlcv, "load_basic_table", basic)
    monkeypatch.setattr(ohlcv, "_downloads", {})


@pytest.fixture
def upstream(monkeypatch):
    """`upstream(plan)`：`plan(url, n)` 決定第 n 次（從 1 起，同一 URL）請求的行為：
    "ok"、"hang"（不送資料，由 httpx 自己的逾時結束）、秒數（慢但正常）、HTTP 狀態碼用 ("status", 307)。"""
    calls = []

    def install(plan):
        async def get(self, url, **kwargs):
            url = str(url)
            calls.append(url)
            what, req = plan(url, calls.count(url)), httpx.Request("GET", url)
            if what == "hang":
                await asyncio.sleep(self.timeout.read)
                raise httpx.ReadTimeout("", request=req)
            if isinstance(what, tuple):
                return httpx.Response(what[1], request=req, text="<html>blocked</html>")
            if what != "ok":
                await asyncio.sleep(what)
            return httpx.Response(200, request=req, **answer(url))
        monkeypatch.setattr(httpx.AsyncClient, "get", get)
        return calls
    return install


def api(market, start, end=None):
    return lambda: main.ohlcv(stk_code=CODES[market], from_date=start, to_date=end or start)


# (呼叫, 上游, 檔案, 訊息裡的日期)
CASES = [
    pytest.param(api("上市", "2024-01-02"), "TWSE", "MI_INDEX", "2024-01-02", id="MI_INDEX"),
    pytest.param(api("上櫃", "2024-01-02"), "TPEx", "dailyQuotes", "2024-01-02", id="dailyQuotes"),
    pytest.param(api("上市", "2024-01-01", "2024-01-31"), "TWSE", "STOCK_DAY", "2024-01", id="STOCK_DAY"),
    pytest.param(api("上櫃", "2024-01-01", "2024-01-31"), "TPEx", "tradingStock", "2024-01", id="tradingStock"),
]


def source_error_logs(caplog):
    return [m for m in caplog.messages if m.startswith("[source-error]")]


def test_budget_leaves_a_margin_below_the_postgres_timeout():
    assert ohlcv.TOTAL_BUDGET_S == MAX_S <= POSTGRES_TIMEOUT_S - 10
    assert 3 * ohlcv.MI_INDEX_ATTEMPT_TIMEOUT_S + 0.6 + 1.2 < MAX_S
    assert 2 * ohlcv.ATTEMPT_TIMEOUT_S + 0.6 < MAX_S


@pytest.mark.parametrize("call, source, name, day", CASES)
def test_slow_download_answers_504_naming_upstream_and_date(upstream, caplog, call, source, name, day):
    upstream(lambda url, n: 60)
    with caplog.at_level(logging.WARNING):
        out, elapsed = run(call)
    assert isinstance(out, HTTPException) and out.status_code == 504
    assert elapsed == pytest.approx(MAX_S, abs=0.1)
    assert f"{source}: {name} " in out.detail and day in out.detail
    [log] = source_error_logs(caplog)
    assert f"source={source} " in log and name in log and day in log


@pytest.mark.parametrize("call, source, name, day", CASES)
def test_every_attempt_hanging_answers_502_within_budget(upstream, caplog, tmp_path, call, source, name, day):
    upstream(lambda url, n: "hang")
    with caplog.at_level(logging.WARNING):
        out, elapsed = run(call)
    assert isinstance(out, HTTPException) and out.status_code == 502 and elapsed < MAX_S
    assert source in out.detail and name in out.detail and day in out.detail and "timeout" in out.detail.lower()
    assert any(f"source={source} " in m and name in m for m in source_error_logs(caplog))
    assert not list(tmp_path.rglob("*.json.gz"))


@pytest.mark.parametrize("call, source, name, day", CASES)
def test_one_hang_then_success_returns_the_normal_answer(upstream, monkeypatch, tmp_path, call, source, name, day):
    upstream(lambda url, n: "ok")
    expected, _ = run(call)
    assert expected["found"] and len(expected["rows"]) == 1 and "error" not in expected and "reason" not in expected
    monkeypatch.setattr(ohlcv, "CACHE_ROOT", tmp_path / "again")
    calls = upstream(lambda url, n: "hang" if n == 1 else "ok")
    calls.clear()
    out, elapsed = run(call)
    assert out == expected and len(calls) == 2 and elapsed <= 16


@pytest.mark.parametrize("call, source, name, day", CASES)
def test_blocked_upstream_is_visible_and_not_retried_more_than_before(upstream, call, source, name, day):
    calls = upstream(lambda url, n: ("status", 307))
    out, _ = run(call)
    assert out.status_code == 502 and f"{source} status=307 (rate limited)" in out.detail
    assert len(calls) == (3 if name == "MI_INDEX" else 2)


@pytest.mark.parametrize("call, source, name, day", CASES)
def test_next_call_joins_the_running_download_then_uses_the_disk_cache(upstream, call, source, name, day):
    calls = upstream(lambda url, n: 50)

    async def scenario():
        loop = asyncio.get_running_loop()
        with pytest.raises(HTTPException) as first:
            await call()
        assert ohlcv._downloads
        joined_at = loop.time()
        second = await call()
        waited = loop.time() - joined_at
        return first.value.status_code, second, waited, await call()

    (status, second, waited, third), _ = run(scenario)
    assert status == 504 and second["found"] and len(second["rows"]) == 1 and third == second
    assert waited == pytest.approx(15, abs=0.1) and len(calls) == 1 and not ohlcv._downloads


def test_concurrent_requests_share_one_download(upstream):
    calls = upstream(lambda url, n: 5)

    async def scenario():
        return await asyncio.gather(*(api("上櫃", "2024-01-02")() for _ in range(4)))

    out, elapsed = run(scenario)
    assert all(r == out[0] and r["found"] for r in out) and len(calls) == 1 and elapsed < 6


def test_failed_download_is_not_reused(upstream):
    calls = upstream(lambda url, n: ("status", 500) if n <= 2 else "ok")
    call = api("上櫃", "2024-01-02")

    async def scenario():
        with pytest.raises(HTTPException) as first:
            await call()
        return first.value.status_code, await call()

    (status, second), _ = run(scenario)
    assert status == 502 and second["found"] and len(calls) == 3


def test_timeout_names_only_the_dates_still_downloading(upstream):
    upstream(lambda url, n: 60 if "20240103" in url else 1)
    out, _ = run(api("上市", "2024-01-02", "2024-01-05"))
    assert out.status_code == 504 and "TWSE: MI_INDEX 2024-01-03 not ready" in out.detail


def test_long_range_resumes_from_finished_months(upstream):
    """12 個月、並行 3、每個 10 秒 = 40 秒：第一次逾時，第二次只補剩下的。"""
    calls = upstream(lambda url, n: 10)
    call = api("上櫃", "2023-01-01", "2023-12-31")

    async def scenario():
        with pytest.raises(HTTPException) as first:
            await call()
        return first.value.status_code, await call()

    (status, second), _ = run(scenario)
    assert status == 504 and [r["trade_date"][:7] for r in second["rows"]] == [f"2023-{m:02d}" for m in range(1, 13)]
    assert len(calls) == len(set(calls)) == 12


@pytest.mark.parametrize("lookup, what", [("load_basic_table", "listed-company list"),
                                          ("delisted_on", "delisted-company list")])
def test_slow_company_list_is_named(monkeypatch, lookup, what):
    async def empty():
        return {}

    async def forever(*args):
        await asyncio.sleep(10_000)

    monkeypatch.setattr(ohlcv, "load_basic_table", empty)
    monkeypatch.setattr(ohlcv, lookup, forever)
    monkeypatch.setattr(ohlcv, "loading_source", lambda: "TPEx")
    out, elapsed = run(api("上市", "2024-01-02"))
    assert out.status_code == 504 and f"TPEx: {what} not ready" in out.detail
    assert elapsed == pytest.approx(MAX_S, abs=0.1)
