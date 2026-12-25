"""listed_company_factory flattens a stored response: one row per factory and snapshot, nothing for NULL or empty."""
import json


def test_listed_company_factory_flattens_each_snapshot(pipeline):
    schema, tool = "test_factory_registry", pipeline._db_tool
    factory = {"stock_id": "0001", "factory_id": "99000001", "factory_name": "虛構甲一廠", "tax_id": "10000001",
               "address": "虛構路1號", "township": "虛構里", "organization_type": "股份有限公司", "status": "生產中",
               "industries": [{"code": "22", "name": "塑膠製品製造業"}], "products": [],
               "establishment_approval_date": None, "registration_approval_date": "2011-01-05"}
    november = {**factory, "data_month": "2026-11"}
    rows = [("2026-12-25", {"factories": [november, {**november, "factory_id": "99000002"}]}),
            ("2027-01-25", {"factories": [{**factory, "data_month": None}]}),
            ("2027-02-25", {"factories": []}), ("2027-03-25", None)]
    tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        tool.execute_query(f"CREATE TABLE {schema}.raw_factory_registry (available_date DATE, factory_registry JSONB);")
        for day, body in rows:
            value = "NULL" if body is None else f"'{json.dumps(body, ensure_ascii=False)}'"
            tool.execute_query(f"INSERT INTO {schema}.raw_factory_registry VALUES (DATE '{day}', {value});")
        tool.execute_query(pipeline._get_view_create_sql(schema, "listed_company_factory.sql", target_schema=schema))
        got = tool.fetch_all(
            f"SELECT available_date::text, data_month_end::text, stk_code, factory_id, registration_approval_date::text, "
            f"establishment_approval_date, industries->0->>'code' FROM {schema}.listed_company_factory ORDER BY 1, 4;")
        assert [tuple(r) for r in got] == [
            ("2026-12-25", "2026-11-30", "0001", "99000001", "2011-01-05", None, "22"),
            ("2026-12-25", "2026-11-30", "0001", "99000002", "2011-01-05", None, "22"),
            ("2027-01-25", None, "0001", "99000001", "2011-01-05", None, "22")]
        sql = pipeline._get_view_create_sql(schema, "listed_company_factory.sql", target_schema=schema)
        code = "\n".join(line.split("--")[0] for line in sql.splitlines())
        assert code.count("factory_registry->") == 1             # read per row, the 2 MB response took 135 s to insert
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
