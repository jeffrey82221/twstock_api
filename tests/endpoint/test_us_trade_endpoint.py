"""The three US trade routes: status codes and response models. The Census API is replaced by made-up data."""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import icchain, main
from app import us_trade_source as src
from tests.source.us_trade_data import FakeCensus, full_history

KEY = "made-up-key-0123456789"
HS4 = "/api/us-trade/hs4/{}"
CHANGES = "/api/us-trade/changes"


@pytest.fixture
def census():
    return FakeCensus(full_history())


@pytest.fixture
def client(monkeypatch, census):
    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(icchain, "ensure_loaded", nothing)
    monkeypatch.setattr(src, "_send", census)
    monkeypatch.setattr(src, "ATTEMPTS", 1)
    monkeypatch.setattr(src, "RETRY_AFTER_S", 0)
    monkeypatch.setattr(src, "_now", lambda: datetime(2012, 5, 11, 12, tzinfo=timezone(timedelta(hours=8))))
    monkeypatch.setenv(src.KEY_NAME, KEY)
    with TestClient(main.app) as c:
        yield c


def test_newest_month_and_range(client):
    body = client.get(HS4.format("8542"), params={"start": "2012-01-01", "end": "2012-02-01"}).json()
    assert (body["as_of"], body["data_month"], body["flow"]) == ("2012-05-11", "2012-03-01", "imports")
    assert [i["data_month"] for i in body["items"]] == ["2012-01-01", "2012-02-01"] and body["count"] == 2
    assert body["taiwan_value_usd"] == 303 and body["all_countries_value_usd"] == 3003
    assert body["source"] == src.CREDIT and "not endorsed or certified" in body["notice"]


def test_a_day_before_the_release_uses_the_previous_month(client):
    release = src.RELEASE_DATES["2012-03"]
    for day, month in ((release, "2012-03-01"), (release - timedelta(days=1), "2012-02-01")):
        body = client.get(HS4.format("8471"), params={"as_of": day.isoformat(), "flow": "exports"}).json()
        assert body["data_month"] == month and body["available_date"] <= body["as_of"]


@pytest.mark.parametrize("hs4, params, status, text", [
    ("8542", {"as_of": "2010-03-10"}, 400, "2010-03-11"), ("8542", {"as_of": "2012-05-12"}, 400, "today"),
    ("8542", {"start": "2012-02-01", "end": "2012-01-01"}, 400, "start"), ("8542", {"as_of": "x"}, 422, ""),
    ("8542", {"flow": "both"}, 422, "imports"), ("854", {}, 422, ""), ("ABCD", {}, 422, ""), ("9999", {}, 404, "9999")])
def test_bad_requests(client, hs4, params, status, text):
    response = client.get(HS4.format(hs4), params=params)
    assert response.status_code == status and text in response.text


def test_changes(client):
    body = client.get(CHANGES).json()
    assert body["newest_month"] == "2012-03" and body["years_to_load"] == 0 and body["source_errors"] == []
    assert len(body["changes"]) == 54 and "not endorsed or certified" in body["notice"]
    params = {"data_month": "2012-01-01", "obtained_date": "2012-05-11"}
    one = client.get(f"{CHANGES}/imports", params=params).json()
    assert one["count"] == len(one["items"]) == 5 and one["value_basis"] == "general_imports_customs_value"
    assert client.get(f"{CHANGES}/imports", params={**params, "obtained_date": "2012-05-10"}).status_code == 404
    assert client.get(f"{CHANGES}/imports").status_code == 422 and client.get(f"{CHANGES}/both", params=params).status_code == 422


@pytest.mark.parametrize("path", [CHANGES, HS4.format("8542")])
def test_without_a_key(client, monkeypatch, path):
    monkeypatch.delenv(src.KEY_NAME)
    response = client.get(path)
    assert response.status_code == 503 and "CENSUS_API_KEY is not set" in response.text
    assert client.get("/api/health").status_code == 200


def test_errors_do_not_show_the_key(client, census):
    census.fail = (500, {})
    response = client.get(CHANGES)
    assert response.status_code == 503 and "HTTP 500" in response.text and KEY not in response.text


def test_stored_data_survives_an_upstream_failure(client, census, monkeypatch):
    client.get(CHANGES)
    census.fail = (500, {})
    monkeypatch.setattr(src, "_now", lambda: datetime(2012, 5, 12, 12, tzinfo=timezone(timedelta(hours=8))))
    response = client.get(HS4.format("8542"))
    assert response.status_code == 200 and "HTTP 500" in response.json()["source_errors"][0] and KEY not in response.text


def test_openapi_states_the_limits(client):
    text = client.get("/openapi.json").json()["paths"]["/api/us-trade/hs4/{hs4}"]["get"]["description"]
    for part in ("2010-03-11", "available_date", "vintage_date", "CENSUS_API_KEY", "not endorsed or certified", "原產地"):
        assert part in text
