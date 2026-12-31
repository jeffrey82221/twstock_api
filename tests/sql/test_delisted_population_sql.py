"""I062: the listed population only grows, so a company that delists later stays in it. Seeds must stop at its last day."""
from datetime import date, timedelta

import pytest

MONTHLY = {"company_valuation_monthly_list": "valuation_date", "foreign_ownership_monthly_list": "month_start_date",
           "institutional_monthly_list": "month_start_date", "sbl_history_monthly_list": "month_start_date",
           "ohlcv_monthly_list": "month_start_date"}


@pytest.fixture
def schema(pipeline):
    """LIVE is listed; GONE delisted 200 days ago but is still in both listed tables; REUSED is a new company with an old code."""
    name, tool = "test_delisted_population", pipeline._db_tool
    tool.execute_query(f"DROP SCHEMA IF EXISTS {name} CASCADE;")
    tool.execute_query(f"CREATE SCHEMA {name};")
    try:
        tool.execute_query(f"CREATE TABLE {name}.company_basic_info_list (stk_code TEXT, listing_date DATE, market TEXT);")
        tool.execute_query(f"CREATE TABLE {name}.listed_company_list (stk_code TEXT, company_name TEXT);")
        tool.execute_query(f"CREATE TABLE {name}.delisted_company_list (stk_code TEXT, company_name TEXT, market TEXT, delisting_date DATE);")
        for code in ("LIVE", "GONE", "REUSED"):
            tool.execute_query(f"INSERT INTO {name}.company_basic_info_list VALUES (%s, DATE '2019-03-01', '上市');", (code,))
        tool.execute_query(f"INSERT INTO {name}.listed_company_list VALUES ('LIVE', '甲'), ('GONE', '乙');")
        tool.execute_query(f"INSERT INTO {name}.delisted_company_list VALUES ('GONE', '乙', '上市', CURRENT_DATE - 200), "
                           "('REUSED', '舊公司', '上市', DATE '2018-06-01');")
        yield name
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {name} CASCADE;")


@pytest.mark.parametrize("seed", MONTHLY)
def test_monthly_seed_stops_the_day_before_delisting(pipeline, schema, seed):
    tool, column = pipeline._db_tool, MONTHLY[seed]
    tool.execute_query(pipeline._get_view_create_sql(schema, f"{seed}.sql", target_schema=schema))
    today = tool.fetch_all("SELECT CURRENT_DATE;")[0][0]
    last = {code: day for code, day in tool.fetch_all(f"SELECT stk_code, max({column}) FROM {schema}.{seed} GROUP BY 1;")}
    first = tool.fetch_all(f"SELECT stk_code, min({column}) FROM {schema}.{seed} WHERE {column} >= '2019-01-01' AND stk_code <> 'REUSED' GROUP BY 1;")
    assert last["GONE"] < today - timedelta(days=200)
    assert last["GONE"] >= today - timedelta(days=232)                   # the last month before delisting is still there
    assert last["LIVE"] == last["REUSED"] >= today - timedelta(days=62)  # an older delisting of the same code does not count
    assert all(day <= date(2019, 3, 5) for _, day in first)              # history starts where it did


def test_daily_seed_and_registry_leave_delisted_companies_out(pipeline, schema):
    tool = pipeline._db_tool
    for seed in ("ohlcv_current_day_list", "openfun_company_list"):
        tool.execute_query(pipeline._get_view_create_sql(schema, f"{seed}.sql", target_schema=schema))
    assert {r[0] for r in tool.fetch_all(f"SELECT DISTINCT stk_code FROM {schema}.ohlcv_current_day_list;")} == {"LIVE", "REUSED"}
    assert [r[0] for r in tool.fetch_all(f"SELECT stk_code FROM {schema}.openfun_company_list;")] == ["LIVE"]


def test_institutional_seed_starts_when_each_market_publishes(pipeline, schema):
    """I084: TPEx has nothing before 2014-12-01, TWSE starts on 2012-05-02."""
    tool = pipeline._db_tool
    for code, market, listed in (("OLD1", "上市", "1990-01-01"), ("OLD2", "上櫃", "1990-01-01"), ("NEW2", "上櫃", "2016-03-20")):
        tool.execute_query(f"INSERT INTO {schema}.company_basic_info_list VALUES (%s, %s, %s);", (code, listed, market))
    tool.execute_query(pipeline._get_view_create_sql(schema, "institutional_monthly_list.sql", target_schema=schema))
    first = {code: day for code, day in tool.fetch_all(f"SELECT stk_code, min(month_start_date) FROM {schema}.institutional_monthly_list GROUP BY 1;")}
    assert (first["OLD1"], first["OLD2"], first["NEW2"]) == (date(2012, 5, 5), date(2014, 12, 5), date(2016, 3, 5))
