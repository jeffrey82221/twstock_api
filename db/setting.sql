

CREATE EXTENSION IF NOT EXISTS http;

CREATE EXTENSION IF NOT EXISTS pg_ivm;

-- pg_cron must be created in the database pinned by cron.database_name in
-- postgresql.conf (see db/enable_pg_cron.sh). For this project that is
-- POSTGRES_DB (=app_db) as set in db/docker-compose.yaml.
CREATE EXTENSION IF NOT EXISTS pg_cron;

-- HTTP timeouts are set per DATABASE, not per session: http_set_curlopt()
-- only affects the session that runs this file, so every other connection
-- (pg_cron workers, pipeline probes, MCP) fell back to pgsql-http's 5s
-- default and turned slow-but-healthy API calls into NULLs. Keep this above
-- the API's 30s upstream timeout so it can return its handled timeout response.
-- Applies to sessions opened after this runs.
DO $$
BEGIN
    EXECUTE format('ALTER DATABASE %I SET http.timeout_msec = 45000', current_database());
    EXECUTE format('ALTER DATABASE %I SET http.curlopt_connecttimeout_ms = 15000', current_database());
END
$$;
SET http.timeout_msec = 45000;

SET work_mem = '1GB';

CREATE SCHEMA IF NOT EXISTS poc;

CREATE SCHEMA IF NOT EXISTS pop;

CREATE SCHEMA IF NOT EXISTS hidden;

-- Schema-scoped immutable helper functions (e.g. {schema}.http_get_content)
-- are now rendered from db/immutable_func.sql and installed by
-- pipeline.Pipeline.create_views() / create_mat_views() at runtime.
CREATE SCHEMA IF NOT EXISTS custom;
-- Immutable helper functions for schema {{ schema }}
-- This file is rendered as a Jinja template by pipeline.py; the
-- {{ schema }} placeholder is filled per-schema (e.g. poc, pop) and
-- executed before views / materialized views that reference these
-- functions are created.
--
-- Why wrap built-ins?
-- pg_ivm requires every expression in an incremental materialized view
-- to be IMMUTABLE. Several built-in date helpers are only STABLE
-- because their behavior depends on session GUCs (DateStyle, TimeZone):
--   - text::date              -> STABLE (DateStyle dependent)
--   - to_date(text, text)     -> STABLE (DateStyle dependent)
--   - date_trunc(text, ts)    -> STABLE (TimeZone dependent for ts)
-- We re-implement the equivalent operations using only IMMUTABLE
-- building blocks (make_date, substring, integer math) and mark the
-- wrapper IMMUTABLE so they can be safely used inside views and immvs.


-- Parse an ISO-8601 date string ('YYYY-MM-DD') into a date without
-- depending on DateStyle. Equivalent to:
--   text::date                 (when text matches 'YYYY-MM-DD')
--   to_date(text, 'YYYY-MM-DD')
-- but IMMUTABLE.
CREATE OR REPLACE FUNCTION custom.parse_iso_date(p_text text)
RETURNS date
LANGUAGE sql
IMMUTABLE
AS $$
  SELECT CASE
    WHEN p_text IS NULL OR length(p_text) < 10 THEN NULL
    ELSE make_date(
      substring(p_text FROM 1 FOR 4)::int,
      substring(p_text FROM 6 FOR 2)::int,
      substring(p_text FROM 9 FOR 2)::int
    )
  END
$$;

-- Truncate a date to the first day of its year. Equivalent to:
--   date_trunc('year', d)::date
-- but IMMUTABLE (extract(year from date) is IMMUTABLE; date_trunc on a
-- timestamp/timestamptz is only STABLE).
CREATE OR REPLACE FUNCTION custom.trunc_year(p_date date)
RETURNS date
LANGUAGE sql
IMMUTABLE
AS $$
  SELECT make_date(EXTRACT(YEAR FROM p_date)::int, 1, 1)
$$;

-- Last day of the month containing p_date. Equivalent to:
--   (p_date + INTERVAL '1 month' - INTERVAL '1 day')::date
-- but expressed with IMMUTABLE building blocks only (make_date + date - int),
-- so non-_list poc SQL can use it without a ::DATE cast (db/poc rule 1 / 3).
CREATE OR REPLACE FUNCTION custom.month_end(p_date date)
RETURNS date
LANGUAGE sql
IMMUTABLE
AS $$
  SELECT CASE
    WHEN EXTRACT(MONTH FROM p_date)::int = 12
      THEN make_date(EXTRACT(YEAR FROM p_date)::int + 1, 1, 1)
    ELSE make_date(EXTRACT(YEAR FROM p_date)::int, EXTRACT(MONTH FROM p_date)::int + 1, 1)
  END - 1
$$;

-- Point-in-time publication deadlines (verify_questions README §13, I032). Same rules as
-- app/pit.py; IMMUTABLE so normalized (non-_list) views can expose an available_date column.
-- Monthly revenue / product revenue for the month containing p_month: the 10th of the next month.
CREATE OR REPLACE FUNCTION custom.revenue_available_date(p_month date)
RETURNS date
LANGUAGE sql
IMMUTABLE
AS $$
  SELECT custom.month_end(p_month) + 10
$$;

-- Annual report (and the annual financial-analysis ratios) for fiscal year p_year: March 31 of the next year.
CREATE OR REPLACE FUNCTION custom.annual_report_available_date(p_year integer)
RETURNS date
LANGUAGE sql
IMMUTABLE
AS $$
  SELECT make_date(p_year + 1, 3, 31)
$$;

-- Format a date as 'YYYY-MM-DD' text without depending on DateStyle.
-- Replaces implicit date->text conversion ('foo' || date_value), which
-- relies on date_out() (STABLE) and changes output under non-ISO
-- DateStyle settings.
CREATE OR REPLACE FUNCTION custom.date_to_iso(p_date date)
RETURNS text
LANGUAGE sql
IMMUTABLE
AS $$
  SELECT lpad(EXTRACT(YEAR FROM p_date)::int::text, 4, '0') || '-' ||
         lpad(EXTRACT(MONTH FROM p_date)::int::text, 2, '0') || '-' ||
         lpad(EXTRACT(DAY FROM p_date)::int::text, 2, '0')
$$;

-- ============================================================
-- job_control: throttling + audit log for HTTP fetches
-- ============================================================
--
-- custom.http_get_content stays IMMUTABLE (callable from IVM
-- materialized views). For paths that need rate-limiting and an audit
-- trail, use custom.http_get_content_logged (VOLATILE).
--
-- Tables live in their own schema so DROP SCHEMA poc/pop CASCADE in
-- pipeline.py does not wipe them.

CREATE SCHEMA IF NOT EXISTS job_control;

-- Per-key configuration. Currently only 'fetch_sleep_ms' is consumed by
-- http_get_content_logged but the table is structured to hold future
-- throttling knobs without schema changes.
CREATE TABLE IF NOT EXISTS job_control.http_config (
    key   text PRIMARY KEY,
    value text NOT NULL
);

INSERT INTO job_control.http_config (key, value)
VALUES ('fetch_sleep_ms', '1')
ON CONFLICT (key) DO UPDATE
SET key = EXCLUDED.key,
    value = EXCLUDED.value;

-- Append-only audit log. One row per http_get_content_logged call.
CREATE TABLE IF NOT EXISTS job_control.http_log (
    id            bigserial PRIMARY KEY,
    url           text        NOT NULL,
    started_at    timestamptz NOT NULL,
    finished_at   timestamptz NOT NULL,
    success       boolean     NOT NULL,
    status_code   int,            -- NULL when the call raised before getting a response (e.g. timeout)
    error_message text            -- NULL on success; SQLSTATE + message on failure
);

CREATE INDEX IF NOT EXISTS http_log_started_at_idx
    ON job_control.http_log (started_at);

-- Record time per URL (verify_questions I035, README §13.2): when this system FIRST got a
-- usable response for the URL, and whether later fetches returned different content.
--   * first_at   = record time of the version frozen into pop (seed rows are insert-only);
--                  pit_audit.py K3 compares it with the URL's as_of to tell "snapshot taken
--                  around publication" from "backfilled years later" (may contain revisions).
--   * n_changes  = later fetches whose JSON differed from the previous one: an upstream
--                  revision (restated financials, corrected revenue) or a volatile field.
-- Written only on real requests (not cache / pin hits). Never deleted by IMMV rebuilds.
-- first_hash is NULL for rows backfilled from http_log (no body was kept there).
CREATE TABLE IF NOT EXISTS job_control.fetch_record (
    url        text PRIMARY KEY,
    first_at   timestamptz NOT NULL,
    first_hash text,
    last_at    timestamptz NOT NULL,
    last_hash  text,
    n_fetches  int NOT NULL DEFAULT 1,
    n_changes  int NOT NULL DEFAULT 0
);

-- One-time backfill from the audit log (idempotent): earliest successful request per URL.
INSERT INTO job_control.fetch_record (url, first_at, last_at, n_fetches)
SELECT url, min(started_at), max(started_at), count(*)
FROM job_control.http_log WHERE success
GROUP BY url
ON CONFLICT (url) DO NOTHING;

-- Response cache keyed by URL.
--
-- Why: pg_ivm inlines the IMMUTABLE http_get_content() into every
-- expression that reads its result, so one row of a parsed view used to
-- fire the same request once per column (22x for market_valuation_summary,
-- 55x in the sbl_history plan), and every IMMV built on the same seed
-- table re-fetched the same URL. pg_ivm rejects IMMVs defined on other
-- IMMVs, so the duplication cannot be removed in SQL; the cache makes the
-- repeats free instead. NOTE: this table only dedupes ACROSS transactions —
-- inside one IVM maintenance pass its new rows are invisible (fixed
-- snapshot), so in-transaction repeats are handled by the transaction-local
-- memo in custom.http_get_content_logged (step 0).
--
-- 2xx and 4xx responses are cached (4xx here means "no data for this
-- date/stock", which is stable); 5xx and transport errors are not, so they
-- are retried on the next tick.
CREATE UNLOGGED TABLE IF NOT EXISTS job_control.http_cache (
    url         text PRIMARY KEY,
    status_code int         NOT NULL,
    content     jsonb,
    fetched_at  timestamptz NOT NULL
);

INSERT INTO job_control.http_config (key, value)
VALUES ('cache_ttl_seconds', '3600')
ON CONFLICT (key) DO NOTHING;

-- VOLATILE worker behind custom.http_get_content, with:
--   1. URL cache (job_control.http_cache, TTL http_config['cache_ttl_seconds'])
--   2. Configurable pre-call sleep (http_config['fetch_sleep_ms']), only on
--      cache misses
--   3. Audit row in job_control.http_log for every real request
--
-- It runs inside pg_ivm maintenance (through the IMMUTABLE wrapper), so it
-- must NOT use an EXCEPTION block: catching an error rolls back a
-- subtransaction, which corrupts pg_ivm's delta tuplestore ("invalid
-- tuplestore state") and can segfault the backend. A transport error
-- (timeout, connection refused) therefore propagates and aborts the
-- statement cleanly; it shows up in cron.job_run_details and the row is
-- retried on the next run.
--
-- Transaction-local memo (step 0): pg_ivm evaluates the maintenance query
-- under a fixed snapshot, so rows this function INSERTs into
-- job_control.http_cache are NOT visible to later calls in the same IVM
-- maintenance pass. Measured on 2026-11-23: one company_list tick fetched
-- the same /business-items URL 140+ times within ~20 s. The memo keeps each
-- response in a transaction-local custom GUC (set_config(..., is_local =>
-- true)), which is not subject to MVCC visibility and vanishes at
-- COMMIT/ROLLBACK; job_control.http_cache still covers repeats across
-- transactions. Encoding: 'j:<json>' = 2xx JSON, 'n:' = no usable body
-- (4xx / 5xx / non-JSON). A 5xx is memoised only for the rest of the
-- current transaction, so the next tick still retries it.
CREATE OR REPLACE FUNCTION custom.http_get_content_logged(p_url text)
RETURNS jsonb
LANGUAGE plpgsql
VOLATILE
AS $$
DECLARE
    v_sleep_ms    int;
    v_ttl_s       int;
    v_started_at  timestamptz;
    v_status      int;
    v_content     text;
    v_cached      job_control.http_cache%ROWTYPE;
    v_json        jsonb;
    v_success     boolean := false;
    v_memo_key    text := 'twstock_http.u' || md5(p_url);
    v_memo        text;
BEGIN
    -- 0. Transaction-local memo (see header comment). An unset placeholder
    --    reads as NULL, and as '' once it has been reset at transaction end.
    v_memo := current_setting(v_memo_key, true);
    IF v_memo IS NOT NULL AND v_memo <> '' THEN
        RETURN CASE WHEN left(v_memo, 2) = 'j:' THEN substr(v_memo, 3)::jsonb END;
    END IF;

    -- 1. Cache lookup. Non-numeric config values fall back to defaults
    --    without raising (no EXCEPTION blocks allowed here, see above).
    SELECT CASE WHEN value ~ '^\d+$' THEN value::int ELSE 3600 END
      INTO v_ttl_s
      FROM job_control.http_config WHERE key = 'cache_ttl_seconds';
    v_ttl_s := COALESCE(v_ttl_s, 3600);

    IF v_ttl_s > 0 THEN
        SELECT * INTO v_cached FROM job_control.http_cache
         WHERE url = p_url
           AND fetched_at > LEAST(clock_timestamp() - make_interval(secs => v_ttl_s),
                                  -- a rebuild reads what it fetched first, however long ago that was
                                  NULLIF(current_setting('twstock_http.cache_since', true), '')::timestamptz);
        IF FOUND THEN
            v_json := CASE WHEN v_cached.status_code BETWEEN 200 AND 299
                           THEN v_cached.content END;
            PERFORM set_config(v_memo_key,
                               CASE WHEN v_json IS NULL THEN 'n:' ELSE 'j:' || v_json::text END,
                               true);
            RETURN v_json;
        END IF;
    END IF;

    -- 2. Throttle real requests only.
    SELECT CASE WHEN value ~ '^\d+$' THEN value::int ELSE 0 END
      INTO v_sleep_ms
      FROM job_control.http_config WHERE key = 'fetch_sleep_ms';
    IF COALESCE(v_sleep_ms, 0) > 0 THEN
        PERFORM pg_sleep(v_sleep_ms / 1000.0);
    END IF;

    -- 3. Fetch. Transport errors propagate (see header comment).
    v_started_at := clock_timestamp();
    SELECT status, content INTO v_status, v_content FROM http_get(p_url);

    IF v_status BETWEEN 200 AND 299 AND pg_input_is_valid(v_content, 'jsonb') THEN
        v_json := v_content::jsonb;
    END IF;

    -- 3a. Inside custom.insert_seed a failure must not become data: raise, and that one row is rolled back.
    --     An answer that is only partly there (source_errors, yet found) is let in on the last attempts.
    IF current_setting('twstock_http.strict', true) = 'on' THEN
        IF v_status >= 500 OR (v_status BETWEEN 200 AND 299 AND v_json IS NULL) THEN
            RAISE EXCEPTION 'upstream failed: HTTP %', v_status
                USING ERRCODE = 'TW001', DETAIL = p_url, HINT = v_status::text;
        ELSIF (CASE WHEN jsonb_typeof(v_json -> 'source_errors') = 'array'
                    THEN jsonb_array_length(v_json -> 'source_errors') > 0 ELSE false END)
              AND (COALESCE(current_setting('twstock_http.accept_partial', true), '') <> 'on'
                   OR v_json -> 'found' = 'false'::jsonb) THEN
            RAISE EXCEPTION 'upstream failed: %', left((v_json -> 'source_errors')::text, 500)
                USING ERRCODE = 'TW001', DETAIL = p_url, HINT = v_status::text;
        END IF;
    END IF;

    v_success := v_json IS NOT NULL
        AND NOT (CASE WHEN jsonb_typeof(v_json -> 'source_errors') = 'array'
                      THEN jsonb_array_length(v_json -> 'source_errors') > 0
                      ELSE false END);

    INSERT INTO job_control.http_log
        (url, started_at, finished_at, success, status_code, error_message)
    VALUES
        (p_url, v_started_at, clock_timestamp(),
         v_success, v_status,
         CASE WHEN v_status BETWEEN 200 AND 299 AND v_json IS NULL
              THEN 'response body is not valid JSON' END);

    -- 3b. Record time (I035): first successful fetch per URL + revision counter.
    IF v_success THEN
        INSERT INTO job_control.fetch_record (url, first_at, first_hash, last_at, last_hash)
        VALUES (p_url, v_started_at, md5(v_json::text), v_started_at, md5(v_json::text))
        ON CONFLICT (url) DO UPDATE
           SET last_at   = EXCLUDED.last_at,
               n_fetches = job_control.fetch_record.n_fetches + 1,
               n_changes = job_control.fetch_record.n_changes
                           + CASE WHEN job_control.fetch_record.last_hash IS DISTINCT FROM EXCLUDED.last_hash
                                   AND job_control.fetch_record.last_hash IS NOT NULL THEN 1 ELSE 0 END,
               first_hash = COALESCE(job_control.fetch_record.first_hash, EXCLUDED.first_hash),
               last_hash = EXCLUDED.last_hash;
    END IF;

    -- 4. Cache 2xx (valid JSON) and 4xx; skip 5xx so it is retried.
    --    Also skip 2xx bodies that report upstream failures (non-empty
    --    "source_errors", e.g. FinMind 402 "Requests reach the upper limit"
    --    wrapped as found=false): caching them would hand the failure to
    --    every retry within the TTL.
    --    CASE (not AND) so that a missing key / 4xx (v_json NULL) yields
    --    false instead of NULL -- NOT NULL would skip caching every response
    --    without "source_errors" -- and jsonb_array_length never sees a
    --    non-array (no EXCEPTION block may catch that error here).
    IF v_ttl_s > 0
       AND (v_success OR v_status BETWEEN 400 AND 499) THEN
        INSERT INTO job_control.http_cache (url, status_code, content, fetched_at)
        VALUES (p_url, v_status, v_json, clock_timestamp())
        ON CONFLICT (url) DO UPDATE
           SET status_code = EXCLUDED.status_code,
               content     = EXCLUDED.content,
               fetched_at  = EXCLUDED.fetched_at;
    END IF;

    PERFORM set_config(v_memo_key,
                       CASE WHEN v_json IS NULL THEN 'n:' ELSE 'j:' || v_json::text END,
                       true);
    RETURN v_json;
END;
$$;

-- HTTP fetch helper -- already used by raw_* views.
CREATE OR REPLACE FUNCTION custom.http_get_content(p_url text)
RETURNS jsonb
LANGUAGE sql
IMMUTABLE
AS $$
  SELECT custom.http_get_content_logged(p_url)
$$;


-- Read one URL into the cache (its own transaction per call). NULL when the answer is there, else what went wrong.
-- Pipeline.update_mat_views does this for every row before it replaces an IMMV (I072).
CREATE OR REPLACE FUNCTION custom.prefetch(p_url text, p_accept_partial boolean DEFAULT false)
RETURNS text
LANGUAGE plpgsql
VOLATILE
AS $$
DECLARE
    v_json   jsonb;
    v_state  text;
    v_error  text;
    v_status text;
BEGIN
    PERFORM set_config('twstock_http.strict', 'on', true);
    PERFORM set_config('twstock_http.accept_partial', CASE WHEN p_accept_partial THEN 'on' ELSE 'off' END, true);
    v_json := custom.http_get_content_logged(p_url);
    IF p_accept_partial AND v_json ? 'source_errors' THEN      -- http_get_content_logged never caches these
        INSERT INTO job_control.http_cache (url, status_code, content, fetched_at)
        VALUES (p_url, 200, v_json, clock_timestamp())
        ON CONFLICT (url) DO UPDATE SET status_code = 200, content = EXCLUDED.content, fetched_at = EXCLUDED.fetched_at;
    END IF;
    RETURN NULL;
EXCEPTION WHEN OTHERS THEN
    GET STACKED DIAGNOSTICS v_state = RETURNED_SQLSTATE, v_error = MESSAGE_TEXT, v_status = PG_EXCEPTION_HINT;
    IF v_error ~* '(failed to|could ?n.t|could not) (connect|resolve)' THEN      -- the API is not running
        RAISE;
    END IF;
    IF v_state = 'TW001' THEN
        INSERT INTO job_control.http_log (url, started_at, finished_at, success, status_code, error_message)
        VALUES (p_url, clock_timestamp(), clock_timestamp(), false, v_status::int, left(v_error, 1000));
    END IF;
    RETURN v_error;
END;
$$;

-- ============================================================
-- Filling a seed table: a row goes in with all its data, or not at all
-- ============================================================
--
-- A pop IMMV row is computed once, when its seed row is inserted. If the API answered 5xx at that moment, NULL used to be
-- stored for good: the seed row existed, so nothing asked again. custom.insert_seed inserts row by row, each in its own
-- subtransaction. A failure takes back that seed row with everything computed from it, is written down in
-- job_control.seed_failure, and the row is picked again after next_retry_at. "No data" (4xx) is an answer, not a failure.
-- (The rule against EXCEPTION blocks above is about code that runs INSIDE pg_ivm maintenance; this block is around the
-- whole INSERT statement, which pg_ivm rolls back cleanly.)
CREATE TABLE IF NOT EXISTS job_control.seed_failure (
    seed            text        NOT NULL,
    key             jsonb       NOT NULL,          -- the seed row
    attempts        int         NOT NULL,
    first_failed_at timestamptz NOT NULL,
    last_failed_at  timestamptz NOT NULL,
    next_retry_at   timestamptz NOT NULL,          -- 10 min, 40 min, 160 min, ... at most a day after the last attempt
    error           text        NOT NULL,
    url             text,                          -- the request that failed, when the failure was an answer
    PRIMARY KEY (seed, key)
);

-- One line per call that inserted or failed anything: what the monitoring counts.
CREATE TABLE IF NOT EXISTS job_control.seed_tick (
    seed     text        NOT NULL,
    at       timestamptz NOT NULL,
    inserted int         NOT NULL,
    failed   int         NOT NULL
);
CREATE INDEX IF NOT EXISTS seed_tick_seed_at_idx ON job_control.seed_tick (seed, at);

-- p_pick: the SELECT that chooses the rows (Pipeline._build_seed_tick_sql). Stops after 3 failures in a row (an upstream
-- that is down or out of quota is not asked for every row), and at once when the API itself does not answer.
CREATE OR REPLACE FUNCTION custom.insert_seed(p_seed text, p_pick text)
RETURNS TABLE (inserted int, failed int, last_error text)
LANGUAGE plpgsql
VOLATILE
AS $$
DECLARE
    v_rows     text[];        -- the picked rows as text: jsonb would turn a stored JSON null into SQL NULL
    v_keys     jsonb[];
    v_key      jsonb;
    v_attempts int;
    v_in_a_row int := 0;
    v_url      text;
    v_status   text;
    v_state    text;
BEGIN
    inserted := 0; failed := 0;
    EXECUTE format('SELECT array_agg(q::text), array_agg(to_jsonb(q)) FROM (%s) q', p_pick) INTO v_rows, v_keys;
    PERFORM set_config('twstock_http.strict', 'on', true);
    FOR i IN 1 .. COALESCE(cardinality(v_rows), 0) LOOP
        v_key := v_keys[i];
        SELECT f.attempts INTO v_attempts FROM job_control.seed_failure f WHERE f.seed = p_seed AND f.key = v_key;
        v_attempts := COALESCE(v_attempts, 0);
        PERFORM set_config('twstock_http.accept_partial', CASE WHEN v_attempts >= 4 THEN 'on' ELSE 'off' END, true);
        BEGIN
            EXECUTE format('INSERT INTO pop.%I SELECT ($1::pop.%I).*', p_seed, p_seed) USING v_rows[i];
            inserted := inserted + 1;
            v_in_a_row := 0;
            IF v_attempts > 0 THEN
                DELETE FROM job_control.seed_failure f WHERE f.seed = p_seed AND f.key = v_key;
            END IF;
        EXCEPTION WHEN OTHERS THEN
            GET STACKED DIAGNOSTICS v_state = RETURNED_SQLSTATE, last_error = MESSAGE_TEXT,
                                    v_url = PG_EXCEPTION_DETAIL, v_status = PG_EXCEPTION_HINT;
            IF last_error ~* '(failed to|could ?n.t|could not) (connect|resolve)' THEN      -- the API is not running
                IF inserted + failed = 0 THEN
                    RAISE;
                END IF;
                EXIT;
            END IF;
            failed := failed + 1;
            v_in_a_row := v_in_a_row + 1;
            INSERT INTO job_control.seed_failure AS f
                   (seed, key, attempts, first_failed_at, last_failed_at, next_retry_at, error, url)
            VALUES (p_seed, v_key, 1, clock_timestamp(), clock_timestamp(), clock_timestamp() + interval '10 minutes',
                    left(last_error, 1000), CASE WHEN v_state = 'TW001' THEN v_url END)
            ON CONFLICT (seed, key) DO UPDATE
               SET attempts = f.attempts + 1, last_failed_at = EXCLUDED.last_failed_at, error = EXCLUDED.error, url = EXCLUDED.url,
                   next_retry_at = EXCLUDED.last_failed_at
                                   + LEAST(interval '10 minutes' * (4 ^ LEAST(f.attempts, 6)), interval '1 day');
            IF v_state = 'TW001' THEN      -- the line http_get_content_logged wrote was rolled back with the row
                INSERT INTO job_control.http_log (url, started_at, finished_at, success, status_code, error_message)
                VALUES (v_url, clock_timestamp(), clock_timestamp(), false, v_status::int, left(last_error, 1000));
            END IF;
            EXIT WHEN v_in_a_row >= 3;
        END;
    END LOOP;
    PERFORM set_config('twstock_http.strict', 'off', true);
    IF inserted + failed > 0 THEN
        INSERT INTO job_control.seed_tick VALUES (p_seed, clock_timestamp(), inserted, failed);
    END IF;
    RETURN NEXT;
END;
$$;


CREATE OR REPLACE FUNCTION custom.jsonb_array_elements(data jsonb)
RETURNS SETOF jsonb 
LANGUAGE sql 
IMMUTABLE 
PARALLEL SAFE AS 
$$
    SELECT jsonb_array_elements(data);
$$;


-- MCP Service Setup
DO $$
BEGIN
    CREATE ROLE mcp_reader WITH LOGIN PASSWORD 'password@MCP';
EXCEPTION
    WHEN duplicate_object THEN
        RAISE NOTICE 'Role "mcp_reader" already exists, skipping.';
END
$$;

GRANT CONNECT ON DATABASE app_db TO mcp_reader;
GRANT USAGE ON SCHEMA public TO mcp_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO mcp_reader;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
GRANT SELECT ON TABLES TO mcp_reader;

GRANT USAGE ON SCHEMA pop TO mcp_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA pop TO mcp_reader;

ALTER DEFAULT PRIVILEGES IN SCHEMA pop
GRANT SELECT ON TABLES TO mcp_reader;

GRANT USAGE ON SCHEMA poc TO mcp_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA poc TO mcp_reader;

ALTER DEFAULT PRIVILEGES IN SCHEMA poc
GRANT SELECT ON TABLES TO mcp_reader;


-- 1. Allow the user to see and access objects inside the schema
GRANT USAGE ON SCHEMA custom TO mcp_reader;

GRANT EXECUTE ON ALL ROUTINES IN SCHEMA custom TO mcp_reader;

ALTER DEFAULT PRIVILEGES IN SCHEMA custom 
GRANT EXECUTE ON ROUTINES TO mcp_reader;

-- 以 postgres/admin 身份執行
CREATE or REPLACE VIEW public.job_run_details
  WITH (security_barrier = false)
AS
SELECT * FROM cron.job_run_details;

ALTER VIEW public.job_run_details OWNER TO postgres;

GRANT SELECT ON public.job_run_details TO mcp_reader;

-- 以 postgres/admin 身份執行
CREATE or REPLACE VIEW public.job
  WITH (security_barrier = false)
AS
SELECT * FROM cron.job;

ALTER VIEW public.job OWNER TO postgres;

GRANT SELECT ON public.job TO mcp_reader;