"""The us_listed views flatten the stored responses of the real endpoint (invented data); one query gives the list of any day."""
import json

import pytest

from app import us_listed_source as src
from app.schemas import UsListedCheckResponse
from tests.us_listed_data import fill_store

AS_OF = """SELECT ticker, cik, company_name, exchange, security_kind, kind_basis FROM (
  SELECT DISTINCT ON (ticker, cik) * FROM {s}.us_listed_change WHERE available_date <= DATE '{d}' ORDER BY ticker, cik, obtained_date DESC
) AS latest WHERE change_type <> 'removed' ORDER BY ticker, cik"""


@pytest.fixture(scope="module")
def schema(pipeline, tmp_path_factory):
    name, tool = "test_us_listed", pipeline._db_tool
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(src, "STORE_DIR", tmp_path_factory.mktemp("us_listed"))
        expected = fill_store(patch)
        answers = [UsListedCheckResponse(**src.get_check(d)).model_dump(mode="json") for d in src.check_dates()]
        lists = {str(d): [(i["ticker"], i["cik"], i["company_name"], i["exchange"], i["security_kind"], i["kind_basis"]) for i in src.get_list(d)["items"]] for d in src.check_dates()}
    tool.execute_query(f"DROP SCHEMA IF EXISTS {name} CASCADE; CREATE SCHEMA {name}; "
                       f"CREATE TABLE {name}.raw_us_listed_check (obtained_date DATE, us_listed_check JSONB);")
    try:
        for a in answers:
            literal = json.dumps(a).replace("'", "''")
            tool.execute_query(f"INSERT INTO {name}.raw_us_listed_check VALUES (DATE '{a['obtained_date']}', '{literal}');")
        for view in ("us_listed_check", "us_listed_change"):
            tool.execute_query(pipeline._get_view_create_sql(name, f"{view}.sql", target_schema=name))
        yield name, tool, expected, answers, lists
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {name} CASCADE;")


def test_every_field_arrives(schema):
    name, tool, expected, answers, _ = schema
    checks = [r[0] for r in tool.fetch_all(f"SELECT to_jsonb(v) FROM {name}.us_listed_check AS v ORDER BY obtained_date;")]
    assert checks == [{k: v for k, v in a.items() if k not in ("changes", "change_count", "source")} for a in answers]
    rows = [r[0] for r in tool.fetch_all(f"SELECT to_jsonb(v) FROM {name}.us_listed_change AS v;")]
    items = [{"obtained_date": a["obtained_date"], **c} for a in answers for c in a["changes"]]
    assert len(rows) == expected["us_listed_change"]
    key = lambda r: (r["obtained_date"], r["ticker"], r["cik"])  # noqa: E731
    assert sorted(rows, key=key) == sorted(items, key=key) and len({key(r) for r in rows}) == len(rows)


def test_the_list_of_any_day(schema):
    name, tool, _, _, lists = schema
    for day, rows in lists.items():
        assert [tuple(r) for r in tool.fetch_all(AS_OF.format(s=name, d=day))] == rows
    assert tool.fetch_all(AS_OF.format(s=name, d="2026-03-01")) == []


def test_a_failed_answer_is_a_row_without_values(schema, pipeline):
    name, tool, expected, _, _ = schema
    tool.execute_query(f"INSERT INTO {name}.raw_us_listed_check VALUES (DATE '2026-03-07', NULL);")
    try:
        assert tool.fetch_all(f"SELECT ticker_count FROM {name}.us_listed_check WHERE obtained_date = DATE '2026-03-07'") == [(None,)]
        assert tool.fetch_all(f"SELECT count(*) FROM {name}.us_listed_change")[0][0] == expected["us_listed_change"]
    finally:
        tool.execute_query(f"DELETE FROM {name}.raw_us_listed_check WHERE us_listed_check IS NULL;")
    sql = pipeline._get_view_create_sql(name, "us_listed_change.sql", target_schema=name)
    assert "\n".join(line.split("--")[0] for line in sql.splitlines()).count("us_listed_check->") == 1      # unpacked once per day
