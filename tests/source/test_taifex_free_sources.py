"""TAIFEX through the OpenAPI and FinMind: which source answers a day, what is refused, what is kept. Made-up data, no
network: `net` answers every HTTP request."""
import asyncio
import json
from datetime import date, datetime

import httpx
import pytest

from app import taifex_finmind as fm
from app import taifex_openapi as oa
from app import taifex_source as tx
from app import taifex_store as store
from app.errors import UpstreamBlockedError, UpstreamFetchError, UpstreamQuotaError

DAY = date(2031, 3, 13)                       # a Thursday
CHALLENGE = httpx.Response(403, headers={"cf-mitigated": "challenge"}, html="<title>Just a moment...</title>")
PATHS = {spec["path"]: name for name, spec in oa.DATASETS.items()}
NAMES = {name: key for key, (name, _) in fm.DATASETS.items()}


def _oa_rows(dataset, day=DAY, **change):
    base = {"Date": f"{day:%Y%m%d}", **{c: "10" for c in oa.DATASETS[dataset]["columns"]}}
    product = oa.DATASETS[dataset]["product"]
    if product:
        base[product[0]] = product[1]
    if dataset == "futures":
        variants = [{"ContractMonth(Week)": "203103", "TradingSession": s} for s in ("一般", "盤後")]
        variants += [{"Contract": "MTX", "ContractMonth(Week)": "203103", "TradingSession": "一般"}]
    elif dataset == "options":
        variants = [{"ContractMonth(Week)": "203104", "TradingSession": "一般", "CallPut": cp} for cp in ("買權", "賣權")]
    elif dataset == "pcr":
        variants = [{}]
    else:
        variants = [{"Item": who, **({"CallPut": cp} if cp else {})} for who in ("自營商", "投信", "外資及陸資")
                    for cp in (("CALL", "PUT") if dataset == "inst_options" else (None,))]
    return [{**base, **v, **change} for v in variants]


def _fm_rows(dataset, day=DAY):
    d = day.isoformat()
    if dataset == "futures":
        return [{"date": d, "futures_id": "TX", "contract_date": month, "open": 5.0, "max": 7.0, "min": 4.0, "close": 6.0,
                 "spread": 0.0, "volume": 3, "settlement_price": 0.0, "open_interest": 9, "trading_session": session}
                for month, session in (("203103", "position"), ("203103", "after_market"), ("203103/203104", "position"))]
    if dataset == "options":
        return [{"date": d, "option_id": "TXO", "contract_date": "203112", "strike_price": 100.0, "call_put": cp, "volume": v, "settlement_price": 5.0,
                 "open_interest": oi, "trading_session": "position"} for cp, v, oi in (("call", 4, 8), ("put", 2, 6))]
    row = {"date": d, "long_deal_volume": 5, "short_deal_volume": 7, "long_deal_amount": 1, "short_deal_amount": 1,
           "long_open_interest_balance_volume": 20, "short_open_interest_balance_volume": 50,
           "long_open_interest_balance_amount": 200, "short_open_interest_balance_amount": 500}
    key = {"futures_id": "TX"} if dataset == "inst_futures" else {"option_id": "TXO"}
    return [{**row, **key, "institutional_investors": who, **({"call_put": cp} if cp else {})}
            for who in ("自營商", "投信", "外資") for cp in (("買權", "賣權") if dataset == "inst_options" else (None,))]


class Net:
    """`openapi[dataset]`: rows or a Response; `finmind[dataset]`: list of days or a Response; `site`: a Response."""

    def __init__(self):
        self.openapi = {name: _oa_rows(name) for name in oa.DATASETS}
        self.finmind = {name: [] for name in fm.DATASETS}
        self.site = CHALLENGE
        self.sent = []

    def __call__(self, request):
        self.sent.append(request)
        if request.url.host == oa.HOST:
            answer = self.openapi[PATHS[request.url.path.rsplit("/", 1)[1]]]
            return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)
        if request.url.host == tx.HOST:
            return self.site
        q = request.url.params
        dataset = NAMES[q["dataset"]]
        answer = self.finmind[dataset]
        if isinstance(answer, httpx.Response):
            return answer
        rows = [r for d in answer if q["start_date"] <= d.isoformat() <= q["end_date"] for r in _fm_rows(dataset, d)]
        return httpx.Response(200, json={"msg": "success", "status": 200, "data": rows})

    def hosts(self):
        return [r.url.host for r in self.sent]


@pytest.fixture()
def net(monkeypatch, tmp_path):
    net = Net()
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(net), **kw))
    monkeypatch.setattr(store, "STORE_DIR", tmp_path / "store")
    monkeypatch.setattr(tx, "CACHE_ROOT", tmp_path / "cache")
    monkeypatch.setattr(tx, "MIN_REQUEST_INTERVAL_S", 0)
    monkeypatch.setattr(oa, "MIN_REQUEST_INTERVAL_S", 0)
    monkeypatch.setattr(oa, "_today", lambda: DAY)
    monkeypatch.setattr(fm, "_paused_until", 0.0)
    monkeypatch.delenv("TAIFEX_DOWNLOAD", raising=False)
    monkeypatch.delenv("FINMIND_TOKEN", raising=False)

    async def no_sleep(_):
        return None

    monkeypatch.setattr(tx.asyncio, "sleep", no_sleep)
    _forget()
    yield net
    _forget()


def _forget():
    """What a restart of the service forgets."""
    for memory in (oa._latest, oa._failed, fm._sent, tx._memory_cache):
        memory.clear()


def _ask(day=DAY, lookback=0, now=None):
    now = now or datetime(DAY.year, DAY.month, DAY.day, 18, tzinfo=tx.TAIPEI)
    return asyncio.run(tx.get_market_derivatives_summary(day, lookback, now))


def _evening(day):
    return datetime(day.year, day.month, day.day, 18, tzinfo=tx.TAIPEI)


# ------------------------------------------------------------------ which source

def test_latest_day_comes_from_the_openapi_alone(net):
    pcr_days = [date(2031, 2, n) for n in (24, 25, 26, 27, 28)] + [date(2031, 3, n) for n in (3, 4, 5, 6, 7, 10, 11, 12, 13)]
    net.openapi["pcr"] = [r for d in reversed(pcr_days) for r in _oa_rows("pcr", d)]
    result = _ask()
    assert result["data_date"] == DAY.isoformat() and result["missing"] == []
    assert set(result["sources"].values()) == {tx.OPENAPI}
    assert set(net.hosts()) == {oa.HOST} and len(net.sent) == 5
    assert result["futures"]["total_volume"] == 20                              # TX only, both sessions
    _forget()
    net.sent.clear()
    assert _ask() == result and net.sent == []                                  # kept on disk


def test_old_day_comes_from_finmind_and_has_no_published_ratio(net):
    old = date(2030, 5, 17)
    for name in net.finmind:
        net.finmind[name] = [old]
    result = _ask(old)
    assert result["sources"] == {"futures": tx.FINMIND, "options_quotes": tx.FINMIND, "pcr": None,
                                 "institutional_futures": tx.FINMIND, "institutional_options": tx.FINMIND}
    options = result["options"]
    assert options["pcr_oi"] == 0.75 and options["pcr_volume"] == 0.5
    assert [options[k] for k in ("put_volume", "call_volume", "put_call_volume_ratio_pct", "put_open_interest",
                                 "call_open_interest", "put_call_oi_ratio_pct")] == [None] * 6
    assert result["missing"] == ["pcr"]
    assert result["futures"]["settlement_price"] is None and result["futures"]["change"] == 0
    assert result["futures"]["contract_months"] == 1                            # the spread is left out
    foreign = result["institutional"]["futures_by_identity"]["foreign"]
    assert (foreign["identity"], foreign["net_open_interest"], foreign["net_open_interest_amount_thousand"]) == ("外資及陸資", -30, -300)
    assert set(net.hosts()) == {"api.finmindtrade.com"}


def test_institutional_starts_on_a_fixed_day_that_does_not_move(net):
    first, before = date(2018, 6, 5), date(2018, 6, 4)                          # `today` is 2031: far outside three years
    for name in net.finmind:
        net.finmind[name] = [date(2018, 5, 31), before, first]
    result = _ask(first)
    assert result["institutional_status"] == "ok" and result["sources"]["institutional_options"] == tx.FINMIND
    assert result["institutional"]["futures_by_identity"]["foreign"]["net_open_interest"] == -30
    _forget()
    net.sent.clear()
    earlier = _ask(before)
    assert (earlier["institutional_status"], earlier["institutional_window_start"]) == ("outside_window", "2018-06-05")
    assert earlier["institutional"] is None and "institutional" not in earlier["missing"]
    assert not any("Institutional" in str(r.url) for r in net.sent)


@pytest.mark.parametrize("broken", [httpx.Response(500), []], ids=["error", "empty month"])
@pytest.mark.parametrize("download", ["0", "1"])
def test_institutional_older_than_the_download_window_is_an_error_not_a_stored_gap(net, monkeypatch, broken, download):
    """The download has nothing older than three years; asking it must not turn a FinMind failure into "missing"."""
    monkeypatch.setenv("TAIFEX_DOWNLOAD", download)
    old = date(2026, 5, 15)
    for name in net.finmind:
        net.finmind[name] = [old]
    net.finmind["inst_futures"] = broken

    async def published(*_, **__):
        return {}

    monkeypatch.setattr(tx, "fetch_month", published)
    with pytest.raises(UpstreamFetchError, match="FinMind"):
        _ask(old)


def test_openapi_failure_falls_back_to_finmind_but_never_drops_the_published_ratio(net):
    for name in net.finmind:
        net.finmind[name] = [DAY]
    later = datetime(2031, 3, 14, 18, tzinfo=tx.TAIPEI)
    for name in ("futures", "options", "inst_futures", "inst_options"):
        net.openapi[name] = httpx.Response(500)
    assert _ask(now=later)["sources"]["futures"] == tx.FINMIND
    _forget()
    store.STORE_DIR = store.STORE_DIR / "empty"
    net.openapi["pcr"] = httpx.Response(500)
    with pytest.raises(UpstreamFetchError, match="PutCallRatio"):
        _ask(now=later)


# ------------------------------------------------------------------ point in time, late is not a holiday

def test_today_is_skipped_until_quotes_and_ratio_are_out(net):
    yesterday = date(2031, 3, 12)
    for name in net.finmind:
        net.finmind[name] = [yesterday]
    net.openapi["pcr"] = _oa_rows("pcr", yesterday)
    assert _ask(lookback=3)["data_date"] == yesterday.isoformat()
    _forget()
    net.openapi["futures"] = _oa_rows("futures", TradingSession="盤後")          # only the night session
    assert _ask(lookback=3)["data_date"] == yesterday.isoformat()


def test_late_day_is_an_error_and_a_holiday_is_not_found(net):
    friday = date(2031, 3, 14)
    with pytest.raises(UpstreamFetchError, match="not available from any source yet"):
        _ask(friday, now=datetime(2031, 3, 15, 1, tzinfo=tx.TAIPEI))
    assert _ask(friday, now=datetime(2031, 3, 15, 9, tzinfo=tx.TAIPEI))["found"] is False     # OpenAPI still shows Thursday
    assert _ask(date(2031, 3, 15), now=datetime(2031, 3, 16, 1, tzinfo=tx.TAIPEI))["found"] is False   # a Saturday


def test_holiday_followed_by_a_known_trading_day_needs_no_waiting(net):
    net.finmind["futures"] = [date(2031, 3, 11), DAY]
    net.openapi["futures"] = httpx.Response(500)
    assert _ask(date(2031, 3, 12), now=datetime(2031, 3, 13, 1, tzinfo=tx.TAIPEI))["found"] is False


@pytest.mark.parametrize("late", ["options", "inst_futures", "inst_options"])
def test_recent_day_without_one_table_is_an_error_not_a_stored_gap(net, late):
    for name in net.finmind:
        net.finmind[name] = [] if name == late else [DAY]
    net.openapi[late] = _oa_rows(late, date(2031, 3, 12))
    with pytest.raises(UpstreamFetchError, match="not available from any source yet"):
        _ask(now=datetime(2031, 3, 14, 1, tzinfo=tx.TAIPEI))
    if late != "options":
        assert _ask(now=_evening(DAY))["institutional_status"] in ("missing", "ok")        # today: simply not out yet


# ------------------------------------------------------------------ OpenAPI: refused and kept

@pytest.mark.parametrize("rows, message", [
    ([], "no rows"),
    ({"error": 1}, "no rows"),
    ([{k: v for k, v in r.items() if k != "OpenInterest"} for r in _oa_rows("futures")], "layout changed"),
    (_oa_rows("futures") + _oa_rows("futures", date(2031, 3, 12)), "different days"),
    (_oa_rows("futures", date(2031, 3, 14)), "later than today"),
    (_oa_rows("futures", Date="2031/03/13"), "unexpected Date"),
    (_oa_rows("futures", Contract="MTX"), "incomplete"),
])
def test_bad_openapi_answers_are_refused_and_not_kept(net, rows, message):
    net.openapi["futures"] = rows
    with pytest.raises(UpstreamFetchError, match=message):
        asyncio.run(oa.refresh("futures"))
    assert not (store.STORE_DIR / "openapi").exists()


@pytest.mark.parametrize("dataset", ["options", "inst_futures", "inst_options"])
def test_partial_openapi_table_is_refused(net, dataset):
    with pytest.raises(ValueError, match="incomplete"):
        oa.check(dataset, _oa_rows(dataset)[:-1], DAY)


def test_openapi_rows_never_answer_another_day(net):
    asyncio.run(oa.refresh("futures"))
    assert oa.kept_rows("futures", DAY) and oa.kept_rows("futures", date(2031, 3, 12)) is None


def test_every_version_is_kept_and_the_newest_is_used(net):
    assert store.save("futures", DAY, _oa_rows("futures"), "u") is True
    assert store.save("futures", DAY, _oa_rows("futures"), "u") is False
    assert store.save("futures", DAY, _oa_rows("futures", Last="11"), "u") is True
    assert len(list((store.STORE_DIR / "openapi" / "futures" / "20310313").iterdir())) == 2
    assert oa.kept_rows("futures", DAY)[0]["收盤價"] == "11"


def test_store_is_outside_the_repo_and_tmp():
    import importlib.util
    spec = importlib.util.find_spec("app.taifex_store")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    path = str(module.STORE_DIR.resolve())
    assert "/tmp" not in path and not path.startswith(str(tx.Path(tx.__file__).resolve().parents[1]))


# ------------------------------------------------------------------ challenge page: six hours, every table

def test_download_is_off_by_default_and_silent_for_six_hours_after_a_challenge(net, monkeypatch):
    old = date(2030, 5, 17)
    for name in net.finmind:
        net.finmind[name] = [old]
    _ask(old)
    assert tx.HOST not in net.hosts()

    monkeypatch.setenv("TAIFEX_DOWNLOAD", "1")
    assert _ask(old)["missing"] == ["pcr"] and net.hosts().count(tx.HOST) == 1
    _forget()                                                                   # a restart does not forget the block
    for dataset in tx.DATASETS:
        with pytest.raises(UpstreamBlockedError, match="left alone until"):
            asyncio.run(tx._post(dataset, old, old))
    assert net.hosts().count(tx.HOST) == 1
    until = json.loads((store.STORE_DIR / "cooldown.json").read_text())[tx.HOST]
    monkeypatch.setattr(store.time, "time", lambda: until - 1)
    assert store.cooldown_until(tx.HOST)
    monkeypatch.setattr(store.time, "time", lambda: until + 1)
    assert store.cooldown_until(tx.HOST) is None and store.COOLDOWN_S >= 6 * 3600


def test_openapi_challenge_also_stops_requests(net):
    net.openapi["futures"] = CHALLENGE
    for dataset in ("futures", "options"):
        with pytest.raises(UpstreamBlockedError):
            asyncio.run(oa.refresh(dataset))
    assert len(net.sent) == 1


def test_no_browser_user_agent(net, monkeypatch):
    monkeypatch.setenv("TAIFEX_DOWNLOAD", "1")
    for name in net.finmind:
        net.finmind[name] = [date(2030, 5, 17)]
    _ask(date(2030, 5, 17))
    _ask()
    assert {tx.HOST, oa.HOST, "api.finmindtrade.com"} <= set(net.hosts())
    assert all(r.headers["user-agent"].startswith("python-httpx") for r in net.sent)


# ------------------------------------------------------------------ FinMind: quota and refused answers

@pytest.mark.parametrize("answer", [
    httpx.Response(402, json={"msg": "Requests reach the upper limit.", "status": 402}),
    httpx.Response(200, json={"msg": "Requests reach the upper limit.", "status": 402}),
])
def test_used_up_quota_is_retryable_stores_nothing_and_pauses(net, answer):
    net.finmind["futures"] = answer
    old = date(2030, 5, 17)
    for _ in range(3):
        with pytest.raises(UpstreamQuotaError):
            _ask(old)
    assert len(net.sent) == 1 and not tx.CACHE_ROOT.exists() and not tx._memory_cache


def test_own_share_of_the_quota(net, monkeypatch):
    monkeypatch.setattr(fm, "MAX_REQUESTS_PER_HOUR", 2)
    for _ in range(2):
        asyncio.run(fm.fetch("futures", DAY, DAY))
    with pytest.raises(UpstreamQuotaError):
        asyncio.run(fm.fetch("futures", DAY, DAY))
    assert len(net.sent) == 2


@pytest.mark.parametrize("answer, message", [
    (httpx.Response(500), "HTTPStatusError"),
    (httpx.Response(200, text="<html>"), "not JSON"),
    (httpx.Response(200, json={"status": 200, "msg": "success"}), "unexpected answer"),
    (httpx.Response(200, json={"status": 400, "msg": "bad"}), "unexpected answer"),
    (httpx.Response(200, json={"status": 200, "data": [{"date": "2030-05-17"}]}), "layout changed"),
    (httpx.Response(200, json={"status": 200, "data": _fm_rows("futures", date(2029, 1, 2))}), "asked for"),
    (httpx.Response(200, json={"status": 200, "data": [{**_fm_rows("futures", date(2030, 5, 17))[0], "trading_session": "x"}]}), "unknown"),
    (httpx.Response(200, json={"status": 200, "data": []}), "no rows for the whole"),
])
def test_bad_finmind_answers_are_errors_and_not_stored(net, answer, message):
    net.finmind["futures"] = answer
    with pytest.raises(UpstreamFetchError, match=message) as caught:
        _ask(date(2030, 5, 17))
    assert not isinstance(caught.value, UpstreamQuotaError) and not tx.CACHE_ROOT.exists()


def test_final_month_is_requested_once(net):
    net.finmind["futures"] = [date(2030, 5, 17), date(2030, 5, 8)]
    for day in (17, 8):
        asyncio.run(tx.finmind_days("futures", date(2030, 5, day), DAY))
        _forget()
    assert len(net.sent) == 1


@pytest.mark.parametrize("day, window", [(1, (1, 10)), (10, (1, 10)), (11, (11, 20)), (21, (21, 31)), (31, (21, 31))])
def test_option_requests_cover_a_third_of_a_month(day, window):
    assert tx._window("options", date(2030, 5, day)) == (date(2030, 5, window[0]), date(2030, 5, window[1]))
