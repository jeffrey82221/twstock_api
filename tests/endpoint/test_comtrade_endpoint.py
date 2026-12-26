"""The three UN Comtrade routes: status codes and response models, on a store filled from a made-up upstream."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import comtrade_source as src
from app import icchain, main
from tests.source.comtrade_data import KEY, small_world

TRADE, CHANGES = "/api/comtrade/trade", "/api/comtrade/changes"


@pytest.fixture
def empty(monkeypatch):
    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(icchain, "ensure_loaded", nothing)
    monkeypatch.setattr(src, "_now", lambda: datetime(2026, 12, 26, 12, tzinfo=timezone(timedelta(hours=8))))
    with TestClient(main.app) as client:
        yield client


@pytest.fixture
def client(empty, monkeypatch):
    with monkeypatch.context() as patch:                 # upstream and the key exist only while downloading
        patch.setattr(src.httpx, "get", small_world().get)
        patch.setenv(src.KEY_NAME, KEY)
        for frequency in "AM":
            src.download(src.make_plan(frequency))
    monkeypatch.setattr(src, "_get", None)
    return empty


def test_series(client):
    body = client.get(TRADE, params={"reporter": "USA", "start": "202401"}).json()
    assert (body["reporter_code"], body["partner_code"], body["commodity"], body["flow"]) == (842, 490, "8542", "M")
    assert (body["data_period"], body["value_usd"], body["available_date"]) == ("202402", 200.0, "2024-04-12")
    assert body["source"] == "Source: UN Comtrade" and body["unit"] == "USD" and body["last_checked"] == "2026-12-26"
    assert [i["period"] for i in body["items"]] == ["202401", "202402"] and body["count"] == 2


def test_as_of_hides_what_was_not_out(client):
    body = client.get(TRADE, params={"reporter": "842", "as_of": "2024-03-31", "start": "202401", "end": "202403"}).json()
    assert [(i["period"], i["status"], i["value_usd"]) for i in body["items"]] == [
        ("202401", "reported", 100.0), ("202402", "not_reported", None), ("202403", "not_reported", None)]
    assert body["available_date"] <= body["as_of"]


def test_nothing_out_yet_is_404(client):
    assert client.get(TRADE, params={"reporter": "USA", "as_of": "2024-03-10"}).status_code == 404


@pytest.mark.parametrize("params, status, text", [
    ({"as_of": "2010-07-16"}, 400, "2010-07-17"), ({"as_of": "2026-12-27"}, 400, "today"), ({"as_of": "x"}, 422, ""),
    ({"frequency": "A", "as_of": "2002-09-01"}, 400, "2002-09-02"), ({"start": "2024"}, 400, "YYYYMM"),
    ({"start": "202413"}, 400, "YYYYMM"), ({"start": "200912"}, 400, "201001"), ({"start": "202402", "end": "202401"}, 400, "start"),
    ({"commodity": "0101"}, 422, "8542"), ({"flow": "Z"}, 422, ""), ({"reporter": "NOPE"}, 400, "unknown country"),
    ({"reporter": "CAN", "partner": "MEX"}, 400, "not collected")])
def test_bad_requests(client, params, status, text):
    response = client.get(TRADE, params={"reporter": "USA", **params})
    assert response.status_code == status and text in response.text


def test_reporter_is_required(client):
    assert client.get(TRADE).status_code == 422


def test_changes(client):
    body = client.get(CHANGES).json()
    assert body["changes"] == [{"frequency": f, "period": p, "obtained_date": "2026-12-26"}
                               for f, p in (("A", "2023"), ("M", "202401"), ("M", "202402"))]
    one = client.get(f"{CHANGES}/M/202402", params={"obtained_date": "2026-12-26"}).json()
    assert {d["status"] for d in one["datasets"]} == {"released", "not_reported"}
    missing = [i for i in one["items"] if i["status"] == "not_listed"]
    assert missing and all("value_usd" not in i for i in missing)       # null fields are left out
    assert client.get(f"{CHANGES}/M/202402", params={"obtained_date": "2026-12-25"}).status_code == 404
    assert client.get(f"{CHANGES}/M/2024", params={"obtained_date": "2026-12-26"}).status_code == 400
    assert client.get(f"{CHANGES}/M/202402").status_code == 422


def test_an_empty_store_is_503_and_other_routes_work(empty):
    for path in (f"{TRADE}?reporter=USA", CHANGES, f"{CHANGES}/M/202401?obtained_date=2026-12-26"):
        response = empty.get(path)
        assert response.status_code == 503 and "comtrade_fetch.py" in response.text and "COMTRADE_API_KEY" in response.text
    assert empty.get("/api/health").status_code == 200


def test_openapi_states_the_limits(client):
    text = client.get("/openapi.json").json()["paths"][TRADE]["get"]["description"]
    for part in ("Source: UN Comtrade", "對外散布", "2010-07-17", "2002-09-02", "490", "not_listed", "RX"):
        assert part in text
