"""The three 登記工廠名錄 routes: status codes and response models. The download and the company list are mocked."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import factory_registry_source as src
from app import icchain, main, sources
from app.errors import UpstreamFetchError
from tests.source.factory_registry_data import LISTED, PERSON, make_zip

COMPANY = "/api/company/{}/factories"
SNAPSHOTS = "/api/factory-registry/snapshots"
MARKET = "/api/factory-registry/listed-factories"
TODAY = date(2026, 12, 25)


@pytest.fixture
def client(monkeypatch):
    async def nothing(*args, **kwargs):
        return None

    async def listed():
        return LISTED

    async def download():
        return make_zip()

    monkeypatch.setattr(icchain, "ensure_loaded", nothing)
    monkeypatch.setattr(sources, "load_basic_table", listed)
    monkeypatch.setattr(src, "_download", download)
    monkeypatch.setattr(src, "taipei_today", lambda: TODAY)
    monkeypatch.setattr(src, "MIN_ROWS", 1)
    monkeypatch.setattr(src, "MIN_MATCHED_COMPANIES", 1)
    with TestClient(main.app) as c:
        yield c


def test_company_factories(client):
    response = client.get(COMPANY.format("0001"))
    body = response.json()
    assert response.status_code == 200 and body["found"] and body["count"] == len(body["items"]) == 2
    assert body["as_of"] == body["available_date"] == "2026-12-25" and body["data_month"] == "2026-11"
    assert body["items"][0]["factory_id"] == "99000001" and body["items"][0]["status"] == "生產中"
    assert body["items"][0]["products"] == [{"code": "220", "name": "塑膠製品"}]
    assert "6569" in body["source"] and PERSON not in response.text


def test_no_factory_is_200_with_a_reason(client):
    body = client.get(COMPANY.format("0002")).json()
    assert body["found"] is False and body["reason"] == "no_registered_factory" and body["items"] == []


@pytest.mark.parametrize("stock_id, params, status, text", [
    ("9999", {}, 404, "not a listed company"),
    ("0001", {"as_of": "2024-01-01"}, 404, "no history"),
    ("0001", {"as_of": "2026-12-26"}, 400, "<= today"),
    ("0001", {"as_of": "x"}, 422, "")])
def test_other_answers(client, stock_id, params, status, text):
    client.get(SNAPSHOTS)
    response = client.get(COMPANY.format(stock_id), params=params)
    assert response.status_code == status and text in response.text


def test_failed_download_is_503(client, monkeypatch):
    async def blocked():
        return b"<html>Access Blocked</html>"

    monkeypatch.setattr(src, "_download", blocked)
    for url in (COMPANY.format("0002"), SNAPSHOTS):
        response = client.get(url)
        assert response.status_code == 503 and "not a complete ZIP" in response.json()["detail"]

    async def list_failed():
        raise UpstreamFetchError("TPEx listed-company list failed")

    async def download():
        return make_zip()

    monkeypatch.setattr(src, "_download", download)
    monkeypatch.setattr(sources, "load_basic_table", list_failed)
    assert client.get(COMPANY.format("0002")).status_code == 503


def test_snapshot_list_and_market_snapshot(client):
    listing = client.get(SNAPSHOTS).json()
    assert listing["last_checked"] == "2026-12-25"
    [info] = listing["snapshots"]
    assert info["registry_rows"] == 5 and info["factory_count"] == 2 and info["company_count"] == 3
    response = client.get(MARKET, params={"available_date": info["available_date"]})
    body = response.json()
    assert {c["stock_id"]: c["factory_count"] for c in body["companies"]} == {"0001": 2, "0002": 0, "9001": None}
    assert {f["data_month"] for f in body["factories"]} == {"2026-11"}
    assert body["factory_count"] == len(body["factories"]) == 2 and PERSON not in response.text
    assert client.get(MARKET, params={"available_date": "2026-12-24"}).status_code == 404
    assert client.get(MARKET).status_code == 422


def test_openapi_has_no_person_field(client):
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    assert set(schemas["FactoryItem"]["properties"]) == {"stock_id", *src.COLUMNS.values()}
