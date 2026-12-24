"""GET /api/company/{stock_id}/material-information and /api/market-material-information — status codes and models.

`load_day` (the source boundary) is mocked; the routes run through FastAPI's TestClient."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import icchain, main
from app import mops_material_info_source as src
from app.sources import UpstreamFetchError

COMPANY = "/api/company/{}/material-information"
MARKET = "/api/market-material-information"
TODAY = date(2026, 12, 24)


def _item(stock_id, clock, subject, **extra):
    return {"stock_id": stock_id, "company_name": "X", "market": "sii", "market_name": "上市",
            "spoke_date": "2024-11-12", "spoke_time": clock, "announced_at": f"2024-11-12T{clock}+08:00",
            "session": src.session_of(clock), "seq_no": 1, "subject": subject,
            "correction_type": src.correction_type(subject), "clause": 51, "event_date": "2024-11-11",
            "description": "1.事實發生日:113/11/11\n2.其他:無", **extra}


DAYS = {
    date(2024, 11, 12): [_item("2317", "08:00:00", "原公告"), _item("2330", "18:08:52", "台積公司董事會決議"),
                         _item("2317", "19:00:00", "(更正)原公告", event_date=None, clause=None)],
    date(1993, 1, 3): [],
    TODAY: [_item("2882", "10:00:00", "盤中公告")],
}


@pytest.fixture
def client(monkeypatch):
    async def no_load(*args, **kwargs):
        return None

    async def fake_day(day):
        if day not in DAYS:
            raise UpstreamFetchError("MOPS t05st02: blocked")
        return DAYS[day], day < TODAY

    monkeypatch.setattr(icchain, "ensure_loaded", no_load)
    monkeypatch.setattr(src, "taipei_today", lambda: TODAY)
    monkeypatch.setattr(src, "load_day", fake_day)
    with TestClient(main.app) as c:
        yield c


def test_company_day(client):
    response = client.get(COMPANY.format("2330"), params={"as_of": "2024-11-12"})
    assert response.status_code == 200
    body = response.json()
    assert body["found"] and body["is_complete"] and body["count"] == 1
    assert body["as_of"] == body["data_date"] == "2024-11-12"
    assert "t05st02" in body["source"]
    item = body["items"][0]
    assert item["announced_at"] == "2024-11-12T18:08:52+08:00"
    assert item["session"] == "after_close"
    assert item["event_date"] == "2024-11-11"


def test_correction_does_not_replace_the_original(client):
    items = client.get(COMPANY.format("2317"), params={"as_of": "2024-11-12"}).json()["items"]
    assert [(i["spoke_time"], i["correction_type"]) for i in items] == [("08:00:00", None), ("19:00:00", "更正")]
    assert items[1]["event_date"] is None and items[1]["clause"] is None


@pytest.mark.parametrize("stock_id, as_of", [("1101", "2024-11-12"), ("9999", "2024-11-12"), ("2330", "1993-01-03")])
def test_no_announcement_is_404(client, stock_id, as_of):
    response = client.get(COMPANY.format(stock_id), params={"as_of": as_of})
    assert response.status_code == 404
    assert as_of in response.json()["detail"]


def test_as_of_defaults_to_today_in_taipei(client):
    body = client.get(COMPANY.format("2882")).json()
    assert body["as_of"] == "2026-12-24" and body["is_complete"] is False


def test_market_day_and_empty_market_day(client):
    body = client.get(MARKET, params={"date": "2024-11-12"}).json()
    assert body["count"] == len(body["items"]) == 3 and body["is_complete"]
    empty = client.get(MARKET, params={"date": "1993-01-03"})
    assert empty.status_code == 200                      # an empty day is data, not an error
    assert empty.json()["found"] is False and empty.json()["items"] == [] and empty.json()["data_date"] is None


@pytest.mark.parametrize("path, name", [(COMPANY.format("2330"), "as_of"), (MARKET, "date")])
def test_dates_outside_range_invalid_and_upstream_failure(client, path, name):
    assert client.get(path, params={name: "1990-01-01"}).status_code == 400
    assert client.get(path, params={name: "2026-12-25"}).status_code == 400
    assert client.get(path, params={name: "2024-13-01"}).status_code == 422
    failed = client.get(path, params={name: "2024-11-13"})
    assert failed.status_code == 502 and "MOPS" in failed.json()["detail"]


def test_market_requires_a_date(client):
    assert client.get(MARKET).status_code == 422


def test_openapi_documents_the_floor_and_fields(client):
    spec = client.get("/openapi.json").json()
    for path in ("/api/company/{stock_id}/material-information", MARKET):
        assert src.MIN_DATE.isoformat() in spec["paths"][path]["get"]["description"]
    assert {"announced_at", "event_date", "session", "clause"} <= set(
        spec["components"]["schemas"]["MaterialInfoItem"]["properties"])
