"""`tools/finnhub_update.py purge`: nothing without --yes; with it everything of Finnhub goes and nothing else."""
import pytest

from app import finnhub_client, finnhub_news_source
from tools import finnhub_update

OURS = ("http://host.docker.internal:5002/api/us-news/finnhub/updates", "http://host.docker.internal:5002/api/us-news/finnhub/updates/EXA?x=1")
OTHER = "http://host.docker.internal:5002/api/company/2330/news/finmind"


@pytest.fixture
def filled(pipeline, tmp_path, monkeypatch):
    tool = pipeline._db_tool
    monkeypatch.setattr(finnhub_client, "STATE_DIR", tmp_path / "state")
    store = tmp_path / "store" / "news.sqlite3"
    monkeypatch.setattr(finnhub_news_source, "STORE_DIR", store.parent)
    for folder in ("state", "store"):
        (tmp_path / folder).mkdir()
    store.write_bytes(b"x")
    tool.execute_query("DROP SCHEMA IF EXISTS pop CASCADE; CREATE SCHEMA pop;")
    tool.execute_query("CREATE TABLE pop.finnhub_news_update_list (symbol TEXT); INSERT INTO pop.finnhub_news_update_list VALUES ('EXA');")
    tool.execute_query("DELETE FROM job_control.http_cache;")
    for url in (*OURS, OTHER):
        tool.execute_query(f"INSERT INTO job_control.http_cache (url, status_code, content, fetched_at) VALUES ('{url}', 200, '{{}}', now());")
    yield tool, store
    tool.execute_query("DROP SCHEMA IF EXISTS pop CASCADE; DELETE FROM job_control.http_cache;")


def test_purge(filled, pg_dsn):
    tool, store = filled
    rows = lambda: (tool.fetch_all("SELECT count(*) FROM pop.finnhub_news_update_list")[0][0],
                    sorted(r[0] for r in tool.fetch_all("SELECT url FROM job_control.http_cache")))
    assert finnhub_update.main(["purge", "--dsn", pg_dsn]) == 0
    assert rows() == (1, sorted([*OURS, OTHER])) and store.exists()
    assert finnhub_update.main(["purge", "--dsn", pg_dsn, "--yes"]) == 0
    assert rows() == (0, [OTHER])
    assert not store.exists() and not finnhub_client.STATE_DIR.exists()
