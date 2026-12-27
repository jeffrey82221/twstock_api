"""The SEC annual report routes. Invented data; nothing is sent."""
import pytest
from fastapi.testclient import TestClient

from app import icchain, main
from tests.source.test_sec_annual import AMENDED, ORIGINAL, read_all, site  # noqa: F401  (a fixture)

UPDATES, COMPANY = "/api/sec/annual-updates", "/api/sec/companies/EXDV"
DAY = {"obtained_date": "2026-12-26"}


@pytest.fixture
def client(monkeypatch, site):  # noqa: F811
    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(icchain, "ensure_loaded", nothing)
    with TestClient(main.app) as c:
        yield c


def test_nothing_read_yet_is_404_not_an_empty_list(client):
    assert client.get(f"{COMPANY}/subsidiaries").status_code == client.get(f"{COMPANY}/business").status_code == 404
    assert client.get(UPDATES).json()["no_10k"] == ["FRGN"]


def test_reports(client):
    read_all()
    body = client.get(f"{COMPANY}/business", params={"as_of": "2026-12-26"}).json()
    assert body["report"]["accession_number"] == ORIGINAL and body["report"]["text"].endswith("The end.")
    assert [a["status"] for a in body["amendments"]] == ["not_found"]
    body = client.get(f"{COMPANY}/subsidiaries", params={"country": "taiwan"}).json()["report"]
    assert body["count"] == 2 and [i["name"] for i in body["items"]] == ["Exampledev Taiwan Ltd."]
    assert client.get(f"{COMPANY}/subsidiaries", params={"accession_number": AMENDED}).json()["report"]["status"] == "no_exhibit"
    assert client.get(f"{COMPANY}/business", params={"accession_number": "x"}).status_code == 422
    assert client.get(f"{COMPANY}/business", params={"as_of": "1998-03-01"}).status_code == 404


def test_updates(client):
    read_all()
    assert client.get(UPDATES).json()["updates"] == [{"cik": 1, **DAY}]
    assert client.get(f"{UPDATES}/1/business", params=DAY).json()["count"] == 3
    assert [i["count"] for i in client.get(f"{UPDATES}/1/subsidiaries", params=DAY).json()["items"]] == [1, 2, 0]
    assert client.get(f"{UPDATES}/1/business", params={"obtained_date": "2026-12-25"}).status_code == 404
