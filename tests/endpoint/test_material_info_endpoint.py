"""/api/company/{stock_id}/material-information, /api/market-material-information and /coverage — status codes, models.

The archive is real (a temporary directory filled from the OpenAPI fixtures); no upstream is reachable."""
import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import icchain, main
from app import material_info_source as src
from app import mops_material_info_source as mops
from app.sources import UpstreamFetchError

COMPANY = "/api/company/{}/material-information"
MARKET = "/api/market-material-information"
FIXTURES = Path(__file__).resolve().parents[1] / "source" / "fixtures" / "material_info"
FILES = {"sii": "twse_t187ap04_L_20261222_cut.json", "otc": "tpex_t187ap04_O_20261222_cut.json"}
NOW = datetime(2026, 12, 23, 8, 0, tzinfo=src.TAIPEI)


def _rows(market):
    return json.loads((FIXTURES / FILES[market]).read_text(encoding="utf-8"))


@pytest.fixture
def client(monkeypatch, tmp_path):
    async def no_load(*args, **kwargs):
        return None

    async def no_mops(day):
        raise AssertionError("MOPS must not be called")

    monkeypatch.setattr(icchain, "ensure_loaded", no_load)
    monkeypatch.setattr(src, "now_taipei", lambda: NOW)
    monkeypatch.setattr(mops, "_post_day", no_mops)
    monkeypatch.delenv(mops.ENABLE_ENV, raising=False)
    monkeypatch.setenv(src.ARCHIVE_ENV, str(tmp_path))
    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def filled(client):
    for market in FILES:
        src.store(market, _rows(market), NOW)
    return client


def test_company_day(filled):
    response = filled.get(COMPANY.format("2327"), params={"as_of": "2026-12-22"})
    assert response.status_code == 200
    body = response.json()
    assert body["found"] and body["count"] == 1 and body["as_of"] == body["data_date"] == "2026-12-22"
    assert "OpenAPI" in body["source"]
    item = body["items"][0]
    assert item["announced_at"] == "2026-12-22T06:20:14+08:00" and item["fetched_at"] == "2026-12-23T08:00:00+08:00"
    assert item["event_date"] == "2026-12-20" and item["session"] == "before_open"


def test_none_not_collected_and_failure_are_three_answers(filled, monkeypatch):
    none = filled.get(COMPANY.format("9999"), params={"as_of": "2026-12-22"})
    assert none.status_code == 404 and "2026-12-22" in none.json()["detail"]
    for path, params in ((COMPANY.format("9999"), {"as_of": "2024-11-12"}), (MARKET, {"date": "2024-11-12", "market": "sii"})):
        absent = filled.get(path, params=params)
        assert absent.status_code == 409
        detail = absent.json()["detail"]
        assert (detail["code"], detail["reason"]) == ("not_collected", "before_start") and "沒有收錄" in detail["message"]

    async def failing(day):
        raise UpstreamFetchError("blocked")

    monkeypatch.setenv(mops.ENABLE_ENV, "1")
    monkeypatch.setattr(mops, "load_day", failing)
    assert filled.get(COMPANY.format("9999"), params={"as_of": "2024-11-12"}).status_code == 502


def test_one_missing_market_is_not_a_404(client):
    src.store("sii", _rows("sii"), NOW)
    response = client.get(COMPANY.format("9999"), params={"as_of": "2026-12-22"})
    assert response.status_code == 409 and response.json()["detail"]["markets"] == ["otc"]


def test_market_day_and_snapshot(filled):
    body = filled.get(MARKET, params={"market": "otc", "date": "2026-12-22"}).json()
    assert body["count"] == len(body["items"]) == len(_rows("otc")) and {i["market"] for i in body["items"]} == {"otc"}
    assert filled.get(MARKET, params={"market": "otc", "date": "2026-12-22", "snapshot_no": 1}).json()["count"] == body["count"]
    assert filled.get(MARKET, params={"market": "otc", "date": "2026-12-22", "snapshot_no": 2}).status_code == 409


def test_coverage(client):
    empty = client.get(MARKET + "/coverage").json()
    assert empty["start_date"] is None and empty["snapshots"] == [] and len(empty["markets"]) == 2
    src.store("sii", _rows("sii"), NOW)
    body = client.get(MARKET + "/coverage").json()
    assert body["start_date"] == body["expected_through"] == "2026-12-22"
    assert [m["pending_dates"] for m in body["markets"]] == [[], ["2026-12-22"]]
    assert body["snapshots"] == [{"market": "sii", "spoke_date": "2026-12-22", "snapshot_no": 1,
                                  "published_date": "2026-12-23", "fetched_at": "2026-12-23T08:00:00+08:00",
                                  "count": len(_rows("sii"))}]


def test_invalid_parameters(client):
    assert client.get(COMPANY.format("2330"), params={"as_of": "2026-12-24"}).status_code == 400     # future
    assert client.get(COMPANY.format("2330")).status_code == 422
    assert client.get(MARKET, params={"date": "2026-12-22"}).status_code == 422                      # market is required
    assert client.get(MARKET, params={"date": "2026-12-22", "market": "rotc"}).status_code == 422


def test_openapi_documents_not_collected(client):
    spec = client.get("/openapi.json").json()
    for path in ("/api/company/{stock_id}/material-information", MARKET):
        assert "409" in spec["paths"][path]["get"]["responses"]
    assert {"announced_at", "fetched_at", "event_date", "announcement_id"} <= set(
        spec["components"]["schemas"]["MaterialInfoItem"]["properties"])
