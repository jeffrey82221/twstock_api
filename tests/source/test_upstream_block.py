"""A blocked TAIFEX must end as "not verified", and every other problem as a failure. All data is made up; no network.

Runs the real contract tests and the real adapter against fake HTTP answers.
"""
from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

import app.taifex_source as tx
from app import taifex_store
from app.errors import CHALLENGE_MARKER, UpstreamBlockedError, UpstreamFetchError, is_cloudflare_challenge
from tests.upstream_block import NOT_VERIFIED, publish, taifex_block_in_api_log

TESTS = Path(__file__).resolve().parents[1]
CHALLENGE_HTML = '<!DOCTYPE html><html lang="en-US"><head><title>Just a moment...</title></head></html>'
CHALLENGE = dict(status_code=403, headers={"cf-mitigated": "challenge"}, html=CHALLENGE_HTML)
OTHER_403 = {
    "no challenge header": dict(status_code=403, html=CHALLENGE_HTML),
    "other page": dict(status_code=403, headers={"cf-mitigated": "challenge"}, html="<title>Access denied</title>"),
    "firewall rule": dict(status_code=403, html="<title>Attention Required! | Cloudflare</title>"),
    "plain": dict(status_code=403, text="Forbidden"),
}
Skipped = pytest.skip.Exception


def _load(relative: str):
    spec = importlib.util.spec_from_file_location("block_" + Path(relative).stem, TESTS / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _own_store(tmp_path, monkeypatch):
    monkeypatch.setattr(taifex_store, "STORE_DIR", tmp_path / "store")


@pytest.fixture()
def contracts():
    return _load("upstream/test_upstream_contracts.py")


@pytest.fixture()
def upstream(monkeypatch):
    """`upstream(answer)`: every HTTP request gets `answer` (response kwargs or an exception). Returns the requests."""
    real_client = httpx.AsyncClient

    def install(answer):
        sent = []

        def handler(request):
            sent.append(request)
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(**answer)

        monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
        return sent

    async def no_sleep(_):
        return None

    monkeypatch.setattr(tx.asyncio, "sleep", no_sleep)
    return install


def test_only_the_challenge_page_is_a_block():
    assert is_cloudflare_challenge(httpx.Response(**CHALLENGE))
    for name, answer in OTHER_403.items():
        assert not is_cloudflare_challenge(httpx.Response(**answer)), name
    for status in (200, 429, 503):
        assert not is_cloudflare_challenge(httpx.Response(**{**CHALLENGE, "status_code": status})), status


def test_blocked_contract_tests_skip_as_not_verified_after_one_request(contracts, upstream):
    sent = upstream(CHALLENGE)
    for test in (contracts.test_taifex_download_quotes_and_put_call_contracts,
                 contracts.test_taifex_download_institutional_contracts_inside_three_year_window,
                 contracts.test_taifex_download_institutional_rejects_dates_before_window,
                 contracts.test_taifex_download_put_call_open_interest_excludes_contracts_settled_that_day):
        with pytest.raises(Skipped, match=NOT_VERIFIED):
            test()
    assert len(sent) == 1


@pytest.mark.parametrize("answer, message", [
    *[(a, "403|HTTPStatusError") for a in OTHER_403.values()],
    (dict(status_code=503, html=CHALLENGE_HTML), "HTTPStatusError"),
    (httpx.ReadTimeout("slow"), "timeout"),
    (dict(status_code=200, content="交易日期,契約\n2024/12/02,TX\n".encode("cp950")), "layout changed"),
    (dict(status_code=200, html=CHALLENGE_HTML), "unexpected HTML"),
    (dict(status_code=200, content=b""), "empty response"),
])
def test_everything_else_fails_the_contract_test(contracts, upstream, answer, message):
    upstream(answer)
    with pytest.raises(UpstreamFetchError, match=message) as caught:
        contracts.test_taifex_download_quotes_and_put_call_contracts()
    assert not isinstance(caught.value, UpstreamBlockedError)


def test_csv_without_rows_fails_the_contract_test(contracts, upstream):
    header = ",".join(tx.DATASETS["futures"]["required"])
    upstream(dict(status_code=200, content=(header + "\n").encode("cp950")))
    with pytest.raises(KeyError):
        contracts.test_taifex_download_quotes_and_put_call_contracts()


@pytest.mark.parametrize("answer, outcome", [
    (CHALLENGE, Skipped),
    (OTHER_403["plain"], UpstreamFetchError),
    (dict(status_code=200, json=[]), ValueError),
    (dict(status_code=200, json=[{"Date": "20240102"}]), ValueError),
])
def test_openapi_contract_outcomes(contracts, upstream, answer, outcome):
    upstream(answer)
    with pytest.raises(outcome):
        contracts.test_taifex_openapi_contract("pcr")


# ------------------------------------------------------------- live-sql: the reason comes from the API log

ROUTE = 'INFO:     127.0.0.1:1 - "GET /api/market-derivatives-summary?date=1998-07-21&max_lookback_days=0 HTTP/1.1" '
BLOCKED_502 = ROUTE + "502 Bad Gateway\n"


def _error_line(upstream, caplog, answer) -> str:
    """The `[source-error]` line the real adapter logs for `answer`."""
    import asyncio

    upstream(answer)
    (taifex_store.STORE_DIR / "cooldown.json").unlink(missing_ok=True)
    caplog.clear()
    with pytest.raises(UpstreamFetchError):
        asyncio.run(tx._post("futures", date(1998, 7, 21), date(1998, 7, 31)))
    return caplog.records[-1].getMessage() + "\n"


def test_api_log_tells_a_block_from_other_failures(upstream, caplog):
    blocked = _error_line(upstream, caplog, CHALLENGE)
    other = _error_line(upstream, caplog, OTHER_403["firewall rule"])
    timeout = _error_line(upstream, caplog, httpx.ReadTimeout("slow"))
    assert CHALLENGE_MARKER in taifex_block_in_api_log(blocked + BLOCKED_502)
    for log in ("", BLOCKED_502, blocked, other + BLOCKED_502, timeout + BLOCKED_502,
                blocked + other + BLOCKED_502,
                blocked + BLOCKED_502 + ROUTE + "500 Internal Server Error\n",
                blocked + BLOCKED_502 + ROUTE + "200 OK\n"):
        assert taifex_block_in_api_log(log) is None, log


@pytest.fixture()
def live_sql(monkeypatch, tmp_path):
    """The real live-sql test function, with the database query and the API log replaced."""
    module = _load("live_sql/test_sql_select_one_row.py")
    log = tmp_path / "uvicorn.log"
    log.write_text(f"[source-error] source=TAIFEX status=403 url=x :: {CHALLENGE_MARKER} old\n{BLOCKED_502}")
    monkeypatch.setattr(module, "_API_LOG_PATH", str(log))

    def run(view, columns, oids, row, logged):
        def select(*_):
            with log.open("a") as f:
                f.write(logged)
            return columns, oids, row

        monkeypatch.setattr(module, "_select_one", select)
        schema = SimpleNamespace(_db_tool=SimpleNamespace(_dsn=""))
        module.test_view_select_one_row_succeeds(None, schema, None, {}, None, None, None, None, None, None, f"{view}.sql")

    return run


DAY = date(1998, 7, 21)
NO_DATA = {
    "raw_taifex_derivatives": (["trade_date", "taifex_derivatives"], [1082, 3802], (DAY, None)),
    "taifex_derivatives_daily": (["trade_date", "as_of", "data_date", "tx_close"], [1082, 1082, 1082, 1700],
                                 (DAY, DAY, None, None)),
}
BLOCKED_LOG = f"[source-error] source=TAIFEX status=403 url=x :: {CHALLENGE_MARKER} new\n{BLOCKED_502}"


@pytest.mark.parametrize("view", NO_DATA)
def test_live_sql_view_without_data(live_sql, view):
    with pytest.raises(Skipped, match=NOT_VERIFIED):
        live_sql(view, *NO_DATA[view], BLOCKED_LOG)
    with pytest.raises(AssertionError):  # nothing blocked during this query: the old log lines don't count
        live_sql(view, *NO_DATA[view], ROUTE + "502 Bad Gateway\n")
    columns, oids, _ = NO_DATA[view]
    with pytest.raises(AssertionError, match="0 列"):
        live_sql(view, columns, oids, None, BLOCKED_LOG)


def test_live_sql_view_with_data_passes_and_other_sources_never_skip(live_sql):
    live_sql("taifex_derivatives_daily", ["trade_date", "data_date", "tx_close"], [1082, 1082, 1700], (DAY, DAY, 1), "")
    with pytest.raises(AssertionError):
        live_sql("raw_company_valuation", ["as_of", "payload"], [1082, 3802], (DAY, None), BLOCKED_LOG)


# ------------------------------------------------------------- what CI shows

def _report(name, outcome, reason=""):
    return SimpleNamespace(nodeid=name, when="call", passed=outcome == "passed", skipped=outcome == "skipped",
                           longrepr=("f.py", 1, f"Skipped: {reason}") if outcome == "skipped" else None)


@pytest.mark.parametrize("reports, exitstatus, output, warned", [
    ([_report("a", "passed")], 0, "taifex=verified\n", False),
    ([_report("a", "passed"), _report("b", "skipped", NOT_VERIFIED)], 0, "taifex=not_verified\n", True),
    ([_report("b", "skipped", NOT_VERIFIED)], 1, "", True),
    ([_report("a", "passed")], 1, "", False),
    ([], 5, "", False),
])
def test_publish(tmp_path, reports, exitstatus, output, warned):
    out, summary, lines = tmp_path / "out", tmp_path / "summary", []
    out.touch(), summary.touch()
    publish(reports, exitstatus, "taifex", lines.append,
            {"GITHUB_ACTIONS": "true", "GITHUB_OUTPUT": str(out), "GITHUB_STEP_SUMMARY": str(summary)})
    assert out.read_text() == output
    assert any(line.startswith("::warning") for line in lines) is warned
    assert (NOT_VERIFIED in summary.read_text(encoding="utf-8")) is warned


# ---- US trade: skipped only without a key ----
CENSUS_KEY = "made-up-key-0123456789"


def _us_trade_contract(monkeypatch, answer):
    """Runs the real contract test against a fake answer; returns the exception it ends with."""
    from app import us_trade_source as src

    async def send(url, params):
        result = answer(params)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(src, "_send", send)
    monkeypatch.setattr(src, "ATTEMPTS", 1)
    with pytest.raises(BaseException) as caught:
        _load("upstream/test_upstream_contracts.py").test_us_trade_year_contract("imports")
    return caught


def test_us_trade_without_a_key_is_not_verified(monkeypatch):
    monkeypatch.setenv("CENSUS_API_KEY", "")             # what GitHub passes when the secret is missing
    caught = _us_trade_contract(monkeypatch, lambda params: AssertionError("nothing may be sent"))
    assert caught.type is Skipped and NOT_VERIFIED in str(caught.value)


@pytest.mark.parametrize("answer", [
    httpx.Response(302, headers={"location": f"https://x/invalid_key.html?key={CENSUS_KEY}"}),
    httpx.Response(429), httpx.Response(500), httpx.Response(204), httpx.Response(200, json=[["MONTH"], ["01"]]),
    httpx.ReadTimeout(f"https://x/?key={CENSUS_KEY}"), httpx.InvalidURL(f"https://x/?key={CENSUS_KEY}"),
    RuntimeError(f"https://x/?key={CENSUS_KEY}")])
def test_us_trade_with_a_key_fails_and_never_shows_it(monkeypatch, answer):
    monkeypatch.setenv("CENSUS_API_KEY", CENSUS_KEY)
    caught = _us_trade_contract(monkeypatch, lambda params: answer)
    assert issubclass(caught.type, Exception) and caught.type is not Skipped
    assert CENSUS_KEY not in str(caught.getrepr(style="long", funcargs=True))    # what pytest prints


def test_only_the_us_trade_jobs_get_the_key():
    text = (TESTS.parent / ".github" / "workflows" / "test-all.yml").read_text(encoding="utf-8")
    lines = [line.strip() for line in text.splitlines() if "secrets.CENSUS_API_KEY" in line]
    assert len(lines) == 2 and all(
        line.startswith("CENSUS_API_KEY: ${{ matrix.group == 'us-trade' && secrets.CENSUS_API_KEY || '' }}") for line in lines)
    assert "\n  pull_request:\n" in text and "pull_request_target" not in text


# ---- a missing key: NOT VERIFIED for a fork's PR, a failure for a PR from this repository ----
def _key_checks():
    from app import comtrade_source, finnhub_client, openfun_client, sec_client, us_trade_source
    from app.errors import UpstreamFetchError
    from tests import finnhub_live, openfun_live, upstream_block

    def none(error):
        def lookup(*_):
            if error:
                raise error
        return lookup
    return {
        "CENSUS_API_KEY": (us_trade_source, "_api_key", none(UpstreamFetchError("no key")), upstream_block.skip_without_census_key),
        "COMTRADE_API_KEY": (comtrade_source, "api_key", none(None), lambda: upstream_block.skip_without_comtrade("key")),
        "OPENFUN_TOKEN": (openfun_client, "token", none(openfun_client.OpenFunTokenMissing("no token")), openfun_live.skip_without_token),
        "SEC_USER_AGENT": (sec_client, "is_configured", none(None), upstream_block.skip_without_sec_contact),
        "FINNHUB_API_KEY": (finnhub_client, "is_configured", none(None), finnhub_live.skip_without_key),
    }


@pytest.mark.parametrize("name", ["CENSUS_API_KEY", "COMTRADE_API_KEY", "OPENFUN_TOKEN", "SEC_USER_AGENT", "FINNHUB_API_KEY"])
@pytest.mark.parametrize("required", ["1", ""])
def test_a_missing_key(monkeypatch, name, required):
    module, lookup, answer, check = _key_checks()[name]
    monkeypatch.setattr(module, lookup, answer)
    monkeypatch.setenv("REQUIRE_LIVE_KEYS", required)
    with pytest.raises(pytest.fail.Exception if required else Skipped, match=name):
        check()


def test_every_secret_of_the_workflow_is_checked():
    import re

    text = (Path(__file__).parents[2] / ".github/workflows/test-all.yml").read_text(encoding="utf-8")
    assert set(re.findall(r"secrets\.(\w+)", text)) == set(_key_checks())
    assert text.count("REQUIRE_LIVE_KEYS: ${{ github.event.pull_request.head.repo.full_name == github.repository") == 2


# ------------------------------------------------------------------ factory registry: Cloudflare's block page

BLOCK_HTML = ('<!DOCTYPE html><html class="no-js" lang="en-US"><head><title>Attention Required! | Cloudflare</title></head>'
              '<body><div id="cf-error-details">Sorry, you have been blocked</div></body></html>')
BLOCK_PAGE = dict(status_code=403, headers={"server": "cloudflare"}, html=BLOCK_HTML)
NO_BLOCK_PAGE = {
    "other server": {**BLOCK_PAGE, "headers": {"server": "nginx"}},
    "the site's own page": {**BLOCK_PAGE, "html": "<title>403 Forbidden</title>"},
    "title only": {**BLOCK_PAGE, "html": "<title>Attention Required! | Cloudflare</title>"},
    "server error": {**BLOCK_PAGE, "status_code": 503},
    "not found": {**BLOCK_PAGE, "status_code": 404},
}
FACTORY_503 = '"GET /api/factory-registry/snapshots HTTP/1.1" 503 Service Unavailable'


def test_factory_contract_skips_only_the_block_page(contracts, monkeypatch):
    def answer(kwargs):
        monkeypatch.setattr(httpx, "get", lambda url, **_: httpx.Response(**kwargs, request=httpx.Request("GET", url)))

    answer(BLOCK_PAGE)
    with pytest.raises(Skipped, match=NOT_VERIFIED):
        contracts.test_factory_registry_zip_contract()
    monkeypatch.setattr("tests.live_retry.WAIT_S", 0)
    for name, kwargs in NO_BLOCK_PAGE.items():
        answer(kwargs)
        with pytest.raises(httpx.HTTPStatusError):
            contracts.test_factory_registry_zip_contract()


@pytest.mark.parametrize("name, answer", [("block", BLOCK_PAGE), *NO_BLOCK_PAGE.items()])
def test_factory_adapter_names_the_block_page(name, answer, upstream, monkeypatch, tmp_path, capsys, caplog):
    import asyncio

    from app import factory_registry_source as src
    from app.errors import BLOCK_PAGE_MARKER

    recorded = []
    monkeypatch.setattr(src, "STORE_DIR", tmp_path / "factory")
    monkeypatch.setattr(src, "_lock", asyncio.Lock())
    monkeypatch.setattr(src, "_record_source_error", recorded.append)
    upstream(answer)
    with pytest.raises(UpstreamFetchError) as caught:
        asyncio.run(src._refresh())
    assert isinstance(caught.value, UpstreamBlockedError) == (name == "block") == recorded[0].message.startswith(BLOCK_PAGE_MARKER)


def test_factory_block_must_explain_every_error_in_the_api_log():
    from app.errors import BLOCK_PAGE_MARKER
    from tests.upstream_block import factory_block_in_api_log

    blocked = f"[source-error] source=FactoryRegistry status=403 rate_limited=True url=x :: {BLOCK_PAGE_MARKER} new\n"
    assert BLOCK_PAGE_MARKER in factory_block_in_api_log(blocked + FACTORY_503)
    for log in ("", FACTORY_503, blocked, blocked + FACTORY_503.replace("503", "500"), blocked.replace(BLOCK_PAGE_MARKER, "") + FACTORY_503,
                blocked + "[source-error] source=TWSE status=None rate_limited=False url=y :: timeout\n" + FACTORY_503,
                blocked.replace("FactoryRegistry", "TAIFEX") + FACTORY_503):
        assert factory_block_in_api_log(log) is None
