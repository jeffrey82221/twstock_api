"""I051：上市／上櫃公司基本資料的 HTML 數字字元參照要解碼（3714 董事長「彭&#21452;浪」= 彭双浪）。"""
from __future__ import annotations

import asyncio

import pytest

import app.sources as src


def test_text_unescapes_numeric_character_references():
    assert src._text(" 彭&#21452;浪 ") == "彭双浪"
    assert src._text("黃俊&#21234;") == "黃俊勲"
    assert src._text("&#x53CC;") == "双"
    assert src._text(None) == ""
    assert src._text("台積電") == "台積電"


def test_load_basic_table_decodes_both_markets(monkeypatch):
    twse = [{"公司代號": "3714", "公司名稱": "富采控股股份有限公司", "公司簡稱": "富采", "董事長": "彭&#21452;浪",
             "總經理": "范&#29831;益", "住址": "新竹科學園區&#21147;行路", "實收資本額": "4000000000"}]
    tpex = [{"SecuritiesCompanyCode": "8070", "CompanyAbbreviation": "長華*", "GeneralManager": "黃俊&#21234;",
             "Paidin.Capital.NTDollars": "725648455"}]

    async def fake_get(url, source_name=None, **kwargs):
        return twse if url == src.TWSE_BASIC_URL else tpex

    monkeypatch.setattr(src, "_http_get", fake_get)
    monkeypatch.setattr(src, "_BASIC_MINIMUM_COUNTS", {"上市": 1, "上櫃": 1})
    src._basic_cache.clear()
    try:
        table = asyncio.run(src.load_basic_table())
    finally:
        src._basic_cache.clear()
    assert table["3714"]["chairman"] == "彭双浪"
    assert table["3714"]["general_manager"] == "范璇益"
    assert table["3714"]["address"] == "新竹科學園區力行路"
    assert table["8070"]["general_manager"] == "黃俊勲"
    assert all("&#" not in str(v) for row in table.values() for v in row.values())
