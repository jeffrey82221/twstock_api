"""The US listed routes: status codes and response models, on an invented store. They never send a request."""
import pytest
from fastapi.testclient import TestClient

from app import icchain, main, sec_client, us_listed_source as src
from tests.us_listed_data import GONE, NEXT, at, fill_store

ROOT = "/api/us-listed"


@pytest.fixture
def client(monkeypatch):
    async def nothing(*args, **kwargs):
        return None

    async def refuse(*args, **kwargs):
        raise AssertionError("the API must not ask the SEC")

    monkeypatch.setattr(icchain, "ensure_loaded", nothing)
    monkeypatch.setattr(sec_client, "fetch", refuse)
    monkeypatch.setattr(src, "taipei_now", lambda: at("2026-03-08"))
    with TestClient(main.app) as c:
        yield c


def test_empty_store(client):
    assert client.get(f"{ROOT}/checks").json()["count"] == 0
    assert client.get(f"{ROOT}/securities").status_code == 404 and "none has been obtained" in client.get(f"{ROOT}/securities").text


def test_list_and_ticker(client, monkeypatch):
    fill_store(monkeypatch)
    whole = client.get(f"{ROOT}/securities").json()
    assert (whole["count"], whole["available_date"], whole["as_of"], whole["days_old"]) == (10, "2026-03-06", "2026-03-08", 2)
    assert client.get(f"{ROOT}/securities", params={"exchange": "nyse"}).json()["count"] == 3
    assert client.get(f"{ROOT}/securities", params={"as_of": "2026-03-02", "exchange": "none"}).json()["items"][0]["ticker"] == "QGNX"
    for day, cik in (("2026-03-05", GONE), ("2026-03-06", NEXT)):
        assert client.get(f"{ROOT}/securities/QGON", params={"as_of": day}).json()["items"][0]["cik"] == cik
    missing = client.get(f"{ROOT}/securities/QNOT")
    assert missing.status_code == 200 and missing.json()["reason"] == "never_in_list"


@pytest.mark.parametrize("path, params, status", [
    ("/securities", {"as_of": "2026-03-01"}, 404), ("/securities/QALF", {"as_of": "2026-03-01"}, 404),
    ("/securities", {"as_of": "2026-03-09"}, 400), ("/securities/QALF", {"as_of": "x"}, 422),
    ("/checks/2026-03-04", {}, 404), ("/checks/x", {}, 422)])
def test_refusals(client, monkeypatch, path, params, status):
    fill_store(monkeypatch)
    assert client.get(ROOT + path, params=params).status_code == status


def test_checks(client, monkeypatch):
    fill_store(monkeypatch)
    checks = client.get(f"{ROOT}/checks").json()["checks"]
    assert [(c["obtained_date"], c["missed_days"], c["is_new_list"]) for c in checks] == \
        [("2026-03-02", 0, True), ("2026-03-03", 0, False), ("2026-03-06", 2, True)]
    one = client.get(f"{ROOT}/checks/2026-03-06").json()
    assert one["change_count"] == len(one["changes"]) == 9 and (one["added_count"], one["changed_count"], one["removed_count"]) == (4, 2, 3)
