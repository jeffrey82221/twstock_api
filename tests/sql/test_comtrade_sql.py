"""comtrade_dataset and comtrade_trade flatten one stored response: missing stays NULL, zero stays zero."""
import json


def test_comtrade_views_flatten_a_change(pipeline):
    schema, tool = "test_comtrade", pipeline._db_tool
    body = {"datasets": [
        {"period": "202402", "period_end": "2024-02-29", "reporter_code": 842, "reporter_name": "USA", "status": "released",
         "hs_edition": "H6", "first_released_date": "2024-04-11", "last_released_date": "2025-01-02",
         "first_available_date": "2024-04-12", "available_date": "2025-01-03", "available_basis": "official_revision"},
        {"period": "202402", "period_end": "2024-02-29", "reporter_code": 124, "status": "not_reported",
         "available_date": "2026-12-26", "available_basis": "obtained"}],
        "items": [{"reporter_code": 842, "partner_code": 490, "partner_name": "Other Asia, nes", "commodity": code, "flow": "M",
                   "available_date": "2025-01-03", "available_basis": "official_revision", "hs_edition": "H6", **rest}
                  for code, rest in (("8542", {"status": "reported", "value_usd": 12.5, "cif_usd": 12.5, "is_reported": False, "is_aggregate": True}),
                                     ("8471", {"status": "reported", "value_usd": 0.0}), ("8473", {"status": "not_listed"}))]}
    tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        tool.execute_query(f"CREATE TABLE {schema}.raw_comtrade (frequency TEXT, period TEXT, obtained_date DATE, comtrade JSONB);")
        tool.execute_query(f"INSERT INTO {schema}.raw_comtrade VALUES ('M', '202402', DATE '2026-12-26', '{json.dumps(body)}'), "
                           "('M', '202403', DATE '2026-12-26', NULL);")
        for view in ("comtrade_dataset", "comtrade_trade"):
            sql = pipeline._get_view_create_sql(schema, f"{view}.sql", target_schema=schema)
            tool.execute_query(sql)
            code = "\n".join(line.split("--")[0] for line in sql.splitlines())
            assert code.count("comtrade->") == 1                   # once per row would parse the whole response each time
        got = tool.fetch_all(f"SELECT commodity, status, value_usd::float, cif_usd::float, is_aggregate, available_date::text "
                             f"FROM {schema}.comtrade_trade ORDER BY 1;")
        assert [tuple(r) for r in got] == [
            ("8471", "reported", 0.0, None, None, "2025-01-03"), ("8473", "not_listed", None, None, None, "2025-01-03"),
            ("8542", "reported", 12.5, 12.5, True, "2025-01-03")]
        got = tool.fetch_all(f"SELECT reporter_code, status, first_available_date::text, available_date::text, period_end::text "
                             f"FROM {schema}.comtrade_dataset ORDER BY 1;")
        assert [tuple(r) for r in got] == [(124, "not_reported", None, "2026-12-26", "2024-02-29"),
                                           (842, "released", "2024-04-12", "2025-01-03", "2024-02-29")]
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
