"""app/mops_material_info_source.py — t05st02 parser, day boundary, PIT fields, cache and failure rules.

Fixtures are written by hand: the markup follows the MOPS page, every company, code and text is made up.
The live contract tests (tests/upstream) check the real page."""
import asyncio
import re
from datetime import date
from pathlib import Path

import httpx
import pytest

from app import mops_material_info_source as src
from app.sources import UpstreamFetchError

FIXTURES = Path(__file__).parent / "fixtures" / "mops_material_info"
DAY = date(2024, 11, 12)


def _page(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(src, "CACHE_ROOT", tmp_path)
    monkeypatch.setattr(src, "MIN_REQUEST_INTERVAL_S", 0)
    monkeypatch.setattr(src, "taipei_today", lambda: date(2026, 12, 24))
    src._today_cache.clear()


def _serve(monkeypatch, *answers):
    """Replace the POST; each answer is a page or an exception. Returns the list of requested days."""
    calls, queue = [], list(answers)

    async def fake(day):
        calls.append(day)
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(src, "_post_day", fake)
    return calls


def _status_error(code):
    request = httpx.Request("POST", src.T05ST02_URL)
    return httpx.HTTPStatusError("x", request=request, response=httpx.Response(code, request=request))


def test_parses_fields_of_an_announcement():
    row = next(r for r in src.parse_day(_page("t05st02_20241112.html"), DAY)
               if r["stock_id"] == "T001" and r["subject"] == "測試主旨：甲公司第一則")
    assert row["company_name"] == "虛構甲"
    assert (row["market"], row["market_name"]) == ("sii", "上市")
    assert (row["spoke_date"], row["spoke_time"]) == ("2024-11-12", "18:08:52")
    assert row["announced_at"] == "2024-11-12T18:08:52+08:00"
    assert row["session"] == "after_close"
    assert row["event_date"] == "2024-11-12"
    assert (row["clause"], row["seq_no"]) == (51, 1)
    assert row["description"] == "1.說明:自編測試內容，不是真實公告。\n2.第二行:多行說明\n3.第三行:無"


def test_every_market_is_returned_with_its_label():
    rows = src.parse_day(_page("t05st02_20241112.html"), DAY)
    assert {r["market"]: r["market_name"] for r in rows} == {
        "sii": "上市", "otc": "上櫃", "rotc": "興櫃", "pub": "公開發行"}


def test_correction_and_original_are_separate_rows():
    rows = [r for r in src.parse_day(_page("t05st02_20241112.html"), DAY) if r["stock_id"] == "T003"]
    assert [(r["spoke_time"], r["seq_no"], r["correction_type"]) for r in rows] == [
        ("10:15:00", 1, None), ("19:30:00", 2, "更正")]


def test_previous_evening_rows_belong_to_the_previous_day():
    """The page says 本日重大訊息包含前一日17:30以後之訊息."""
    page = _page("t05st02_20241112.html")
    assert "value='20241111'" in page
    rows = src.parse_day(page, DAY)
    assert rows and {r["spoke_date"] for r in rows} == {"2024-11-12"}
    weekend = src.parse_day(_page("t05st02_20241117.html"), date(2024, 11, 17))
    assert [r["stock_id"] for r in weekend] and len(weekend) == 2      # 3 rows on the page, 1 from Saturday 18:04


def test_html_entities_are_decoded():
    texts = [r["subject"] + r["description"] for r in src.parse_day(_page("t05st02_20241112.html"), DAY)]
    assert any("A&B" in t and "X&Y" in t for t in texts)
    assert not any("&amp;" in t for t in texts)


def test_rows_are_unique_and_in_time_order():
    rows = src.parse_day(_page("t05st02_20241112.html"), DAY)
    keys = [(r["stock_id"], r["spoke_date"], r["spoke_time"], r["seq_no"]) for r in rows]
    assert len(set(keys)) == len(keys)
    assert [r["spoke_time"] for r in rows] == sorted(r["spoke_time"] for r in rows)


def test_no_data_page_is_an_empty_day():
    assert src.parse_day(_page("t05st02_empty.html"), date(2026, 12, 25)) == []


@pytest.mark.parametrize("page, reason", [
    ("<html>因為安全性考量，您所執行的頁面無法呈現。</html>", "blocked"),
    ("<html><body>maintenance</body></html>", "unexpected"),
    ("", "unexpected"),
])
def test_other_pages_without_rows_are_failures_not_empty_days(page, reason):
    with pytest.raises(UpstreamFetchError, match=reason):
        src.parse_day(page, DAY)


def test_truncated_page_changed_layout_and_wrong_day_are_failures():
    page = _page("t05st02_20241112.html")
    with pytest.raises(UpstreamFetchError, match="truncated"):
        src.parse_day(page[: len(page) * 2 // 3], DAY)
    with pytest.raises(UpstreamFetchError, match="layout"):
        src.parse_day(page.replace("name='h18'", "name='x18'"), DAY)
    with pytest.raises(UpstreamFetchError, match="發言日期"):
        src.parse_day(page, date(2024, 11, 20))


def test_blank_values_become_none():
    page = re.sub(r"(name='h\d[67]' value=')\d+'", r"\g<1>0'", _page("t05st02_20241117.html"))
    row = next(r for r in src.parse_day(page, date(2024, 11, 17)) if r["stock_id"] == "T006")
    assert row["event_date"] is None and row["clause"] is None


def test_unrecorded_time_has_no_announced_at():
    """1993-06-15, 2015: MOPS holds time `0`. Midnight would make it look known before the open."""
    page = re.sub(r"(name='h\d3' value=')\d+'", r"\g<1>0'", _page("t05st02_20241117.html"))
    rows = src.parse_day(page, date(2024, 11, 17))
    assert rows and all(r["spoke_time"] is None and r["announced_at"] is None and r["session"] is None for r in rows)


@pytest.mark.parametrize("raw, clock, session", [
    ("62014", "06:20:14", "before_open"), ("85959", "08:59:59", "before_open"),
    ("90000", "09:00:00", "trading_hours"), ("133000", "13:30:00", "trading_hours"),
    ("133001", "13:30:01", "after_close"), ("1", "00:00:01", "before_open"), ("0", None, None), ("000000", None, None),
    ("", None, None), ("250000", None, None), ("-", None, None),
])
def test_clock_and_session(raw, clock, session):
    assert src._hhmmss(raw) == clock
    assert src.session_of(src._hhmmss(raw)) == session


def test_correction_type_comes_from_the_subject():
    assert src.correction_type("(更正)測試主旨") == "更正"
    assert src.correction_type("(補充公告)測試主旨") == "補充"
    assert src.correction_type("測試主旨") is None


def test_company_day_filters_by_stock_and_keeps_every_announcement(monkeypatch):
    calls = _serve(monkeypatch, _page("t05st02_20241112.html"))
    company = asyncio.run(src.get_company_day("T001", DAY))
    market = asyncio.run(src.get_market_day(DAY))
    unknown = asyncio.run(src.get_company_day("9999", DAY))
    assert company["found"] and company["data_date"] == "2024-11-12" and company["is_complete"]
    assert company["count"] == len(company["items"]) == sum(r["stock_id"] == "T001" for r in market["items"]) == 2
    assert not unknown["found"] and unknown["items"] == [] and unknown["data_date"] is None
    assert calls == [DAY]                                              # one request serves the whole market


def test_finished_day_is_never_overwritten_by_a_later_page(monkeypatch):
    first = _page("t05st02_20241112.html")
    calls = _serve(monkeypatch, first, first.replace("甲公司第一則", "改寫後的主旨"))
    assert first != first.replace("甲公司第一則", "改寫後的主旨")
    before, _ = asyncio.run(src.load_day(DAY))
    after, _ = asyncio.run(src.load_day(DAY))
    assert before == after and len(calls) == 1


def test_today_is_incomplete_and_not_written_to_disk(monkeypatch, tmp_path):
    monkeypatch.setattr(src, "taipei_today", lambda: DAY)
    calls = _serve(monkeypatch, _page("t05st02_20241112.html"), _page("t05st02_20241112.html"))
    result = asyncio.run(src.get_market_day(DAY))
    assert result["found"] and result["is_complete"] is False
    assert not list(tmp_path.rglob("*.gz"))
    asyncio.run(src.load_day(DAY))
    assert len(calls) == 1                                             # memory cache within the TTL
    monkeypatch.setattr(src, "taipei_today", lambda: date(2024, 11, 13))
    assert asyncio.run(src.load_day(DAY))[1] is True                   # the day ended: read again and keep
    assert len(calls) == 2 and list(tmp_path.rglob("*.gz"))


def test_transient_failure_is_retried_then_reported_and_not_cached(monkeypatch, tmp_path):
    calls = _serve(monkeypatch, _status_error(503), _page("t05st02_20241112.html"))
    assert asyncio.run(src.load_day(DAY))[0]
    assert len(calls) == 2
    other = date(2024, 11, 13)
    _serve(monkeypatch, httpx.ReadTimeout("t"), httpx.ReadTimeout("t"))
    with pytest.raises(UpstreamFetchError):
        asyncio.run(src.load_day(other))
    assert src._cache_read(other) is None


def test_block_is_not_retried(monkeypatch):
    calls = _serve(monkeypatch, _status_error(403))
    with pytest.raises(UpstreamFetchError):
        asyncio.run(src.load_day(DAY))
    assert len(calls) == 1
    calls = _serve(monkeypatch, "<html>FOR SECURITY REASONS, THIS PAGE CAN NOT BE ACCESSED.</html>")
    with pytest.raises(UpstreamFetchError, match="blocked"):
        asyncio.run(src.load_day(DAY))
    assert len(calls) == 1
