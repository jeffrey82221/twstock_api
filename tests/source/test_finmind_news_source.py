from datetime import date

import httpx
import pytest

from app import finmind_news_source
from app.errors import UpstreamFetchError, UpstreamQuotaError
from tests import live_retry


@pytest.mark.anyio
async def test_get_news_queries_only_as_of_day(monkeypatch):
    calls = []

    async def fake_fetch_day(stock_id, day):
        calls.append((stock_id, day))
        return [{
            "date": "2024-01-08 09:00:00",
            "stock_id": stock_id,
            "title": "sample",
            "source": "source",
            "link": "https://example.com/news",
        }]

    monkeypatch.setattr(finmind_news_source, "_fetch_day", fake_fetch_day)
    result = await finmind_news_source.get_news("2330", date(2024, 1, 8))

    assert result["data_date"] == "2024-01-08"
    assert len(calls) == 1
    assert calls[0] == ("2330", date(2024, 1, 8))


@pytest.mark.anyio
async def test_get_news_returns_not_found_without_fallback(monkeypatch):
    calls = []

    async def fake_fetch_day(stock_id, day):
        calls.append(day)
        return []

    monkeypatch.setattr(finmind_news_source, "_fetch_day", fake_fetch_day)
    result = await finmind_news_source.get_news("2330", date(2024, 1, 6))

    assert result["found"] is False
    assert result["data_date"] is None
    assert calls == [date(2024, 1, 6)]

@pytest.mark.anyio
async def test_get_news_keeps_one_row_per_link(monkeypatch):
    """I018: an updated article has several title versions; Yahoo股市／奇摩股市 repost the same link."""
    rows = [
        {"date": "2022-07-05 08:00:00", "stock_id": "2330", "title": "v1", "source": "ETtoday", "link": "https://x/a"},
        {"date": "2022-07-05 11:30:00", "stock_id": "2330", "title": "v3", "source": "ETtoday", "link": "https://x/a"},
        {"date": "2022-07-05 09:15:00", "stock_id": "2330", "title": "v2", "source": "ETtoday", "link": "https://x/a"},
        {"date": "2022-07-05 10:00:00", "stock_id": "2330", "title": "y", "source": "Yahoo股市", "link": "https://x/b"},
        {"date": "2022-07-05 10:00:00", "stock_id": "2330", "title": "y", "source": "奇摩股市", "link": "https://x/b"},
        {"date": "2022-07-05 12:00:00", "stock_id": "2330", "title": "other", "source": "cnyes", "link": "https://x/c"},
    ]

    async def fake_fetch_day(stock_id, day):
        return rows

    monkeypatch.setattr(finmind_news_source, "_fetch_day", fake_fetch_day)
    result = await finmind_news_source.get_news("2330", date(2022, 7, 5))
    links = [r["link"] for r in result["items"]]
    assert sorted(links) == ["https://x/a", "https://x/b", "https://x/c"]
    assert next(r for r in result["items"] if r["link"] == "https://x/a")["title"] == "v3"


@pytest.mark.anyio
@pytest.mark.parametrize("answer, error, asked_again", [
    (httpx.ReadTimeout("slow"), UpstreamFetchError, True),
    (httpx.Response(502), UpstreamFetchError, True),
    (httpx.Response(402, json={"msg": "limit", "status": 402}), UpstreamQuotaError, False),
    (httpx.Response(200, json={"msg": "limit", "status": 402}), UpstreamQuotaError, False),
    (httpx.Response(200, text="<html>"), UpstreamFetchError, False),
    (httpx.Response(200, json={"msg": "bad", "status": 400}), UpstreamFetchError, False),
])
async def test_an_upstream_failure_is_recorded(monkeypatch, caplog, answer, error, asked_again):
    """It is no bug of ours (500), and the live tests ask again after a lost connection only."""
    def handler(request):
        if isinstance(answer, Exception):
            raise answer
        return answer

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(handler)))
    with pytest.raises(error) as raised:
        await finmind_news_source.get_news("0000", date(2024, 1, 9))
    assert type(raised.value) is error
    assert "[source-error] source=FinMind" in caplog.text
    assert bool(live_retry.connection_failure(caplog.text)) is asked_again
