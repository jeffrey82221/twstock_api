"""tests/live_retry.py: only a lost connection may be asked again."""
import httpx
import pytest

from app.errors import UpstreamFetchError
from tests import live_retry


def _line(status, message, limited=False):
    return f"WARNING [source-error] source=TPEx status={status} rate_limited={limited} url=https://x.test/a?b=1 :: {message}\n"


@pytest.mark.parametrize("message", [
    "ReadTimeout: timeout", "ConnectTimeout: timeout", "ConnectError: [Errno -2] Name or service not known",
    "delisted-company list not ready within the 35s request budget", "2012-05-27 not ready within the 35s budget",
    "RemoteProtocolError: Server disconnected", "BWIBBU_d timed out 3 times (10s each)",
])
def test_lost_connection_is_recognised(message):
    assert live_retry.connection_failure(_line(None, message))


@pytest.mark.parametrize("log", [
    "",                                                               # no reason logged
    _line(307, "HTTPStatusError: blocked", limited=True),
    _line(403, "HTTPStatusError: x", limited=True),
    _line(503, "HTTPStatusError: x", limited=True),
    _line(404, "HTTPStatusError: x"),
    _line(None, "JSONDecodeError: Expecting value"),
    _line(None, "ReadTimeout: timeout") + _line(307, "HTTPStatusError: blocked", limited=True),
])
def test_other_failures_are_not_asked_again(log):
    assert live_retry.connection_failure(log) is None
    if log:   # a logged reason wins over the timeout seen by Postgres
        assert live_retry.connection_failure(log, "Operation timed out after 45001 milliseconds") is None


def test_server_error_and_database_timeout():
    assert live_retry.connection_failure(_line(525, "HTTPStatusError: x"))
    assert live_retry.connection_failure("", "InternalError_: Operation timed out after 45001 milliseconds with 0 bytes received")
    assert live_retry.connection_failure("", "column does not exist") is None


def _serve(monkeypatch, *answers):
    left = list(answers)

    def fake(url, **kwargs):
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, request=httpx.Request("GET", url))

    monkeypatch.setattr(live_retry.httpx, "get", fake)
    return left


def test_get_asks_again_after_a_lost_connection(monkeypatch):
    left = _serve(monkeypatch, httpx.ConnectError("dns"), 502, 200)
    assert live_retry.get("https://x.test", sleep=lambda s: None).status_code == 200 and not left


def test_get_gives_up_after_the_last_try(monkeypatch):
    left = _serve(monkeypatch, *[httpx.ReadTimeout("t")] * 4)
    with pytest.raises(httpx.ReadTimeout):
        live_retry.get("https://x.test", sleep=lambda s: None)
    assert len(left) == 1


@pytest.mark.parametrize("status", [307, 403, 404, 429])
def test_get_does_not_repeat_a_refused_request(monkeypatch, status):
    left = _serve(monkeypatch, status, 200)
    with pytest.raises(httpx.HTTPStatusError):
        live_retry.get("https://x.test", sleep=lambda s: None)
    assert left == [200]


def _failing(*causes):
    """A source function of the app that fails with these causes, then answers."""
    left = list(causes)

    def fetch():
        if left:
            raise UpstreamFetchError("x") from left.pop(0)
        return "answer"
    return fetch, left


def test_call_asks_again_after_a_lost_connection():
    fetch, left = _failing(httpx.ReadTimeout("t"), httpx.ConnectError("dns"))
    assert live_retry.call(fetch, sleep=lambda s: None) == "answer" and not left


@pytest.mark.parametrize("causes, unused", [
    ([httpx.ReadTimeout("t")] * 4, 1),                                  # the last try
    ([None, None], 1),                                                  # refused, or the quota is used up
    ([ValueError("not JSON"), None], 1),
])
def test_call_gives_up(causes, unused):
    fetch, left = _failing(*causes)
    with pytest.raises(UpstreamFetchError):
        live_retry.call(fetch, sleep=lambda s: None)
    assert len(left) == unused
