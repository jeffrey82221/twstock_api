"""us_trade_hs4_monthly flattens stored responses: one row per version, NULL stays NULL, the total is its own partner."""
import json


def test_us_trade_hs4_monthly_flattens_each_change(pipeline):
    schema, tool = "test_us_trade", pipeline._db_tool
    item = {"data_month": "2012-01-01", "country_code": "5830", "country_name": "TAIWAN", "hs4": "8542", "hs4_name": "ICS",
            "value_usd": 19323131551, "consumption_value_usd": 7, "available_date": "2012-03-09",
            "available_basis": "official_release", "vintage_date": "2013-06-04", "is_revised_history": True,
            "obtained_date": "2013-07-01"}
    rows = [("imports", "2013-07-01", {"items": [item, {**item, "country_code": "-", "value_usd": 0}]}),
            ("imports", "2013-08-01", {"items": [{**item, "value_usd": None, "available_date": "2013-08-01",
                                                  "available_basis": "obtained", "is_revised_history": False}]}),
            ("exports", "2013-07-01", {"items": [{**item, "consumption_value_usd": None}]}),
            ("exports", "2013-08-01", {"items": []}), ("exports", "2013-09-01", None)]
    tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        tool.execute_query(f"CREATE TABLE {schema}.raw_us_trade (flow TEXT, data_month DATE, obtained_date DATE, us_trade JSONB);")
        for flow, day, body in rows:
            value = "NULL" if body is None else f"'{json.dumps(body)}'"
            tool.execute_query(f"INSERT INTO {schema}.raw_us_trade VALUES ('{flow}', DATE '2012-01-01', DATE '{day}', {value});")
        sql = pipeline._get_view_create_sql(schema, "us_trade_hs4_monthly.sql", target_schema=schema)
        tool.execute_query(sql)
        got = tool.fetch_all(f"SELECT flow, country_code, available_date::text, value_usd::bigint, consumption_value_usd::int, "
                             f"vintage_date::text, is_revised_history FROM {schema}.us_trade_hs4_monthly ORDER BY 1, 3, 2;")
        assert [tuple(r) for r in got] == [
            ("exports", "5830", "2012-03-09", 19323131551, None, "2013-06-04", True),
            ("imports", "-", "2012-03-09", 0, 7, "2013-06-04", True),
            ("imports", "5830", "2012-03-09", 19323131551, 7, "2013-06-04", True),
            ("imports", "5830", "2013-08-01", None, 7, "2013-06-04", False)]
        code = "\n".join(line.split("--")[0] for line in sql.splitlines())
        assert code.count("us_trade->") == 1                     # reading it per row would parse the whole response each time
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
