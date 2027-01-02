"""The three SEC tables flatten stored responses: one row per item, NULL stays NULL, times keep their clock."""
import json
from pathlib import Path

import pytest

FINANCIAL = {"metric": "eps_diluted", "period_type": "quarter", "period_start": "2025-10-27", "period_end": "2026-01-25",
             "calendar_period": "2025Q4", "fiscal_year_start": "2025-01-27", "fiscal_quarter": 4, "value": -1.23,
             "unit": "USD/shares", "concept": "us-gaap:EarningsPerShareDiluted", "alternatives": {"x:y": 2}, "is_derived": False,
             "derivation": None, "derived_from_accession": None, "scale_suspect": False, "change_type": "first",
             "previous_value": None, "accession_number": "0009999999-26-000001", "form": "10-K", "filing_date": "2026-02-25",
             "available_at": "2026-02-26T05:30:07", "available_date": "2026-02-26", "available_basis": "acceptance"}
FILING = {"accession_number": "0009999999-26-000006", "form": "8-K", "filing_date": "2026-06-02", "report_date": None,
          "available_at": "2026-06-02T18:00:00", "available_date": "2026-06-02", "available_basis": "dissemination",
          "items": ["1.01", "9.01"], "url": "https://example.test/doc.htm"}
PROFILE = {"scope_ticker": "EXDV", "scope_group": "test", "name": "Example's", "tickers": [{"ticker": "EXDV", "exchange": "Nasdaq"}],
           "sic": "3674", "sic_description": "x", "fiscal_year_end": "0131", "state_of_incorporation": None,
           "filer_category": "x", "former_names": []}


def test_missing_items_are_rows_of_their_own(pipeline):
    schema, tool = "test_sec_financial_missing", pipeline._db_tool
    gap = {"metric": "operating_income", "reason": "industry", "alternative": "pretax_income", "first_filing_date": "2019-02-25",
           "last_filing_date": "2026-05-20", "first_accession_number": "0009999999-19-000001", "last_accession_number": "0009999999-26-000005", "report_count": 30}
    bodies = [{"items": [], "missing": [gap, {**gap, "metric": "equity", "alternative": None}]}, {"items": [], "missing": []}, {"items": []}, None]
    tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE; CREATE SCHEMA {schema}; "
                       f"CREATE TABLE {schema}.raw_sec_financial (cik INT, obtained_date DATE, sec_financial JSONB);")
    try:
        for day, body in enumerate(bodies, 1):
            value = "NULL" if body is None else f"'{json.dumps(body)}'"
            tool.execute_query(f"INSERT INTO {schema}.raw_sec_financial VALUES (1, DATE '2027-01-0{day}', {value});")
        tool.execute_query(pipeline._get_view_create_sql(schema, "sec_financial_missing.sql", target_schema=schema))
        got = tool.fetch_all(f"SELECT metric, reason, alternative, first_filing_date::text, report_count, obtained_date::text FROM {schema}.sec_financial_missing ORDER BY 1 DESC;")
        assert [tuple(r) for r in got] == [("operating_income", "industry", "pretax_income", "2019-02-25", 30, "2027-01-01"),
                                           ("equity", "industry", None, "2019-02-25", 30, "2027-01-01")]
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


def test_the_documented_query_finds_the_company_of_the_day_and_its_predecessor(pipeline):
    """The query of db/poc/README.md: EX became a new company on 2024-05-01 and the old one still reports as its subsidiary, GO went to another one, BANK files elsewhere."""
    schema, tool = "test_sp500_company", pipeline._db_tool
    text = (Path(__file__).resolve().parents[2] / "db" / "poc" / "README.md").read_text(encoding="utf-8")
    query = text.split("## sp500_company\n", 1)[1].split("```sql\n", 1)[1].split("```", 1)[0].strip().replace("pop.", f"{schema}.")
    tool.execute_query(f"""
        DROP SCHEMA IF EXISTS {schema} CASCADE; CREATE SCHEMA {schema};
        CREATE TABLE {schema}.sp500_membership (symbol TEXT, start_date DATE, end_date DATE, obtained_date DATE);
        CREATE TABLE {schema}.sp500_company (symbol TEXT, cik INT, valid_from DATE, valid_to DATE, basis TEXT);
        CREATE TABLE {schema}.sec_financial (cik INT, metric TEXT, value NUMERIC, period_end DATE, available_at TIMESTAMP, available_date DATE, scale_suspect BOOLEAN);
        INSERT INTO {schema}.sp500_membership SELECT s, DATE '2020-01-02', NULL, DATE '2027-01-02' FROM unnest(ARRAY['EX', 'GO', 'BANK']) AS s;
        INSERT INTO {schema}.sp500_company VALUES ('EX', 1, '2019-01-01', '2024-05-01', 'predecessor'), ('EX', 2, '2024-05-01', NULL, 'name'),
            ('GO', 3, '2019-01-01', '2021-01-04', 'delisting_notice'), ('GO', 4, '2021-01-04', NULL, 'name'), ('BANK', NULL, '2019-01-01', NULL, 'not_at_sec');
        INSERT INTO {schema}.sec_financial SELECT cik, 'total_assets', value, day::DATE, known::TIMESTAMP, known::DATE, bad FROM (VALUES
            (1, 10, '2024-03-31', '2024-05-02', FALSE), (1, 1, '2024-05-20', '2024-06-02', FALSE), (2, 11, '2024-06-30', '2024-08-02', FALSE), (3, 30, '2024-03-31', '2024-05-02', FALSE),
            (4, 40, '2023-12-31', '2024-02-02', FALSE), (4, 41, '2024-03-31', '2024-05-02', TRUE)) AS v(cik, value, day, known, bad);""")
    try:
        assert {(r[0], r[1]) for r in tool.fetch_all(query + ";")} == {("EX", 10), ("GO", 40), ("BANK", None)}
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


def test_companies_without_an_end_date_or_a_cik_reach_the_table(pipeline):
    """They could not be stored while the list itself was the seed: each of its columns is part of the primary key."""
    schema, tool = "test_sp500_mapping", pipeline._db_tool
    items = [{"symbol": "EX", "cik": 1, "company": "Example", "valid_from": "2019-01-01", "valid_to": None, "basis": "name", "evidence": "x"},
             {"symbol": "BANK", "cik": None, "company": "Bank", "valid_from": None, "valid_to": "2023-05-04", "basis": "not_at_sec", "evidence": "x"}]
    tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE; CREATE SCHEMA {schema}; CREATE TABLE {schema}.raw_sp500_company (version TEXT, sp500_company JSONB);")
    try:
        tool.execute_query(f"INSERT INTO {schema}.raw_sp500_company VALUES ('v1', '{json.dumps({'items': items})}'), ('v0', NULL);")
        tool.execute_query(pipeline._get_view_create_sql(schema, "sp500_company.sql", target_schema=schema))
        got = tool.fetch_all(f"SELECT symbol, cik, valid_from::text, valid_to::text, version FROM {schema}.sp500_company ORDER BY 1;")
        assert [tuple(r) for r in got] == [("BANK", None, None, "2023-05-04", "v1"), ("EX", 1, "2019-01-01", None, "v1")]
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


@pytest.mark.parametrize("view, raw, item, select, expected", [
    ("sec_financial", "raw_sec_financial", FINANCIAL,
     "value::float, period_start::text, available_at::text, fiscal_quarter, alternatives->>'x:y', previous_value, derivation",
     (-1.23, "2025-10-27", "2026-02-26 05:30:07", 4, "2", None, None)),
    ("sec_filing", "raw_sec_filing", FILING,
     "available_at::text, report_date, item_codes ? '1.01', form", ("2026-06-02 18:00:00", None, True, "8-K")),
    ("sec_company", "raw_sec_company", PROFILE,
     "ticker, company_name, tickers->0->>'exchange', state_of_incorporation", ("EXDV", "Example's", "Nasdaq", None))])
def test_each_item_is_one_row(pipeline, view, raw, item, select, expected):
    schema, tool = f"test_{view}", pipeline._db_tool
    tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        tool.execute_query(f"CREATE TABLE {schema}.{raw} (cik INT, obtained_date DATE, {view} JSONB);")
        for day, body in (("2026-12-26", {"items": [item]}), ("2026-12-27", {"items": []}), ("2026-12-28", None)):
            value = "NULL" if body is None else "'" + json.dumps(body).replace("'", "''") + "'"
            tool.execute_query(f"INSERT INTO {schema}.{raw} VALUES (1, DATE '{day}', {value});")
        sql = pipeline._get_view_create_sql(schema, f"{view}.sql", target_schema=schema)
        tool.execute_query(sql)
        got = tool.fetch_all(f"SELECT cik, obtained_date::text, {select} FROM {schema}.{view};")
        assert [tuple(r) for r in got] == [(1, "2026-12-26", *expected)]
        code = "\n".join(line.split("--")[0] for line in sql.splitlines())
        assert code.count(f"{view}->") == 1                      # reading it per row would parse the whole response each time
        assert "::TIMESTAMP" not in code.upper()                 # not immutable: pg_ivm refuses it
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
