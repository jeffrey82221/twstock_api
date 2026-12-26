"""The SEC text routes: search, names, mentions and stored updates. Invented data; nothing is sent."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from app import icchain, main, sec_edgar_source as edgar, sec_filing_text as text, sec_text_search
from app.errors import UpstreamFetchError
from tests.source.test_sec_filing_text import ANNUAL, EVENT, scan, upstream  # noqa: F401  (a fixture)

SEARCH, MENTIONS, UPDATES = "/api/sec/search", "/api/sec/tw-mentions", "/api/sec/text-updates"


@pytest.fixture
def client(monkeypatch, upstream):  # noqa: F811
    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(icchain, "ensure_loaded", nothing)
    with TestClient(main.app) as c:
        yield c


def reply(monkeypatch, result):
    calls = []

    async def search(q, start, end, forms, cik, limit):
        calls.append((q, start.isoformat(), end.isoformat(), forms, cik, limit))
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(sec_text_search, "search", search)
    return calls


NOTHING = {"total": 0, "total_is_lower_bound": False, "count": 0, "is_truncated": False, "items": []}


def test_search_only_asks_for_what_was_public_on_as_of(client, monkeypatch):
    calls = reply(monkeypatch, NOTHING)
    body = client.get(SEARCH, params={"q": '"design win"', "as_of": "2026-06-10", "form": "8-K", "company": "EXDV"}).json()
    assert (body["total"], body["start"], body["end"]) == (0, "2025-06-09", "2026-06-09")
    # A later `end` cannot reach past as_of.
    client.get(SEARCH, params={"q": "xx", "as_of": "2026-06-10", "start": "2026-01-01", "end": "2026-12-01"})
    assert calls == [('"design win"', "2025-06-09", "2026-06-09", ["8-K"], 1, 20), ("xx", "2026-01-01", "2026-06-09", [], None, 20)]


@pytest.mark.parametrize("params, status", [
    ({"q": "x"}, 422), ({"q": "xx", "start": "2000-12-31"}, 400), ({"q": "xx", "start": "2026-12-26"}, 400),
    ({"q": "xx", "limit": 501}, 422), ({"q": "xx", "as_of": "2027-01-01"}, 400)])
def test_bad_searches(client, monkeypatch, params, status):
    reply(monkeypatch, NOTHING)
    assert client.get(SEARCH, params=params).status_code == status


def test_a_failed_search_is_503_and_a_refused_text_400(client, monkeypatch):
    reply(monkeypatch, UpstreamFetchError("SEC: HTTP 500"))
    assert client.get(SEARCH, params={"q": "xx"}).status_code == 503
    reply(monkeypatch, sec_text_search.BadQuery("no"))
    assert client.get(SEARCH, params={"q": "\\\\"}).status_code == 400


def test_names(client):
    body = client.get("/api/sec/tw-aliases", params={"stock_id": "9901"}).json()
    assert {(i["alias"], i["kind"], i["source"]) for i in body["items"]} == {
        ("EXAMPLETEK", "legal", "trade_registry"), ("Exampletek", "short", "review")}


def test_mentions_and_updates(client, upstream):  # noqa: F811
    assert client.get(MENTIONS).status_code == 404                       # not searched yet: not an empty answer
    assert client.get(UPDATES).json()["not_searched"] == ["EXDV", "SELF"]
    scan(upstream)
    body = client.get(MENTIONS, params={"stock_id": "9901", "relation": "supplier", "company": "exdv"}).json()
    assert body["total"] == 1 and body["items"][0]["accession_number"] == ANNUAL
    assert body["items"][0]["ticker"] == "EXDV"
    assert client.get(MENTIONS, params={"stock_id": "9901", "as_of": "2026-02-25"}).json()["total"] == 0
    assert client.get(MENTIONS, params={"relation": "friend"}).status_code == 422
    day = {"obtained_date": "2026-12-26"}
    assert client.get(UPDATES).json()["updates"] == [{"cik": 1, **day}]
    assert client.get(f"{UPDATES}/1/mentions", params=day).json()["count"] == 4
    assert {i["accession_number"]: i["companies_named"] for i in client.get(f"{UPDATES}/1/scans", params=day).json()["items"]} == {ANNUAL: 3, EVENT: 0}
    filing = text.plan_agreements()[0][1]
    text.store_agreements(1, {EVENT: asyncio.run(text.fetch_agreement(filing))}, edgar.taipei_today())
    assert client.get(f"{UPDATES}/1/agreements", params=day).json()["items"][0]["agreement_type"] == "supply"
    assert client.get(f"{UPDATES}/1/scans", params={"obtained_date": "2026-12-25"}).status_code == 404
