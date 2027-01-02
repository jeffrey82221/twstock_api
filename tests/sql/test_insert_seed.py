"""custom.insert_seed (db/setting.sql, I070): an upstream failure never becomes a stored row.

pgserver has no pg_ivm and no http extension. A trigger that stores the answer of the seed row's request stands in for the
IMMV, and a fake http_get answers by URL. The same scenario on real pg_ivm is described in verify_questions/fixes/I070.md.
"""
from __future__ import annotations

import psycopg
import pytest

SETUP = """
CREATE SCHEMA IF NOT EXISTS pop;
DROP TABLE IF EXISTS pop.t_list, pop.raw_t, public.answers;
CREATE TABLE pop.t_list (k text, d date, PRIMARY KEY (k, d));
CREATE TABLE pop.raw_t (k text, d date, j jsonb);
CREATE TABLE public.answers (k text PRIMARY KEY, status int, body text);
CREATE OR REPLACE FUNCTION public.http_get(p_url text) RETURNS TABLE(status int, content text) LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.answers a WHERE a.k = p_url AND a.status = 0) THEN
        RAISE EXCEPTION '%', (SELECT a.body FROM public.answers a WHERE a.k = p_url);
    END IF;
    RETURN QUERY SELECT a.status, a.body FROM public.answers a WHERE a.k = p_url;
END $$;
CREATE OR REPLACE FUNCTION public.t_immv() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN INSERT INTO pop.raw_t VALUES (NEW.k, NEW.d, custom.http_get_content(NEW.k)); RETURN NEW; END $$;
CREATE TRIGGER t AFTER INSERT ON pop.t_list FOR EACH ROW EXECUTE FUNCTION public.t_immv();
TRUNCATE job_control.seed_failure, job_control.seed_tick, job_control.http_log, job_control.http_cache;
"""
OK, NO_DATA, DOWN = (200, '{"found": true}'), (404, '{"detail": "none"}'), (502, '{"detail": "down"}')
PART = (200, '{"found": true, "source_errors": ["one source failed"]}')
QUOTA = (200, '{"found": false, "source_errors": ["quota"]}')
PICK = "SELECT k, DATE '2026-01-05' AS d FROM public.answers EXCEPT SELECT * FROM pop.t_list ORDER BY k"


@pytest.fixture
def cur(pg_dsn):
    with psycopg.connect(pg_dsn, autocommit=True) as conn, conn.cursor() as c:
        c.execute(SETUP)
        yield c
        c.execute("DROP TABLE pop.t_list, pop.raw_t, public.answers; DROP FUNCTION public.http_get(text), public.t_immv();"
                  "TRUNCATE job_control.seed_failure, job_control.seed_tick, job_control.http_log, job_control.http_cache")


def answers(cur, **by_key):
    for k, (status, body) in by_key.items():
        cur.execute("INSERT INTO public.answers VALUES (%s, %s, %s) ON CONFLICT (k) DO UPDATE "
                    "SET status = EXCLUDED.status, body = EXCLUDED.body", (k, status, body))


def fill(cur, pick=PICK):
    return cur.execute("SELECT * FROM custom.insert_seed('t_list', %s)", (pick,)).fetchone()


def stored(cur):
    return dict(cur.execute("SELECT k, j IS NOT NULL FROM pop.raw_t ORDER BY k").fetchall())


def test_a_failure_stays_out_and_the_others_go_in(cur):
    answers(cur, a=OK, b=DOWN, c=NO_DATA, d=OK)
    assert fill(cur)[:2] == (3, 1)
    assert stored(cur) == {"a": True, "c": False, "d": True}                 # "no data" is an answer
    assert cur.execute("SELECT k FROM pop.t_list ORDER BY k").fetchall() == [("a",), ("c",), ("d",)]
    key, attempts, error, url = cur.execute("SELECT key, attempts, error, url FROM job_control.seed_failure").fetchone()
    assert (key, attempts, url) == ({"k": "b", "d": "2026-01-05"}, 1, "b") and "502" in error
    assert cur.execute("SELECT status_code, success FROM job_control.http_log WHERE url = 'b'").fetchall() == [(502, False)]
    assert cur.execute("SELECT inserted, failed FROM job_control.seed_tick").fetchall() == [(3, 1)]


def test_the_row_goes_in_once_the_upstream_answers(cur):
    answers(cur, b=DOWN)
    for attempt in (1, 2):
        assert fill(cur)[:2] == (0, 1)
        assert cur.execute("SELECT attempts FROM job_control.seed_failure").fetchone() == (attempt,)
    assert cur.execute("SELECT next_retry_at - last_failed_at > interval '30 minutes' FROM job_control.seed_failure").fetchone() == (True,)
    answers(cur, b=OK)
    assert fill(cur) == (1, 0, None)
    assert stored(cur) == {"b": True}
    assert cur.execute("SELECT count(*) FROM job_control.seed_failure").fetchone() == (0,)


def test_part_of_an_answer_is_stored_only_after_four_failures_and_an_empty_one_never(cur):
    answers(cur, p=PART, q=QUOTA)
    for _ in range(4):
        assert fill(cur)[:2] == (0, 2)
    assert fill(cur)[:2] == (1, 1)
    assert stored(cur) == {"p": True}


def test_three_failures_in_a_row_stop_the_call(cur):
    answers(cur, a=DOWN, b=DOWN, c=DOWN, d=DOWN, e=OK)
    assert fill(cur)[:2] == (0, 3)


def test_an_api_that_is_not_running_is_an_error_and_leaves_no_trace(cur):
    answers(cur, a=(0, "Failed to connect to host.docker.internal port 5002"), b=OK)
    with pytest.raises(psycopg.errors.RaiseException, match="Failed to connect"):
        fill(cur)
    assert stored(cur) == {} and cur.execute("SELECT count(*) FROM job_control.seed_failure").fetchone() == (0,)


def test_a_timeout_is_a_failure_of_that_row(cur):
    answers(cur, a=(0, "Operation timed out after 45000 milliseconds"), b=OK)
    assert fill(cur)[:2] == (1, 1)


def test_a_plain_select_still_answers_null(cur):
    answers(cur, b=DOWN)
    fill(cur)
    assert cur.execute("SELECT custom.http_get_content('b')").fetchone() == (None,)


def test_waiting_rows_are_not_picked_until_their_time(cur, monkeypatch):
    import pipeline
    pipe = pipeline.Pipeline(setup_db=False)
    monkeypatch.setattr(pipe, "_get_table_columns", lambda *_: ["k", "d"])
    cur.execute("CREATE SCHEMA IF NOT EXISTS hidden; CREATE OR REPLACE VIEW hidden.t_list AS SELECT k, DATE '2026-01-05' AS d FROM public.answers")
    try:
        answers(cur, a=DOWN, b=OK)
        tick = pipe._build_seed_tick_sql("t_list", row_cnt=5, order_by=["k ASC"])[-1]
        assert cur.execute(tick).fetchone()[:2] == (1, 1)
        assert cur.execute(tick).fetchone()[:2] == (0, 0)                    # `a` waits
        assert cur.execute(pipe._build_seed_tick_sql("t_list", row_cnt=5, retry_now=True)[-1]).fetchone()[:2] == (0, 1)
        cur.execute("UPDATE job_control.seed_failure SET next_retry_at = now() - interval '1 second'")
        answers(cur, a=OK)
        assert cur.execute(tick).fetchone()[:2] == (1, 0)
    finally:
        cur.execute("DROP VIEW hidden.t_list")


@pytest.mark.parametrize("today_only", [False, True])
def test_a_seed_with_only_today_is_tried_again_within_the_hour_however_often_it_failed(cur, monkeypatch, today_only):
    import pipeline
    pipe = pipeline.Pipeline(setup_db=False)
    monkeypatch.setattr(pipe, "_get_table_columns", lambda *_: ["k", "d"])
    monkeypatch.setattr(pipeline, "TODAY_ONLY_SEEDS", frozenset({"t_list"} if today_only else ()))
    cur.execute("CREATE SCHEMA IF NOT EXISTS hidden; CREATE OR REPLACE VIEW hidden.t_list AS SELECT k, DATE '2026-01-05' AS d FROM public.answers")
    try:
        answers(cur, a=DOWN)
        for _ in range(5):
            fill(cur)
        answers(cur, a=OK)
        tick = pipe._build_seed_tick_sql("t_list")[-1]
        for minutes, goes_in in ((40, False), (55, today_only)):
            cur.execute("UPDATE job_control.seed_failure SET next_retry_at = now() + interval '1 day' - interval '1 minute' * %s, "
                        "last_failed_at = now() - interval '1 minute' * %s", (minutes, minutes))
            assert cur.execute(tick).fetchone()[0] == int(goes_in)
    finally:
        cur.execute("DROP VIEW hidden.t_list")


def test_a_json_null_in_the_seed_row_is_kept_and_can_wait(cur, monkeypatch):
    """company_basic_info_list stores JSON null in `error`, a NOT NULL column."""
    import pipeline
    pipe = pipeline.Pipeline(setup_db=False)
    monkeypatch.setattr(pipe, "_get_table_columns", lambda *_: ["k", "d", "e"])
    cur.execute("ALTER TABLE pop.t_list ADD e jsonb NOT NULL; CREATE SCHEMA IF NOT EXISTS hidden; CREATE VIEW hidden.t_list AS "
                "SELECT k, DATE '2026-01-05' AS d, 'null'::jsonb AS e FROM public.answers")
    try:
        answers(cur, a=OK, b=DOWN)
        tick = pipe._build_seed_tick_sql("t_list", row_cnt=5)[-1]
        assert cur.execute(tick).fetchone()[:2] == (1, 1)
        assert cur.execute("SELECT k, e::text FROM pop.t_list").fetchall() == [("a", "null")]
        assert cur.execute(tick).fetchone()[:2] == (0, 0)
    finally:
        cur.execute("DROP VIEW hidden.t_list")
