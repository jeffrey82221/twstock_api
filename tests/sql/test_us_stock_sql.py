"""The us_stock views flatten the stored responses of the real endpoints (invented data): every field arrives, NULL gives no row."""
import json
from datetime import date, datetime, timezone

import pytest

from app import us_price_source as prices, us_valuation
from app.schemas import UsStockUpdatePricesResponse, UsStockUpdateValuationResponse
from tests.us_stock_data import ETF, SYMBOL, fill_store

DAY = date(2026, 1, 2)
VIEWS = {"us_stock_daily": ("price", "items"), "us_stock_coverage": ("price", "coverage"),
         "us_stock_valuation_daily": ("valuation", "items"), "us_stock_valuation_basis": ("valuation", "bases")}


@pytest.fixture(scope="module")
def answers(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(prices, "STORE_DIR", tmp_path_factory.mktemp("us_stock"))
        patch.setattr(prices, "_now", lambda: datetime(2026, 1, 2, tzinfo=timezone.utc))
        expected = fill_store(patch)
        found = {(kind, s): model(**read(s, DAY)).model_dump(mode="json") for s in (SYMBOL, ETF) for kind, model, read in (
            ("price", UsStockUpdatePricesResponse, prices.get_update), ("valuation", UsStockUpdateValuationResponse, us_valuation.get_update))}
    return expected, found


@pytest.mark.parametrize("view", VIEWS)
def test_view_has_every_field_of_every_item(pipeline, answers, view):
    expected, found = answers
    kind, part = VIEWS[view]
    schema, tool = f"test_{view}", pipeline._db_tool
    tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE; CREATE SCHEMA {schema};")
    try:
        tool.execute_query(f"CREATE TABLE {schema}.raw_us_stock_{kind} (symbol TEXT, obtained_date DATE, us_stock_{kind} JSONB);")
        for symbol in (SYMBOL, ETF):
            body = json.dumps(found[kind, symbol]).replace("'", "''")
            tool.execute_query(f"INSERT INTO {schema}.raw_us_stock_{kind} VALUES ('{symbol}', DATE '{DAY}', '{body}'), ('{symbol}', DATE '2026-01-03', NULL);")
        sql = pipeline._get_view_create_sql(schema, f"{view}.sql", target_schema=schema)
        tool.execute_query(sql)
        rows = [r[0] for r in tool.fetch_all(f"SELECT to_jsonb(v) FROM {schema}.{view} AS v;")]
        items = [i for s in (SYMBOL, ETF) for i in found[kind, s][part]]
        assert len(rows) == len(items) == expected[view]
        key = lambda r: (r["symbol"], str(r.get("trade_date") or r.get("basis_date")))  # noqa: E731
        for row, item in zip(sorted(rows, key=key), sorted(items, key=key)):
            assert row == pytest.approx(item) if view == "us_stock_daily" else row == item
        code = "\n".join(line.split("--")[0] for line in sql.splitlines())
        assert code.count(f"us_stock_{kind}->") == 1             # reading it per row would parse the whole response each time
        assert "::DATE" not in code.upper()                      # not immutable: pg_ivm refuses it
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
