"""I043: on ex-rights/ex-dividend days TWSE MI_INDEX writes the direction column as `X` and the
price-difference column as `0.00`. The adapter kept 0.00, so the current-month table recorded
ex-dividend days as unchanged (智邦 2345 closed 1,565 vs reference 1,711.19 on 2026-12-04 and got
change 0.0). STOCK_DAY writes `X0.00` in one cell and already parses to None; both paths must agree.
TPEx writes `除息`／`除權` text in the change column and already parses to None (contract test)."""
from __future__ import annotations

from datetime import date

import app.ohlcv_source as ohlcv

# 2026-12-04 MI_INDEX type=ALLBUT0999 CSV (verbatim header + rows, fetched 2026-12-05)
MI_INDEX_20261204 = "\n".join([
    '"115年12月04日每日收盤行情(全部(不含權證、牛熊證))"',
    '"證券代號","證券名稱","成交股數","成交筆數","成交金額","開盤價","最高價","最低價","收盤價","漲跌(+/-)","漲跌價差","最後揭示買價","最後揭示買量","最後揭示賣價","最後揭示賣量","本益比",',
    '="00632R","元大台灣50反1","352,563,939","28,632","3,733,598,106","10.40","10.79","10.39","10.79","+","0.32","10.78","1,239","10.79","7,690","0.00",',
    '="00638R","元大滬深300反1","12,693","4","93,681","7.37","7.42","7.37","7.42"," ","0.00","7.48","368","7.50","413","0.00",',
    '"2330","台積電","29,037,807","125,779","66,440,832,805","2,330.00","2,335.00","2,255.00","2,260.00","-","55.00","2,260.00","58","2,265.00","896","23.00",',
    '"2345","智邦","5,176,911","14,344","8,528,876,065","1,740.00","1,770.00","1,565.00","1,565.00","X","0.00","1,565.00","14","1,570.00","19","21.43",',
    '"3701","大眾控","9,814,626","7,386","629,533,616","66.10","68.00","61.00","61.00","X","0.00","61.00","88","61.10","2","0.00",',
    "",
])


def _parsed():
    return ohlcv._parse_twse_mi_index_csv(MI_INDEX_20261204, date(2026, 12, 4))


def test_mi_index_ex_dividend_change_is_none():
    out = _parsed()
    assert out["2345"]["change"] is None and out["2345"]["close"] == 1565.0
    assert out["3701"]["change"] is None and out["3701"]["close"] == 61.0


def test_mi_index_signed_and_unchanged_rows_keep_values():
    out = _parsed()
    assert out["2330"]["change"] == -55.0
    assert out["00632R"]["change"] == 0.32
    assert out["00638R"]["change"] == 0.0          # blank direction = unchanged, not ex-dividend


def test_mi_index_matches_stock_day_contract():
    """STOCK_DAY writes the same day as `X0.00`; both paths must give None."""
    stock_day = ohlcv._normalize_twse_stock_day_rows(
        [["115/12/04", "5,176,911", "8,528,876,065", "1,740.00", "1,770.00", "1,565.00", "1,565.00", "X0.00", "14,344", ""]],
        "2345",
    )
    assert stock_day[0]["change"] is None
    assert _parsed()["2345"]["change"] == stock_day[0]["change"]


def test_tpex_ex_dividend_text_is_none_on_both_paths():
    # 6488 環球晶 2026-07-16 (cash ex-dividend), verbatim from TPEx (fetched 2026-12-05)
    trading_stock = ohlcv._normalize_tpex_trading_stock_rows(
        [["115/07/16", "6,939", "9,762,541", "1,420.00", "1,460.00", "1,355.00", "1,370.00", "除息", "17,230"]],
        "6488",
    )
    assert trading_stock[0]["change"] is None and trading_stock[0]["close"] == 1370.0
    row = ["6488", "環球晶", "1370.00", "除息 ", "1420.00", "1460.00", "1355.00", "1400.0",
           "6,939,000", "9,762,541,000", "17,230"]
    daily = ohlcv._parse_tpex_daily_quotes({"stat": "ok", "tables": [{"data": [row]}]}, date(2026, 7, 16))
    assert daily["6488"]["change"] is None and daily["6488"]["close"] == 1370.0
