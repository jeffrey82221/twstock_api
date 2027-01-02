"""The us_history and sp500 views flatten the stored responses of the real endpoints (invented data): every field arrives, NULL gives no row,
and one query gives the members of a day with their prices."""
import json
from datetime import date
from pathlib import Path

import pytest

from app import us_history_files, us_history_source as src
from app.schemas import Sp500UpdateResponse, UsHistoryUpdatePricesResponse
from tests import us_history_data as data

DAY = date(2026, 1, 2)
VIEWS = {"us_history_daily": ("price", "items", ("security_id", "trade_date")), "us_history_security": ("price", "coverage", ("security_id",)),
         "sp500_membership": ("sp500", "membership", ("symbol", "start_date")), "sp500_change": ("sp500", "changes", ("change_date", "symbol"))}


@pytest.fixture(scope="module")
def schema(pipeline, tmp_path_factory):
    name, tool = "test_us_history", pipeline._db_tool
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(us_history_files, "STORE_DIR", tmp_path_factory.mktemp("us_history"))
        expected = data.fill_store(DAY)
        prices = [UsHistoryUpdatePricesResponse(**src.get_update(u["security_id"], DAY)).model_dump(mode="json") for u in src.list_updates()["updates"]]
        members = Sp500UpdateResponse(**src.get_sp500_update(DAY)).model_dump(mode="json")
    tool.execute_query(f"DROP SCHEMA IF EXISTS {name} CASCADE; CREATE SCHEMA {name}; "
                       f"CREATE TABLE {name}.raw_us_history_price (security_id TEXT, obtained_date DATE, us_history_price JSONB); "
                       f"CREATE TABLE {name}.raw_sp500 (obtained_date DATE, sp500 JSONB);")
    try:
        def literal(body):
            return json.dumps(body).replace("'", "''")
        for p in prices:
            tool.execute_query(f"INSERT INTO {name}.raw_us_history_price VALUES ('{p['security_id']}', DATE '{DAY}', '{literal(p)}'), "
                               f"('{p['security_id']}', DATE '2026-01-03', NULL);")
        tool.execute_query(f"INSERT INTO {name}.raw_sp500 VALUES (DATE '{DAY}', '{literal(members)}'), (DATE '2026-01-03', NULL);")
        code = {}
        for view in VIEWS:
            code[view] = pipeline._get_view_create_sql(name, f"{view}.sql", target_schema=name)
            tool.execute_query(code[view])
        yield name, tool, expected, code, {"price": prices, "sp500": [members]}
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {name} CASCADE;")


@pytest.mark.parametrize("view", VIEWS)
def test_view_has_every_field_of_every_item(schema, view):
    name, tool, expected, code, answers = schema
    kind, part, key = VIEWS[view]
    rows = [r[0] for r in tool.fetch_all(f"SELECT to_jsonb(v) FROM {name}.{view} AS v;")]
    items = [{"obtained_date": str(DAY), **i} for a in answers[kind] for i in a[part]]
    assert len(rows) == len(items) == expected[view]
    order = lambda r: [str(r[k]) for k in key]  # noqa: E731
    for row, item in zip(sorted(rows, key=order), sorted(items, key=order)):
        assert row == (pytest.approx(item) if view == "us_history_daily" else item)
    assert len({tuple(order(r)) for r in rows}) == len(rows)
    text = "\n".join(line.split("--")[0] for line in code[view].splitlines())
    assert text.count("jsonb_array_elements") == 1 and "::DATE" not in text.upper()


def test_members_of_a_day_with_prices_in_one_query(schema):
    name, tool, *_ = schema

    def members(day):
        return tool.fetch_all(f"SELECT m.symbol, p.symbol, p.close IS NOT NULL FROM {name}.sp500_membership m LEFT JOIN {name}.us_history_daily p "
                              f"ON p.security_id = m.security_id AND p.trade_date = '{day}' "
                              f"WHERE m.start_date <= '{day}' AND (m.end_date IS NULL OR m.end_date > '{day}') ORDER BY 1;")
    assert members("2022-06-08") == [("FB", "FB", True), ("TWTR", "TWTR", True)]
    assert members(data.RENAMED) == [("META", "META", True), ("TWTR", "TWTR", True)]
    assert members("2022-11-01") == [("META", "META", True)]


def test_query_of_the_documents_takes_the_version_known_on_the_day_of_the_decision(schema):
    """A corrected and then removed price: one row a member, and only what was known. Rolled back by deleting the added versions."""
    name, tool, _, _, answers = schema
    text = (Path(__file__).parents[2] / "db/poc/README.md").read_text(encoding="utf-8")
    query = text.split("## sp500_membership\n", 1)[1].split("```sql\n", 1)[1].split("```", 1)[0].strip().rstrip(";").replace("pop.", f"{name}.")
    sid, day = "TWTR-20210104", "2022-06-08"
    answer = next(a for a in answers["price"] if a["security_id"] == sid)
    bar = next(i for i in answer["items"] if i["trade_date"] == day)
    versions = {"2026-02-02": bar | {"change_type": "revised", "close": 1.5, "available_date": "2026-02-02"},
                "2026-03-02": {k: None for k in bar} | {"security_id": sid, "trade_date": day, "symbol": "TWTR", "change_type": "removed",
                                                       "available_date": "2026-03-02"}}
    for obtained, item in versions.items():
        body = json.dumps({"items": [item], "coverage": []})
        tool.execute_query(f"INSERT INTO {name}.raw_us_history_price VALUES ('{sid}', DATE '{obtained}', '{body}');")
    try:
        def close(decision):
            rows = tool.fetch_all(query.replace("<= DATE '2022-06-09'", f"<= DATE '{decision}'"))
            assert [r[0] for r in sorted(rows)] == ["FB", "TWTR"]
            return next(r[2] for r in rows if r[0] == "TWTR")
        assert float(close("2022-06-09")) == float(close("2026-02-01")) == bar["close"]
        assert float(close("2026-02-02")) == 1.5 and close("2026-03-02") is None
    finally:
        tool.execute_query(f"DELETE FROM {name}.raw_us_history_price WHERE obtained_date > DATE '2026-01-03';")
