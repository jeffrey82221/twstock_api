"""app/finnhub_news_source.py and pit.finnhub_published_at, with made-up news."""
import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest

from app import finnhub_client, finnhub_news_source as src
from app.errors import UpstreamFetchError
from app.pit import finnhub_published_at
from tests.source.finnhub_data import SCOPE, Upstream, article, stamp

DAY = date(2026, 12, 10)


@pytest.fixture
def world(monkeypatch):
    """`world.now` is the clock; `world.up` the upstream."""
    class World:
        now = datetime(2026, 12, 26, 4, tzinfo=timezone.utc)
        up = Upstream([])

        def load(self, *articles):
            self.up = Upstream(articles)
            return self.up

        def download(self, start=DAY, end=DAY, symbol="EXA", **kw):
            return asyncio.run(src.download(symbol, start, end, **kw))

    w = World()

    async def fetch_json(path, params):
        return await w.up.fetch_json(path, params)
    monkeypatch.setattr(src, "scope", lambda: SCOPE)
    monkeypatch.setattr(src, "_now", lambda: w.now)
    monkeypatch.setattr(finnhub_client, "fetch_json", fetch_json)
    return w


# ---------- clock ----------
@pytest.mark.parametrize("medium, given, taipei, basis", [
    ("Yahoo", "2026-12-10T12:00:00", "2026-12-10T20:00:00", "utc"),
    ("CNBC", "2026-12-10T12:00:00", "2026-12-11T01:00:00", "us_eastern"),                # winter: 5 hours
    ("CNBC", "2026-07-10T12:00:00", "2026-07-11T00:00:00", "us_eastern"),                # summer: 4 hours
    ("CNBC", "2026-11-01T01:30:00", "2026-11-01T14:30:00", "us_eastern"),                # this hour occurs twice: the later one
    ("Benzinga", "2026-12-10T12:00:00", "2026-12-11T00:00:00", "utc_minus_4"),
    ("Benzinga", "2026-07-10T12:00:00", "2026-07-11T00:00:00", "utc_minus_4"),
    ("SeekingAlpha", "2026-12-10T12:00:00", "2026-12-11T01:00:00", "us_eastern_estimated"),
    ("Never Seen", "2026-07-10T12:00:00", "2026-07-11T01:00:00", "unverified")])
def test_published_at(medium, given, taipei, basis):
    moment, how = finnhub_published_at(medium, stamp(given))
    assert (src._iso(moment), how) == (taipei, basis)
    assert moment.timestamp() >= stamp(given)                                            # never earlier than upstream says


# ---------- windows and the cap ----------
def _many(day: date, count: int, first_id: int) -> list:
    return [article(first_id + n, (datetime.combine(day, datetime.min.time()) + timedelta(minutes=2 * n)).isoformat())
            for n in range(count)]


def test_windows_shrink_until_nothing_is_cut(world):
    days = [DAY + timedelta(days=n) for n in range(7)]
    news = [a for n, d in enumerate(days) for a in _many(d, 60, 1000 * (n + 1))]
    up = world.load(*news)
    result = world.download(days[0], days[-1])
    with src._db() as db:
        assert db.execute("SELECT count(*) FROM article").fetchone()[0] == len(news) == result["changed"]
        assert db.execute("SELECT count(*), sum(is_capped) FROM day").fetchone()[:] == (7, 0)
    assert result["requests"] == len(up.requests) and result["days"] == 7 and result["capped_days"] == 0


def test_a_day_that_reaches_the_cap_is_marked_not_hidden(world):
    world.load(*_many(DAY, 400, 1), *_many(DAY - timedelta(days=1), 5, 9001))
    result = world.download(DAY - timedelta(days=1), DAY)
    assert result["capped_days"] == 1
    with src._db() as db:
        rows = {r["news_day"]: src._day(r) for r in db.execute("SELECT * FROM day")}
    full, quiet = rows["2026-12-10"], rows["2026-12-09"]
    assert full["is_capped"] and full["article_count"] == 250 and full["complete_from"] == "2026-12-10T05:00:00"
    assert not quiet["is_capped"] and quiet["article_count"] == 5 and quiet["complete_from"] is None


def test_the_next_midnight_belongs_to_the_next_day(world):
    world.load(article(1, "2026-12-11T00:00:00"))
    world.download()
    with src._db() as db:
        assert db.execute("SELECT count(*) FROM article").fetchone()[0] == 0
    world.download(end=DAY + timedelta(days=1))
    with src._db() as db:
        assert [tuple(r) for r in db.execute("SELECT id, news_day FROM article")] == [(1, "2026-12-11")]


def test_only_missing_or_unsettled_days_are_read_again(world):
    world.now = datetime(2026, 12, 11, 1, tzinfo=timezone.utc)
    up = world.load(article(1, "2026-12-10T12:00:00"))
    world.download()                                         # one hour after the day ended
    assert src.due_days("EXA", DAY, DAY) == [DAY]
    world.now = datetime(2026, 12, 13, 1, tzinfo=timezone.utc)
    up.articles.append(article(2, "2026-12-10T13:00:00"))    # collected late
    assert world.download()["changed"] == 1
    assert src.due_days("EXA", DAY, DAY) == [] and world.download()["requests"] == 0
    assert src.due_days("EXA", DAY, DAY, recheck=True) == [DAY]


def test_days_that_are_not_over_or_expired_are_never_asked_for(world):
    days = src.due_days("EXA")
    assert days[-1] == date(2026, 12, 25) and days[0] == src.earliest_day() == date(2026, 1, 1)


@pytest.mark.parametrize("bad", [{"id": None}, {"datetime": "x"}, {"headline": " "}, {"related": "OTHER"}, {"datetime": 0}])
def test_an_unknown_layout_fails_without_showing_the_news(world, monkeypatch, bad):
    async def fetch_json(path, params):
        return [{**article(1, "2026-12-10T12:00:00", headline="PRIVATE"), **bad}]
    monkeypatch.setattr(finnhub_client, "fetch_json", fetch_json)
    with pytest.raises(UpstreamFetchError) as error:
        world.download()
    assert "PRIVATE" not in str(error.value) and not (src._path().exists() and src.list_updates()["count"])


@pytest.mark.parametrize("answer", [{}, [article(n, "2026-12-10T12:00:00") for n in range(1, 252)], [article(1, "2026-12-08T12:00:00")]])
def test_an_answer_that_breaks_the_known_rules_fails(world, monkeypatch, answer):
    async def fetch_json(path, params):
        return answer
    monkeypatch.setattr(finnhub_client, "fetch_json", fetch_json)
    with pytest.raises(UpstreamFetchError):
        world.download()


# ---------- versions ----------
def test_a_rewritten_article_is_a_new_version_known_from_the_day_we_saw_it(world):
    up = world.load(article(1, "2026-12-10T12:00:00"), article(2, "2026-12-10T13:00:00"))
    world.now = datetime(2026, 12, 11, 1, tzinfo=timezone.utc)
    world.download(DAY - timedelta(days=1), DAY)
    up.articles = [article(1, "2026-12-10T12:00:00", headline="Example Chips rewritten")]    # and number 2 is gone
    world.now = datetime(2026, 12, 14, 2, tzinfo=timezone.utc)
    world.download()
    old = src.get_update("EXA", date(2026, 12, 1), date(2026, 12, 11))
    new = src.get_update("EXA", date(2026, 12, 1), date(2026, 12, 14))
    assert [i["change_type"] for i in old["items"]] == ["first", "first"] and old["items"][0]["headline"] == "Example Chips item 1"
    assert old["items"][0]["available_at"] == "2026-12-10T20:00:00" and not old["items"][0]["is_backfilled"]
    (item,), (day,) = new["items"], new["days"]
    assert (item["change_type"], item["available_basis"], item["available_at"]) == ("revised", "obtained", "2026-12-14T10:00:00")
    assert day["not_returned_count"] == 1 and day["is_settled"]
    assert src.get_news("EXA", DAY)["items"][-1]["headline"] == "Example Chips item 1"       # the past does not change
    assert src.get_news("EXA", DAY)["total"] == 2


def test_page_escapes_are_read_and_an_old_stored_copy_is_not_a_revision(world):
    world.load(article(1, "2026-12-10T12:00:00", headline="Example&#39;s A&amp;B", summary="&amp;#34;x&amp;#34;"))
    world.download(DAY - timedelta(days=1), DAY)
    with src._db(write=True) as db:                                              # as stored before the fix
        db.execute("UPDATE article SET headline = 'Example&#39;s A&amp;B', summary = '&amp;#34;x&amp;#34;'")
    world.now += timedelta(days=1)
    assert world.download(DAY - timedelta(days=1), DAY, recheck=True)["changed"] == 0
    (item,) = src.get_news("EXA", DAY)["items"]
    assert (item["headline"], item["summary"]) == ("Example's A&B", '"x"')


def test_history_loaded_later_is_marked(world):
    world.load(article(1, "2026-12-10T12:00:00"))
    world.download(DAY - timedelta(days=1), DAY)
    assert src.get_news("EXA", DAY)["items"][0]["is_backfilled"]


# ---------- reading ----------
def test_one_article_of_two_companies_and_where_the_name_is(world):
    shared = dict(headline="Sample Foundry expands", summary="Its customer Example Chips agrees.")
    world.load(article(7, "2026-12-10T12:00:00", "EXA", **shared), article(7, "2026-12-10T12:00:00", "EXB", **shared),
               article(8, "2026-12-10T12:30:00", "EXA", headline="Stocks fall", summary=""))
    for symbol in SCOPE:
        world.download(DAY - timedelta(days=1), DAY, symbol)
    a, b = src.get_news("EXA", DAY), src.get_news("EXB", DAY)
    assert {i["article_id"]: i["mention"] for i in a["items"]} == {7: "summary", 8: "none"}
    assert [(i["article_id"], i["mention"]) for i in b["items"]] == [(7, "headline")]
    assert a["items"][0]["summary"] is None
    assert [src.get_news("EXA", DAY, m)["count"] for m in (None, "any", "headline")] == [2, 1, 0]
    assert src.list_updates()["not_downloaded"] == [] and src.list_updates()["count"] == 2


def test_a_taipei_day_takes_the_evening_before_and_corrected_clocks(world):
    world.load(article(1, "2026-12-09T15:59:59"), article(2, "2026-12-09T16:00:00"), article(3, "2026-12-10T15:59:59"),
               article(4, "2026-12-10T16:00:00"), article(5, "2026-12-09T11:00:00", source="CNBC"), article(6, "2026-12-10T11:00:00", source="CNBC"),
               article(7, "2026-12-10T10:00:00", source="CNBC"), article(8, "2026-12-10T12:00:00"))
    world.download(DAY - timedelta(days=1), DAY)
    assert [i["article_id"] for i in src.get_news("EXA", DAY)["items"]] == [3, 7, 8, 5, 2]      # newest first, by the corrected time


def test_no_news_and_not_downloaded_are_different(world):
    with pytest.raises(src.NotDownloaded):
        src.get_news("EXA", DAY)
    world.load(article(1, "2026-12-10T12:00:00"))
    world.download()
    with pytest.raises(src.NotDownloaded, match="2026-12-09"):
        src.get_news("EXA", DAY)
    world.download(DAY - timedelta(days=3), DAY)
    with pytest.raises(src.NoData):
        src.get_news("EXA", DAY - timedelta(days=1))


def test_a_cut_off_day_is_reported(world):
    after = DAY + timedelta(days=1)
    world.load(*_many(DAY, 400, 1), article(9001, "2026-12-11T01:00:00"), article(9002, "2026-12-09T20:00:00"))
    world.download(DAY - timedelta(days=1), after)
    assert src.get_news("EXA", DAY)["is_cut_off"]
    assert not src.get_news("EXA", after)["is_cut_off"]      # what was lost is older than the start of this Taipei day


def test_purge_leaves_nothing(world):
    world.load(article(1, "2026-12-10T12:00:00"))
    world.download()
    assert src.purge() > 0 and not src.STORE_DIR.exists() and src.list_updates()["count"] == 0


def test_the_company_list():
    companies = src._read_scope(src.SCOPE_FILE, 0.0)
    assert 30 <= len(companies) <= 60 and "TSM" in companies
    assert src.mention_of(companies["TSM"], "tsmc raises capex", "") == "headline"
    assert src.mention_of(companies["ON"], "Stocks to watch on Friday", "Hold on.") == "none"
