"""Made-up news in the layout of Finnhub's /company-news. No real article may enter this public repository."""
from datetime import date, datetime, time, timedelta, timezone

from app.finnhub_news_source import CAP, Company

SCOPE = {"EXA": Company("EXA", "Example Chips", "test", r"example chips|\bEXA\b"),
         "EXB": Company("EXB", "Sample Foundry", "test", r"sample foundry")}


def stamp(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


def article(number: int, when: str, symbol: str = "EXA", **changes) -> dict:
    return {"category": "company", "datetime": stamp(when), "headline": f"Example Chips item {number}", "id": number,
            "image": "", "related": symbol, "source": "Yahoo", "summary": f"Made-up summary {number}.",
            "url": f"https://example.test/news/{number}", **changes}


class Upstream:
    """Answers like Finnhub: the newest CAP articles of the days asked for, newest first, one per headline."""

    def __init__(self, articles):
        self.articles, self.requests = list(articles), []

    async def fetch_json(self, path, params):
        assert path == "company-news"
        self.requests.append((params["from"], params["to"]))
        start = stamp(params["from"])
        end = stamp((datetime.combine(date.fromisoformat(params["to"]), time()) + timedelta(days=1)).isoformat())
        found = sorted((a for a in self.articles if a["related"] == params["symbol"] and start <= a["datetime"] <= end),
                       key=lambda a: -a["datetime"])[:CAP]
        return list({a["headline"]: a for a in reversed(found)}.values())[::-1]
