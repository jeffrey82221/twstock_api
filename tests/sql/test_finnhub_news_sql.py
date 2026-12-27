"""The two Finnhub tables flatten one stored response: one row per item, NULL stays NULL, times keep their clock."""
import json

import pytest

ITEM = {"symbol": "EXA", "article_id": 5000000001, "change_type": "revised", "headline": "Example's news", "summary": None, "medium": "CNBC",
        "url": "https://example.test/1", "mention": "none", "finnhub_datetime": "2026-12-10T18:30:05", "published_at": "2026-12-11T07:30:05",
        "clock_basis": "us_eastern", "available_at": "2026-12-26T09:00:00", "available_date": "2026-12-26", "available_basis": "obtained",
        "is_backfilled": True, "news_day": "2026-12-10", "obtained_date": "2026-12-26"}
DAYS = [{"symbol": "EXA", "news_day": "2026-12-10", "article_count": 250, "is_capped": True, "complete_from": "2026-12-10T05:00:00",
         "is_settled": True, "not_returned_count": 0, "obtained_date": "2026-12-26"},
        {"symbol": "EXA", "news_day": "2026-12-11", "article_count": 0, "is_capped": False, "complete_from": None,
         "is_settled": False, "not_returned_count": 1, "obtained_date": "2026-12-26"}]


@pytest.mark.parametrize("view, select, expected", [
    ("finnhub_news", "article_id, summary, finnhub_datetime::text, published_at::text, available_at::text, available_date::text, is_backfilled, news_day::text",
     [(5000000001, None, "2026-12-10 18:30:05", "2026-12-11 07:30:05", "2026-12-26 09:00:00", "2026-12-26", True, "2026-12-10")]),
    ("finnhub_news_day", "news_day::text, article_count, is_capped, complete_from::text, is_settled, not_returned_count",
     [("2026-12-10", 250, True, "2026-12-10 05:00:00", True, 0), ("2026-12-11", 0, False, None, False, 1)])])
def test_each_item_is_one_row(pipeline, view, select, expected):
    schema, tool = f"test_{view}", pipeline._db_tool
    tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        tool.execute_query(f"CREATE TABLE {schema}.raw_finnhub_news (symbol TEXT, news_month DATE, obtained_date DATE, finnhub_news JSONB);")
        for day, body in (("2026-12-26", {"items": [ITEM], "days": DAYS}), ("2026-12-27", {"items": [], "days": []}), ("2026-12-28", None)):
            value = "NULL" if body is None else "'" + json.dumps(body).replace("'", "''") + "'"
            tool.execute_query(f"INSERT INTO {schema}.raw_finnhub_news VALUES ('EXA', DATE '2026-12-01', DATE '{day}', {value});")
        sql = pipeline._get_view_create_sql(schema, f"{view}.sql", target_schema=schema)
        tool.execute_query(sql)
        got = tool.fetch_all(f"SELECT symbol, obtained_date::text, {select} FROM {schema}.{view} ORDER BY news_day;")
        assert [tuple(r) for r in got] == [("EXA", "2026-12-26", *row) for row in expected]
        code = "\n".join(line.split("--")[0] for line in sql.splitlines())
        assert code.count("finnhub_news->") == 1                 # reading it per row would parse the whole response each time
        assert "::TIMESTAMP" not in code.upper()                 # not immutable: pg_ivm refuses it
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
