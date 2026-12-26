"""GET /api/market-material-information/openfun and /api/company/{stock_id}/material-information/openfun."""
import pytest
from fastapi.testclient import TestClient

from app import openfun_announcements_source as src
from app.main import app
from tests.source.openfun_data import DAY, answer, hit

client = TestClient(app)
MARKET, COMPANY = "/api/market-material-information/openfun", "/api/company/{}/material-information/openfun"


@pytest.fixture
def day(monkeypatch):
    replies = []

    async def request_json(method, url, json=None):
        return replies.pop(0)

    async def basic():
        return {"1111": {"listing_date": "20000101"}}

    monkeypatch.setattr(src.openfun_client, "request_json", request_json)
    monkeypatch.setattr(src, "load_basic_table", basic)
    return replies


def test_market_day(day):
    day.append(answer([hit(), hit("4444", market=None)], bins={"17:30": 7}))
    body = client.get(MARKET, params={"date": DAY.isoformat()}).json()
    assert (body["count"], body["excluded_count"], body["all_types_count"]) == (1, 1, 7)
    assert body["items"][0]["listing_basis"] == "official_list" and body["coverage_status"] == "no_gap_found"


def test_gap_window_keeps_its_field_names(day):
    day.append(answer([hit()], bins={"11:50": 200, "12:20": 200}))
    assert client.get(MARKET, params={"date": DAY.isoformat()}).json()["coverage_gaps"] == [{"from": "12:00", "to": "12:20"}]


def test_empty_day_is_200_for_the_market_and_404_for_a_company(day):
    day.extend([answer([])])
    assert client.get(MARKET, params={"date": DAY.isoformat()}).json()["found"] is False
    response = client.get(COMPANY.format("1111"), params={"as_of": DAY.isoformat()})
    assert response.status_code == 404 and "may be missing" not in response.text


def test_404_says_when_the_day_has_a_gap(day):
    day.append(answer([]))
    response = client.get(COMPANY.format("1111"), params={"as_of": "2022-11-10"})
    assert response.status_code == 404 and "gap_confirmed" in response.json()["detail"]


def test_company_day(day):
    day.append(answer([hit(), hit(seq=2)]))
    body = client.get(COMPANY.format("1111"), params={"as_of": DAY.isoformat()}).json()
    assert body["found"] and body["count"] == 2 and body["scope"] == src.SCOPE_NOTE


@pytest.mark.parametrize("value", ["2012-12-31", "2999-01-01"])
def test_dates_outside_the_range_are_400(value):
    assert client.get(MARKET, params={"date": value}).status_code == 400
    assert client.get(COMPANY.format("1111"), params={"as_of": value}).status_code == 400


def test_without_a_token_only_these_endpoints_answer_503():
    response = client.get(MARKET, params={"date": DAY.isoformat()})
    assert response.status_code == 503 and "OPENFUN_TOKEN is not set" in response.json()["detail"]
    assert client.get("/openapi.json").status_code == 200
