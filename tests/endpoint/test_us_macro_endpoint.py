"""The three US yield / WTI routes: status codes and response models. The downloads are mocked."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app import icchain, main
from app import us_macro_source as src
from tests.source.us_macro_data import eia_days, h15_days, make_eia, make_h15

SERIES = "/api/us-macro/series/{}"
CHANGES = "/api/us-macro/changes"


@pytest.fixture
def files():
    return {src.H15_URL: make_h15(h15_days({"2026-12-21": 2.5, "2026-12-22": 2.6, "2026-12-25": None})),
            src.EIA_URL: make_eia(eia_days(_2020_04_20=-12.34, _2020_04_21=1.5))}


@pytest.fixture
def client(monkeypatch, files):
    async def nothing(*args, **kwargs):
        return None

    async def download(url):
        if isinstance(files[url], Exception):
            raise files[url]
        return files[url]

    monkeypatch.setattr(icchain, "ensure_loaded", nothing)
    monkeypatch.setattr(src, "_download", download)
    monkeypatch.setattr(src, "_now", lambda: datetime(2026, 12, 26, 12, tzinfo=timezone(timedelta(hours=8))))
    with TestClient(main.app) as c:
        yield c


def test_latest_value(client):
    body = client.get(SERIES.format("US10Y")).json()
    assert (body["as_of"], body["data_date"], body["value"]) == ("2026-12-26", "2026-12-22", 2.6)
    assert body["unit"] == "percent_per_year" and body["source_series_id"] == "RIFLGFCY10_N.B" and "H.15" in body["source"]
    assert body["items"] == [] and body["count"] == 0


def test_range_keeps_the_negative_price(client):
    body = client.get(SERIES.format("WTI"), params={"as_of": "2020-05-02", "start": "2020-04-20", "end": "2020-04-20"}).json()
    assert [(i["observation_date"], i["value"], i["available_date"]) for i in body["items"]] == [
        ("2020-04-20", -12.34, "2020-04-25")]
    assert body["data_date"] == "2020-04-21" and body["available_date"] <= body["as_of"]


def test_a_weekend_uses_the_last_public_value(client):
    body = client.get(SERIES.format("US2Y"), params={"as_of": "2026-12-25"}).json()
    assert body["data_date"] == "2026-12-21" and body["available_date"] == "2026-12-23"


@pytest.mark.parametrize("series, params, status, text", [
    ("US10Y", {"as_of": "1962-01-09"}, 400, "1962-01-10"), ("WTI", {"as_of": "1986-01-10"}, 400, "1986-01-11"),
    ("US10Y", {"as_of": "2026-12-27"}, 400, "today"), ("US10Y", {"as_of": "x"}, 422, ""),
    ("US10Y", {"start": "2026-12-02", "end": "2026-12-01"}, 400, "start"), ("DGS10", {}, 422, "US10Y")])
def test_bad_requests(client, series, params, status, text):
    response = client.get(SERIES.format(series), params=params)
    assert response.status_code == status and text in response.text


def test_changes(client):
    body = client.get(CHANGES).json()
    assert body["source_errors"] == [] and body["last_checked"] == {"h15": "2026-12-26", "eia": "2026-12-26"}
    assert {r["series_id"]: r["count"] for r in body["changes"]} == {"US2Y": 4, "US10Y": 4, "US30Y": 4, "WTI": 3}
    one = client.get(f"{CHANGES}/US10Y", params={"obtained_date": "2026-12-26"}).json()
    assert one["count"] == len(one["items"]) == 4 and one["items"][-1]["value"] is None
    assert {i["unit"] for i in one["items"]} == {"percent_per_year"}
    assert client.get(f"{CHANGES}/US10Y", params={"obtained_date": "2026-12-25"}).status_code == 404
    assert client.get(f"{CHANGES}/US10Y").status_code == 422


def test_upstream_failures(client, files):
    files[src.EIA_URL] = httpx.ConnectTimeout("slow")
    assert client.get(SERIES.format("WTI")).status_code == 503
    assert client.get(SERIES.format("US10Y")).status_code == 200
    assert len(client.get(CHANGES).json()["source_errors"]) == 1


def test_both_sources_down(client, files):
    files[src.EIA_URL] = files[src.H15_URL] = httpx.ConnectTimeout("slow")
    assert client.get(CHANGES).status_code == 503


def test_openapi_states_the_limits(client):
    text = client.get("/openapi.json").json()["paths"]["/api/us-macro/series/{series_id}"]["get"]["description"]
    for part in ("1962-01-10", "1986-01-11", "available_date", "負值", "FRED"):
        assert part in text
