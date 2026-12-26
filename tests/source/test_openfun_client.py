"""app/openfun_client.py — the token never leaves the Authorization header; refusals are not retried."""
import asyncio
import logging

import httpx
import pytest

from app import openfun_client as client
from app.errors import UpstreamFetchError

SECRET = "synthetic-token-1234567890"
URL = "https://openfun.invalid/x"


@pytest.fixture
def upstream(monkeypatch):
    """Answers from a list; an exception in it is raised. Collects the requests."""
    sent, replies = [], []

    def handle(request):
        sent.append(request)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    real = httpx.AsyncClient
    monkeypatch.setattr(client.httpx, "AsyncClient",
                        lambda **kwargs: real(transport=httpx.MockTransport(handle), **kwargs))
    return sent, replies


def ask():
    return asyncio.run(client.request_json("POST", URL, json={"q": 1}))


def test_no_token_is_a_clear_error_and_sends_nothing(upstream):
    with pytest.raises(client.OpenFunTokenMissing, match="OPENFUN_TOKEN is not set"):
        ask()
    assert upstream[0] == []


def test_token_is_sent_in_the_header_only(upstream, monkeypatch):
    monkeypatch.setenv("OPENFUN_TOKEN", SECRET)
    upstream[1].append(httpx.Response(200, json={"ok": 1}))
    assert ask() == {"ok": 1}
    request = upstream[0][0]
    assert request.headers["authorization"] == f"Bearer {SECRET}"
    assert SECRET not in str(request.url) and SECRET.encode() not in request.content


@pytest.mark.parametrize("line", [f"OPENFUN_TOKEN={SECRET}", f"export OPENFUN_TOKEN='{SECRET}'", f'OPENFUN_TOKEN = "{SECRET}"  # x'])
def test_token_is_read_from_an_env_file(tmp_path, monkeypatch, line):
    path = tmp_path / ".env"
    path.write_text(f"OTHER=1\n{line}\n", encoding="utf-8")
    monkeypatch.setattr(client, "_env_files", lambda: [tmp_path / "missing", path])
    assert client.token() == SECRET


@pytest.mark.parametrize("replies", [
    [httpx.Response(400, text=f"bad header Bearer {SECRET}")],
    [httpx.Response(401, text=SECRET)],
    [httpx.Response(302, headers={"location": f"https://login.invalid/?t={SECRET}"})],
    [httpx.Response(200, text=f"<html>{SECRET}</html>")],
    [httpx.Response(500, text=SECRET)] * 2,
    [httpx.ConnectError(f"failed with {SECRET}")] * 2,
])
def test_error_messages_and_logs_never_contain_the_token(upstream, monkeypatch, caplog, capsys, replies):
    monkeypatch.setenv("OPENFUN_TOKEN", SECRET)
    upstream[1].extend(replies)
    with caplog.at_level(logging.DEBUG), pytest.raises(UpstreamFetchError) as caught:
        ask()
    chain, error = "", caught.value
    while error is not None:                     # what a traceback would print
        chain += repr(error) + str(error)
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    output = capsys.readouterr()
    assert SECRET not in chain + caplog.text + output.out + output.err


@pytest.mark.parametrize("status", [302, 401, 402, 403, 429])
def test_a_refusal_stops_at_once(upstream, monkeypatch, status):
    monkeypatch.setenv("OPENFUN_TOKEN", SECRET)
    upstream[1].extend([httpx.Response(status)] * 3)
    with pytest.raises(client.OpenFunRefused):
        ask()
    assert len(upstream[0]) == 1                 # no retry, no redirect followed


def test_a_server_error_is_retried_once(upstream, monkeypatch):
    monkeypatch.setenv("OPENFUN_TOKEN", SECRET)
    upstream[1].extend([httpx.Response(503), httpx.Response(200, json=[])])
    assert ask() == []
