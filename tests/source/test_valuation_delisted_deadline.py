"""估值與已下市名單：一次請求的總時間必須低於 Postgres 的 45 秒，失敗要指出是哪個上游，共用載入不受單一請求影響。"""
import asyncio
import logging
from datetime import date

import httpx
import pytest

import app.delisted_source as ds
import app.foreign_ownership_source as fo
import app.institutional_source as inst
import app.main as main
import app.ohlcv_source as ohlcv
import app.sources as sources
import app.valuation_source as vs
from app.sources import UpstreamFetchError
from fake_clock import POSTGRES_TIMEOUT_S, run

pytestmark = pytest.mark.real_delisted
DAY = date(2024, 4, 3)
MAX_S = 35.0
BASIC = {"2330": {"market": "上市", "short_name": "台積電", "paid_in_capital": 1000},
         "6488": {"market": "上櫃", "short_name": "環球晶", "paid_in_capital": 1000}}
TWSE_DELISTED = [{"DelistingDate": "115/11/18", "Company": "永冠-KY", "Code": "1589"}]
TPEX_DELISTED = {"tables": [{"fields": ["股票代號", "公司名稱", "終止上櫃日期", "終止上櫃原因"], "totalCount": 1,
                             "data": [["3144", "新揚科", "114-11-11", "x"]]}]}
QFIIS_CSV = (
    '"證券代號","證券名稱","國際證券編碼","發行股數","外資及陸資尚可投資股數","外資及陸資持有股數","外資及陸資尚可投資比率",'
    '"外資及陸資持股比率","外資及陸資法令投資上限比率","陸資法令投資上限比率","與前日異動原因","最近一次異動日期"\n'
    '"2330","台積電","TW0002330008","1000","500","500","50%","50%","100%","30%","",""\n').encode("big5")
OK = {
    "BWIBBU_d": {"stat": "OK", "fields": vs._BWIBBU_DEFAULT_FIELDS,
                 "data": [["2330", "台積電", "100", "5", "112", "10", "2", "112/4"]]},
    "MI_QFIIS": QFIIS_CSV,
    "peQryDate": {"stat": "ok", "date": "20240403",
                  "tables": [{"date": "113/04/03", "data": [["6488", "環球晶", "20", "16", "112", "3.5", "2.8"]]}]},
    "dailyQuotes": {"stat": "ok", "date": "20240403", "tables": [{"date": "113/04/03", "data": [
        ["6488", "環球晶", "453", "1", "450", "455", "449", "452", "1,000", "453,000", "10"]]}]},
    "qfii": {"stat": "ok", "date": "20240403", "tables": [{"date": "113/04/03", "data": [
        ["1", "6488", "環球晶", "1,000", "500", "500", "50%", "50%", "100%", ""]]}]},
    "suspendListing": TWSE_DELISTED,
    "deListed": TPEX_DELISTED,
}


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    async def basic():
        return dict(BASIC)

    for module in (vs, fo, ohlcv, inst):
        monkeypatch.setattr(module, "CACHE_ROOT", tmp_path / module.__name__)
    for module in (vs, ds, inst):
        monkeypatch.setattr(module, "load_basic_table", basic)
    monkeypatch.setattr(ds, "MIN_COUNTS", {"上市": 1, "上櫃": 1})
    for module, lock, cache in ((sources, "_basic_lock", "_basic_cache"), (ds, "_lock", "_cache")):
        monkeypatch.setattr(module, lock, asyncio.Lock())
        monkeypatch.setattr(module, cache, {})


@pytest.fixture
def upstream(monkeypatch):
    """`upstream(BWIBBU_d=["hang", OK])`: answers per upstream, the last one repeats; anything not named answers OK.
    "hang" sends no data, so httpx's own per-phase timeout ends it, as in production."""
    calls = []

    def install(**plans):
        async def request(self, url, **kwargs):
            url = str(url)
            name = next(n for n in OK if f"/{n}" in url)
            plan = plans.get(name, ["ok"])
            answer = plan[min(sum(c == name for c in calls), len(plan) - 1)]
            calls.append(name)
            req = httpx.Request("GET", url)
            if isinstance(answer, tuple):
                await asyncio.sleep(answer[1])
                answer = "ok"
            if answer == "hang":
                await asyncio.sleep(self.timeout.read)
                raise httpx.ReadTimeout("", request=req)
            if isinstance(answer, int):
                return httpx.Response(answer, request=req, text="<html>blocked</html>")
            body = OK[name] if answer == "ok" else answer
            return httpx.Response(200, request=req, **({"content": body} if isinstance(body, bytes) else {"json": body}))

        monkeypatch.setattr(httpx.AsyncClient, "get", request)
        monkeypatch.setattr(httpx.AsyncClient, "post", request)
        return calls
    return install


def company(code):
    return lambda: vs.get_company_valuation(code, DAY)


def market():
    return vs.get_market_valuation_summary(DAY)


def failure(out):
    """The upstream error text, whichever way it is reported; never "no data"."""
    if isinstance(out, Exception):
        assert isinstance(out, UpstreamFetchError), repr(out)
        return str(out)
    assert out["found"] is False and out["reason"] == "upstream_error"
    return out["error"]


def cached_files(tmp_path):
    return sorted(p.parent.name for p in tmp_path.rglob("*.json.gz"))


def test_budgets_leave_a_margin_below_the_postgres_timeout():
    for module in (vs, ds):
        assert module.TOTAL_BUDGET_S <= POSTGRES_TIMEOUT_S - 10
        assert 3 * module.ATTEMPT_TIMEOUT_S + 0.6 + 1.2 < module.TOTAL_BUDGET_S


CASES = [(company("2330"), "BWIBBU_d", "TWSE"), (company("2330"), "MI_QFIIS", "TWSE"),
         (company("6488"), "peQryDate", "TPEx"), (company("6488"), "dailyQuotes", "TPEx"),
         (company("6488"), "qfii", "TPEx"), (market, "BWIBBU_d", "TWSE"), (market, "MI_QFIIS", "TWSE")]


@pytest.mark.parametrize("call, name, source", CASES)
def test_hanging_upstream_fails_within_budget_and_is_named(upstream, caplog, tmp_path, call, name, source):
    upstream(**{name: ["hang"]})
    with caplog.at_level(logging.WARNING):
        out, elapsed = run(call)
    assert elapsed <= MAX_S
    assert source in failure(out) and ("timed out" in failure(out) or "timeout" in failure(out).lower())
    message = next(m for m in caplog.messages if m.startswith("[valuation] upstream failure"))
    assert source in message and "2024-04-03" in message
    assert call is market or "stock_id=" in message


@pytest.mark.parametrize("call, name, source", CASES)
def test_one_timeout_then_success_returns_the_same_result(upstream, monkeypatch, tmp_path, call, name, source):
    normal = upstream()
    expected, _ = run(call)
    assert expected["found"] and "error" not in expected
    asked = normal.count(name)          # 有財報年/季時會多讀一次季底的日檔（I087）
    for module in (vs, fo, ohlcv):
        monkeypatch.setattr(module, "CACHE_ROOT", tmp_path / "again" / module.__name__)
    calls = upstream(**{name: ["hang", "ok"]})
    calls.clear()
    out, elapsed = run(call)
    assert out == expected
    assert calls.count(name) == asked + 1 and elapsed <= 11


def test_slow_but_normal_otc_download_survives_one_timeout(upstream):
    """GitHub runner: 1593 took up to 24.3s for its three TPEx files without a stall."""
    slow = ("slow", 24.3 / 3)
    upstream(peQryDate=["hang", slow], dailyQuotes=[slow], qfii=[slow])
    out, elapsed = run(company("6488"))
    assert out["found"] and 30 < elapsed < MAX_S


@pytest.mark.parametrize("call, name, source", CASES)
def test_rate_limit_is_visible_in_the_error(upstream, call, name, source):
    upstream(**{name: [307]})
    out, elapsed = run(call)
    assert f"{source} status=307 (rate limited)" in failure(out) and elapsed < 5


def test_failed_download_is_not_cached(upstream, tmp_path):
    upstream(dailyQuotes=["hang"])
    run(company("6488"))
    assert not cached_files(tmp_path)


def test_long_walk_back_stops_at_the_budget_and_is_not_no_data(upstream):
    """Every day is a slow but valid holiday answer."""
    async def slow_holiday(self, url, **kwargs):
        await asyncio.sleep(6)
        return httpx.Response(200, request=httpx.Request("GET", url), json={"stat": "很抱歉，沒有符合條件的資料!"})

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(httpx.AsyncClient, "get", slow_holiday)
        out, elapsed = run(company("2330"))
    assert elapsed == pytest.approx(MAX_S, abs=0.1) and "TWSE: BWIBBU_d" in failure(out)


# ---------- 已下市名單（多支 API 共用） ----------

@pytest.mark.parametrize("name, source", [("suspendListing", "TWSE"), ("deListed", "TPEx")])
def test_delisted_endpoint_fails_within_budget_and_is_named(upstream, caplog, name, source):
    upstream(**{name: ["hang"]})
    with caplog.at_level(logging.WARNING):
        out, elapsed = run(main.api_list_delisted_companies)
    assert out.status_code == 503 and source in out.detail and elapsed <= MAX_S
    assert f"source={source} " in caplog.text and "[delisted] upstream failure" in caplog.text
    assert not ds._cache


@pytest.mark.parametrize("name", ["suspendListing", "deListed"])
def test_delisted_endpoint_survives_one_timeout(upstream, name):
    upstream(**{name: ["hang", "ok"]})
    out, elapsed = run(main.api_list_delisted_companies)
    assert out["count"] == 2 and elapsed <= 11


def test_delisted_rate_limit_is_recorded(upstream, caplog):
    upstream(deListed=[307])
    with caplog.at_level(logging.WARNING):
        out, _ = run(main.api_list_delisted_companies)
    assert out.status_code == 503 and "TPEx" in out.detail
    assert "source=TPEx status=307 rate_limited=True" in caplog.text


@pytest.mark.parametrize("name, source", [("suspendListing", "TWSE"), ("deListed", "TPEx")])
def test_delisted_deadline_names_the_upstream_being_read(monkeypatch, name, source):
    """A load that trickles past the budget: the marker, not the retry loop, has to name the upstream."""
    async def rows():
        return TWSE_DELISTED

    async def forever():
        await asyncio.sleep(10_000)

    monkeypatch.setattr(ds, "_fetch_twse_rows", forever if source == "TWSE" else rows)
    monkeypatch.setattr(ds, "_fetch_tpex_payload", forever)
    for call in (main.api_list_delisted_companies, company("1589")):
        monkeypatch.setattr(ds, "_lock", asyncio.Lock())
        out, elapsed = run(call)
        assert elapsed == pytest.approx(MAX_S, abs=0.1)
        text = out.detail if hasattr(out, "detail") else str(out)
        assert f"{source}: delisted-company list not ready" in text


def test_one_request_running_out_of_time_does_not_break_the_shared_load(monkeypatch):
    """A gives up at 35s; the load keeps going, and B (which joined later) gets the complete list from it."""
    loads = []

    async def slow_twse():
        loads.append(1)
        await asyncio.sleep(40)
        return TWSE_DELISTED

    async def tpex():
        return TPEX_DELISTED

    monkeypatch.setattr(ds, "_fetch_twse_rows", slow_twse)
    monkeypatch.setattr(ds, "_fetch_tpex_payload", tpex)

    async def scenario():
        loop = asyncio.get_running_loop()
        first = asyncio.ensure_future(main.api_list_delisted_companies())
        valuation = asyncio.ensure_future(vs.get_company_valuation("1589", DAY))
        await asyncio.sleep(20)
        assert not ds._cache
        institutional = asyncio.ensure_future(inst._company_info("1589", DAY, loop.time() + inst.TOTAL_BUDGET_S))
        plain = asyncio.ensure_future(ds.delisted_on("3144", DAY))      # e.g. ohlcv / sbl: no deadline of its own
        done = await asyncio.gather(first, valuation, institutional, plain, return_exceptions=True)
        return done, sorted(ds._cache["merged"])

    (first, valuation, institutional, plain), cached = run(scenario)[0]
    assert first.status_code == 503 and isinstance(valuation, UpstreamFetchError)
    assert institutional["market"] == "上市" and plain["market"] == "上櫃"
    assert cached == ["1589", "3144"] and len(loads) == 1
