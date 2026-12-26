"""openfun_material_info / openfun_material_info_day: a failed, an empty and an incomplete day stay distinguishable."""
import json


def test_views_flatten_the_stored_answer(pipeline):
    schema, tool = "test_openfun", pipeline._db_tool
    item = {"stock_id": "1111", "company_name": "測試", "openfun_market": None, "listing_basis": "official_list",
            "spoke_date": "2024-05-06", "spoke_time": "17:30:05", "session": "after_close", "seq_no": 1, "subject": "主旨",
            "correction_type": None, "clause": 51, "event_date": "2024-05-03", "has_detail": True, "description": "內文"}
    no_text = {**item, "seq_no": 2, "correction_type": "更正", "clause": None, "event_date": None, "has_detail": False, "description": None}
    summary = {"count": 0, "no_detail_count": 0, "excluded_count": 0, "all_types_count": 0,
               "coverage_status": "no_gap_found", "coverage_gaps": [], "late_night_incomplete": False, "items": []}
    gap = [{"from": "10:20", "to": "16:00"}]
    days = {"2024-05-06": {**summary, "count": 2, "no_detail_count": 1, "all_types_count": 9, "items": [item, no_text]},
            "2024-05-07": summary, "2024-05-08": {**summary, "coverage_status": "gap_confirmed", "coverage_gaps": gap}, "2024-05-09": None}
    tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        tool.execute_query(f"CREATE TABLE {schema}.raw_openfun_material_info (spoke_date DATE, material_info JSONB);")
        for day, body in days.items():
            tool.execute_query(f"INSERT INTO {schema}.raw_openfun_material_info VALUES (%s, %s);",
                               (day, None if body is None else json.dumps(body)))
        for name in ("openfun_material_info", "openfun_material_info_day"):
            tool.execute_query(pipeline._get_view_create_sql(schema, f"{name}.sql", target_schema=schema))
        rows = tool.fetch_all(f"SELECT stk_code, as_of::text, announced_at::text, seq_no, clause, event_date::text, has_detail, description "
                              f"FROM {schema}.openfun_material_info ORDER BY seq_no;")
        assert [tuple(r) for r in rows] == [
            ("1111", "2024-05-06", "2024-05-06 17:30:05", 1, 51, "2024-05-03", True, "內文"),
            ("1111", "2024-05-06", "2024-05-06 17:30:05", 2, None, None, False, None)]
        rows = tool.fetch_all(f"SELECT spoke_date::text, is_loaded, item_count, no_detail_count, coverage_status, coverage_gaps "
                              f"FROM {schema}.openfun_material_info_day ORDER BY 1;")
        assert [tuple(r) for r in rows] == [
            ("2024-05-06", True, 2, 1, "no_gap_found", []), ("2024-05-07", True, 0, 0, "no_gap_found", []),
            ("2024-05-08", True, 0, 0, "gap_confirmed", gap), ("2024-05-09", False, None, None, None, None)]
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
