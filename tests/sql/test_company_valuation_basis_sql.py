"""I087：API 的標示欄要原樣進 company_valuation；舊的回應（沒有這些欄位）是 NULL，不是 'ok'。"""
import json
from datetime import date
from pathlib import Path

import psycopg

SQL = (Path(__file__).resolve().parents[2] / "db/poc/company_valuation.sql").read_text(encoding="utf-8")
COLUMNS = ("basis_reference_date, shares_change_ratio, shares_status, per_basis_status, pbr_basis_status, "
           "dividend_yield_basis_status, pbr")


def select(dsn, constituent):
    raw = "(SELECT 'x'::text AS stk_code, DATE '2026-09-05' AS as_of, %s::jsonb AS company_valuation) AS raw"
    query = SQL.replace("{{ schema }}.raw_company_valuation", raw).rstrip().rstrip(";")
    with psycopg.connect(dsn) as conn:
        return conn.execute(f"SELECT {COLUMNS} FROM ({query}) v", (json.dumps({"constituent": constituent}),)).fetchone()


def test_status_columns_come_from_the_response(pg_dsn):
    row = select(pg_dsn, {
        "pbr": 1.06, "basis_reference_date": "2026-06-30", "shares_change_ratio": 10.0, "shares_status": "changed",
        "per_basis_status": "ok", "pbr_basis_status": "shares_changed", "dividend_yield_basis_status": "ok"})
    assert row[0] == date(2026, 6, 30) and float(row[1]) == 10.0 and float(row[6]) == 1.06
    assert row[2:6] == ("changed", "ok", "shares_changed", "ok")


def test_a_response_stored_before_i087_has_null_status(pg_dsn):
    assert select(pg_dsn, {"pbr": 2.0})[:6] == (None,) * 6
