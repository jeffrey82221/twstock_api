"""app/material_info_source.py — OpenAPI parsing, the create-only archive, coverage, and "not collected" vs "none".

Fixtures are rows of the real TWSE / TPEx OpenAPI responses read on 2026-12-24 (whole rows, fewer of them)."""
import asyncio
import gzip
import json
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import httpx
import pytest

from app import material_info_source as src
from app import mops_material_info_source as mops
from app.sources import UpstreamFetchError

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures" / "material_info"
FILES = {"sii": "twse_t187ap04_L_20261222_cut.json", "otc": "tpex_t187ap04_O_20261222_cut.json"}
DAY = date(2026, 12, 22)
REAL_CLIENT = httpx.AsyncClient


def _rows(market):
    return json.loads((FIXTURES / FILES[market]).read_text(encoding="utf-8"))


def _on(market, day, issued, rows=None):
    """The fixture rows moved to another day, in the upstream's ROC format."""
    roc = lambda d: str(int(d.strftime("%Y%m%d")) - 19110000)  # noqa: E731
    issued_key = "出表日期" if market == "sii" else "Date"
    return [{**r, "發言日期": roc(day), issued_key: roc(issued)} for r in (rows or _rows(market))]


def _at(*args):
    return datetime(*args, tzinfo=src.TAIPEI)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv(src.ARCHIVE_ENV, str(tmp_path / "archive"))
    monkeypatch.delenv(mops.ENABLE_ENV, raising=False)
    monkeypatch.setattr(src, "RETRY_WAIT_S", 0)
    _clock(monkeypatch, _at(2026, 12, 23, 8, 0))

    class NoNetwork:
        def __init__(self, *args, **kwargs):
            raise AssertionError("network access")

    monkeypatch.setattr(httpx, "AsyncClient", NoNetwork)


def _clock(monkeypatch, moment):
    monkeypatch.setattr(src, "now_taipei", lambda: moment)


def _serve(monkeypatch, *answers):
    """Answer each GET with a (status, body) pair or an exception. Returns the requested URLs."""
    calls, queue = [], list(answers)

    def handler(request):
        calls.append(str(request.url))
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer[0], content=answer[1].encode())

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw))
    return calls


def _files():
    return {p.name: p.read_bytes() for p in src.archive_dir().rglob("*.json.gz")}


def _company(code, day=DAY):
    return asyncio.run(src.get_company_day(code, day))


def _reason(call):
    with pytest.raises(src.NotCollectedError) as error:
        asyncio.run(call)
    return error.value.reason


# ---------------------------------------------------------------- parsing

@pytest.mark.parametrize("market", ["sii", "otc"])
def test_both_layouts_give_the_same_fields(market):
    rows = _rows(market)
    src.store(market, rows, src.now_taipei())
    items = asyncio.run(src.get_market_day(market, DAY))["items"]
    assert len(items) == len(rows) and {i["market"] for i in items} == {market}
    for item in items:
        assert item["spoke_date"] == "2026-12-22" and item["announced_at"].startswith("2026-12-22T")
        assert item["fetched_at"] == "2026-12-23T08:00:00+08:00"
        assert item["stock_id"] and item["company_name"] and item["subject"] and item["description"]
        assert isinstance(item["clause"], int) and item["event_date"].startswith("20")
        assert "\r" not in item["subject"] + item["description"]
    assert [i["spoke_time"] for i in items] == sorted(i["spoke_time"] for i in items)


def test_known_row():
    src.store("sii", _rows("sii"), src.now_taipei())
    src.store("otc", _rows("otc"), src.now_taipei())
    item = _company("2327")["items"][0]
    assert (item["spoke_time"], item["session"], item["clause"]) == ("06:20:14", "before_open", 26)
    assert item["event_date"] == "2026-12-20" and item["subject"] == "本公司網路資安事件說明"


@pytest.mark.parametrize("rows, reason", [
    ([], "empty response"),
    ({"message": "x"}, "not a list"),
    ([{"出表日期": "1151223"}], "layout changed"),
    (_on("sii", DAY, date(2026, 12, 23))[:1] + _on("sii", date(2026, 12, 21), date(2026, 12, 23))[1:2], "expected one day"),
    (_on("sii", DAY, date(2026, 12, 22)), "implausible"),
    (_on("sii", date(2027, 1, 5), date(2027, 1, 6)), "implausible"),
])
def test_unusable_responses_are_failures_and_store_nothing(rows, reason):
    with pytest.raises(UpstreamFetchError, match=reason):
        src.store("sii", rows, src.now_taipei())
    assert _files() == {}


# ---------------------------------------------------------------- archive

def test_day_comes_from_the_response_not_from_the_clock(monkeypatch):
    _clock(monkeypatch, _at(2026, 12, 24, 1, 5))  # before the morning replacement: still the 22nd
    assert src.store("sii", _rows("sii"), src.now_taipei())["spoke_date"] == "2026-12-22"


def test_rerun_is_a_no_op_and_keeps_the_first_fetch_time(monkeypatch):
    src.store("sii", _rows("sii"), src.now_taipei())
    before = _files()
    _clock(monkeypatch, _at(2026, 12, 23, 20, 0))
    again = src.store("sii", list(reversed(_rows("sii"))), src.now_taipei())
    assert again["status"] == "already_collected" and again["new"] == 0
    assert _files() == before


def test_later_response_adds_a_snapshot_and_keeps_every_earlier_row(monkeypatch):
    rows = _rows("sii")
    src.store("sii", rows[:-1], src.now_taipei())
    before = _files()
    _clock(monkeypatch, _at(2026, 12, 23, 20, 0))
    rewritten = {**rows[0], "說明": "改寫後的說明"}
    result = src.store("sii", [rewritten, *rows[1:]], src.now_taipei())
    assert (result["status"], result["snapshot_no"], result["new"]) == ("collected", 2, 2)
    assert {k: v for k, v in _files().items() if k in before} == before          # first file untouched
    everything = asyncio.run(src.get_market_day("sii", DAY))["items"]
    first = asyncio.run(src.get_market_day("sii", DAY, 1))["items"]
    second = asyncio.run(src.get_market_day("sii", DAY, 2))["items"]
    assert len(first) == len(rows) - 1 and len(second) == 2 and len(everything) == len(rows) + 1
    assert {i["fetched_at"] for i in first} == {"2026-12-23T08:00:00+08:00"}
    assert {i["fetched_at"] for i in second} == {"2026-12-23T20:00:00+08:00"}
    assert not {i["announcement_id"] for i in first} & {i["announcement_id"] for i in second}
    assert _reason(src.get_market_day("sii", DAY, 3)) == "no_such_snapshot"


def test_simultaneous_collectors_do_not_overwrite_each_other(monkeypatch):
    rows, real_link, raced = _rows("sii"), src.os.link, []

    def link(source, target):
        if not raced:
            raced.append(target)
            with gzip.open(target, "wt", encoding="utf-8") as handle:       # the other collector wins number 1
                json.dump({"market": "sii", "spoke_date": "2026-12-22", "published_date": "2026-12-23",
                           "fetched_at": "2026-12-23T07:59:59+08:00", "rows": rows[:1]}, handle)
        return real_link(source, target)

    monkeypatch.setattr(src.os, "link", link)
    result = src.store("sii", rows, src.now_taipei())
    assert (result["snapshot_no"], result["new"]) == (2, len(rows) - 1)
    assert not list(src.archive_dir().rglob("*.tmp"))


def test_correction_and_original_are_both_kept():
    original = {**_rows("sii")[0], "主旨 ": "公告財務報告", "發言時間": "162259"}
    corrected = {**original, "主旨 ": "(更正)公告財務報告", "發言時間": "173040"}
    src.store("sii", [original, corrected], src.now_taipei())
    items = asyncio.run(src.get_market_day("sii", DAY))["items"]
    assert [(i["spoke_time"], i["correction_type"]) for i in items] == [("16:22:59", None), ("17:30:40", "更正")]


# ---------------------------------------------------------------- collecting

def test_collect_retries_a_cut_connection_and_logs_every_attempt(monkeypatch):
    body = json.dumps(_rows("otc"))
    calls = _serve(monkeypatch, httpx.RemoteProtocolError("peer closed"), (200, body[:500]), (200, body),
                   (503, ""), (503, ""), (503, ""))
    assert asyncio.run(src.collect("otc"))["status"] == "collected"
    assert calls == [src.URLS["otc"]] * 3
    failed = asyncio.run(src.collect("otc"))
    assert failed["status"] == "failed" and "503" in failed["error"]
    log = [json.loads(line) for line in (src.archive_dir() / "attempts.jsonl").read_text().splitlines()]
    assert [e["status"] for e in log] == ["collected", "failed"] and all(e["attempted_at"] for e in log)


def test_collect_does_not_retry_a_refusal(monkeypatch):
    calls = _serve(monkeypatch, (403, ""))
    assert asyncio.run(src.collect("sii"))["status"] == "failed"
    assert len(calls) == 1 and _files() == {}


def test_empty_response_is_not_a_day_without_announcements(monkeypatch):
    _serve(monkeypatch, *[(200, "[]")] * 3)
    assert asyncio.run(src.collect("sii"))["status"] == "failed"
    assert _files() == {} and src.coverage()["start_date"] is None


# ---------------------------------------------------------------- coverage, "not collected" vs "none"

def test_missed_and_pending_days_are_listed_per_market(monkeypatch):
    for day in (22, 24):
        moment = _at(2026, 12, day + 1, 8, 0)
        src.store("sii", _on("sii", date(2026, 12, day), date(2026, 12, day + 1)), moment)
    src.store("otc", _on("otc", date(2026, 12, 24), date(2026, 12, 25)), _at(2026, 12, 25, 8, 0))
    _clock(monkeypatch, _at(2026, 12, 26, 8, 0))
    result = src.coverage()
    sii, otc = result["markets"]
    assert result["start_date"] == date(2026, 12, 22) and result["expected_through"] == date(2026, 12, 25)
    assert (sii["missed_dates"], sii["pending_dates"]) == ([date(2026, 12, 23)], [date(2026, 12, 25)])
    assert otc["missed_dates"] == [date(2026, 12, 22), date(2026, 12, 23)]       # late start of one market shows
    assert [(s["market"], s["spoke_date"], s["snapshot_no"]) for s in result["snapshots"]] == [
        ("sii", "2026-12-22", 1), ("sii", "2026-12-24", 1), ("otc", "2026-12-24", 1)]
    for day, reason in ((21, "before_start"), (23, "missed"), (25, "pending"), (26, "not_published")):
        assert _reason(src.get_market_day("sii", date(2026, 12, day))) == reason


def test_a_day_is_not_expected_before_the_morning_file(monkeypatch):
    src.store("sii", _rows("sii"), src.now_taipei())
    _clock(monkeypatch, _at(2026, 12, 24, 5, 0))
    assert src.coverage()["markets"][0]["pending_dates"] == []
    _clock(monkeypatch, _at(2026, 12, 24, 6, 0))
    assert src.coverage()["markets"][0]["pending_dates"] == [date(2026, 12, 23)]


def test_no_announcement_needs_both_markets():
    assert _reason(src.get_company_day("9999", DAY)) == "nothing_collected"
    src.store("sii", _rows("sii"), src.now_taipei())
    assert _company("2327")["found"]                                             # found: one market is enough
    with pytest.raises(src.NotCollectedError) as error:
        _company("9999")
    assert error.value.markets == ["otc"]
    src.store("otc", _rows("otc"), src.now_taipei())
    assert _company("9999")["found"] is False


# ---------------------------------------------------------------- the MOPS history crawler is off by default

def test_history_is_answered_without_touching_mops():
    assert mops.enabled() is False
    assert _reason(src.get_company_day("2330", date(2024, 11, 12))) == "nothing_collected"  # NoNetwork would raise
    for call in (mops.load_day(date(2024, 11, 12)), mops._post_day(date(2024, 11, 12))):
        with pytest.raises(mops.MopsDisabledError):
            asyncio.run(call)


def test_history_uses_mops_only_when_enabled_and_never_enters_the_archive(monkeypatch, tmp_path):
    page = (Path(__file__).parent / "fixtures/mops_material_info/t05st02_20241112_cut.html").read_text(encoding="utf-8")
    monkeypatch.setenv(mops.ENABLE_ENV, "1")
    monkeypatch.setattr(mops, "CACHE_ROOT", tmp_path / "mops")

    async def post(day):
        return page

    monkeypatch.setattr(mops, "_post_day", post)
    result = _company("2330", date(2024, 11, 12))
    assert result["source"] == mops.SOURCE and result["items"][0]["snapshot_no"] is None
    assert result["items"][0]["fetched_at"] and _files() == {} and src.coverage()["snapshots"] == []


# ---------------------------------------------------------------- command line

def test_status_command_reports_gaps_without_network(tmp_path):
    src.store("sii", _rows("sii"), src.now_taipei())
    run = subprocess.run([sys.executable, "tools/collect_material_info.py", "--status"], cwd=ROOT,
                         capture_output=True, text=True)
    assert "start=2026-12-22" in run.stdout and "sii: 1 days" in run.stdout and "otc: 0 days" in run.stdout, run.stderr
    assert run.returncode == 2                                                   # nothing failed, but days are missing
