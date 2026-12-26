"""GET /api/market-derivatives-summary（TAIFEX TX / TXO）— route, status codes and response model.

The source adapter boundary (`taifex_source.get_market_derivatives_summary`) is mocked; the route handler
itself is exercised through FastAPI's TestClient."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import icchain, main, taifex_source
from app.errors import UpstreamQuotaError
from app.sources import UpstreamFetchError

PATH = "/api/market-derivatives-summary"


def _summary(d, data_date, institutional=True, options=True):
    return {
        "found": True, "date": d.isoformat(), "data_date": data_date, "source": taifex_source.SOURCE,
        "futures": {
            "commodity": "TX", "contract_month": "202412", "open": 22530.0, "high": 22828.0, "low": 22498.0,
            "close": 22827.0, "change": 520.0, "settlement_price": 22822.0, "volume": 61921,
            "open_interest": 78718, "after_hours": {"open": 22297.0, "high": 22579.0, "low": 22160.0,
                                                    "close": 22548.0, "volume": 55241},
            "regular_volume": 62502, "after_hours_volume": 55682, "total_volume": 118184,
            "total_open_interest": 82577, "contract_months": 6,
        },
        "options": None if not options else {
            "commodity": "TXO", "put_volume": 369290, "call_volume": 304499, "put_call_volume_ratio_pct": 121.28,
            "put_open_interest": 174156, "call_open_interest": 163310, "put_call_oi_ratio_pct": 106.64,
            "quotes_call_volume": 304499, "quotes_put_volume": 369290, "quotes_call_open_interest": 163310,
            "quotes_put_open_interest": 174156, "quotes_regular_rows": 1086, "quotes_expiries": 7,
            "pcr_volume": 1.2128, "pcr_oi": 1.0664,
        },
        "institutional": None if not institutional else {
            "futures": [{"identity": "外資及陸資", "identity_en": "foreign", "long_trade_volume": 56146,
                         "short_trade_volume": 51166, "net_trade_volume": 4980, "long_open_interest": 15865,
                         "short_open_interest": 53374, "net_open_interest": -37509,
                         "net_open_interest_amount_thousand": -171215793}],
            "options": [{"call_put": "PUT", "identity": "外資及陸資", "identity_en": "foreign",
                         "buy_trade_volume": 84478, "sell_trade_volume": 85661, "net_trade_volume": -1183,
                         "buy_open_interest": 22518, "sell_open_interest": 28387, "net_open_interest": -5869,
                         "net_open_interest_amount_thousand": -41923}],
        },
        "institutional_status": "ok" if institutional else "outside_window",
        "institutional_window_start": "2018-06-05",
        "missing": [],
    }


@pytest.fixture
def client(monkeypatch):
    async def fake_ensure_loaded(*args, **kwargs):
        return None

    monkeypatch.setattr(icchain, "ensure_loaded", fake_ensure_loaded)
    monkeypatch.setattr(taifex_source, "taipei_today", lambda: date(2026, 12, 20))
    with TestClient(main.app) as c:
        yield c


def _mock(monkeypatch, fn):
    calls = []

    async def fake(d, max_lookback_days=taifex_source.MAX_LOOKBACK_DAYS):
        calls.append((d, max_lookback_days))
        return fn(d, max_lookback_days)

    monkeypatch.setattr(taifex_source, "get_market_derivatives_summary", fake)
    return calls


@pytest.mark.parametrize("day", ["2002-01-02", "2010-06-01", "2017-05-16", "2020-03-19", "2024-12-02", "2026-12-18"])
def test_success_across_years(client, monkeypatch, day):
    d = date.fromisoformat(day)
    calls = _mock(monkeypatch, lambda d, lb: _summary(d, day))
    response = client.get(PATH, params={"date": day})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["date"] == body["data_date"] == day
    assert body["futures"]["contract_month"] == "202412" and body["options"]["pcr_oi"] == 1.0664
    assert body["source"].startswith("TAIFEX")
    assert calls == [(d, 14)]


def test_non_trading_day_returns_actual_data_date(client, monkeypatch):
    _mock(monkeypatch, lambda d, lb: _summary(d, "2024-12-06"))
    body = client.get(PATH, params={"date": "2024-12-08"}).json()
    assert body["date"] == "2024-12-08" and body["data_date"] == "2024-12-06"


def test_outside_institutional_window_and_before_options(client, monkeypatch):
    _mock(monkeypatch, lambda d, lb: _summary(d, "1999-06-01", institutional=False, options=False))
    body = client.get(PATH, params={"date": "1999-06-01"}).json()
    assert body["institutional"] is None and body["institutional_status"] == "outside_window"
    assert body["options"] is None


def test_max_lookback_is_passed_and_bounded(client, monkeypatch):
    calls = _mock(monkeypatch, lambda d, lb: _summary(d, "2024-12-02"))
    assert client.get(PATH, params={"date": "2024-12-02", "max_lookback_days": 3}).status_code == 200
    assert calls[-1][1] == 3
    assert client.get(PATH, params={"date": "2024-12-02", "max_lookback_days": 32}).status_code == 422
    assert client.get(PATH, params={"date": "2024-12-02", "max_lookback_days": -1}).status_code == 422


@pytest.mark.parametrize(("params", "status"), [
    ({}, 422),                              # missing date
    ({"date": "2024/12/02"}, 400),          # wrong format
    ({"date": "2024-02-30"}, 400),          # invalid day
    ({"date": ""}, 400),
    ({"date": "1998-07-20"}, 400),          # before the first TX trading day
    ({"date": "2026-12-21"}, 400),          # after today (Asia/Taipei)
])
def test_validation(client, monkeypatch, params, status):
    calls = _mock(monkeypatch, lambda d, lb: _summary(d, "2024-12-02"))
    assert client.get(PATH, params=params).status_code == status
    assert calls == []


def test_first_trading_day_is_accepted(client, monkeypatch):
    _mock(monkeypatch, lambda d, lb: _summary(d, "1998-07-21", institutional=False, options=False))
    assert client.get(PATH, params={"date": "1998-07-21"}).status_code == 200


def test_no_trading_day_is_404(client, monkeypatch):
    _mock(monkeypatch, lambda d, lb: {"found": False, "date": d.isoformat(), "data_date": None,
                                      "reason": "no_market_data", "source": taifex_source.SOURCE})
    response = client.get(PATH, params={"date": "2025-01-29", "max_lookback_days": 3})
    assert response.status_code == 404
    assert "2025-01-29" in response.json()["detail"]


def test_upstream_failure_is_502_not_cached_4xx(client, monkeypatch):
    def boom(d, lb):
        raise UpstreamFetchError("TAIFEX futDataDown: error code: 520")

    _mock(monkeypatch, boom)
    response = client.get(PATH, params={"date": "2024-12-02"})
    assert response.status_code == 502
    assert "TAIFEX upstream error" in response.json()["detail"]


def test_used_up_quota_is_503_with_retry_after(client, monkeypatch):
    def boom(d, lb):
        raise UpstreamQuotaError("FinMind quota used up")

    _mock(monkeypatch, boom)
    response = client.get(PATH, params={"date": "2024-12-02"})
    assert response.status_code == 503 and response.headers["retry-after"] == "900"


def test_sources_are_in_the_response(client, monkeypatch):
    sources = {"futures": "finmind", "options_quotes": "finmind", "pcr": None,
               "institutional_futures": "taifex_openapi", "institutional_options": "taifex_openapi"}
    _mock(monkeypatch, lambda d, lb: {**_summary(d, "2024-12-02"), "sources": sources})
    assert client.get(PATH, params={"date": "2024-12-02"}).json()["sources"] == sources


def test_openapi_documents_route_and_earliest_date(client):
    spec = client.get("/openapi.json").json()
    op = spec["paths"][PATH]["get"]
    assert "1998-07-21" in op["description"] and "2001-12-24" in op["description"]
    assert "三大法人自 `2018-06-05` 起" in op["description"]
    assert op["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("MarketDerivativesSummaryResponse")
    names = {p["name"] for p in op["parameters"]}
    assert names == {"date", "max_lookback_days"}
