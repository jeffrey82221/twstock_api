"""GET /api/company/{stock_id}/registration and …/registration/versions."""
import pytest
from fastapi.testclient import TestClient

from app import openfun_company_source as src
from app.main import app
from app.openfun_client import OpenFunRefused
from tests.source.openfun_company_data import NOT_REGISTERED, SECRET_NAMES, TAX_ID, answer

client = TestClient(app)
AS_OF, VERSIONS = "/api/company/{}/registration", "/api/company/{}/registration/versions"


@pytest.fixture
def replies(monkeypatch):
    queue = []

    async def request_json(method, url, params=None):
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def basic():
        return {"1111": {"tax_id": TAX_ID}, "9999": {"tax_id": "00000000"}}

    monkeypatch.setattr(src.openfun_client, "request_json", request_json)
    monkeypatch.setattr(src, "load_basic_table", basic)
    return queue


def test_versions(replies):
    replies.append(answer())
    response = client.get(VERSIONS.format("1111"))
    body = response.json()
    assert response.status_code == 200 and body["count"] == 3 and body["tax_id"] == TAX_ID and "CC-BY-4.0" in body["source"]
    assert not any(name in response.text for name in SECRET_NAMES)
    assert [v["available_date"] for v in body["versions"]] == ["2013-02-01", "2014-03-05", "2020-06-05"]


def test_registration_on_a_day(replies):
    replies.append(answer())
    body = client.get(AS_OF.format("1111"), params={"as_of": "2014-03-04"}).json()
    assert body["registration"]["paid_in_capital"] == 1_000_000 and body["data_date"] == "2013-02-01"
    body = client.get(AS_OF.format("1111"), params={"as_of": "2014-03-05"}).json()
    assert body["registration"]["paid_in_capital"] == 2_000_000


def test_no_registration_is_200_for_versions_and_404_for_a_day(replies):
    replies.append(NOT_REGISTERED)
    body = client.get(VERSIONS.format("1111")).json()
    assert body["found"] is False and body["versions"] == []
    assert client.get(AS_OF.format("1111"), params={"as_of": "2020-01-01"}).status_code == 404
    assert client.get(VERSIONS.format("9999")).json()["tax_id"] is None


def test_unknown_stock_is_404(replies):
    assert client.get(VERSIONS.format("0001")).status_code == 404
    assert client.get(AS_OF.format("0001"), params={"as_of": "2020-01-01"}).status_code == 404


@pytest.mark.parametrize("value", ["2013-01-31", "2999-01-01"])
def test_dates_outside_the_range_are_400(value):
    assert client.get(AS_OF.format("1111"), params={"as_of": value}).status_code == 400


def test_refused_is_503(replies):
    replies.append(OpenFunRefused("OpenFun HTTP 429: rate limited"))
    assert client.get(VERSIONS.format("1111")).status_code == 503


def test_without_a_token_only_these_endpoints_answer_503(monkeypatch):
    async def basic():
        return {"1111": {"tax_id": TAX_ID}}

    monkeypatch.setattr(src, "load_basic_table", basic)
    response = client.get(VERSIONS.format("1111"))
    assert response.status_code == 503 and "OPENFUN_TOKEN is not set" in response.json()["detail"]
    assert client.get("/openapi.json").status_code == 200
