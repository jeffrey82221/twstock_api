"""The SEC routes: status codes, response models, and errors that name the missing setting but no address."""
import copy
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import icchain, main, sec_client
from app import sec_edgar_source as src
from tests.source import sec_data as d

COMPANY = "/api/sec/companies/{}/{}"
UPDATES = "/api/sec/updates"


@pytest.fixture
def answers():
    return {"submissions": d.submissions(d.FILINGS), "facts": d.company_facts(Revenues=copy.deepcopy(d.REVENUE))}


@pytest.fixture
def client(monkeypatch, answers):
    async def nothing(*args, **kwargs):
        return None

    async def fetch_json(url, **kwargs):
        if url == src.TICKERS_URL:
            return {"fields": ["cik", "name", "ticker", "exchange"], "data": [[1, "Example", "EXDV", "Nasdaq"]]}
        answer = answers["facts" if url.startswith(src.FACTS_URL) else "submissions"]
        if isinstance(answer, Exception):
            raise answer
        return copy.deepcopy(answer)

    monkeypatch.setattr(icchain, "ensure_loaded", nothing)
    monkeypatch.setattr(sec_client, "fetch_json", fetch_json)
    monkeypatch.setattr(src, "_now", lambda: datetime(2026, 12, 26, 12, tzinfo=timezone(timedelta(hours=8))))
    monkeypatch.setattr(src, "scope", lambda: {1: src.ScopeCompany(1, "EXDV", "Example", "test", "")})
    monkeypatch.setattr(src, "index_companies", lambda: (
        src.IndexCompany("EXDV", 1, "Example", "2019-01-01", None, "ticker_and_name", "Example Devices Inc"),
        src.IndexCompany("BANK", None, "Example Bank", "2019-01-01", "2020-01-02", "not_at_sec", "x")))
    src.companies.cache_clear()
    with TestClient(main.app) as c:
        yield c


def test_financials(client):
    body = client.get(COMPANY.format("exdv", "financials"), params={"as_of": "2026-02-26", "metric": "revenue", "period_type": "quarter"}).json()
    assert body["company"]["cik"] == 1 and body["company"]["profile_obtained_date"] == "2026-12-26"
    assert body["company"]["former_names"] == [{"name": "Old Example", "from": "2001-01-01", "to": "2005-01-01"}]
    newest = body["items"][0]
    assert (newest["value"], newest["is_derived"], newest["concept"], newest["unit"]) == (210, True, "us-gaap:Revenues", "USD")
    assert all(i["available_date"] <= body["as_of"] for i in body["items"]) and body["count"] == 4


def test_filings(client):
    body = client.get(COMPANY.format("1", "filings"), params=[("form", "10-Q"), ("form", "10-K"), ("limit", 2)]).json()
    assert (body["total"], body["count"]) == (5, 2) and body["items"][0]["form"] == "10-Q"
    body = client.get(COMPANY.format("1", "filings"), params={"item": "1.01"}).json()
    assert body["items"][0]["items"] == ["1.01", "9.01"] and body["items"][0]["available_basis"] == "dissemination"


@pytest.mark.parametrize("company, kind, params, status", [
    ("NOPE", "financials", {}, 404), ("EXDV", "financials", {"as_of": "2025-05-28"}, 404),
    ("EXDV", "financials", {"as_of": "2026-12-27"}, 400), ("EXDV", "filings", {"as_of": "1992-12-31"}, 400),
    ("EXDV", "financials", {"metric": "ebitda"}, 422), ("EXDV", "filings", {"item": "x"}, 422), ("EXDV", "filings", {"as_of": "x"}, 422)])
def test_bad_requests(client, company, kind, params, status):
    assert client.get(COMPANY.format(company, kind), params=params).status_code == status


def test_updates(client):
    assert client.get(UPDATES).json() == {"count": 0, "updates": [], "companies_in_scope": 1, "not_downloaded": ["EXDV"]}
    assert client.get(f"{UPDATES}/1/filings", params={"obtained_date": "2026-12-26"}).status_code == 404
    client.get(COMPANY.format("EXDV", "filings"))
    assert client.get(UPDATES).json()["updates"] == [{"cik": 1, "obtained_date": "2026-12-26"}]
    counts = {k: client.get(f"{UPDATES}/1/{k}", params={"obtained_date": "2026-12-26"}).json() for k in ("profile", "filings", "financials")}
    assert {k: v["count"] for k, v in counts.items()} == {"profile": 1, "filings": 6, "financials": 8}
    assert counts["profile"]["items"][0]["scope_ticker"] == "EXDV"
    assert {i["obtained_date"] for k in ("filings", "financials") for i in counts[k]["items"]} == {"2026-12-26"}
    assert client.get(f"{UPDATES}/1/filings", params={"obtained_date": "2026-12-25"}).status_code == 404


def test_index_companies(client):
    client.get(COMPANY.format("EXDV", "filings"))
    body = client.get("/api/sec/index-companies").json()
    assert [(i["symbol"], i["cik"], i["first_filing_date"], i["last_filing_date"]) for i in body["items"]] == [
        ("EXDV", 1, "2025-05-28", "2026-05-20"), ("BANK", None, None, None)]
    assert client.get("/api/sec/index-companies", params={"version": body["version"]}).json() == body
    assert client.get("/api/sec/index-companies", params={"version": "old"}).status_code == 404
    missing = client.get(f"{UPDATES}/1/financials", params={"obtained_date": "2026-12-26"}).json()["missing"]
    assert {(m["metric"], m["reason"], m["report_count"]) for m in missing} == {(m, "not_tagged", 5) for m in src.ITEMS}


def test_an_upstream_failure_is_503(client, answers):
    answers["facts"] = {"unexpected": 1}
    response = client.get(COMPANY.format("EXDV", "financials"))
    assert response.status_code == 503 and "unexpected data" in response.text


def test_without_a_contact_only_the_sec_routes_fail(monkeypatch):
    async def nothing(*args, **kwargs):
        return None
    monkeypatch.setattr(icchain, "ensure_loaded", nothing)
    with TestClient(main.app) as c:
        response = c.get(COMPANY.format("NVDA", "financials"))
        assert response.status_code == 503 and "SEC_USER_AGENT is not set" in response.text and "@" not in response.text
        assert c.get("/api/health").status_code == 200 and c.get(UPDATES).status_code == 200


def test_openapi_states_the_limits(client):
    paths = client.get("/openapi.json").json()["paths"]
    text = paths["/api/sec/companies/{company}/financials"]["get"]["description"]
    for part in ("只有現值", "available_date", "is_derived", "SEC_USER_AGENT", "2009"):
        assert part in text
