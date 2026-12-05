"""I035: custom.http_get_content_logged keeps a durable record time per URL (job_control.fetch_record):
the first successful fetch, and a counter of later fetches whose content changed (upstream revisions)."""
from __future__ import annotations

import psycopg
import pytest

BASE = "http://fake-record.local/"


@pytest.fixture()
def conn(pg_dsn):
    setup = psycopg.connect(pg_dsn, autocommit=True)
    with setup.cursor() as cur:
        cur.execute("CREATE TABLE IF NOT EXISTS public.fake_body (url text PRIMARY KEY, status int, body text)")
        cur.execute("""
            CREATE OR REPLACE FUNCTION public.http_get(p_url text)
            RETURNS TABLE(status int, content text)
            LANGUAGE sql VOLATILE AS $$ SELECT f.status, f.body FROM public.fake_body f WHERE f.url = p_url $$;
        """)
        cur.execute("DELETE FROM job_control.fetch_record WHERE url LIKE %s", (BASE + "%",))
        cur.execute("DELETE FROM job_control.http_log WHERE url LIKE %s", (BASE + "%",))
        cur.execute("SELECT value FROM job_control.http_config WHERE key = 'cache_ttl_seconds'")
        old_ttl = cur.fetchone()[0]
        cur.execute("UPDATE job_control.http_config SET value = '0' WHERE key = 'cache_ttl_seconds'")   # every call is a real request
    c = psycopg.connect(pg_dsn, autocommit=True)
    try:
        yield c
    finally:
        c.close()
        with setup.cursor() as cur:
            cur.execute("DELETE FROM job_control.fetch_record WHERE url LIKE %s", (BASE + "%",))
            cur.execute("DELETE FROM job_control.http_log WHERE url LIKE %s", (BASE + "%",))
            cur.execute("UPDATE job_control.http_config SET value = %s WHERE key = 'cache_ttl_seconds'", (old_ttl,))
            cur.execute("DROP FUNCTION IF EXISTS public.http_get(text)")
            cur.execute("DROP TABLE IF EXISTS public.fake_body")
        setup.close()


def _set(conn, key, status, body):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO public.fake_body VALUES (%s, %s, %s) ON CONFLICT (url) DO UPDATE SET status = EXCLUDED.status, body = EXCLUDED.body",
                    (BASE + key, status, body))


def _fetch(conn, key):
    with conn.cursor() as cur:            # autocommit: each call is its own transaction (no memo carry-over)
        cur.execute("SELECT custom.http_get_content_logged(%s)", (BASE + key,))
        cur.execute("SELECT first_at, last_at, n_fetches, n_changes, first_hash, last_hash FROM job_control.fetch_record WHERE url = %s",
                    (BASE + key,))
        return cur.fetchone()


def test_first_fetch_is_kept_and_revisions_are_counted(conn):
    _set(conn, "rev", 200, '{"eps": 1.0}')
    first = _fetch(conn, "rev")
    assert first[2:4] == (1, 0) and first[4] == first[5]
    again = _fetch(conn, "rev")                               # same content
    assert again[0] == first[0] and again[2:4] == (2, 0)
    _set(conn, "rev", 200, '{"eps": 1.1}')                    # upstream restated
    revised = _fetch(conn, "rev")
    assert revised[0] == first[0] and revised[2:4] == (3, 1) and revised[4] != revised[5]


def test_failed_fetch_leaves_no_record(conn):
    _set(conn, "down", 503, "unavailable")
    assert _fetch(conn, "down") is None


def test_200_source_error_is_not_a_successful_fetch(conn):
    _set(conn, "wrapped-error", 200, '{"found": false, "source_errors": [{"status": 429}]}')
    assert _fetch(conn, "wrapped-error") is None
    with conn.cursor() as cur:
        cur.execute(
            "SELECT success FROM job_control.http_log WHERE url = %s ORDER BY started_at DESC LIMIT 1",
            (BASE + "wrapped-error",),
        )
        assert cur.fetchone() == (False,)
