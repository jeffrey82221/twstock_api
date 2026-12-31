"""/api/us-history/... over an invented store. The API reads no source."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests import us_history_data as data

client = TestClient(app)


@pytest.fixture
def stored():
    return data.fill_store()


def get(path, **params):
    return client.get(f"/api/us-history/{path}", params=params)


def test_symbol_is_read_as_of_the_day(stored):
    ids = {(s, d): get(f"securities/{s}/prices", as_of=d).json()["security_id"] for s, d in
           (("fb", "2022-01-10"), ("META", "2022-01-10"), ("META", "2022-07-10"))}
    assert ids == {("fb", "2022-01-10"): "FB-20210104", ("META", "2022-01-10"): "META-20210706", ("META", "2022-07-10"): "FB-20210104"}


def test_prices_know_only_what_was_known(stored):
    early = get("securities/FB/prices", as_of=data.SPLIT_SEEN, days=5).json()
    assert early["data_date"] == "2021-08-11" and early["items"][0]["split_adjusted_close"] == early["items"][0]["close"]
    late = next(i for i in get("securities/FB/prices", as_of="2021-08-31", days=20).json()["items"] if i["trade_date"] == "2021-08-11")
    assert late["split_adjusted_close"] == pytest.approx(late["close"] / 4)


def test_members_of_a_day_with_their_prices(stored):
    before, after = get("sp500", as_of="2022-10-28").json(), get("sp500", as_of="2022-11-01").json()
    assert [i["symbol"] for i in before["items"]] == ["TWTR", "META"] and before["with_price"] == 2
    assert before["items"][0]["price"]["trade_date"] == data.GONE
    assert [i["symbol"] for i in after["items"]] == ["META"]
    old = get("sp500", as_of="2000-01-03").json()
    assert old["count"] == 1 and old["items"][0]["price"] is None and "end_date" not in old["items"][0]


def test_updates(stored):
    listed = get("updates").json()
    assert listed["count"] == stored["us_history_update_list"] == 5 and listed["sp500_updates"] == [{"obtained_date": "2026-01-02"}]
    total = sum(get(f"updates/{u['security_id']}/prices", obtained_date=u["obtained_date"]).json()["count"] for u in listed["updates"])
    assert total == stored["us_history_daily"]
    members = get("sp500/updates/2026-01-02").json()
    assert len(members["membership"]) == stored["sp500_membership"] and len(members["changes"]) == stored["sp500_change"]


def test_errors(stored):
    assert get("securities/NOPE/prices").status_code == 404
    assert get("securities/TWTR/prices", as_of="2020-01-02").status_code == 404
    assert get("securities/TWTR/prices", as_of="2999-01-02").status_code == 400
    assert get("sp500", as_of="1990-01-02").status_code == 404
    assert get("updates/FB-20210104/prices", obtained_date="2020-01-02").status_code == 404
    assert get("sp500/updates/2020-01-02").status_code == 404


def test_nothing_built():
    assert get("updates").json()["count"] == 0
    assert get("securities/FB/prices").status_code == get("sp500").status_code == 503
