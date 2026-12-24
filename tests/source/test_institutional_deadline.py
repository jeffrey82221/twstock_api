"""institutional_source：一次請求的總時間必須低於 Postgres 的 45 秒 http.timeout_msec，失敗要指出是哪個上游。

用模擬時鐘的 event loop：等待只會把時鐘往前撥，不會真的睡。"""
import asyncio
import logging
import re
import selectors
from datetime import date
from pathlib import Path

import httpx
import pytest

import app.delisted_source as ds
import app.institutional_source as inst
import app.sources as sources
from app.sources import UpstreamFetchError

DAY = date(2024, 4, 3)
SETTING_SQL = Path(__file__).resolve().parents[2] / "db" / "setting.sql"
POSTGRES_TIMEOUT_S = int(re.search(r"^SET http\.timeout_msec = (\d+);", SETTING_SQL.read_text(encoding="utf-8"), re.M).group(1)) / 1000
OK_TPEX = {"stat": "ok", "date": "20240403", "tables": [{"date": "113/04/03", "data": [
    ["6488", "環球晶"] + ["1,000"] * 22]}]}
OK_TWSE = {"stat": "OK", "data": [["2330", "台積電"] + ["1,000"] * 17]}


class _FakeClockLoop(asyncio.SelectorEventLoop):
    def __init__(self):
        self.now = 1000.0
        selector = selectors.DefaultSelector()
        real_select = selector.select

        def select(timeout=None):
            self.now += timeout or 0
            return real_select(0)

        selector.select = select
        super().__init__(selector)

    def time(self):
        return self.now


def _run(coro_fn):
    """(result or exception, simulated seconds)"""
    loop = _FakeClockLoop()
    try:
        start = loop.now
        try:
            out = loop.run_until_complete(coro_fn())
        except Exception as exc:  # noqa: BLE001
            out = exc
        elapsed = loop.now - start
        pending = asyncio.all_tasks(loop)
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.wait(pending))
        return out, elapsed
    finally:
        loop.close()


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    async def basic():
        return {"2330": {"market": "上市", "short_name": "台積電"}, "6488": {"market": "上櫃", "short_name": "環球晶"}}

    monkeypatch.setattr(inst, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(inst, "load_basic_table", basic)
    # fresh locks and caches: they are module globals and would belong to another event loop
    for module, lock, cache in ((sources, "_basic_lock", "_basic_cache"), (ds, "_lock", "_cache")):
        monkeypatch.setattr(module, lock, asyncio.Lock())
        monkeypatch.setattr(module, cache, {})


def _upstream(monkeypatch, *answers):
    """Each answer: "hang", ("slow", seconds, payload), a status code or a payload. The last one repeats."""
    calls = []

    async def get(self, url, **kwargs):
        answer = answers[min(len(calls), len(answers) - 1)]
        calls.append(str(url))
        if answer == "hang":
            await asyncio.sleep(10_000)
        if isinstance(answer, tuple):
            await asyncio.sleep(answer[1])
            answer = answer[2]
        request = httpx.Request("GET", url)
        if isinstance(answer, int):
            return httpx.Response(answer, request=request, text="upstream says no")
        return httpx.Response(200, request=request, json=answer)

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    return calls


def test_budget_leaves_a_margin_below_the_postgres_timeout():
    assert POSTGRES_TIMEOUT_S == 45
    assert inst.TOTAL_BUDGET_S <= POSTGRES_TIMEOUT_S - 10
    one_day = inst.ATTEMPTS * inst.ATTEMPT_TIMEOUT_S + sum(inst.RETRY_BACKOFF_S * n for n in range(1, inst.ATTEMPTS))
    assert one_day < inst.TOTAL_BUDGET_S      # all attempts fit, so the real error is recorded, not just "budget"


@pytest.mark.parametrize("stock, source", [("2330", "TWSE"), ("6488", "TPEx")])
def test_hanging_upstream_fails_within_budget_and_is_named(monkeypatch, caplog, tmp_path, stock, source):
    calls = _upstream(monkeypatch, "hang")
    with caplog.at_level(logging.WARNING):
        out, elapsed = _run(lambda: inst.get_institutional_net_buy_sell(stock, DAY))
    assert len(calls) == inst.ATTEMPTS
    assert elapsed <= inst.TOTAL_BUDGET_S
    assert out["row"] is None and out["reason"] == "upstream_error"
    assert source in out["error"] and "timeout" in out["error"].lower()
    assert f"source={source}" in caplog.text
    assert any(f"stk_code={stock}" in m and source in m for m in caplog.messages)
    assert not list(tmp_path.rglob("*.json.gz"))


def test_second_attempt_succeeds_after_a_timeout(monkeypatch):
    calls = _upstream(monkeypatch, "hang", OK_TPEX)
    out, elapsed = _run(lambda: inst.get_institutional_net_buy_sell("6488", DAY))
    assert out["row"]["total_institutional_net_buy_sell"] == 1000 and "error" not in out
    assert len(calls) == 2 and elapsed == pytest.approx(inst.ATTEMPT_TIMEOUT_S + inst.RETRY_BACKOFF_S, abs=0.1)


def test_second_attempt_succeeds_after_a_server_error(monkeypatch):
    calls = _upstream(monkeypatch, 525, OK_TWSE)
    out, _ = _run(lambda: inst.get_institutional_net_buy_sell("2330", DAY))
    assert out["row"]["total_institutional_net_buy_sell"] == 1000 and len(calls) == 2


def test_server_error_status_is_reported(monkeypatch):
    _upstream(monkeypatch, 525)
    out, _ = _run(lambda: inst.get_institutional_net_buy_sell("6488", DAY))
    assert out["reason"] == "upstream_error" and "TPEx status=525" in out["error"]


def test_slow_holidays_stop_at_the_budget_and_are_not_reported_as_no_data(monkeypatch, tmp_path):
    """Eleven slow but valid holiday answers: the walk back must stop, keep what it has, and say it failed."""
    calls = _upstream(monkeypatch, ("slow", 6, {"stat": "很抱歉，沒有符合條件的資料!"}))
    out, elapsed = _run(lambda: inst.get_institutional_net_buy_sell("2330", DAY))
    assert elapsed == pytest.approx(inst.TOTAL_BUDGET_S, abs=0.1)
    assert out["reason"] == "upstream_error" and "TWSE" in out["error"] and "budget" in out["error"]
    assert len(calls) == 6 and len(list(tmp_path.rglob("*.json.gz"))) == 5      # finished days are kept


@pytest.mark.parametrize("hang_at", [0, 7, 10])
def test_full_walk_back_survives_one_timeout(monkeypatch, tmp_path, hang_at):
    """CI run 51614708318: 1593 on 2012-06-05 walks back 11 empty TPEx days; with a 25s budget one timeout
    on the way made it a 502. 2.4s per day is near the slowest full walk seen on CI (29.1s / 11 days)."""
    day = ("slow", 2.4, {"stat": "ok", "tables": [{}, {"data": []}]})
    answers = [day] * 12
    answers[hang_at] = "hang"
    calls = _upstream(monkeypatch, *answers)
    clients = []
    new_client = inst._new_client
    monkeypatch.setattr(inst, "_new_client", lambda: clients.append(new_client()) or clients[-1])
    out, elapsed = _run(lambda: inst.get_institutional_net_buy_sell("6488", date(2012, 6, 5)))
    assert out["found"] and out["row"] is None and out["reason"] is None      # really no data, not a failure
    assert len(calls) == inst.MAX_LOOKBACK_DAYS + 2 and len(list(tmp_path.rglob("*.json.gz"))) == 11
    assert elapsed < inst.TOTAL_BUDGET_S
    assert len(clients) == 1      # one connection for the whole walk


def test_no_trading_day_keeps_the_previous_response_shape(monkeypatch):
    _upstream(monkeypatch, {"stat": "很抱歉，沒有符合條件的資料!"})
    out, _ = _run(lambda: inst.get_institutional_net_buy_sell("2330", DAY))
    assert out["row"] is None and out["reason"] is None and "error" not in out


@pytest.mark.parametrize("hanging, source", [(sources.TWSE_BASIC_URL, "TWSE"), (sources.TPEX_BASIC_URL, "TPEx")])
def test_hanging_company_list_fails_within_budget_and_is_named(monkeypatch, caplog, hanging, source):
    async def http_get(url, **kwargs):
        if url == hanging:
            await asyncio.sleep(10_000)
        return []

    monkeypatch.setattr(inst, "load_basic_table", sources.load_basic_table)
    monkeypatch.setattr(sources, "_http_get", http_get)
    with caplog.at_level(logging.WARNING):
        out, elapsed = _run(lambda: inst.get_institutional_net_buy_sell("2330", DAY))
    assert isinstance(out, UpstreamFetchError) and str(out).startswith(f"{source}: listed-company list")
    assert elapsed <= inst.TOTAL_BUDGET_S + 0.1
    assert f"source={source} " in caplog.text and "stk_code=2330" in caplog.text


@pytest.mark.real_delisted
@pytest.mark.parametrize("hanging, source", [("_fetch_twse_rows", "TWSE"), ("_fetch_tpex_payload", "TPEx")])
def test_hanging_delisted_list_fails_within_budget_and_is_named(monkeypatch, hanging, source):
    async def rows():
        return [{"DelistingDate": "115/11/18", "Company": "X", "Code": "1589"}]

    async def hang():
        await asyncio.sleep(10_000)

    monkeypatch.setattr(ds, "_fetch_twse_rows", rows)
    monkeypatch.setattr(ds, hanging, hang)
    out, elapsed = _run(lambda: inst.get_institutional_net_buy_sell("1589", DAY))
    assert isinstance(out, UpstreamFetchError) and str(out).startswith(f"{source}: delisted-company list")
    assert elapsed <= inst.TOTAL_BUDGET_S + 0.1


def test_company_list_and_download_share_one_budget(monkeypatch):
    async def slow_basic():
        await asyncio.sleep(20)
        return {"6488": {"market": "上櫃", "short_name": "環球晶"}}

    monkeypatch.setattr(inst, "load_basic_table", slow_basic)
    _upstream(monkeypatch, "hang")
    out, elapsed = _run(lambda: inst.get_institutional_net_buy_sell("6488", DAY))
    assert elapsed <= inst.TOTAL_BUDGET_S + 0.1
    assert out["reason"] == "upstream_error" and "TPEx" in out["error"]
