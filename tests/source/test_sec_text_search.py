"""app/sec_text_search.py: a failed or partial search is never "no results". Made-up answers; nothing is sent."""
import asyncio
from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest

from app import sec_client, sec_text_search as search
from app.errors import UpstreamFetchError

D = date.fromisoformat


def hit(n, filed="2026-03-12", **source):
    return {"_id": f"0009999999-26-{n:06d}:doc{n}.htm", "_source": {
        "ciks": ["0000000001"], "display_names": ["Example Devices Inc"], "file_date": filed, "file_type": "10-K",
        "form": "10-K", "period_ending": "2025-12-31", "items": [], **source}}


def answer(hits, total=None, relation="eq", **extra):
    return {"timed_out": False, "_shards": {"total": 50, "successful": 50, "failed": 0},
            "hits": {"total": {"value": len(hits) if total is None else total, "relation": relation}, "hits": hits}, **extra}


@pytest.fixture
def upstream(monkeypatch):
    """`state.reply(query)` answers; `query` holds the parameters of the request."""
    class State:
        calls = []
        reply = staticmethod(lambda query: answer([]))

    async def fetch_json(url, **kwargs):
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        State.calls.append(query)
        result = State.reply(query)
        if isinstance(result, Exception):
            raise result
        return result

    State.calls = []
    monkeypatch.setattr(sec_client, "fetch_json", fetch_json)
    monkeypatch.setattr(search, "RETRY_PAUSES_S", (0.0, 0.0))
    return State


def run(limit=100, **kwargs):
    return asyncio.run(search.search('"Exampletek"', D("2026-01-01"), D("2026-12-25"), ["10-K"], 1, limit=limit, **kwargs))


def test_a_result_with_its_link_and_the_latest_possible_publication_time(upstream):
    upstream.reply = lambda q: answer([hit(1)])
    out = run()
    row = out["items"][0]
    assert (out["total"], out["is_truncated"], out["total_is_lower_bound"]) == (1, False, False)
    assert row["url"] == "https://www.sec.gov/Archives/edgar/data/1/000999999926000001/doc1.htm"
    # Filed on the 12th, no acceptance time: 22:00 Eastern, the next morning in Taipei.
    assert (row["available_date"], row["available_basis"]) == ("2026-03-13", "filing_date")
    assert upstream.calls[0] == {"q": '"Exampletek"', "dateRange": "custom", "startdt": "2026-01-01", "enddt": "2026-12-25",
                                 "from": "0", "forms": "10-K", "ciks": "0000000001"}


@pytest.mark.parametrize("body", [
    answer([hit(1)], timed_out=True),
    answer([], _shards={"total": 50, "successful": 49, "failed": 1}),
    {"error": "x"},                                       # what upstream sends beyond the 10,000th result
    answer([{"_id": "nonsense", "_source": {}}]),
])
def test_a_partial_or_strange_answer_is_an_error(upstream, body):
    upstream.reply = lambda q: body
    with pytest.raises(UpstreamFetchError):
        run()


def test_http_500_is_tried_again_and_then_reported(upstream):
    replies = [UpstreamFetchError("HTTP 500"), answer([hit(1)])]
    upstream.reply = lambda q: replies.pop(0)
    assert run()["total"] == 1
    upstream.reply = lambda q: UpstreamFetchError("HTTP 500")
    with pytest.raises(UpstreamFetchError):
        run()


def test_a_refusal_is_not_tried_again(upstream):
    upstream.reply = lambda q: sec_client.SecBlocked("HTTP 429")
    with pytest.raises(sec_client.SecBlocked):
        run()
    assert len(upstream.calls) == 1


def test_a_query_upstream_rejects(upstream):
    upstream.reply = lambda q: sec_client.SecBadRequest("HTTP 400")
    with pytest.raises(search.BadQuery):
        run()


def test_truncation_is_said(upstream):
    upstream.reply = lambda q: answer([hit(int(q["from"]) + i) for i in range(100)], total=250)
    out = run(limit=150)
    assert (out["total"], out["count"], out["is_truncated"]) == (250, 150, True)
    assert [q["from"] for q in upstream.calls] == ["0", "100"]
    upstream.reply = lambda q: answer([hit(1)], total=10_000, relation="gte")
    out = run(limit=1)
    assert out["total_is_lower_bound"] and out["is_truncated"]


def test_search_all_reads_every_page_and_splits_the_dates_when_there_are_too_many(upstream):
    def reply(q):
        if (q["startdt"], q["enddt"]) == ("2026-01-01", "2026-01-04"):
            return answer([hit(0)], total=10_000, relation="gte")
        first = 1000 if q["startdt"] == "2026-01-03" else 0
        return answer([hit(first + n) for n in range(int(q["from"]), min(int(q["from"]) + 100, 120))], total=120)

    upstream.reply = reply
    rows = asyncio.run(search.search_all("x", D("2026-01-01"), D("2026-01-04"), ["10-K"], [1]))
    assert len({r["accession_number"] for r in rows}) == 240
    assert {(q["startdt"], q["enddt"]) for q in upstream.calls[1:]} == {("2026-01-01", "2026-01-02"), ("2026-01-03", "2026-01-04")}


def test_search_all_halves_the_dates_when_pages_came_up_short(upstream):
    upstream.reply = lambda q: answer([hit(1)], total=2) if q["startdt"] != q["enddt"] else answer([hit(int(q["startdt"][-2:]))])
    rows = asyncio.run(search.search_all("x", D("2026-01-01"), D("2026-01-02"), ["10-K"], [1]))
    assert len(rows) == 2


@pytest.mark.parametrize("relation, total, message", [("eq", 2, "1 of 2"), ("gte", 10_000, "more than")])
def test_search_all_fails_when_one_day_stays_incomplete(upstream, relation, total, message):
    upstream.reply = lambda q: answer([hit(1)], total=total, relation=relation)
    with pytest.raises(UpstreamFetchError, match=message):
        asyncio.run(search.search_all("x", D("2026-01-01"), D("2026-01-02"), ["10-K"], [1]))
