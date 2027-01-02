"""The us_listed views flatten the answers of the real endpoint code (invented data); SQL gives what changed between two days."""
import json
import re
from pathlib import Path

import pytest

from app import us_listed_source as src
from app.schemas import UsListedCheckResponse
from tests.us_listed_data import ALFA, DAYS, DELTA, EPSI, GONE, NEXT, at, body, small_lists

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def schema(pipeline):
    name, tool = "test_us_listed", pipeline._db_tool
    with pytest.MonkeyPatch.context() as patch:
        small_lists(patch)
        answers = [UsListedCheckResponse(**src.answer(body(rows), at(day))).model_dump(mode="json") for day, rows in DAYS.items()]
    stored = [dict(a) for a in answers]
    stored[0]["changes"] = [{**s, "change_type": "first", "available_date": "2026-03-02"} for s in stored[0].pop("securities")]   # as 2027-01-02 is stored
    tool.execute_query(f"DROP SCHEMA IF EXISTS {name} CASCADE; CREATE SCHEMA {name}; "
                       f"CREATE TABLE {name}.raw_us_listed_check (obtained_date DATE, us_listed_check JSONB);")
    try:
        for a in stored:
            literal = json.dumps(a).replace("'", "''")
            tool.execute_query(f"INSERT INTO {name}.raw_us_listed_check VALUES (DATE '{a['obtained_date']}', '{literal}');")
        for view in ("us_listed_check", "us_listed_security"):
            tool.execute_query(pipeline._get_view_create_sql(name, f"{view}.sql", target_schema=name))
        yield name, tool, answers
    finally:
        tool.execute_query(f"DROP SCHEMA IF EXISTS {name} CASCADE;")


def test_every_field_arrives_from_both_layouts(schema):
    name, tool, answers = schema
    checks = [r[0] for r in tool.fetch_all(f"SELECT to_jsonb(v) FROM {name}.us_listed_check AS v ORDER BY obtained_date;")]
    assert checks == [{k: v for k, v in a.items() if k not in ("securities", "source")} for a in answers]
    rows = [r[0] for r in tool.fetch_all(f"SELECT to_jsonb(v) FROM {name}.us_listed_security AS v;")]
    items = [{"obtained_date": a["obtained_date"], **s} for a in answers for s in a["securities"]]
    key = lambda r: (r["obtained_date"], r["ticker"], r["cik"])  # noqa: E731
    assert sorted(rows, key=key) == sorted(items, key=key) and len({key(r) for r in rows}) == len(rows) == 9 + 9 + 10


def _documented(name, heading, number=0):
    text = (ROOT / "db/poc/README.md").read_text(encoding="utf-8").split(f"\n## {heading}\n")[1].split("\n## ")[0]
    return re.findall(r"```sql\n(.*?)```", text, re.S)[number].replace("pop.", f"{name}.").replace("2027-01-04", "2026-03-03").replace("2027-01-05", "2026-03-06")


def test_the_documented_queries_show_changes_and_missed_days(schema):
    name, tool, _ = schema
    changes = {(r[2], r[0], r[1]) for r in tool.fetch_all(_documented(name, "us_listed_security"))}
    assert changes == {("added", "QDLT", DELTA), ("removed", "QDELW", DELTA), ("changed", "QALF", ALFA), ("removed", "QGON", GONE),
                       ("added", "QGON", NEXT), ("removed", "QGNX", GONE), ("added", "QEPS", EPSI), ("added", "QEPSW", EPSI)}
    assert [tuple(map(str, r)) for r in tool.fetch_all(_documented(name, "us_listed_check"))] == [("2026-03-04", "2026-03-05")]


def test_the_question_tells_a_new_ticker_from_another_company(schema):
    name, tool, _ = schema
    text = next((ROOT / "verify_questions/questions").glob("Q203-*.md")).read_text(encoding="utf-8")
    rows = tool.fetch_all(re.search(r"## 決策 SQL\n```sql\n(.*?)```", text, re.S)[1].replace("pop.", f"{name}."))
    assert {(r[1], r[4], r[5], r[6], r[7]) for r in rows} == {
        ("QDELW", "QDLT", None, 2, "可能改代號，要查證"), ("QGON", None, NEXT, 2, "代號換公司使用"), ("QGNX", None, None, 2, "不在清單，原因不明")}


def test_a_failed_answer_is_a_row_without_values(schema, pipeline):
    name, tool, _ = schema
    tool.execute_query(f"INSERT INTO {name}.raw_us_listed_check VALUES (DATE '2026-03-07', NULL);")
    try:
        assert tool.fetch_all(f"SELECT ticker_count FROM {name}.us_listed_check WHERE obtained_date = DATE '2026-03-07'") == [(None,)]
        assert tool.fetch_all(f"SELECT count(*) FROM {name}.us_listed_security")[0][0] == 28
    finally:
        tool.execute_query(f"DELETE FROM {name}.raw_us_listed_check WHERE us_listed_check IS NULL;")


def test_the_seed_is_only_today(pipeline):
    assert pipeline._db_tool.fetch_all((ROOT / "db/poc/us_listed_check_list.sql").read_text(encoding="utf-8")) == \
        pipeline._db_tool.fetch_all("SELECT (now() AT TIME ZONE 'Asia/Taipei')::date")
