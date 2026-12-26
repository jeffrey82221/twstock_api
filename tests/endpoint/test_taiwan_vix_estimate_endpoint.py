"""GET /api/taiwan-vix-estimate: status codes and response model. Made-up numbers, no network."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import main, taifex_source, taiwan_vix_estimate
from app.errors import UpstreamFetchError, UpstreamQuotaError

PATH = "/api/taiwan-vix-estimate"
TERM = {"contract_month": "203103", "final_settlement_date": "2031-03-19", "days": 14, "schedule_checked": False, "strikes": 90,
        "forward": 10000.0, "forward_source": "tx_close", "edge_ratio": 0.01, "volatility": 20.0}
ANSWER = {"found": True, "date": "2020-01-02", "data_date": "2020-01-02", "available_date": "2020-01-03", "is_official": False,
          "method": taiwan_vix_estimate.METHOD, "price_basis": "daily_settlement", "rate": 0.015, "vix_estimate": 20.0,
          "reason": None, "strikes_truncated": False, "near": TERM, "next": TERM, "sources": {"tx": "finmind", "txo": "finmind"}}


@pytest.fixture
def client(monkeypatch):
    async def no_startup(*args, **kwargs):
        return None

    monkeypatch.setattr(main.icchain, "ensure_loaded", no_startup)
    with TestClient(main.app) as test_client:
        yield test_client


def _mock(monkeypatch, answer):
    calls = []

    async def fake(d, lookback):
        calls.append((d.isoformat(), lookback))
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(taiwan_vix_estimate, "get_estimate", fake)
    return calls


def test_answer_and_parameters(client, monkeypatch):
    calls = _mock(monkeypatch, ANSWER)
    body = client.get(PATH, params={"date": "2020-01-02", "max_lookback_days": 0})
    assert body.status_code == 200 and body.json() == ANSWER and calls == [("2020-01-02", 0)]


def test_day_that_cannot_be_calculated_is_an_answer_with_null(client, monkeypatch):
    _mock(monkeypatch, {**ANSWER, "vix_estimate": None, "reason": "why", "next": None})
    response = client.get(PATH, params={"date": "2020-01-02"})
    assert response.status_code == 200 and response.json()["vix_estimate"] is None and response.json()["reason"] == "why"


@pytest.mark.parametrize("answer, status", [({"found": False}, 404), (UpstreamFetchError("x"), 502), (UpstreamQuotaError("x"), 503)])
def test_failures(client, monkeypatch, answer, status):
    _mock(monkeypatch, answer)
    assert client.get(PATH, params={"date": "2020-01-02"}).status_code == status


def test_bad_dates(client, monkeypatch):
    calls = _mock(monkeypatch, ANSWER)
    tomorrow = (taifex_source.taipei_today() + timedelta(days=1)).isoformat()
    for bad in ("2001-12-23", tomorrow, "20200102"):
        assert client.get(PATH, params={"date": bad}).status_code == 400
    assert calls == []


def test_documentation_says_it_is_not_the_official_index(client):
    op = client.get("/openapi.json").json()["paths"][PATH]["get"]
    assert "非期交所官方" in op["summary"] and "2001-12-24" in op["description"]
