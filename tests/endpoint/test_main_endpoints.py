from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app.main as main


def _financials(stock_id: str = "2330", as_of: str = "2024-01-05") -> dict:
    return {"found": True, "stock_id": stock_id, "as_of": as_of, "eps": {"ttm_quarters": []}, "net_income": {"ttm_quarters": []}, "source": "test-source"}


def _company(stock_id: str = "2330") -> dict:
    return {"found": True, "stock_id": stock_id, "as_of": "2024-01-05", "basic": {"business_items": {"narrative": [], "categories": []}}, "eps": {"ttm_quarters": []}, "revenue": {}, "net_income": {"ttm_quarters": []}, "sources": ["test-source"], "value_chain": {"status": "ok", "memberships": [], "neighbors_by_chain": {}}}


@pytest.fixture
def client(monkeypatch):
    async def no_startup(*args, **kwargs):
        return None

    monkeypatch.setattr(main.icchain, "ensure_loaded", no_startup)
    with TestClient(main.app) as test_client:
        yield test_client


def test_catalog_and_chain_endpoints(client, monkeypatch):
    monkeypatch.setattr(main.icchain, "status", lambda: {"loaded": True, "loading": False, "chain_count": 1, "indexed_companies": 1})
    monkeypatch.setattr(main.icchain, "is_loaded", lambda: True)
    monkeypatch.setattr(main.icchain, "get_chain_response_bytes", lambda code: None)
    monkeypatch.setattr(main.icchain, "_chain_company_count", lambda chain: 1)
    monkeypatch.setattr(main.icchain, "list_chains", lambda: [{"ic_code": "D000", "ic_name": "test"}])
    monkeypatch.setattr(main.icchain, "get_chain", lambda code: {"ic_code": code, "ic_name": "test", "segments": {}})
    monkeypatch.setattr(main.icchain, "refresh_cache", lambda: None, raising=False)

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/chains").json()["chains"]
    assert client.get("/api/chain/D000").json()["ic_code"] == "D000"
    assert client.post("/api/chain/refresh").status_code == 200


def test_search_endpoint(client, monkeypatch):
    async def fake_search(keyword, limit=20):
        assert keyword == "2330"
        return [{"stock_id": "2330", "company_name": "台積電"}]

    monkeypatch.setattr(main, "search_companies", fake_search)
    response = client.get("/api/search", params={"q": "2330", "limit": 5})
    assert response.status_code == 200
    assert response.json()["results"][0]["stock_id"] == "2330"


def test_company_endpoint_family(client, monkeypatch):
    async def fake_query(stock_id, as_of=None):
        return _company(stock_id)

    async def fake_basic(stock_id):
        return {"found": True, "stock_id": stock_id}

    async def fake_business(stock_id):
        return {"found": True, "stock_id": stock_id, "narrative": [], "categories": []}

    async def fake_financials(stock_id, as_of=None):
        return _financials(stock_id, as_of or "2024-01-05")

    async def fake_revenue(stock_id, as_of=None):
        return {"found": True, "stock_id": stock_id, "as_of": as_of or "2024-01-05", "source": "test-source"}

    async def fake_dividend(stock_id, as_of=None):
        return {"found": True, "stock_id": stock_id, "as_of": as_of or "2024-01-05", "dividend": None, "source": "test-source"}

    async def fake_history(stock_id):
        return {"found": True, "stock_id": stock_id, "events": [], "source": "test-source"}

    async def fake_value_chain(stock_id):
        return {"found": True, "stock_id": stock_id, "status": "ok", "memberships": [], "neighbors_by_chain": {}}

    async def fake_product_revenue(stock_id, as_of=None):
        return {"found": True, "stock_id": stock_id, "as_of": as_of or "2024-01-05", "items": [], "source": "test-source"}

    for name, value in {
        "query": fake_query,
        "query_basic": fake_basic,
        "query_business_items": fake_business,
        "query_financials": fake_financials,
        "query_financials_yfinance": fake_financials,
        "query_revenue": fake_revenue,
        "query_revenue_twse": fake_revenue,
        "query_dividend": fake_dividend,
        "query_dividend_yfinance": fake_dividend,
        "query_dividend_history": fake_history,
        "query_dividend_history_yfinance": fake_history,
        "query_value_chain": fake_value_chain,
        "query_product_revenue": fake_product_revenue,
    }.items():
        monkeypatch.setattr(main, name, value)

    cases = [("2330", "2018-01-05"), ("2317", "2020-01-06"), ("2454", "2022-01-05"), ("1101", "2024-01-05"), ("2882", "2025-01-06")]
    for stock_id, as_of in cases:
        paths = [
            f"/api/company/{stock_id}?as_of={as_of}",
            f"/api/company/{stock_id}/basic",
            f"/api/company/{stock_id}/business-items",
            f"/api/company/{stock_id}/financials?as_of={as_of}",
            f"/api/company/{stock_id}/financials/yfinance?as_of={as_of}",
            f"/api/company/{stock_id}/revenue?as_of={as_of}",
            f"/api/company/{stock_id}/revenue/twse?as_of={as_of}",
            f"/api/company/{stock_id}/dividend?as_of={as_of}",
            f"/api/company/{stock_id}/dividend/yfinance?as_of={as_of}",
            f"/api/company/{stock_id}/dividend/history",
            f"/api/company/{stock_id}/dividend/history/yfinance",
            f"/api/company/{stock_id}/value-chain",
            f"/api/company/{stock_id}/product-revenue?as_of={as_of}",
        ]
        for path in paths:
            response = client.get(path)
            assert response.status_code == 200, (path, response.text)


def test_market_data_endpoint_family(client, monkeypatch):
    async def fake_ohlcv(*args, **kwargs):
        return {"found": True, "stk_code": "2330", "from_date": "2024-01-05", "to_date": "2024-01-05", "strategy": "test", "data": []}

    async def fake_institutional(*args, **kwargs):
        return {"found": True, "stk_code": "2330", "trade_date": "2024-01-05", "source": "test-source"}

    async def fake_foreign(*args, **kwargs):
        return {"trade_date": "2024-01-05", "stock_id": "2330", "stock_name": "台積電"}

    async def fake_market_valuation(*args, **kwargs):
        return {"found": True, "date": "2024-01-05", "market_scope": "TWSE", "calculation_method": "test", "source": "test-source"}

    async def fake_company_valuation(*args, **kwargs):
        return {"found": True, "date": "2024-01-05", "stock_id": "2330", "calculation_method": "test", "source": "test-source", "constituent": {"stk_code": "2330", "included_in_per": True, "included_in_pbr": True, "included_in_yield": True,
            "shares_status": "ok", "per_basis_status": "ok", "pbr_basis_status": "ok", "dividend_yield_basis_status": "ok"}}

    async def fake_analysis(*args, **kwargs):
        return {"found": True, "year": 2024, "stock_id": "2330", "source": "test-source"}

    monkeypatch.setattr(main.ohlcv_source, "get_ohlcv", fake_ohlcv)
    monkeypatch.setattr(main.institutional_source, "get_institutional_net_buy_sell", fake_institutional)
    async def fake_market_of(stock_id, on=None):
        return "上市"

    monkeypatch.setattr(main.foreign_ownership_source, "get_foreign_ownership", fake_foreign)
    monkeypatch.setattr(main.foreign_ownership_source, "market_of", fake_market_of)
    monkeypatch.setattr(main.valuation_source, "get_market_valuation_summary", fake_market_valuation)
    monkeypatch.setattr(main.valuation_source, "get_company_valuation", fake_company_valuation)
    monkeypatch.setattr(main.mops_financial_analysis, "get_annual_financial_analysis", fake_analysis)

    cases = [("2330", "2018-01-05"), ("2317", "2020-01-06"), ("2454", "2022-01-05"), ("1101", "2024-01-05"), ("2882", "2025-01-06")]
    for stock_id, day in cases:
        requests = [
            ("/api/ohlcv", {"stk_code": stock_id, "from": day, "to": day}),
            ("/api/institutional-net-buy-sell", {"stk_code": stock_id, "date": day}),
            (f"/api/company/{stock_id}/foreign-ownership", {"as_of": day}),
            ("/api/market-valuation-summary", {"date": day}),
            ("/api/company-valuation", {"stock_id": stock_id, "date": day}),
            ("/api/v1/fundamentals/financial-analysis", {"stock_id": stock_id, "year": day[:4]}),
        ]
        for path, params in requests:
            response = client.get(path, params=params)
            assert response.status_code == 200, (path, response.text)


def test_product_filers_endpoint(client, monkeypatch):
    async def fake_filers(ym, market):
        return {"found": True, "ym": ym, "market": market, "filers": []}

    monkeypatch.setattr(main, "query_product_revenue_filers", fake_filers)
    response = client.get("/api/product-revenue/filers", params={"ym": "202401", "market": "sii"})
    assert response.status_code == 200
    assert response.json()["ym"] == "202401"


def test_endpoint_validation_and_not_found(client, monkeypatch):
    async def not_found(*args, **kwargs):
        return {"found": False, "stock_id": "9999", "error": "not found"}

    monkeypatch.setattr(main, "query", not_found)
    assert client.get("/api/company/9999").status_code == 404
    assert client.get("/api/ohlcv", params={"stk_code": "2330", "from": "bad", "to": "2024-01-05"}).status_code == 400
    assert client.get("/api/institutional-net-buy-sell", params={"stk_code": "2330", "date": "bad"}).status_code == 400
    assert client.get("/api/company/2330/foreign-ownership", params={"as_of": "2000-01-01"}).status_code == 400
    assert client.get("/api/company-valuation", params={"stock_id": "2330", "date": "2000-01-01"}).status_code == 400
    assert client.get("/api/v1/fundamentals/financial-analysis", params={"stock_id": "2330", "year": "2999"}).status_code == 400

def test_mops_upstream_failures_are_5xx_not_cached_404(client, monkeypatch):
    """db/setting.sql caches 4xx responses but retries 5xx, so a MOPS timeout
    must surface as 504 (and a failed download as 502), never as 404."""
    async def timed_out_analysis(*args, **kwargs):
        return {"found": False, "year": 2024, "stock_id": "2330", "reason": "upstream_timeout", "data": None, "source": "test"}

    async def failed_quarterly(*args, **kwargs):
        return {"found": False, "stock_id": "2330", "reason": "upstream_error", "data": None, "source": "test"}

    monkeypatch.setattr(main.mops_financial_analysis, "get_annual_financial_analysis", timed_out_analysis)
    monkeypatch.setattr(main.mops_quarterly_financials, "get_quarterly_financials", failed_quarterly)
    assert client.get("/api/v1/fundamentals/financial-analysis", params={"stock_id": "2330", "year": "2024"}).status_code == 504
    assert client.get("/api/company/2330/quarterly-financials", params={"as_of": "2024-05-10"}).status_code == 502


def test_revenue_twse_upstream_timeout_is_504(client, monkeypatch):
    """/revenue/twse fans out to many MOPS pages; a budget timeout must be a
    504 (retried by http_cache), not a 200 that looks like "no revenue"."""
    async def timed_out_revenue(*args, **kwargs):
        return {"found": False, "stock_id": "2330", "as_of": "2010-01-01", "reason": "upstream_timeout", "source": "test"}

    monkeypatch.setattr(main, "query_revenue_twse", timed_out_revenue)
    assert client.get("/api/company/2330/revenue/twse", params={"as_of": "2010-01-01"}).status_code == 504


def test_valuation_upstream_error_is_502_and_no_data_is_404(client, monkeypatch):
    """TWSE BWIBBU_d failures must be 5xx (retried) rather than a cached 404."""
    reasons = {"reason": "upstream_error"}

    async def fake_company(stock_id, d):
        return {"found": False, "reason": reasons["reason"]}

    async def fake_market(d, sample_size=5):
        return {"found": False, "reason": reasons["reason"]}

    monkeypatch.setattr(main.valuation_source, "get_company_valuation", fake_company)
    monkeypatch.setattr(main.valuation_source, "get_market_valuation_summary", fake_market)
    company = ("/api/company-valuation", {"stock_id": "2330", "date": "2026-09-05"})
    market = ("/api/market-valuation-summary", {"date": "2026-09-05"})

    assert client.get(company[0], params=company[1]).status_code == 502
    assert client.get(market[0], params=market[1]).status_code == 502
    reasons["reason"] = "no_market_data"
    assert client.get(company[0], params=company[1]).status_code == 404
    assert client.get(market[0], params=market[1]).status_code == 404



def test_institutional_upstream_failure_is_502_not_cached_200(client, monkeypatch):
    """I010: a T86 failure used to be a 200 with row=null, cached by http_cache and frozen
    in pop as an empty trading day."""
    async def failed(*args, **kwargs):
        return {"found": True, "stk_code": "2330", "market": "上市", "trade_date": "2017-06-05",
                "row": None, "source": "test", "reason": "upstream_error",
                "error": "TWSE status=None: ReadTimeout: timeout"}

    monkeypatch.setattr(main.institutional_source, "get_institutional_net_buy_sell", failed)
    response = client.get("/api/institutional-net-buy-sell", params={"stk_code": "2330", "date": "2017-06-05"})
    assert response.status_code == 502
    assert "2330" in response.json()["detail"] and "TWSE status=None: ReadTimeout" in response.json()["detail"]


def test_foreign_ownership_otc_reports_tpex_source(client, monkeypatch):
    seen = {}

    async def fake_market_of(stock_id, on=None):
        return "上櫃"

    async def fake_foreign(stock_id, as_of, max_lookback_days, market=None):
        seen["market"] = market
        return {"trade_date": "2024-04-03", "stock_id": stock_id, "stock_name": "環球晶"}

    monkeypatch.setattr(main.foreign_ownership_source, "market_of", fake_market_of)
    monkeypatch.setattr(main.foreign_ownership_source, "get_foreign_ownership", fake_foreign)
    body = client.get("/api/company/6488/foreign-ownership", params={"as_of": "2024-04-03"}).json()
    assert seen["market"] == "上櫃"
    assert body["source"] == "TPEx qfii" and body["found"] is True


# --- I028: /api/companies/listed is the official listed/OTC population for company_list ---

def _basic(n_listed, n_otc):
    out = {f"1{i:03d}": {"market": "上市", "short_name": f"L{i}", "company_name": f"L{i} 股份有限公司"} for i in range(n_listed)}
    out.update({f"6{i:03d}": {"market": "上櫃", "short_name": f"O{i}", "company_name": f"O{i}"} for i in range(n_otc)})
    for b in out.values():
        b["tax_id"] = "12345678"
    out["910322"] = {"market": "上市", "short_name": "康師傅-DR", "tax_id": "00000000"}   # TDR: excluded
    out["911608"] = {"market": "上市", "short_name": "明輝-DR", "tax_id": "26264842"}     # TDR with a tax id
    return out


def test_listed_companies_endpoint_returns_both_markets(client, monkeypatch):
    import app.sources as sources

    async def full():
        return _basic(600, 350)

    monkeypatch.setattr(sources, "load_basic_table", full)
    response = client.get("/api/companies/listed")
    assert response.status_code == 200
    body = response.json()
    assert body["counts"] == {"上市": 600, "上櫃": 350} and body["count"] == 950
    assert body["companies"][0] == {"stk_code": "1000", "company_name": "L0", "market": "上市"}
    assert not any(c["company_name"].endswith("-DR") for c in body["companies"])


def test_listed_companies_endpoint_rejects_partial_population(client, monkeypatch):
    import app.sources as sources

    async def otc_failed():
        return _basic(600, 0)                      # TPEx down: only the 上市 half came back

    monkeypatch.setattr(sources, "load_basic_table", otc_failed)
    assert client.get("/api/companies/listed").status_code == 503


def test_listed_companies_endpoint_names_the_stuck_upstream(client, monkeypatch):
    """Without a limit Postgres gave up after 45 s and nobody knew who was slow."""
    import asyncio
    import app.delisted_source as ds
    import app.sources as sources

    async def stuck():
        sources.basic_table_loading_from = "TPEx"
        await asyncio.sleep(30)

    monkeypatch.setattr(sources, "load_basic_table", stuck)
    monkeypatch.setattr(sources, "basic_table_loading_from", None)
    monkeypatch.setattr(ds, "TOTAL_BUDGET_S", 0.05)
    response = client.get("/api/companies/listed")
    assert response.status_code == 503
    assert "TPEx" in response.json()["detail"] and "not ready within" in response.json()["detail"]


def test_basic_table_not_cached_when_one_market_fails(monkeypatch):
    import asyncio
    import app.sources as sources

    async def fake_get(url, **kwargs):
        if url == sources.TPEX_BASIC_URL:
            raise RuntimeError("TPEx down")
        return [{"公司代號": "2330", "公司簡稱": "台積電"}]

    monkeypatch.setattr(sources, "_http_get", fake_get)
    sources._basic_cache.clear()
    with pytest.raises(sources.UpstreamFetchError, match="TPEx listed-company list failed"):
        asyncio.run(sources.load_basic_table())
    assert "merged" not in sources._basic_cache


def test_basic_table_rejects_short_market_list_before_caching(monkeypatch):
    import asyncio
    import app.sources as sources

    async def fake_get(url, **kwargs):
        if url == sources.TWSE_BASIC_URL:
            return [{"公司代號": "2330", "公司簡稱": "台積電"}]
        return [
            {"SecuritiesCompanyCode": str(6000 + i), "CompanyName": f"TPEx {i}"}
            for i in range(300)
        ]

    monkeypatch.setattr(sources, "_http_get", fake_get)
    sources._basic_cache.clear()
    with pytest.raises(sources.UpstreamFetchError, match="上市.*1"):
        asyncio.run(sources.load_basic_table())
    assert "merged" not in sources._basic_cache


def test_basic_table_upstream_error_is_retryable(client, monkeypatch):
    import app.sources as sources

    async def unavailable():
        raise sources.UpstreamFetchError("listed-company list is incomplete")

    monkeypatch.setattr(sources, "load_basic_table", unavailable)
    response = client.get("/api/companies/listed")
    assert response.status_code == 503
    assert "listed-company list is incomplete" in response.json()["detail"]


# --- I034: /api/companies/delisted is the delisted population for delisted_company_list ---

def _delisted(n_listed, n_otc):
    out = {}
    for i in range(n_listed):
        out[f"2{i:03d}"] = {"company_name": f"D{i}", "market": "上市", "delisting_date": "2018-04-30", "reason": None,
                            "market_history": [{"market": "上市", "until": "2018-04-30"}]}
    for i in range(n_otc):
        out[f"5{i:03d}"] = {"company_name": f"P{i}", "market": "上櫃", "delisting_date": "2022-11-11", "reason": "r",
                            "market_history": [{"market": "上櫃", "until": "2022-11-11"}]}
    out["9103"] = {"company_name": "美德醫療-DR", "market": "上市", "delisting_date": "2025-01-01", "reason": None,
                   "market_history": [{"market": "上市", "until": "2025-01-01"}]}   # TDR: excluded
    return out


def test_delisted_companies_endpoint(client, monkeypatch):
    import app.delisted_source as ds

    async def full():
        return _delisted(250, 350)

    monkeypatch.setattr(ds, "load_delisted_table", full)
    response = client.get("/api/companies/delisted")
    assert response.status_code == 200
    body = response.json()
    assert body["counts"] == {"上市": 250, "上櫃": 350} and body["count"] == 600
    assert body["companies"][0] == {"stk_code": "2000", "company_name": "D0", "market": "上市", "delisting_date": "2018-04-30",
                                    "reason": None, "market_history": [{"market": "上市", "until": "2018-04-30"}]}
    assert not any(c["company_name"].endswith("-DR") for c in body["companies"])


def test_delisted_companies_endpoint_rejects_partial_list(client, monkeypatch):
    import app.delisted_source as ds

    async def otc_failed():
        return _delisted(250, 0)

    monkeypatch.setattr(ds, "load_delisted_table", otc_failed)
    assert client.get("/api/companies/delisted").status_code == 503


def test_delisted_source_failures_remain_retryable(client, monkeypatch):
    from app.sources import UpstreamFetchError
    import app.delisted_source as ds

    async def failed(*args, **kwargs):
        raise UpstreamFetchError("temporary source failure")

    monkeypatch.setattr(ds, "load_delisted_table", failed)
    assert client.get("/api/companies/delisted").status_code == 503

    monkeypatch.setattr(main.foreign_ownership_source, "market_of", failed)
    foreign = client.get(
        "/api/company/2325/foreign-ownership", params={"as_of": "2018-04-27"},
    )
    assert foreign.status_code == 502

    monkeypatch.setattr(main.institutional_source, "get_institutional_net_buy_sell", failed)
    institutional = client.get(
        "/api/institutional-net-buy-sell", params={"stk_code": "2325", "date": "2018-04-27"},
    )
    assert institutional.status_code == 502

    monkeypatch.setattr(main.valuation_source, "get_company_valuation", failed)
    valuation = client.get(
        "/api/company-valuation", params={"stock_id": "2325", "date": "2018-04-27"},
    )
    assert valuation.status_code == 502
