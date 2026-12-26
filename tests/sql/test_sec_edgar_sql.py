"""The three SEC tables flatten stored responses: one row per item, NULL stays NULL, times keep their clock."""
import json

import pytest

FINANCIAL = {"metric": "eps_diluted", "period_type": "quarter", "period_start": "2025-10-27", "period_end": "2026-01-25",
             "calendar_period": "2025Q4", "fiscal_year_start": "2025-01-27", "fiscal_quarter": 4, "value": -1.23,
             "unit": "USD/shares", "concept": "us-gaap:EarningsPerShareDiluted", "alternatives": {"x:y": 2}, "is_derived": False,
             "derivation": None, "derived_from_accession": None, "may_not_be_comparable": False, "change_type": "first",
             "previous_value": None, "accession_number": "0009999999-26-000001", "form": "10-K", "filing_date": "2026-02-25",
             "available_at": "2026-02-26T05:30:07", "available_date": "2026-02-26", "available_basis": "acceptance"}
FILING = {"accession_number": "0009999999-26-000006", "form": "8-K", "filing_date": "2026-06-02", "report_date": None,
          "available_at": "2026-06-02T18:00:00", "available_date": "2026-06-02", "available_basis": "dissemination",
          "items": ["1.01", "9.01"], "url": "https://example.test/doc.htm"}
PROFILE = {"scope_ticker": "EXDV", "scope_group": "test", "name": "Example's", "tickers": [{"ticker": "EXDV", "exchange": "Nasdaq"}],
           "sic": "3674", "sic_description": "x", "fiscal_year_end": "0131", "state_of_incorporation": None,
           "filer_category": "x", "former_names": []}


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
