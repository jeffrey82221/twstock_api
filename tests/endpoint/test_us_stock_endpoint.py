"""/api/us-stock/... over an invented store. The API never reads Yahoo."""
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import us_price_source as prices, us_valuation
from app.main import app
from tests.us_stock_data import ETF, SYMBOL, fill_store

client = TestClient(app)


@pytest.fixture
def stored(monkeypatch):
    monkeypatch.setattr(prices, "_now", lambda: datetime(2026, 1, 2, tzinfo=timezone.utc))
    expected = fill_store(monkeypatch)

    def no_upstream(symbol):
        raise AssertionError("the API must not read Yahoo")
    monkeypatch.setattr(prices, "_fetch", no_upstream)
    return expected


def get(path, **params):
    return client.get(f"/api/us-stock/{path}", params=params)


def test_prices_at_a_day(stored):
    body = get(f"companies/{SYMBOL.lower()}/prices", as_of="2020-03-02", days=5).json()
    assert body["data_date"] == "2020-02-28" and body["count"] == 5
    assert body["items"][0]["split_adjusted_close"] == body["items"][0]["close"]
    assert all(i["available_date"] <= "2020-03-02" for i in body["items"])


def test_same_day_is_adjusted_differently_later(stored):
    """The 4-for-1 split of the invented company is on 2020-03-26."""
    def row(as_of):
        return next(i for i in get(f"companies/{SYMBOL}/prices", as_of=as_of, days=100).json()["items"] if i["trade_date"] == "2020-03-20")
    early, late = row("2020-03-24"), row("2020-04-30")
    assert early["close"] == late["close"] == early["split_adjusted_close"]
    assert late["split_adjusted_close"] == pytest.approx(late["close"] / 4)


def test_valuation_at_a_day(stored):
    body = get(f"companies/{SYMBOL}/valuation", as_of="2020-03-02").json()
    assert body["item"]["market_cap"] == round(body["close"] * 0.99e6) and body["item"]["pe_status"] == "ok"
    assert body["basis"]["basis_date"] == body["item"]["basis_date"] == "2020-02-11"
    early = get(f"companies/{SYMBOL}/valuation", as_of="2020-02-11").json()
    assert early["item"]["pe_ttm"] is None and early["status_text"]["pe_status"] == us_valuation.STATUSES["missing_net_income"]


def test_updates(stored):
    listed = get("updates").json()
    assert listed["count"] == 2 and listed["symbols_in_scope"] == len(prices.symbols()) == 231
    found = get(f"updates/{SYMBOL}/prices", obtained_date="2026-01-02").json()
    assert found["count"] == stored["us_stock_daily"] / 2 and found["coverage"][0]["status"] == "ok"
    assert get(f"updates/{SYMBOL}/valuation", obtained_date="2026-01-02").json()["count"] == stored["us_stock_valuation_daily"]


@pytest.mark.parametrize("path, params, status", [
    (f"companies/{SYMBOL}/prices", {"as_of": "2026-01-03"}, 400),          # tomorrow in Taipei
    (f"companies/{SYMBOL}/prices", {"as_of": "1950-01-01"}, 400),
    (f"companies/{SYMBOL}/prices", {"as_of": "2018-12-03"}, 404),          # before the history
    ("companies/NOTINLIST/prices", {}, 404),
    ("companies/MSFT/prices", {}, 503),                                     # in the list, not downloaded
    ("companies/MSFT/valuation", {}, 503),
    (f"companies/{ETF}/valuation", {}, 404),
    (f"companies/{SYMBOL}/prices", {"days": 0}, 422),
    (f"updates/{SYMBOL}/prices", {"obtained_date": "2020-01-01"}, 404),
    (f"updates/{SYMBOL}/valuation", {}, 422),
])
def test_refusals(stored, path, params, status):
    assert get(path, **params).status_code == status


def test_empty_machine():
    assert get("updates").json()["updates"] == []
    assert get(f"companies/{SYMBOL}/prices").status_code == 503
