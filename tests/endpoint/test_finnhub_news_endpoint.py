"""The Finnhub routes: status codes, response models, and that no request ever goes upstream. Made-up news."""
import asyncio
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import finnhub_client, finnhub_news_source as src, icchain, main
from tests.source.finnhub_data import SCOPE, Upstream, article

NEWS, UPDATES = "/api/us-news/finnhub/companies/{}", "/api/us-news/finnhub/updates"


@pytest.fixture
def client(monkeypatch):
    async def nothing(*args, **kwargs):
        return None
    up = Upstream([article(1, "2026-12-10T12:00:00"), article(2, "2026-12-10T13:00:00", headline="Stocks fall", source="CNBC")])
    monkeypatch.setattr(icchain, "ensure_loaded", nothing)
    monkeypatch.setattr(src, "scope", lambda: SCOPE)
    monkeypatch.setattr(src, "_now", lambda: datetime(2026, 12, 26, 4, tzinfo=timezone.utc))
    monkeypatch.setattr(finnhub_client, "fetch_json", up.fetch_json)
    asyncio.run(src.download("EXA", date(2026, 12, 8), date(2026, 12, 11)))

    async def forbidden(*args, **kwargs):
        raise AssertionError("the API must not call Finnhub")
    monkeypatch.setattr(finnhub_client, "fetch_json", forbidden)
    with TestClient(main.app) as c:
        yield c


def test_news_of_a_day(client):
    body = client.get(NEWS.format("exa"), params={"as_of": "2026-12-10"}).json()
    assert (body["symbol"], body["data_date"], body["total"], body["count"], body["is_cut_off"]) == ("EXA", "2026-12-10", 1, 1, False)
    item = body["items"][0]
    assert item["available_at"] == "2026-12-10T20:00:00" and item["mention"] == "headline" and item["is_backfilled"]
    late = client.get(NEWS.format("EXA"), params={"as_of": "2026-12-11"}).json()["items"]
    assert [(i["article_id"], i["clock_basis"], i["available_at"]) for i in late] == [(2, "us_eastern", "2026-12-11T02:00:00")]


@pytest.mark.parametrize("symbol, params, status", [
    ("EXA", {"as_of": "2026-12-09"}, 404), ("NOPE", {"as_of": "2026-12-10"}, 404), ("EXA", {"as_of": "2026-12-27"}, 400),
    ("EXA", {"as_of": "2026-12-20"}, 503), ("EXB", {"as_of": "2026-12-10"}, 503), ("EXA", {"as_of": "2026-12-10", "mention": "x"}, 422)])
def test_status_codes(client, symbol, params, status):
    assert client.get(NEWS.format(symbol), params=params).status_code == status


def test_updates(client):
    body = client.get(UPDATES).json()
    assert body["updates"] == [{"symbol": "EXA", "news_month": "2026-12-01", "obtained_date": "2026-12-26"}]
    assert body["not_downloaded"] == ["EXB"]
    one = client.get(f"{UPDATES}/EXA", params={"news_month": "2026-12-01", "obtained_date": "2026-12-26"}).json()
    assert one["count"] == 2 and len(one["days"]) == 4 and "Finnhub" in one["source"]
    assert client.get(f"{UPDATES}/EXA", params={"news_month": "2026-11-01", "obtained_date": "2026-12-26"}).status_code == 404


def test_an_empty_store_lists_nothing(client):
    src.purge()
    assert client.get(UPDATES).json()["updates"] == []
    assert client.get(f"{UPDATES}/EXA", params={"news_month": "2026-12-01", "obtained_date": "2026-12-26"}).status_code == 503
