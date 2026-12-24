"""已下市名單與 adapter 的退回查詢（verify_questions I034 方案 A）。"""
import asyncio
from datetime import date

import pytest

import app.foreign_ownership_source as fo
import app.institutional_source as inst
import app.ohlcv_source as ohlcv
import app.twse_sbl_source as sbl
import app.valuation_source as vs
from app import delisted_source as ds

TWSE_ROWS = [
    {"DelistingDate": "107/04/30", "Company": "矽品", "Code": "2325"},
    {"DelistingDate": "110/01/06", "Company": "晶電", "Code": "2448"},
    {"DelistingDate": "090/01/20", "Company": "國豐企業", "Code": "2301"},   # 代號後來給光寶科重用
    {"DelistingDate": "113/01/02", "Company": "轉上市後下市", "Code": "9999"},
]
TPEX_PAYLOAD = {"tables": [{
    "fields": ["股票代號", "公司名稱", "終止上櫃日期", "終止上櫃原因", "公司資料網址"],
    "data": [["5820", "日盛金融控股股份有限公司", "111-11-11", "業務規則第12條之2", "u"],
             ["9999", "轉上市後下市", "105-03-01", "業務規則第12條之2第1項第1款", "u"],
             ["6488", "環球晶圓", "103-09-25", "轉上市", "u"]],   # 現行上櫃：不收
    "totalCount": 3}]}
CURRENT = {"2301": {"market": "上市"}, "6488": {"market": "上櫃"}, "2330": {"market": "上市"}}
DELISTED = ds.merge_delisted(ds.parse_twse_delisted(TWSE_ROWS) + ds.parse_tpex_delisted(TPEX_PAYLOAD), set(CURRENT))


def _patch_delisted(monkeypatch, table=DELISTED):
    async def fake():
        return table
    monkeypatch.setattr(ds, "load_delisted_table", fake)


@pytest.mark.parametrize("raw, iso", [("107/04/30", "2018-04-30"), ("090/01/20", "2001-01-20"),
                                      ("111-11-11", "2022-11-11"), ("", None), ("abc", None), ("111/02/30", None)])
def test_roc_to_iso(raw, iso):
    assert ds.roc_to_iso(raw) == iso


@pytest.mark.parametrize("payload", [[], {}, {"error": "temporarily unavailable"}])
def test_twse_delisted_rejects_empty_or_invalid_payload(payload):
    with pytest.raises(ValueError):
        ds.parse_twse_delisted(payload)


def test_merge_skips_current_codes_and_orders_market_history():
    assert set(DELISTED) == {"2325", "2448", "5820", "9999"}        # 2301、6488 仍上市櫃
    t = DELISTED["9999"]
    assert t["market"] == "上市" and t["delisting_date"] == "2024-01-02"
    assert t["market_history"] == [{"market": "上櫃", "until": "2016-03-01"}, {"market": "上市", "until": "2024-01-02"}]
    assert DELISTED["5820"]["reason"].startswith("業務規則")
    assert DELISTED["2325"]["listing_date"] == "" and DELISTED["2325"]["paid_in_capital"] is None


def test_market_on_follows_listing_segments():
    t = DELISTED["9999"]
    assert ds.market_on(t, date(2015, 5, 5)) == "上櫃"
    assert ds.market_on(t, date(2016, 3, 1)) == "上市"       # 終止上櫃當天起算上市
    assert ds.market_on(t, date(2024, 1, 1)) == "上市"
    assert ds.market_on(t, date(2024, 1, 2)) is None        # 終止日當天已不在市場上


def test_delisted_on(monkeypatch):
    _patch_delisted(monkeypatch)
    assert asyncio.run(ds.delisted_on("2325", date(2017, 5, 5)))["market"] == "上市"
    assert asyncio.run(ds.delisted_on("2325", date(2018, 5, 5))) is None
    assert asyncio.run(ds.delisted_on("2330", date(2018, 5, 5))) is None


def test_incomplete_delisted_lookup_is_not_reported_as_missing(monkeypatch):
    async def incomplete():
        raise ds.UpstreamFetchError("temporary source failure")

    monkeypatch.setattr(ds, "load_delisted_table", incomplete)
    with pytest.raises(ds.UpstreamFetchError, match="temporary source failure"):
        asyncio.run(ds.delisted_on("unknown", date(2018, 5, 5)))


@pytest.mark.real_delisted
def test_load_caches_only_complete_lists(monkeypatch):
    async def basic():
        return CURRENT

    async def twse():
        return TWSE_ROWS

    truncated = {"tables": [{**TPEX_PAYLOAD["tables"][0], "totalCount": 99}]}
    payloads = [truncated, TPEX_PAYLOAD]

    async def tpex():
        return payloads.pop(0)

    monkeypatch.setattr(ds, "MIN_COUNTS", {"上市": 3, "上櫃": 1})   # fixture 規模；DELISTED 是 3 上市、1 上櫃
    monkeypatch.setattr(ds, "load_basic_table", basic)
    monkeypatch.setattr(ds, "_fetch_twse_rows", twse)
    monkeypatch.setattr(ds, "_fetch_tpex_payload", tpex)
    with pytest.raises(ds.UpstreamFetchError):
        asyncio.run(ds.load_delisted_table())
    assert "merged" not in ds._cache                                # TPEx 截斷 → 不快取或回傳部分清單
    second = asyncio.run(ds.load_delisted_table())
    assert second == DELISTED and ds._cache["merged"] == DELISTED


@pytest.mark.real_delisted
def test_load_rejects_nonempty_but_truncated_twse_list(monkeypatch):
    """TWSE 回非空但被截斷的名單（只有 1 筆有效列）、TPEx 完整：載入層要在快取前依每市場筆數下限拒絕，
    不能等 endpoint 的門檻（只回 503、擋不住 adapter 用的快取）。上游恢復後要能載入完整名單。"""
    async def basic():
        return CURRENT

    twse_payloads = [TWSE_ROWS[:1], TWSE_ROWS]

    async def twse():
        return twse_payloads.pop(0)

    async def tpex():
        return TPEX_PAYLOAD

    monkeypatch.setattr(ds, "MIN_COUNTS", {"上市": 3, "上櫃": 1})
    monkeypatch.setattr(ds, "load_basic_table", basic)
    monkeypatch.setattr(ds, "_fetch_twse_rows", twse)
    monkeypatch.setattr(ds, "_fetch_tpex_payload", tpex)
    with pytest.raises(ds.UpstreamFetchError, match="incomplete"):
        asyncio.run(ds.load_delisted_table())
    assert "merged" not in ds._cache
    assert asyncio.run(ds.load_delisted_table()) == DELISTED


def test_min_counts_ignore_depositary_receipts():
    table = {"9103": {"company_name": "美德醫療-DR", "market": "上市"}, "2325": {"company_name": "矽品", "market": "上市"}}
    assert ds.market_counts(table) == {"上市": 1, "上櫃": 0}
    assert ds.short_markets(table) == {"上市": 1, "上櫃": 0}


@pytest.mark.real_delisted
def test_load_does_not_cache_when_one_market_fails(monkeypatch):
    async def basic():
        return CURRENT

    async def twse():
        raise RuntimeError("TWSE down")

    async def tpex():
        return TPEX_PAYLOAD

    monkeypatch.setattr(ds, "load_basic_table", basic)
    monkeypatch.setattr(ds, "_fetch_twse_rows", twse)
    monkeypatch.setattr(ds, "_fetch_tpex_payload", tpex)
    with pytest.raises(ds.UpstreamFetchError):
        asyncio.run(ds.load_delisted_table())
    assert "merged" not in ds._cache


@pytest.mark.real_delisted
def test_load_does_not_cache_when_current_list_is_incomplete(monkeypatch):
    async def basic():
        raise ds.UpstreamFetchError("listed-company list is incomplete")

    monkeypatch.setattr(ds, "load_basic_table", basic)
    monkeypatch.setattr(ds, "_fetch_twse_rows", lambda: asyncio.sleep(0, result=TWSE_ROWS))
    monkeypatch.setattr(ds, "_fetch_tpex_payload", lambda: asyncio.sleep(0, result=TPEX_PAYLOAD))
    with pytest.raises(ds.UpstreamFetchError, match="listed-company list is incomplete"):
        asyncio.run(ds.load_delisted_table())
    assert "merged" not in ds._cache


# ---------- adapter：現行清單查不到 → 已下市名單 ----------

async def _no_basic():
    return {}


def test_ohlcv_resolves_delisted_market_by_date(monkeypatch):
    _patch_delisted(monkeypatch)
    monkeypatch.setattr(ohlcv, "load_basic_table", _no_basic)
    assert asyncio.run(ohlcv._resolve_market("9999", date(2015, 5, 1))) == "上櫃"
    assert asyncio.run(ohlcv._resolve_market("9999", date(2020, 5, 1))) == "上市"
    assert asyncio.run(ohlcv._resolve_market("9999", date(2024, 2, 1))) is None
    assert asyncio.run(ohlcv._resolve_market("9999")) is None        # 沒給日期：維持舊行為


def test_institutional_uses_delisted_market(monkeypatch):
    _patch_delisted(monkeypatch)
    monkeypatch.setattr(inst, "load_basic_table", _no_basic)
    seen = []

    async def fake_fetch(mkt, d, client=None):
        seen.append(mkt)
        return {"5820": {"stock_name": "日盛金", "total_institutional_net_buy_sell": 33}}

    monkeypatch.setattr(inst, "_fetch_per_day_market", fake_fetch)
    out = asyncio.run(inst.get_institutional_net_buy_sell("5820", date(2022, 5, 5)))
    assert out["found"] is True and out["market"] == "上櫃" and seen and set(seen) == {"上櫃"}
    after = asyncio.run(inst.get_institutional_net_buy_sell("5820", date(2022, 12, 5)))
    assert after["found"] is False                                    # 終止日之後


def test_sbl_accepts_delisted_before_delisting_date(monkeypatch):
    _patch_delisted(monkeypatch)
    monkeypatch.setattr(sbl, "load_basic_table", _no_basic)
    calls = []

    async def fake_window(stock, start, end):
        calls.append((stock, start, end))
        return [{"completion_date": "2017-05-03", "stock_id": stock}]

    monkeypatch.setattr(sbl, "_fetch_window", fake_window)
    assert asyncio.run(sbl.get_sbl_history("2325", date(2017, 5, 5)))["found"] is True
    calls.clear()
    assert asyncio.run(sbl.get_sbl_history("2325", date(2018, 5, 5)))["found"] is False
    assert calls == []                                                # 終止後不打上游


def test_foreign_ownership_market_of_delisted(monkeypatch):
    _patch_delisted(monkeypatch)
    monkeypatch.setattr(fo, "load_basic_table", _no_basic)
    assert asyncio.run(fo.market_of("5820", date(2022, 5, 5))) == "上櫃"
    assert asyncio.run(fo.market_of("5820")) is None


def test_company_valuation_uses_shares_on_date_for_delisted(monkeypatch):
    _patch_delisted(monkeypatch)
    monkeypatch.setattr(vs, "load_basic_table", _no_basic)
    d = date(2017, 5, 5)
    markets = []

    async def fake_latest(day, *args, market="上市", **kwargs):
        markets.append(market)
        return d, {"2325": {"stock_name": "矽品", "close_price": 48.6, "per": 16.25, "pbr": 2.25, "dividend_yield": 3.6}}

    async def fake_qfiis(day):
        assert day == d
        return {"2325": {"issued_shares": 3_116_361_139.0}}

    monkeypatch.setattr(vs, "_fetch_latest_trading_day", fake_latest)
    monkeypatch.setattr(fo, "_fetch_day", fake_qfiis)
    out = asyncio.run(vs.get_company_valuation("2325", d))
    assert out["found"] is True and set(markets) == {"上市"}
    assert "issued shares on data_date" in out["calculation_method"]   # 股數來源寫在回應裡，不是 paid_in_capital / 10
    c = out["constituent"]
    assert c["eps_ttm"] == pytest.approx(48.6 / 16.25)
    assert c["estimated_shares"] == pytest.approx(3_116_361_139.0)


def test_company_valuation_delisted_without_shares_is_no_shares(monkeypatch):
    _patch_delisted(monkeypatch)
    monkeypatch.setattr(vs, "load_basic_table", _no_basic)
    d = date(2022, 5, 5)

    async def fake_latest(day, *args, market="上市", **kwargs):
        assert market == "上櫃"
        return d, {"5820": {"stock_name": "日盛金", "close_price": 11.65, "per": 4.45, "pbr": 0.89, "dividend_yield": 0.7}}

    async def tpex_day(day):
        return {"6488": {"issued_shares": 1_000.0}}     # day file fetched, but 5820 is not in it

    monkeypatch.setattr(vs, "_fetch_latest_trading_day", fake_latest)
    monkeypatch.setattr(fo, "_fetch_tpex_day", tpex_day)
    out = asyncio.run(vs.get_company_valuation("5820", d))
    assert out["found"] is False and out["reason"] == "no_shares"


def test_company_valuation_empty_share_day_is_upstream_error(monkeypatch):
    """An empty day file on a trading day is an upstream failure, not "no shares" (no 404 frozen in pop)."""
    from app.sources import UpstreamFetchError

    _patch_delisted(monkeypatch)
    monkeypatch.setattr(vs, "load_basic_table", _no_basic)
    d = date(2022, 5, 5)

    async def fake_latest(day, *args, market="上市", **kwargs):
        return d, {"5820": {"stock_name": "日盛金", "close_price": 11.65, "per": 4.45, "pbr": 0.89, "dividend_yield": 0.7}}

    async def empty_tpex_day(day):
        return {}

    monkeypatch.setattr(vs, "_fetch_latest_trading_day", fake_latest)
    monkeypatch.setattr(fo, "_fetch_tpex_day", empty_tpex_day)
    with pytest.raises(UpstreamFetchError, match="no rows for trading day"):
        asyncio.run(vs.get_company_valuation("5820", d))


def test_company_valuation_propagates_share_source_failure(monkeypatch):
    from app.sources import UpstreamFetchError

    _patch_delisted(monkeypatch)
    monkeypatch.setattr(vs, "load_basic_table", _no_basic)
    d = date(2022, 5, 5)

    async def fake_latest(day, *args, market="上市", **kwargs):
        return d, {"5820": {"stock_name": "日盛金", "close_price": 11.65, "per": 4.45, "pbr": 0.89, "dividend_yield": 0.7}}

    async def failed_tpex_day(day):
        raise UpstreamFetchError("temporary timeout")

    monkeypatch.setattr(vs, "_fetch_latest_trading_day", fake_latest)
    monkeypatch.setattr(fo, "_fetch_tpex_day", failed_tpex_day)
    with pytest.raises(UpstreamFetchError, match="temporary timeout"):
        asyncio.run(vs.get_company_valuation("5820", d))
