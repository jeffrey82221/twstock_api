"""GET /api/us-listed/checks/{obtained_date}. The list is invented; nothing is sent to the SEC."""
import pytest
from fastapi.testclient import TestClient

from app import main, sec_client, us_listed_source as src
from tests.us_listed_data import FIRST, at, body, small_lists

URL = "/api/us-listed/checks/"


@pytest.fixture
def client(monkeypatch):
    small_lists(monkeypatch)
    monkeypatch.setattr(src, "taipei_now", lambda: at("2026-03-02"))
    with TestClient(main.app) as c:
        yield c


def sec(monkeypatch, result):
    async def fetch(url, **_):
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(sec_client, "fetch", fetch)


def test_today(client, monkeypatch):
    sec(monkeypatch, body(FIRST))
    got = client.get(URL + "2026-03-02").json()
    assert got["ticker_count"] == len(got["securities"]) == 9 and got["available_date"] == "2026-03-02"
    assert [s["exchange"] for s in got["securities"] if s["ticker"] == "QGNX"] == [None]


@pytest.mark.parametrize("day, result", [
    ("2026-03-01", body(FIRST)), ("2026-03-03", body(FIRST)), ("2026-03-02", body([])), ("2026-03-02", b"<html>"),
    ("2026-03-02", sec_client.SecNotFound("HTTP 404")), ("2026-03-02", sec_client.SecBlocked("HTTP 403")), ("2026-03-02", sec_client.SecNotConfigured("no contact"))])
def test_every_failure_is_a_503(client, monkeypatch, day, result):
    """custom.insert_seed and custom.prefetch store a 4xx as `no data`: that would lose the day for good."""
    sec(monkeypatch, result)
    assert client.get(URL + day).status_code == 503


def test_there_is_no_endpoint_for_earlier_lists(client):
    assert client.get("/api/us-listed/securities").status_code == client.get("/api/us-listed/checks").status_code == 404
