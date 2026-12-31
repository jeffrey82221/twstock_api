"""I081: listed companies whose stored basics are missing or carry an old name are reloaded; nothing else is touched.

Runs on the pgserver mock DB: pop tables are plain tables, hidden.* are tables that stand for what the API answers now."""
from __future__ import annotations

import psycopg
import pytest

import pop_maintenance

_SETUP = """
CREATE SCHEMA IF NOT EXISTS pop; CREATE SCHEMA IF NOT EXISTS hidden;
DROP TABLE IF EXISTS pop.listed_company_list, pop.company_list, pop.company_basic_info_list CASCADE;
DROP TABLE IF EXISTS hidden.listed_company_list, hidden.company_list, hidden.company_basic_info_list CASCADE;
CREATE TABLE pop.listed_company_list (stk_code text, company_name text, PRIMARY KEY (stk_code, company_name));
CREATE TABLE pop.company_list (LIKE pop.listed_company_list);
CREATE TABLE pop.company_basic_info_list (stk_code text, short_name text);
CREATE TABLE hidden.listed_company_list (LIKE pop.listed_company_list);
CREATE TABLE hidden.company_list (LIKE pop.listed_company_list);
CREATE TABLE hidden.company_basic_info_list (LIKE pop.company_basic_info_list);
DELETE FROM job_control.seed_failure;
-- 1101-1120 unchanged; 3708 renamed; 6599 listed since the last run; 2314 delisted; 9999 is a chain company, never listed.
INSERT INTO pop.listed_company_list SELECT c::text, '甲' || c FROM generate_series(1101, 1120) c;
INSERT INTO hidden.listed_company_list SELECT * FROM pop.listed_company_list;
INSERT INTO pop.listed_company_list VALUES ('3708', '舊名'), ('2314', '台揚');
INSERT INTO hidden.listed_company_list VALUES ('3708', '新名'), ('6599', '普達');
INSERT INTO pop.company_list SELECT c::text, '甲' || c FROM generate_series(1101, 1120) c;
INSERT INTO pop.company_list VALUES ('3708', '舊名'), ('2314', '台揚'), ('6599', '普達'), ('9999', '未上市');
INSERT INTO hidden.company_list SELECT * FROM pop.company_list;
INSERT INTO pop.company_basic_info_list SELECT c::text, '甲' || c FROM generate_series(1101, 1120) c;
INSERT INTO pop.company_basic_info_list VALUES ('3708', '舊名'), ('2314', '台揚');
INSERT INTO hidden.company_basic_info_list SELECT * FROM pop.company_basic_info_list WHERE stk_code NOT IN ('3708', '2314');
INSERT INTO hidden.company_basic_info_list VALUES ('3708', '新名'), ('6599', '普達');
"""


@pytest.fixture
def conn(pipeline, pg_dsn):
    pipeline._db_tool.execute_query(_SETUP)
    connection = psycopg.connect(pg_dsn)
    yield connection
    connection.close()
    pipeline._db_tool.execute_query("DROP TABLE IF EXISTS " + ", ".join(
        f"{s}.{t}" for s in ("pop", "hidden") for t in ("listed_company_list", "company_list", "company_basic_info_list")) + " CASCADE;")


def _state(conn):
    out = {t: sorted(conn.execute(f"SELECT * FROM pop.{t}").fetchall())
           for t in ("listed_company_list", "company_list", "company_basic_info_list")}
    conn.rollback()
    return out


def test_dry_run_lists_the_work_and_changes_nothing(pipeline, conn):
    before = _state(conn)
    r = pop_maintenance.refresh_companies(conn, pipeline)
    assert r["result"] == "dry_run" and _state(conn) == before
    assert r["removed_from_list"] == [("2314", "台揚"), ("3708", "舊名")]
    assert r["added_to_list"] == [("3708", "新名"), ("6599", "普達")]
    assert [o["stk_code"] for o in r["outdated"]] == ["3708", "6599"]


def test_reloads_only_the_companies_that_differ(pipeline, conn):
    before = _state(conn)
    r = pop_maintenance.refresh_companies(conn, pipeline, dry_run=False)
    after = _state(conn)
    assert r["result"] == "done" and r["still_outdated"] == []
    assert set(after["listed_company_list"]) == set(before["listed_company_list"]) - {("2314", "台揚"), ("3708", "舊名")} | {("3708", "新名"), ("6599", "普達")}
    assert after["company_list"] == before["company_list"]                       # the chain name and the unlisted company stay
    basics = dict(after["company_basic_info_list"])
    assert len(basics) == len(after["company_basic_info_list"])                  # a renamed company does not end up twice
    assert basics["3708"] == "新名" and basics["6599"] == "普達" and basics["2314"] == "台揚"
    again = pop_maintenance.refresh_companies(conn, pipeline, dry_run=False)
    assert again["outdated"] == [] and _state(conn) == after


def test_a_company_the_api_still_does_not_know_is_reported(pipeline, conn):
    conn.execute("DELETE FROM hidden.company_basic_info_list WHERE stk_code = '6599'")
    conn.commit()
    r = pop_maintenance.refresh_companies(conn, pipeline, dry_run=False)
    assert r["result"] == "incomplete" and r["still_outdated"] == ["6599"]


@pytest.mark.parametrize("sql", ["DELETE FROM hidden.listed_company_list",                       # the API is down
                                 "DELETE FROM hidden.listed_company_list WHERE stk_code < '1110'"])  # half a list
def test_a_short_live_list_changes_nothing(pipeline, conn, sql):
    conn.execute(sql)
    conn.commit()
    before = _state(conn)
    with pytest.raises(ValueError, match="nothing was changed"):
        pop_maintenance.refresh_companies(conn, pipeline, dry_run=False)
    assert _state(conn) == before


def test_too_many_companies_is_refused(pipeline, conn):
    before = _state(conn)
    with pytest.raises(ValueError, match="above the limit"):
        pop_maintenance.refresh_companies(conn, pipeline, dry_run=False, max_companies=1)
    assert _state(conn) == before
