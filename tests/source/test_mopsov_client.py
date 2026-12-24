"""app/mopsov_client.py: one interval for every module and process, stop on a block, API deadline, page cache.

Simulated clock and made-up pages; nothing is sent."""
import asyncio
import json
import os
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import mops_annual_statements as annual
from app import mops_financial_analysis as analysis
from app import mops_material_info_source as material
from app import mops_quarterly_financials as quarterly
from app import mopsov_client as mc
from app import sources
from app.errors import UpstreamFetchError
from app.main import app
from tests.source.fake_clock import POSTGRES_TIMEOUT_S, run

BLOCK_PAGE = "<html>查詢過於頻繁，請稍後再試</html>"
NO_DATA = "<html><body>查詢無資料!</body></html>"
TABLE = '<html><table class="hasBorder"><tr><td>x</td></tr></table></html>'


def revenue_page(value="1,000"):
    cells = ["0001", "虛構甲", value, "1", "1", "1", "1", "1", "1", "1", "-"]
    row = "".join(f"<td>{c}</td>" for c in cells)
    return f"<html><table><tr><th>產業別：虛構業</th></tr><tr>{row}</tr><tr><th>合計</th></tr></table></html>"


class Site:
    """Stands in for the network. `answer(url)` returns text, an httpx.Response or an exception."""

    def __init__(self, answer, takes=1.0):
        self.answer, self.takes, self.log, self.active = answer, takes, [], 0

    async def request(self, client, method, url, **kwargs):
        assert self.active == 0, "two requests at the same time"
        self.active += 1
        start = asyncio.get_running_loop().time()
        try:
            await asyncio.sleep(self.takes)
            out = self.answer(url)
        finally:
            self.active -= 1
            self.log.append((start, asyncio.get_running_loop().time(), method, url))
        if isinstance(out, Exception):
            raise out
        request = httpx.Request(method, url)
        if isinstance(out, httpx.Response):
            out.request = request
            return out
        return httpx.Response(200, content=out.encode("big5" if "/nas/t21/" in url else "utf-8"), request=request)

    @property
    def gaps(self):
        return [b[0] - a[1] for a, b in zip(self.log, self.log[1:])]


@pytest.fixture
def site(monkeypatch):
    def install(answer, takes=1.0):
        fake = Site(answer, takes)
        monkeypatch.setattr(httpx.AsyncClient, "get", lambda self, url, **kw: fake.request(self, "GET", url, **kw))
        monkeypatch.setattr(httpx.AsyncClient, "post", lambda self, url, **kw: fake.request(self, "POST", url, **kw))
        monkeypatch.setattr(mc, "MIN_REQUEST_INTERVAL_S", 3.0)
        monkeypatch.setattr(mc, "_now", lambda: asyncio.get_running_loop().time())
        return fake
    return install


# ---- interval ----

def test_every_module_shares_one_interval_also_when_called_at_once(site):
    def answer(url):
        if "redirectToOld" in url:
            return json.dumps({"code": 200, "result": {"url": "https://mopsov.twse.com.tw/mops/web/filers"}})
        if "t05st02" in url:
            return "<html>查無 113/11/12 之重大訊息資料</html>"
        return revenue_page() if "/nas/" in url else NO_DATA

    fake = site(answer)

    async def everything():
        return await asyncio.gather(
            sources._fetch_mops_revenue_page("sii", 113, 1),
            quarterly._fetch("operating", "sii", 113, 1), quarterly._fetch("income", "otc", 113, 1),
            annual.fetch_summary("balance", "sii", 112), analysis._fetch_mops_t51sb02("sii", 112),
            material.load_day(date(2024, 11, 12)), sources.get_product_revenue_filers("11301", "sii"))

    out, _ = run(everything)
    assert not isinstance(out, Exception), out
    assert len(fake.log) == 8 and len({url.split("?")[0] for *_, url in fake.log}) == 8
    assert all(gap >= 3.0 for gap in fake.gaps)


def test_retries_wait_for_the_interval_too(site):
    answers = [httpx.ConnectTimeout("t"), httpx.Response(503), revenue_page()]
    fake = site(lambda url: answers.pop(0))
    out, _ = run(lambda: sources._fetch_mops_revenue_page("sii", 113, 1))
    assert out["0001"]["當月營收"] == "1,000"
    assert len(fake.log) == 3 and all(gap >= 3.0 for gap in fake.gaps)


def test_redirect_is_a_request_of_its_own_and_only_within_mops(site):
    first = "https://mopsov.twse.com.tw/a"
    fake = site(lambda url: httpx.Response(302, headers={"location": "/b"}) if url == first else TABLE)

    async def go(url):
        async with mc.new_client() as client:
            return await mc.send(client, "POST", url, data={"x": 1})

    out, _ = run(lambda: go(first))
    assert out.status_code == 200
    assert [(m, u) for *_, m, u in fake.log] == [("POST", first), ("GET", "https://mopsov.twse.com.tw/b")]
    assert fake.gaps[0] >= 3.0
    site(lambda url: httpx.Response(302, headers={"location": "https://example.com/"}))
    out, _ = run(lambda: go(first))
    assert isinstance(out, mc.MopsovBlocked)


def test_same_page_asked_twice_at_once_is_downloaded_once(site):
    fake = site(lambda url: revenue_page())

    async def twice():
        return await asyncio.gather(*[sources._fetch_mops_revenue_page("sii", 113, 1) for _ in range(5)])

    run(twice)
    assert len(fake.log) == 1


def test_other_processes_share_the_interval(tmp_path):
    """Real processes and a real clock: the prefetch tool and the API do not share memory."""
    code = """
import asyncio, sys, time
from pathlib import Path
from app import mopsov_client as mc
mc.STATE_DIR, mc.MIN_REQUEST_INTERVAL_S = Path(sys.argv[1]), 0.3
class Client:
    async def get(self, url):
        start = time.time(); await asyncio.sleep(0.05)
        print(start, time.time(), flush=True)
        class R: status_code, content = 200, b""
        return R()
async def main():
    for _ in range(3): await mc.send(Client(), "GET", "https://mopsov.twse.com.tw/x")
asyncio.run(main())
"""
    root = Path(__file__).resolve().parents[2]
    workers = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path)], cwd=root, stdout=subprocess.PIPE, text=True)
               for _ in range(3)]
    spans = sorted(tuple(map(float, line.split())) for w in workers for line in w.communicate(timeout=60)[0].splitlines())
    assert len(spans) == 9
    assert all(b[0] - a[1] >= 0.29 for a, b in zip(spans, spans[1:]))


def test_clock_set_back_waits_one_interval_not_forever(site):
    fake = site(lambda url: revenue_page())
    fd = mc._try_lock()
    mc._update_state(last_finished_at=10_000_000)
    os.close(fd)
    out, seconds = run(lambda: sources._fetch_mops_revenue_page("sii", 113, 1))
    assert out["0001"] and len(fake.log) == 1 and 3 <= seconds < 5


# ---- block ----

@pytest.mark.parametrize("answer", [
    BLOCK_PAGE, "<html>FOR SECURITY REASONS, THIS PAGE CAN NOT BE ACCESSED.</html>", "<html>請輸入驗證碼</html>",
    httpx.Response(403), httpx.Response(429), httpx.Response(307)],
    ids=["too-many", "security", "captcha", "403", "429", "307"])
def test_block_stops_every_module_until_cleared(site, answer):
    fake = site(lambda url: answer)
    out, _ = run(lambda: sources._fetch_mops_revenue_page("sii", 113, 1))
    assert isinstance(out, mc.MopsovBlocked) and "clear-block" in str(out)
    for work in (lambda: quarterly._fetch("income", "sii", 113, 1), lambda: annual.fetch_summary("income", "sii", 112),
                 lambda: analysis._fetch_mops_t51sb02("sii", 112), lambda: material.load_day(date(2024, 11, 12)),
                 lambda: sources.get_product_revenue_filers("11301", "sii"),
                 lambda: sources.get_product_revenue_at("0001", 2024, 1), lambda: sources.get_product_revenue("0001")):
        assert isinstance(run(work)[0], mc.MopsovBlocked)
    assert len(fake.log) == 1                                  # one request, no retry, nothing after it
    assert not list(mc.CACHE_DIR.rglob("*.gz"))
    mc.clear_block()
    site(lambda url: revenue_page())
    assert run(lambda: sources._fetch_mops_revenue_page("sii", 113, 1))[0]["0001"]


def test_queued_requests_are_not_sent_after_a_block(site):
    fake = site(lambda url: BLOCK_PAGE)

    async def many():
        return await asyncio.gather(*[sources._fetch_mops_revenue_page("sii", 113, m) for m in range(1, 7)],
                                    return_exceptions=True)

    out, _ = run(many)
    assert all(isinstance(e, mc.MopsovBlocked) for e in out) and len(fake.log) == 1


def test_announcement_text_is_not_a_block():
    """A company may write about a cost overrun, a CAPTCHA or even quote the message itself."""
    page = "<form action='/mops/web/ajax_t05st02'>成本 overrun、驗證碼、查詢過於頻繁</form>"
    assert mc._block_reason(httpx.Response(200, content=page.encode())) is None
    table = '<table class="hasBorder"><td>overrun</td></table>'
    assert mc._block_reason(httpx.Response(200, content=table.encode())) is None


def test_unreadable_state_file_stops_requests(site):
    fake = site(lambda url: revenue_page())
    mc.STATE_DIR.mkdir(parents=True)
    (mc.STATE_DIR / "state.json").write_text("{")
    assert isinstance(run(lambda: sources._fetch_mops_revenue_page("sii", 113, 1))[0], mc.MopsovStop)
    assert fake.log == []


# ---- API deadline ----

@pytest.fixture
def company(monkeypatch):
    import app.service as service

    async def basic(*_):
        return {"market": "上市"}

    async def table():
        return {"0001": {"market": "上市"}}

    async def nothing(_):
        return []

    monkeypatch.setattr(service, "_get_basic", basic)
    monkeypatch.setattr(service, "get_twse_monthly_revenue_all", nothing)
    monkeypatch.setattr(quarterly, "load_basic_table", table)
    return service


def test_cold_revenue_query_sends_nothing_and_names_the_download(site, company):
    fake = site(lambda url: revenue_page())
    out, seconds = run(lambda: company.query_revenue_twse("0001", "2024-12-10"))
    assert isinstance(out, mc.MopsovNotReady) and fake.log == [] and seconds < 1
    assert "26 mopsov pages" in str(out)
    assert "revenue --from 2022-10 --to 2024-11 --market sii --download" in str(out)


def test_revenue_query_reads_the_last_few_pages_itself(site, company):
    fake = site(lambda url: revenue_page())
    months = [(2024, m) for m in range(11, 0, -1)] + [(2023, m) for m in range(12, 0, -1)] + [(2022, m) for m in (12, 11, 10)]
    for y, m in months[3:]:
        mc.write_page(sources._revenue_page_path("sii", y - 1911, m), {"0001": {"當月營收": "1,000"}})
    out, seconds = run(lambda: company.query_revenue_twse("0001", "2024-12-10"))
    assert out["found"] and out["ttm_value"] == 12_000_000 and out["ttm_yoy_pct"] == 0
    assert len(fake.log) == 3 and seconds < POSTGRES_TIMEOUT_S


def test_one_failed_month_fails_the_query_instead_of_leaving_it_out(site, company):
    site(lambda url: httpx.Response(500))
    for y, m in [(2024, m) for m in range(1, 11)] + [(2023, m) for m in range(1, 13)] + [(2022, m) for m in (10, 11, 12)]:
        mc.write_page(sources._revenue_page_path("sii", y - 1911, m), {"0001": {"當月營收": "1,000"}})
    out, seconds = run(lambda: company.query_revenue_twse("0001", "2024-12-10"))
    assert isinstance(out, UpstreamFetchError) and "113/11" in str(out) and seconds < POSTGRES_TIMEOUT_S


def test_months_before_the_first_page_are_not_requested(site):
    fake = site(lambda url: revenue_page())
    out, _ = run(lambda: sources.get_mops_revenue_history("0001", "L", 2010, 3))
    assert [(r["revenue_year"], r["revenue_month"]) for r in out] == [(2010, 2), (2010, 1), (2009, 12)]
    assert len(fake.log) == 3


def test_walk_back_stops_at_the_deadline_and_continues_on_the_next_call(site, company):
    """Product revenue does not know in advance how many months it has to look at."""
    def answer(url):
        if "redirectToOld" in url:
            return json.dumps({"code": 200, "result": {"url": "https://mopsov.twse.com.tw/mops/web/x"}})
        return NO_DATA

    fake = site(answer)
    sources._last_filed_cache["0001"] = (2026, 1)
    sources._basic_cache.clear()

    async def call():
        async def markets(_):
            return ["sii", "otc"]
        original, sources._resolve_typek_for_stock = sources._resolve_typek_for_stock, markets
        try:
            result = await asyncio.gather(company.query_product_revenue("0001", "2024-12-01"), return_exceptions=True)
            await asyncio.sleep(300)                          # what the background task does after the answer
            return result[0]
        finally:
            sources._resolve_typek_for_stock = original

    out, _ = run(call)
    assert isinstance(out, UpstreamFetchError)
    first = len(fake.log)
    assert 0 < first <= 7 and fake.log[-1][0] - fake.log[0][0] <= sources.UPSTREAM_TOTAL_BUDGET_S
    run(call)
    urls_saved = len(list(mc.CACHE_DIR.rglob("*.gz")))
    assert urls_saved > first // 2                            # the second call went on from the saved months


@pytest.mark.parametrize("path", [
    "/api/company/0001/revenue/twse?as_of=2024-12-10", "/api/company/0001/quarterly-financials?as_of=2024-12-10",
    "/api/v1/fundamentals/financial-analysis?stock_id=0001&year=2023", "/api/company/0001/product-revenue",
    "/api/company/0001/product-revenue?as_of=2024-12-01", "/api/product-revenue/filers?ym=11312&market=sii",
    "/api/company/0001/material-information?as_of=2024-11-12", "/api/market-material-information?date=2024-11-12"])
def test_blocked_site_is_a_5xx_with_the_reason_on_every_endpoint(company, monkeypatch, path):
    """5xx is not kept by job_control.http_cache; a 200 or 404 would look like "this company has no data"."""
    async def table():
        return {"0001": {"market": "上市"}}

    monkeypatch.setattr(analysis, "load_basic_table", table)
    fd = mc._try_lock()
    mc._update_state(blocked={"at": "2026-12-25T10:00:00+08:00", "reason": "測試", "url": "x"})
    os.close(fd)
    response = TestClient(app).get(path)
    assert response.status_code in (502, 503), response.text
    assert "clear-block" in response.json()["detail"]


# ---- cache ----

def test_page_is_kept_for_good_only_when_saved_after_the_period_is_final(tmp_path):
    path, final_on = tmp_path / "p.json.gz", date(2024, 12, 25)
    assert mc.is_stale(path, final_on)
    mc.write_page(path, {"a": 1})
    assert mc.read_page(path, final_on) == {"a": 1}
    before = time.mktime((final_on - timedelta(days=1)).timetuple())
    os.utime(path, (before, before))
    assert mc.read_page(path, final_on) is None               # saved too early: read again
    assert mc.read_page(path, date.today() + timedelta(days=9)) is None
    os.utime(path, None)
    assert mc.read_page(path, date.today() + timedelta(days=9)) == {"a": 1}   # not final, but fresh


def test_default_cache_is_outside_the_repo_and_outside_tmp():
    out = subprocess.run([sys.executable, "-c", "from app import mopsov_client as m; print(m.CACHE_DIR)"],
                         cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, check=True,
                         env={k: v for k, v in os.environ.items() if k != "MOPSOV_CACHE_DIR"}).stdout.strip()
    root = Path(__file__).resolve().parents[2]
    assert root not in Path(out).parents and not out.startswith(("/tmp", "/private/tmp"))


def test_detail_uses_the_saved_filer_list_and_then_the_saved_page(site):
    page = ("<html><TABLE class='hasBorder'><TR class='odd'><TD>(1)</TD><TD>產品甲</TD><TD>1,000</TD></TR>"
            "<TR class='even'><TD>合計</TD><TD>業務營收淨額</TD><TD>1,000</TD></TR></TABLE></html>")
    fake = site(lambda url: page)
    mc.write_page(sources._filer_list_path("11301", "sii"), [["0001"], {"year": "113", "month": "01"}, None])
    out, _ = run(lambda: sources.get_product_revenue_at("0001", 2024, 1))
    assert out["found"] and out["total_revenue"] == 1_000_000 and len(fake.log) == 1
    sources._product_revenue_at_cache.clear()
    again, _ = run(lambda: sources.get_product_revenue_at("0001", 2024, 1))
    assert again == out and len(fake.log) == 1


def test_missing_redirect_url_is_not_an_empty_filer_list(site):
    site(lambda url: json.dumps({"code": 500, "message": "x"}))
    assert run(lambda: sources.get_product_revenue_filers("11301", "sii"))[0] == []      # recorded as a source error
    assert sources._cached_filer_list("11301", "sii") is None


def test_failed_financial_analysis_download_is_not_no_market_data(site, monkeypatch):
    async def table():
        return {"0001": {"market": "上市"}}

    monkeypatch.setattr(analysis, "load_basic_table", table)
    site(lambda url: httpx.Response(500))
    assert isinstance(run(lambda: analysis.get_annual_financial_analysis("0001", 2023))[0], UpstreamFetchError)
