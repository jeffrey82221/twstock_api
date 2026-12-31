"""I086: FinMind has no news before 2021-02, so neither news seed may ask for an earlier day (the API answers 400)."""
import pytest

from app.finmind_news_source import MIN_DATE


@pytest.mark.parametrize("seed, column", [("finmind_news_daily_list", "news_date"), ("finmind_news_monthly_list", "month_start_date")])
def test_news_seeds_start_with_the_source_or_the_listing(pipeline, seed, column):
    name, tool = "test_finmind_news_start", pipeline._db_tool
    tool.execute_query(f"DROP SCHEMA IF EXISTS {name} CASCADE;")
    tool.execute_query(f"CREATE SCHEMA {name};")
    try:
        tool.execute_query(f"CREATE TABLE {name}.company_basic_info_list (stk_code TEXT, listing_date DATE);")
        tool.execute_query(f"INSERT INTO {name}.company_basic_info_list VALUES ('OLD', DATE '1994-09-05'), ('NEW', DATE '2023-03-01');")
        tool.execute_query(pipeline._get_view_create_sql(name, f"{seed}.sql", target_schema=name))
        first = dict(tool.fetch_all(f"SELECT stk_code, min({column}) FROM {name}.{seed} GROUP BY 1;"))
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {name} CASCADE;")
    assert MIN_DATE <= first["OLD"] and (first["OLD"] - MIN_DATE).days < 5
    assert (first["NEW"].year, first["NEW"].month) == (2023, 3)
