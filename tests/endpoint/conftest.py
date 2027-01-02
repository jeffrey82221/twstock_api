"""已下市名單（app/delisted_source.py，I034）預設為空：adapter 在現行清單查不到時會退回查它，
測試不可因此打到 TWSE／TPEx。要測真的合併邏輯的測試加 `@pytest.mark.real_delisted`，自己 patch 上游。"""
import asyncio

import pytest

from app import (
    comtrade_source, delisted_source, factory_registry_source, finnhub_client, finnhub_news_source, mops_annual_statements, mops_financial_analysis, mops_material_info_source,
    mops_quarterly_financials, mopsov_client, openfun_announcements_source, openfun_client, openfun_company_source, sec_client, sec_edgar_source, sources,
    us_history_files, us_listed_source, us_macro_source, us_price_source, us_trade_source,
)


@pytest.fixture(autouse=True)
def _empty_delisted_table(request, monkeypatch):
    delisted_source._cache.clear()
    if request.node.get_closest_marker("real_delisted") is None:
        async def _empty():
            return {}
        monkeypatch.setattr(delisted_source, "load_delisted_table", _empty)
    yield
    delisted_source._cache.clear()


@pytest.fixture(autouse=True)
def _isolated_mopsov(tmp_path, monkeypatch):
    """mopsov 的快取、封鎖記錄與共用間隔不可碰到使用者真正的資料夾；間隔由 test_mopsov_client.py 用模擬時鐘測。"""
    monkeypatch.setattr(mopsov_client, "CACHE_DIR", tmp_path / "mopsov")
    monkeypatch.setattr(mopsov_client, "STATE_DIR", tmp_path / "mopsov_state")
    monkeypatch.setattr(mopsov_client, "MIN_REQUEST_INTERVAL_S", 0.0)
    for cache in (sources._mops_revenue_history_cache, sources._mops_filer_cache, sources._product_revenue_cache,
                  sources._product_revenue_at_cache, sources._last_filed_cache, sources._last_filed_notes):
        cache.clear()
    for module, name in ((mops_quarterly_financials, "quarterly"), (mops_annual_statements, "annual_statements"),
                         (mops_financial_analysis, "t51sb02"), (mops_material_info_source, "material_info")):
        monkeypatch.setattr(module, "CACHE_ROOT", tmp_path / "mopsov" / name)


@pytest.fixture(autouse=True)
def _isolated_factory_registry(tmp_path, monkeypatch):
    """The snapshots cannot be downloaded again: tests must never touch the real folder."""
    monkeypatch.setattr(factory_registry_source, "STORE_DIR", tmp_path / "factory_registry")
    factory_registry_source._read.cache_clear()


@pytest.fixture(autouse=True)
def _isolated_us_macro(tmp_path, monkeypatch):
    """Old versions cannot be downloaded again: tests must never touch the real folder."""
    monkeypatch.setattr(us_macro_source, "STORE_DIR", tmp_path / "us_macro")
    monkeypatch.setattr(us_macro_source, "_locks", {key: asyncio.Lock() for key in us_macro_source.SOURCES})


@pytest.fixture(autouse=True)
def _isolated_us_trade(tmp_path, monkeypatch):
    """No test reads the real key or the real folder (old versions cannot be downloaded again)."""
    monkeypatch.setattr(us_trade_source, "STORE_DIR", tmp_path / "us_trade")
    monkeypatch.setattr(us_trade_source, "_lock", asyncio.Lock())
    monkeypatch.setattr(us_trade_source, "_failed", None)
    monkeypatch.delenv(us_trade_source.KEY_NAME, raising=False)
    monkeypatch.setenv("TWSTOCK_ENV_FILE", str(tmp_path / "no-such.env"))


@pytest.fixture(autouse=True)
def _isolated_comtrade(tmp_path, monkeypatch):
    """Tests must never touch the real store, the real key or the real quota."""
    monkeypatch.setattr(comtrade_source, "STORE_DIR", tmp_path / "comtrade")
    monkeypatch.setattr(comtrade_source, "MIN_INTERVAL_S", 0.0)
    monkeypatch.setattr(comtrade_source, "_env_files", lambda: [])
    monkeypatch.delenv(comtrade_source.KEY_NAME, raising=False)


@pytest.fixture(autouse=True)
def _isolated_openfun(tmp_path, monkeypatch):
    """Tests must never read the owner's token or cache."""
    monkeypatch.delenv(openfun_client.TOKEN_NAME, raising=False)
    monkeypatch.setattr(openfun_client, "_env_files", lambda: [])
    monkeypatch.setattr(openfun_client, "MIN_REQUEST_INTERVAL_S", 0.0)
    monkeypatch.setattr(openfun_announcements_source, "CACHE_ROOT", tmp_path / "openfun")
    openfun_announcements_source._recent.clear()
    monkeypatch.setattr(openfun_company_source, "CACHE_DIR", tmp_path / "openfun_company")


@pytest.fixture(autouse=True)
def _isolated_sec(tmp_path, monkeypatch):
    """No contact, no shared state, no stored company: a test that wants one sets it up."""
    monkeypatch.setattr(sec_client, "CACHE_DIR", tmp_path / "sec_cache")
    monkeypatch.setattr(sec_edgar_source, "STORE_DIR", tmp_path / "sec_edgar")
    monkeypatch.setattr(sec_edgar_source, "_locks", {})
    monkeypatch.delenv(sec_client.CONTACT_NAME, raising=False)
    monkeypatch.setenv("TWSTOCK_ENV_FILE", str(tmp_path / "no.env"))


@pytest.fixture(autouse=True)
def _isolated_finnhub(tmp_path, monkeypatch):
    """No key, no shared state, no stored news: a test that wants one sets it up."""
    monkeypatch.setattr(finnhub_client, "STATE_DIR", tmp_path / "finnhub_state")
    monkeypatch.setattr(finnhub_news_source, "STORE_DIR", tmp_path / "finnhub_news")
    monkeypatch.delenv(finnhub_client.KEY_NAME, raising=False)
    monkeypatch.setenv("TWSTOCK_ENV_FILE", str(tmp_path / "no.env"))


@pytest.fixture(autouse=True)
def _isolated_us_price(tmp_path, monkeypatch):
    """No test reads the real prices."""
    monkeypatch.setattr(us_price_source, "STORE_DIR", tmp_path / "us_price")
    monkeypatch.setattr(us_history_files, "STORE_DIR", tmp_path / "us_history")


@pytest.fixture(autouse=True)
def _isolated_us_listed(tmp_path, monkeypatch):
    """Old lists cannot be downloaded again: tests must never touch the real folder."""
    monkeypatch.setattr(us_listed_source, "STORE_DIR", tmp_path / "us_listed")
