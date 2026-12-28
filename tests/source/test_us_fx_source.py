"""app/us_fx_source.py with an invented H.10 file: units for one dollar, holidays left out, and only rates already published."""
from datetime import date

import httpx
import pytest

from app import pit, us_fx_source as src, us_price_source as prices
from app.errors import UpstreamFetchError
from tests.source.us_macro_data import make_zip

ROWS = {"RXI_N.B.TA": [("2020-01-02", "30", "A"), ("2020-01-03", "-9999", "ND"), ("2020-01-06", "31", "A")],
        "RXI_N.B.CH": [("2020-01-02", "7", "A")], "RXI$US_N.B.EU": [("2020-01-02", "1.25", "A")], "RXI_N.B.JA": [("2020-01-02", "110", "A")]}


def file(rows=ROWS):
    series = "".join(f'<k:Series SERIES_NAME="{name}">' + "".join(
        f'<f:Obs OBS_STATUS="{status}" OBS_VALUE="{value}" TIME_PERIOD="{day}"/>' for day, value, status in found) + "</k:Series>" for name, found in rows.items())
    return make_zip({"H10_data.xml": f'<m xmlns:k="k" xmlns:f="f">{series}</m>', "H10_struct.xsd": "<x/>"})


@pytest.fixture
def store(monkeypatch, tmp_path):
    monkeypatch.setattr(prices, "STORE_DIR", tmp_path)
    monkeypatch.setattr(httpx, "get", lambda url, timeout: httpx.Response(200, content=file(), request=httpx.Request("GET", url)))


def test_parse():
    assert src.parse(file()) == {"TWD": {"2020-01-02": 30.0, "2020-01-06": 31.0}, "CNY": {"2020-01-02": 7.0}, "EUR": {"2020-01-02": 0.8}}


@pytest.mark.parametrize("content", [
    b"<html>", make_zip({"other.xml": "<x/>"}), make_zip({"H10_data.xml": "<a><b>"}), file({**ROWS, "RXI_N.B.CH": []}),
    file({**ROWS, "RXI_N.B.CH": [("2020-01-02", "7", "E")]}), file({**ROWS, "RXI_N.B.CH": [("2020-01-02", "0", "A")]})])
def test_damaged_file(content):
    with pytest.raises(ValueError):
        src.parse(content)


@pytest.mark.parametrize("day, expected", [
    ("2020-01-07", None), ("2020-01-08", ("2020-01-02", 30.0)), ("2020-01-14", ("2020-01-02", 30.0)), ("2020-01-15", ("2020-01-06", 31.0)),
    ("2020-01-27", ("2020-01-06", 31.0)), ("2020-01-28", None)])                # older than MAX_AGE_DAYS
def test_only_published_and_recent_rates(store, day, expected):
    assert src.rate_known_on("TWD", day) is None                               # nothing downloaded yet
    assert src.download() == "2020-01-02"                                      # the currency that ends first
    assert src.rate_known_on("TWD", day) == expected
    assert src.rate_known_on("RUB", day) is None


def test_failed_download_keeps_the_old_file(store, monkeypatch):
    src.download()
    monkeypatch.setattr(httpx, "get", lambda url, timeout: httpx.Response(503, request=httpx.Request("GET", url)))
    with pytest.raises(UpstreamFetchError):
        src.download()
    assert src.rate_known_on("TWD", "2020-01-08") == ("2020-01-02", 30.0)


def test_h10_available_date():
    """The week of Monday 2020-01-06 comes out on Monday the 13th, or on Tuesday after a holiday: Wednesday in Taipei."""
    assert {pit.h10_available_date(date(2020, 1, d)) for d in range(6, 11)} == {date(2020, 1, 15)}
