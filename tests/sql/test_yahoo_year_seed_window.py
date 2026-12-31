"""I085: a full year can only be asked of Yahoo until its second-quarter report; later the seed must be empty, not full of
companies whose answer would be stored as "not found" for good."""
from datetime import date

import pytest

SEED = "financial_year_yfinance_list"


@pytest.mark.parametrize("today, expected", [
    ("2026-03-30", None), ("2026-03-31", "2026-03-31"), ("2026-08-12", "2026-03-31"), ("2026-08-13", None),
    ("2026-12-31", None), ("2027-01-01", None), ("2027-03-31", "2027-03-31")])
def test_the_seed_is_empty_when_yahoo_cannot_answer(pipeline, today, expected):
    name, tool = "test_yahoo_year_window", pipeline._db_tool
    tool.execute_query(f"DROP SCHEMA IF EXISTS {name} CASCADE;")
    tool.execute_query(f"CREATE SCHEMA {name};")
    try:
        tool.execute_query(f"CREATE TABLE {name}.company_basic_info_list (stk_code TEXT, incorporation_date DATE);")
        tool.execute_query(f"INSERT INTO {name}.company_basic_info_list VALUES ('2330', DATE '1987-02-21');")
        sql = pipeline._get_view_create_sql(name, f"{SEED}.sql", target_schema=name)
        assert "CURRENT_DATE" in sql
        tool.execute_query(sql.replace("CURRENT_DATE", f"DATE '{today}'"))
        rows = tool.fetch_all(f"SELECT stk_code, year_start_date FROM {name}.{SEED};")
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {name} CASCADE;")
    assert rows == ([("2330", date.fromisoformat(expected))] if expected else [])
