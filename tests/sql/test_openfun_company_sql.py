"""openfun_company*: failed, not registered and loaded stay distinguishable; seats only where the board changed."""
import json

VIEWS = ("openfun_company", "openfun_company_version", "openfun_company_board_seat")


def test_views_flatten_the_stored_answer(pipeline):
    schema, tool = "test_openfun_company", pipeline._db_tool
    seat = {"seat_no": 1, "title": "董事長", "is_independent": False, "is_vacant": False, "represented_entity": "測試投資", "shares": 10}
    first = {"version_no": 1, "detected_at": None, "available_date": "2013-02-01", "approval_date": "2012-07-01", "approval_advanced": False,
             "is_first": True, "changed_fields": [], "representative_changed": False, "board_members_changed": False,
             "company_name": "舊名", "status": "核准設立", "authorized_capital": 5000000000000, "paid_in_capital": 1, "address": "地址",
             "registry_office": "機關", "setup_date": "1990-01-02", "business_item_codes": ["CC01080"],
             "board": [seat, {**seat, "seat_no": 2, "represented_entity": None, "shares": None}]}
    second = {**first, "version_no": 2, "detected_at": "2014-03-05T10:00:00+08:00", "available_date": "2014-03-05", "is_first": False,
              "approval_date": "2014-02-20", "approval_advanced": True, "changed_fields": ["company_name"], "company_name": "新名", "board": None}
    summary = {"tax_id": "12345678", "fetched_at": "2026-12-27T00:00:00+08:00", "format_only_count": 1, "chain_breaks": 0}
    rows = {"1111": {**summary, "found": True, "count": 2, "versions": [first, second]},
            "2222": {**summary, "tax_id": None, "fetched_at": None, "found": False, "count": 0, "versions": []}, "3333": None}
    tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        tool.execute_query(f"CREATE TABLE {schema}.raw_openfun_company (stk_code TEXT, openfun_company JSONB);")
        for code, body in rows.items():
            tool.execute_query(f"INSERT INTO {schema}.raw_openfun_company VALUES (%s, %s);", (code, None if body is None else json.dumps(body)))
        for name in VIEWS:
            tool.execute_query(pipeline._get_view_create_sql(schema, f"{name}.sql", target_schema=schema))
        got = tool.fetch_all(f"SELECT stk_code, is_loaded, found, tax_id, version_count, fetched_at::text FROM {schema}.openfun_company ORDER BY 1;")
        assert [tuple(r) for r in got] == [("1111", True, True, "12345678", 2, "2026-12-27 00:00:00"),
                                              ("2222", True, False, None, 0, None), ("3333", False, None, None, None, None)]
        got = tool.fetch_all(f"SELECT version_no, detected_at::text, available_date::text, approval_date::text, company_name, authorized_capital, "
                             f"changed_fields, business_item_codes FROM {schema}.openfun_company_version ORDER BY 1;")
        assert [tuple(r) for r in got] == [
            (1, None, "2013-02-01", "2012-07-01", "舊名", 5000000000000, [], ["CC01080"]),
            (2, "2014-03-05 10:00:00", "2014-03-05", "2014-02-20", "新名", 5000000000000, ["company_name"], ["CC01080"])]
        got = tool.fetch_all(f"SELECT version_no, seat_no, available_date::text, represented_entity, shares FROM {schema}.openfun_company_board_seat ORDER BY 2;")
        assert [tuple(r) for r in got] == [(1, 1, "2013-02-01", "測試投資", 10), (1, 2, "2013-02-01", None, None)]
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
