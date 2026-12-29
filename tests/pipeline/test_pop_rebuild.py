"""Pipeline.update_mat_views replaces an IMMV only when every answer is there (I072).

pgserver has neither pg_ivm nor http: a fake pgivm.create_immv makes a plain table and a fake http_get answers by URL. The
same scenario on real pg_ivm is described in verify_questions/fixes/I072.md.
"""
from __future__ import annotations

import pytest

import pipeline as pipeline_module

RAW, FLAT, SEED = "raw_sbl_history", "sbl_history", "sbl_history_monthly_list"
SETUP = """
DROP SCHEMA IF EXISTS pop CASCADE; DROP SCHEMA IF EXISTS hidden CASCADE; CREATE SCHEMA pop; CREATE SCHEMA hidden;
DROP TABLE IF EXISTS public.down; CREATE TABLE public.down (stk text, left_over int);
CREATE SCHEMA IF NOT EXISTS pgivm;
CREATE OR REPLACE FUNCTION pgivm.create_immv(p_name text, p_sql text) RETURNS int LANGUAGE plpgsql AS $$
BEGIN EXECUTE 'CREATE TABLE ' || p_name || ' AS ' || p_sql; RETURN 1; END $$;
CREATE OR REPLACE FUNCTION public.http_get(p_url text) RETURNS TABLE(status int, content text) LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.down d WHERE p_url LIKE '%/' || d.stk || '/%') THEN
        RETURN QUERY SELECT 502, '{"detail": "down"}'; RETURN;
    END IF;
    RETURN QUERY SELECT 200, '{"found": true, "stock_id": "x", "items": []}';
END $$;
TRUNCATE job_control.http_log, job_control.http_cache;
"""


@pytest.fixture
def p(pipeline, monkeypatch):
    pipeline.create_views()
    db = pipeline._db_tool
    db.execute_query(SETUP)
    db.execute_query(f"CREATE TABLE pop.{SEED} AS SELECT * FROM poc.{SEED} WITH NO DATA")
    for stock in ("0001", "0002", "0003"):
        db.execute_query(f"INSERT INTO pop.{SEED} (stk_code, month_start_date) VALUES ('{stock}', '2026-01-05')")
    monkeypatch.setattr(pipeline_module.Pipeline._prefetch, "__defaults__", ((0, 0),))
    monkeypatch.setattr(pipeline, "pop_definition_drift", lambda names=None: [
        {"name": n, "kind": "immv", "status": "changed", "table_exists": True, "error": None} for n in names])
    yield pipeline
    db.execute_query("DROP SCHEMA pop CASCADE; DROP SCHEMA hidden CASCADE; DROP SCHEMA pgivm CASCADE; DROP TABLE public.down;"
                     "DROP FUNCTION public.http_get(text); TRUNCATE job_control.http_log, job_control.http_cache")


def rows(p, sql):
    return p._db_tool.fetch_all(sql)


def old_table(p):
    p._db_tool.execute_query(f"CREATE TABLE pop.{RAW} AS SELECT 'old' AS stk_code")


def test_the_old_table_stays_when_an_answer_is_missing(p):
    old_table(p)
    p._db_tool.execute_query("INSERT INTO public.down VALUES ('0002')")
    (done,) = p.update_mat_views([RAW])
    assert done["result"].startswith("error: 1 requests failed, the old table is unchanged")
    assert "/0002/" in done["failed_requests"][0]["url"] and "502" in done["failed_requests"][0]["error"]
    assert rows(p, f"SELECT stk_code FROM pop.{RAW}") == [("old",)]
    assert rows(p, "SELECT count(*) FROM job_control.http_log WHERE NOT success") == [(3,)]            # asked three times


def test_it_is_replaced_once_every_answer_is_there_and_each_is_asked_once(p):
    old_table(p)
    p._db_tool.execute_query("INSERT INTO public.down VALUES ('0002')")
    p.update_mat_views([RAW])
    p._db_tool.execute_query("DELETE FROM public.down")
    (done,) = p.update_mat_views([RAW])
    assert done["result"] == "ok"
    assert rows(p, f"SELECT count(*), count(sbl_history) FROM pop.{RAW}") == [(3, 3)]
    assert rows(p, "SELECT count(*) FROM job_control.http_log WHERE success") == [(3,)]


def test_answers_older_than_the_cache_time_are_still_used_by_the_same_rebuild(p):
    ((since,),) = rows(p, "SELECT clock_timestamp()::text")
    p._db_tool.execute_query("UPDATE job_control.http_config SET value = '1' WHERE key = 'cache_ttl_seconds'")
    try:
        assert p._prefetch(RAW, since) == []
        rows(p, "SELECT pg_sleep(1.2)")
        p._db_tool.execute_query("INSERT INTO public.down VALUES ('0001'), ('0002'), ('0003')")
        p._replace_immv([p._get_matview_create_sqls("pop", f"{RAW}.sql")], since)
    finally:
        p._db_tool.execute_query("UPDATE job_control.http_config SET value = '3600' WHERE key = 'cache_ttl_seconds'")
    assert rows(p, f"SELECT count(sbl_history) FROM pop.{RAW}") == [(3,)]


def test_a_failure_while_replacing_undoes_the_drop(p):
    old_table(p)
    p._db_tool.execute_query("INSERT INTO public.down VALUES ('0003')")
    ((since,),) = rows(p, "SELECT clock_timestamp()::text")
    with pytest.raises(Exception, match="upstream failed"):
        p._replace_immv([f"DROP TABLE pop.{RAW}", p._get_matview_create_sqls("pop", f"{RAW}.sql")], since)
    assert rows(p, f"SELECT stk_code FROM pop.{RAW}") == [("old",)]


def test_an_upstream_that_is_down_is_not_asked_for_every_row(p):
    p._db_tool.execute_query(f"INSERT INTO pop.{SEED} (stk_code, month_start_date) SELECT '1' || lpad(n::text, 3, '0'), '2026-01-05' FROM generate_series(1, 20) n")
    p._db_tool.execute_query("INSERT INTO public.down SELECT stk_code FROM pop." + SEED)
    (done,) = p.update_mat_views([RAW])
    assert "23 requests failed" in done["result"]
    assert rows(p, "SELECT count(*) FROM job_control.http_log") == [(15,)]


def test_normalized_tables_ask_for_what_their_raw_view_asks(p):
    assert p._raw_upstreams(FLAT) == [RAW] and p._raw_upstreams(RAW) == [RAW]
    every = [path.split(".")[0] for path in p._sql_paths if not path.endswith("_list.sql")]
    without = [name for name in every if not p._raw_upstreams(name)]
    assert without == [], "these make no request the rebuild can read first"
