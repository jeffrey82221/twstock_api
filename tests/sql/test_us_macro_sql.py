"""us_macro_daily flattens stored responses: one row per version, NULL stays NULL, negative prices stay."""
import json


def test_us_macro_daily_flattens_each_change(pipeline):
    schema, tool = "test_us_macro", pipeline._db_tool
    item = {"observation_date": "2020-04-20", "value": -12.34, "available_date": "2020-04-25",
            "available_basis": "release_schedule", "is_estimated": False, "obtained_date": "2026-12-26",
            "source_series_id": "RWTC", "unit": "usd_per_barrel"}
    rows = [("2026-12-26", {"items": [item, {**item, "observation_date": "2020-04-21", "value": None}]}),
            ("2026-12-28", {"items": [{**item, "value": 1.5, "available_date": "2026-12-28", "available_basis": "obtained"}]}),
            ("2026-12-29", {"items": []}), ("2026-12-30", None)]
    tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        tool.execute_query(f"CREATE TABLE {schema}.raw_us_macro (series_id TEXT, obtained_date DATE, us_macro JSONB);")
        for day, body in rows:
            value = "NULL" if body is None else f"'{json.dumps(body)}'"
            tool.execute_query(f"INSERT INTO {schema}.raw_us_macro VALUES ('WTI', DATE '{day}', {value});")
        sql = pipeline._get_view_create_sql(schema, "us_macro_daily.sql", target_schema=schema)
        tool.execute_query(sql)
        got = tool.fetch_all(f"SELECT observation_date::text, available_date::text, value::float, unit, available_basis, is_estimated "
                             f"FROM {schema}.us_macro_daily ORDER BY 1, 2;")
        assert [tuple(r) for r in got] == [
            ("2020-04-20", "2020-04-25", -12.34, "usd_per_barrel", "release_schedule", False),
            ("2020-04-20", "2026-12-28", 1.5, "usd_per_barrel", "obtained", False),
            ("2020-04-21", "2020-04-25", None, "usd_per_barrel", "release_schedule", False)]
        code = "\n".join(line.split("--")[0] for line in sql.splitlines())
        assert code.count("us_macro->") == 1                     # reading it per row would parse the whole response each time
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
