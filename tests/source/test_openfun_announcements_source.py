"""app/openfun_announcements_source.py — parsing, PIT fields, listing rule, gap marks, cache. Synthetic data only."""
import asyncio
from datetime import date, timedelta

import pytest

from app import delisted_source, openfun_client
from app import openfun_announcements_source as src
from app.errors import UpstreamFetchError
from tests.source.openfun_data import DAY, answer, hit

LISTED = {"1111": {"listing_date": "20000101"}, "2222": {"listing_date": "20240507"}, "3333": {"listing_date": "20250101"}}


@pytest.fixture
def openfun(monkeypatch):
    replies, bodies = [], []

    async def request_json(method, url, json=None):
        bodies.append(json)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def basic():
        return LISTED

    async def left_tpex(stock_id):
        return {"3333": "2025-01-01"}.get(stock_id)

    monkeypatch.setattr(src.openfun_client, "request_json", request_json)
    monkeypatch.setattr(src, "load_basic_table", basic)
    monkeypatch.setattr(delisted_source, "left_tpex_on", left_tpex)
    return replies, bodies


def market(day=DAY):
    return asyncio.run(src.get_market_day(day))


def test_item_fields_and_known_time(openfun):
    openfun[0].append(answer([hit(clock="07:01:02", subject="更正本公司公告")]))
    body = market()
    item = body["items"][0]
    assert (item["stock_id"], item["seq_no"], item["announced_at"]) == ("1111", 1, "2024-05-06T07:01:02+08:00")
    assert item["session"] == "before_open" and item["correction_type"] == "更正"
    assert item["clause"] == 51 and item["event_date"] == "2024-05-06" and item["description"] == "第一行\n第二行"
    assert body["found"] and body["is_settled"] and "OpenFun" in body["source"] and "MOPS" in body["source"]
    assert "存活者偏誤" in body["scope"] and "上市櫃前" in body["scope"]


def test_request_leaves_out_the_spokesperson(openfun):
    openfun[0].append(answer([]))
    market()
    fields = openfun[1][0]["_source"]
    assert "detail.說明" in fields and "detail" not in fields and not [f for f in fields if "發言人" in f]


def test_a_row_without_text_is_marked_not_dropped(openfun):
    openfun[0].append(answer([hit(text=None), hit(seq=2, text="  ")]))
    body = market()
    assert [(i["has_detail"], i["description"]) for i in body["items"]] == [(False, None)] * 2
    assert body["no_detail_count"] == 2


def test_corrections_are_separate_rows_and_copies_are_merged(openfun):
    openfun[0].append(answer([hit(), hit(seq=2, subject="更正測試主旨"), hit(text=None, market=None)]))
    items = market()["items"]
    assert [(i["seq_no"], i["has_detail"], i["openfun_market"]) for i in items] == [(1, True, "上市"), (2, True, "上市")]


def test_listing_is_decided_by_the_official_list(openfun):
    """2222 lists the day after; 3333 was on TPEx before TWSE; 4444 is unknown (emerging market)."""
    openfun[0].append(answer([hit(c, market=None) for c in ("1111", "2222", "3333", "4444")]))
    body = market()
    assert [(i["stock_id"], i["listing_basis"]) for i in body["items"]] == [("1111", "official_list"), ("3333", "official_list")]
    assert body["excluded_count"] == 2 and body["count"] == 2


def test_openfun_market_is_only_the_fallback(openfun):
    openfun[0].append(answer([hit("4444", market="上櫃"), hit("5555", market="興櫃")]))
    assert [(i["stock_id"], i["listing_basis"]) for i in market()["items"]] == [("4444", "openfun_market")]


def test_an_unavailable_official_list_is_an_error_not_an_unfiltered_day(openfun, monkeypatch):
    async def fail():
        raise UpstreamFetchError("list down")
    monkeypatch.setattr(src, "load_basic_table", fail)
    openfun[0].append(answer([hit(market=None)]))
    with pytest.raises(UpstreamFetchError, match="list down"):
        market()


# ---- gaps ----

def _bins(**counts):
    bins = [0] * 144
    for name, count in counts.items():
        start, end = (int(x) for x in name[1:].split("_"))
        bins[start:end] = [count] * (end - start)
    return bins


def test_a_long_hole_between_busy_periods_is_suspected():
    assert src.find_gaps(_bins(b60_72=60, b74_90=40)) == [{"from": "12:00", "to": "12:20"}]


@pytest.mark.parametrize("bins", [
    _bins(b60_72=6, b78_90=9),        # an ordinary lunch break
    _bins(b60_110=300),               # nothing after 18:20 is not a hole: no busy period follows
    [0] * 144,                        # holiday
])
def test_ordinary_quiet_periods_are_not(bins):
    assert src.find_gaps(bins) == []


def test_gap_marks_reach_the_answer(openfun):
    openfun[0].append(answer([hit()], bins={"11:40": 90, "11:50": 90, "12:20": 90, "12:30": 90}))
    body = market()
    assert body["coverage_status"] == "gap_suspected" and body["coverage_gaps"] == [{"from": "12:00", "to": "12:20"}]


def test_days_compared_with_the_official_page():
    busy = _bins(b60_72=60, b80_90=60)
    assert src.coverage(date(2022, 11, 10), [0] * 144) == ("gap_confirmed", [{"from": "17:10", "to": "17:30"}])
    assert src.coverage(date(2026, 11, 12), [0] * 144) == ("gap_confirmed", [{"from": "10:20", "to": "16:00"}])
    assert src.coverage(min(src.CHECKED_COMPLETE), busy) == ("no_gap_found", [])


def test_late_night_mark(openfun):
    openfun[0].extend([answer([]), answer([])])
    assert market(date(2022, 6, 30))["late_night_incomplete"] is False
    body = market(date(2022, 7, 1))
    assert body["late_night_incomplete"] is True and body["found"] is False


# ---- completeness of one read ----

def test_pages_until_every_row_is_read(openfun):
    openfun[0].extend([answer([hit(seq=1), hit(seq=2)], bins={"17:30": 9}, material=3), answer([hit(seq=3)])])
    body = market()
    assert body["count"] == 3 and body["all_types_count"] == 9
    assert openfun[1][1]["search_after"] == hit(seq=2)["sort"]


@pytest.mark.parametrize("bad", [
    {**answer([hit()]), "timed_out": True},
    {**answer([hit()]), "_shards": {"failed": 1}},
    {"hits": {}},
    answer([hit(day=DAY + timedelta(days=1))]),
    answer([hit(hyperlink="https://example.invalid/none")]),
    answer([hit(spoke_at="2024-05-06T17:30:06+08:00")]),
])
def test_a_partial_or_changed_answer_is_an_error(openfun, bad):
    openfun[0].append(bad)
    with pytest.raises(UpstreamFetchError):
        market()
    assert not list(src.CACHE_ROOT.rglob("*.gz"))


def test_missing_rows_are_an_error(openfun):
    openfun[0].extend([answer([hit()], material=2), answer([])])
    with pytest.raises(UpstreamFetchError, match="1 rows, 2 announced"):
        market()


def test_settled_days_are_kept_and_recent_days_are_not(openfun, monkeypatch):
    openfun[0].extend([answer([hit()]), answer([])])
    market(), market()
    assert len(openfun[1]) == 1 and len(list(src.CACHE_ROOT.rglob("*.gz"))) == 1
    monkeypatch.setattr(src, "taipei_today", lambda: DAY + timedelta(days=3))
    assert market(DAY + timedelta(days=1))["is_settled"] is False
    assert len(list(src.CACHE_ROOT.rglob("*.gz"))) == 1


def test_missing_token_is_not_recorded_as_an_upstream_error(openfun, monkeypatch):
    recorded = []
    monkeypatch.setattr(src, "_record_source_error", recorded.append)
    openfun[0].extend([openfun_client.OpenFunTokenMissing("no token"), openfun_client.OpenFunRefused("HTTP 429")])
    with pytest.raises(openfun_client.OpenFunTokenMissing):
        market()
    with pytest.raises(openfun_client.OpenFunRefused):
        market()
    assert [e.is_rate_limited for e in recorded] == [True]


@pytest.mark.real_delisted
def test_left_tpex_on_knows_transfers_of_current_companies(monkeypatch):
    async def twse():
        return [{"Code": "9001", "Company": "甲", "DelistingDate": "110/01/02"}]

    async def tpex():
        return {"tables": [{"fields": ["股票代號", "公司名稱", "終止上櫃日期", "終止上櫃原因"], "totalCount": 1,
                            "data": [["3333", "乙", "114-01-01", "轉上市"]]}]}

    async def basic():
        return LISTED

    monkeypatch.setattr(delisted_source, "_fetch_twse_rows", twse)
    monkeypatch.setattr(delisted_source, "_fetch_tpex_payload", tpex)
    monkeypatch.setattr(delisted_source, "load_basic_table", basic)
    monkeypatch.setattr(delisted_source, "MIN_COUNTS", {"上市": 1, "上櫃": 0})
    assert asyncio.run(delisted_source.left_tpex_on("3333")) == "2025-01-01"
    assert asyncio.run(delisted_source.left_tpex_on("1111")) is None
