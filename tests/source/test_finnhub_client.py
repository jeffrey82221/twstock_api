"""app/finnhub_client.py: rate, refusals, retries, and the key never leaving the header. Nothing is sent."""
import asyncio
import io
import logging
import traceback

import httpx
import pytest

from app import finnhub_client as fc
from app.errors import UpstreamFetchError
from app.sources import _request_source_errors

SECRET = "made-up-key-123"
_real_client = httpx.AsyncClient


@pytest.fixture
def site(monkeypatch):
    class Site:
        def __init__(self):
            self.answers, self.requests, self.waits = [httpx.Response(200, json=[])], [], []

        def handle(self, request):
            self.requests.append(request)
            answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(answer.status_code, content=answer.content, headers=answer.headers)

    fake = Site()

    async def no_wait(seconds):
        fake.waits.append(seconds)
    monkeypatch.setenv(fc.KEY_NAME, SECRET)
    monkeypatch.setattr(fc.httpx, "AsyncClient", lambda **kw: _real_client(transport=httpx.MockTransport(fake.handle), **kw))
    monkeypatch.setattr(fc.asyncio, "sleep", no_wait)
    return fake


def get():
    return asyncio.run(fc.fetch_json("company-news", {"symbol": "EXA"}))


def test_the_key_is_only_in_the_header(site):
    assert get() == []
    request = site.requests[0]
    assert request.headers["x-finnhub-token"] == SECRET and SECRET not in str(request.url)
    assert request.url.host == "finnhub.io" and request.url.scheme == "https"


@pytest.mark.parametrize("line", [f"FINNHUB_API_KEY={SECRET}", f'export FINNHUB_API_KEY = "{SECRET}"', f"A=1\nFINNHUB_API_KEY='{SECRET}' # x\nB=2"])
def test_the_key_can_come_from_the_env_file(site, monkeypatch, tmp_path, line):
    (tmp_path / ".env").write_text(line)
    monkeypatch.delenv(fc.KEY_NAME)
    monkeypatch.setenv("TWSTOCK_ENV_FILE", str(tmp_path / ".env"))
    get()
    assert site.requests[0].headers["x-finnhub-token"] == SECRET


def test_a_worktree_reads_the_env_file_of_the_main_checkout(monkeypatch, tmp_path):
    main, tree = tmp_path / "main", tmp_path / "tree"
    (main / "envs").mkdir(parents=True)
    tree.mkdir()
    (tree / ".git").write_text(f"gitdir: {main}/.git/worktrees/tree\n")
    (main / "envs" / ".env").write_text(f"FINNHUB_API_KEY={SECRET}\n")
    monkeypatch.delenv("TWSTOCK_ENV_FILE")
    monkeypatch.setattr(fc, "REPO_ROOT", tree)
    assert fc._key() == SECRET


def test_without_a_key_nothing_is_sent(site, monkeypatch):
    monkeypatch.delenv(fc.KEY_NAME)
    with pytest.raises(fc.FinnhubNotConfigured, match="FINNHUB_API_KEY"):
        get()
    assert site.requests == [] and not fc.is_configured()


@pytest.mark.parametrize("status", [401, 403, 429])
def test_a_refusal_stops_every_later_request(site, status):
    site.answers = [httpx.Response(status, text="no"), httpx.Response(200, json=[])]
    with pytest.raises(fc.FinnhubRefused, match=str(status)):
        get()
    with pytest.raises(fc.FinnhubRefused, match="clear-block"):
        get()
    assert len(site.requests) == 1 and fc.block_status()["status"] == status
    fc.clear_block()
    assert get() == [] and len(site.requests) == 2


def test_a_server_error_is_tried_again_and_a_redirect_is_not_followed(site):
    site.answers = [httpx.Response(502), httpx.ConnectError("x"), httpx.Response(200, json=[1])]
    assert get() == [1] and len(site.requests) == 3
    site.answers = [httpx.Response(302, headers={"location": "https://example.test/"})]
    with pytest.raises(UpstreamFetchError, match="HTTP 302"):
        get()
    assert len(site.requests) == 4


def test_slots_are_shared_and_stay_below_50_a_minute(site, monkeypatch):
    monkeypatch.setattr(fc, "_now", lambda: 1000.0)
    waits = [fc._reserve_slot() for _ in range(51)]             # the state is a file: every process sees it
    assert waits[0] == 0 and waits[50] > 60
    assert waits[1] - waits[0] == pytest.approx(fc.MIN_INTERVAL_S)


@pytest.mark.parametrize("answer", [httpx.Response(401, text=SECRET), httpx.Response(500, text=SECRET), httpx.Response(200, text=SECRET),
                                    httpx.ConnectError(f"failed {SECRET}")])
def test_no_message_log_or_traceback_shows_the_key(site, answer):
    site.answers = [answer]
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    logging.getLogger().addHandler(handler)
    errors = []
    token = _request_source_errors.set(errors)
    try:
        with pytest.raises(UpstreamFetchError) as caught:
            get()
    finally:
        logging.getLogger().removeHandler(handler)
        _request_source_errors.reset(token)
    shown = "".join(traceback.format_exception(caught.value)) if caught.value.__suppress_context__ else repr(caught.value)
    assert SECRET not in shown + stream.getvalue() + repr(errors) + str(caught.value)
