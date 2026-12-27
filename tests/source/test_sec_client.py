"""app/sec_client.py: rate, refusals, retries, cache, and the owner's contact never leaving the header. Nothing is sent."""
import asyncio
import io
import json
import logging
import multiprocessing
import traceback
from datetime import date

import httpx
import pytest

from app import sec_client as sc, sec_text_search
from app.errors import UpstreamFetchError
from app.sources import _request_source_errors

SECRET = "someone.private@example.test"
URL = "https://data.sec.gov/submissions/CIK0000000001.json"
_real_client = httpx.AsyncClient


@pytest.fixture
def site(monkeypatch):
    """A fake SEC: `site.answers` is a list of responses or exceptions, the last one repeats."""
    class Site:
        answers = [httpx.Response(200, json={"ok": 1})]
        requests = []

        def handle(self, request):
            self.requests.append(request)
            answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(answer.status_code, content=answer.content, headers=answer.headers)

    fake = Site()
    fake.requests, fake.answers = [], list(Site.answers)
    monkeypatch.setenv(sc.CONTACT_NAME, SECRET)
    monkeypatch.setattr(sc, "MIN_INTERVAL_S", 0.0)
    monkeypatch.setattr(sc.httpx, "AsyncClient", lambda **kw: _real_client(transport=httpx.MockTransport(fake.handle), **kw))

    async def no_wait(_):
        return None
    monkeypatch.setattr(sc.asyncio, "sleep", no_wait)
    return fake


def get(url=URL, **kwargs):
    return asyncio.run(sc.fetch(url, **kwargs))


# ---------- contact ----------
def test_a_bare_address_gets_a_generic_name(site):
    get()
    assert site.requests[0].headers["user-agent"] == f"personal-research {SECRET}"


def test_a_full_contact_is_sent_as_it_is(site, monkeypatch):
    monkeypatch.setenv(sc.CONTACT_NAME, f"some-lab {SECRET}")
    get()
    assert site.requests[0].headers["user-agent"] == f"some-lab {SECRET}"


@pytest.mark.parametrize("line", [f"SEC_USER_AGENT={SECRET}", f'export SEC_USER_AGENT = "{SECRET}"', f"A=1\nSEC_USER_AGENT='{SECRET}'\nB=2"])
def test_the_contact_can_come_from_the_env_file(site, monkeypatch, tmp_path, line):
    (tmp_path / ".env").write_text(line)
    monkeypatch.delenv(sc.CONTACT_NAME)
    monkeypatch.setenv("TWSTOCK_ENV_FILE", str(tmp_path / ".env"))
    get()
    assert site.requests[0].headers["user-agent"].endswith(SECRET)


@pytest.mark.parametrize("value", ["", "  ", "no-address"])
def test_without_a_contact_nothing_is_sent(site, monkeypatch, value):
    monkeypatch.setenv(sc.CONTACT_NAME, value)
    monkeypatch.setenv("TWSTOCK_ENV_FILE", "/nowhere/.env")
    with pytest.raises(sc.SecNotConfigured, match="SEC_USER_AGENT") as error:
        get()
    assert site.requests == [] and not sc.is_configured() and "no-address" not in str(error.value)


@pytest.mark.parametrize("url", ["https://example.com/", "http://www.sec.gov/", "https://sec.gov.example.com/",
                                 "https://notsec.gov/", "https://x@www.sec.gov/"])
def test_only_the_sec_is_contacted(site, url):
    with pytest.raises(ValueError):
        get(url)
    assert site.requests == []


def test_a_redirect_is_not_followed(site):
    site.answers = [httpx.Response(302, headers={"location": "https://example.com/"})]
    with pytest.raises(UpstreamFetchError, match="HTTP 302"):
        get()
    assert [r.url.host for r in site.requests] == ["data.sec.gov"]


def _search():
    return sec_text_search.search_page("x", date(2026, 1, 1), date(2026, 1, 2), ["10-K"], [1])


@pytest.mark.parametrize("ask", [lambda: sc.fetch_json(URL, cache_key="page.json"), _search], ids=["document", "full-text search"])
@pytest.mark.parametrize("answer", [
    httpx.Response(200, json={}), httpx.Response(400, text=SECRET), httpx.Response(200, text="not json " + SECRET), httpx.Response(404, text=SECRET),
    httpx.Response(403, text=f"Undeclared tool {SECRET}"), httpx.Response(500, text=SECRET),
    httpx.ConnectError(f"failed for {SECRET}"), httpx.ReadTimeout(SECRET)])
def test_the_contact_is_in_no_log_error_file_or_recorded_source_error(site, tmp_path, answer, ask):
    site.answers = [answer]
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root, level = logging.getLogger(), logging.getLogger().level
    noisy = [logging.getLogger(n) for n in ("httpx", "httpcore", "twstock_api.sec")]
    before = [n.level for n in noisy]
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    for n in noisy:
        n.setLevel(logging.DEBUG)
    errors: list = []
    token, seen = _request_source_errors.set(errors), ""
    try:
        asyncio.run(ask())
    except (UpstreamFetchError, LookupError, sec_text_search.BadQuery) as exc:
        seen = "".join(traceback.format_exception(exc)) + repr(exc.__context__)
    finally:
        _request_source_errors.reset(token)
        root.removeHandler(handler)
        root.setLevel(level)
        for n, old in zip(noisy, before):
            n.setLevel(old)
    assert site.requests[0].headers["user-agent"].endswith(SECRET)
    everything = seen + stream.getvalue() + json.dumps([e.to_dict() for e in errors])
    assert SECRET not in everything
    if answer.__class__ is httpx.Response and answer.status_code == 200:
        return                                        # what the SEC itself publishes is kept as it is
    for path in sc.CACHE_DIR.rglob("*"):
        assert not path.is_file() or SECRET.encode() not in path.read_bytes()


# ---------- refusals, retries ----------
@pytest.mark.parametrize("status", [403, 429])
def test_a_refusal_stops_every_request_until_it_is_cleared(site, status):
    site.answers = [httpx.Response(status)]
    with pytest.raises(sc.SecBlocked):
        get()
    assert len(site.requests) == 1
    site.answers = [httpx.Response(200, content=b"x")]
    with pytest.raises(sc.SecBlocked, match="clear-block"):
        get("https://www.sec.gov/other")
    assert len(site.requests) == 1 and sc.block_status()["status"] == status
    sc.clear_block()
    assert get() == b"x" and sc.block_status() is None


@pytest.mark.parametrize("answers, calls, ok", [
    ([httpx.Response(500), httpx.Response(200, content=b"x")], 2, True), ([httpx.ReadTimeout(""), httpx.Response(200, content=b"x")], 2, True),
    ([httpx.Response(500)], 3, False), ([httpx.Response(400)], 1, False)])
def test_only_temporary_failures_are_tried_again(site, answers, calls, ok):
    site.answers = answers
    if ok:
        assert get() == b"x"
    else:
        with pytest.raises(UpstreamFetchError, match="HTTP"):
            get()
    assert len(site.requests) == calls


def test_a_missing_document_is_not_an_upstream_failure(site):
    site.answers = [httpx.Response(404)]
    with pytest.raises(sc.SecNotFound):
        get()
    assert len(site.requests) == 1 and sc.block_status() is None


# ---------- cache ----------
def test_cached_documents_are_not_asked_for_again(site, monkeypatch):
    site.answers = [httpx.Response(200, content=b"1"), httpx.Response(200, content=b"2")]
    assert [get(cache_key="a/b.htm") for _ in range(3)] == [b"1"] * 3
    assert get(cache_key="a/b.htm", max_age_s=60) == b"1"
    now = sc._now()
    monkeypatch.setattr(sc, "_now", lambda: now + 100)
    assert get(cache_key="a/b.htm", max_age_s=60) == b"2" and len(site.requests) == 2
    with pytest.raises(ValueError):
        get(cache_key="../x")


# ---------- rate ----------
def _take(args):
    folder, count = args
    sc.CACHE_DIR = folder
    out = []
    for _ in range(count):
        wait = sc._reserve_slot()
        out.append(sc._now() + wait)
    return out


def test_all_processes_share_one_rate(tmp_path):
    with multiprocessing.get_context("spawn").Pool(3) as pool:
        slots = sorted(t for part in pool.map(_take, [(tmp_path, 20)] * 3) for t in part)
    assert len(slots) == 60
    assert slots[-1] - slots[0] >= 59 * sc.MIN_INTERVAL_S - 0.05
    assert sc.MIN_INTERVAL_S >= 0.1                   # the SEC's limit is 10 a second


def test_a_clock_set_back_does_not_stop_requests(monkeypatch):
    sc._reserve_slot()
    now = sc._now()
    monkeypatch.setattr(sc, "_now", lambda: now - 3600)
    assert sc._reserve_slot() == 0


def test_the_request_limit_counts_retries_and_stops_before_sending(site, monkeypatch):
    monkeypatch.setenv(sc.REQUEST_LIMIT, "4")
    site.answers = [httpx.Response(500)] * 3 + [httpx.Response(200, content=b"x")]
    with pytest.raises(UpstreamFetchError):
        get()
    assert get() == b"x"
    with pytest.raises(sc.SecRequestLimit, match="4 requests"):
        get()
    assert len(site.requests) == 4 and sc.block_status() is None
