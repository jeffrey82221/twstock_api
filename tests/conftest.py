"""Shared pytest fixtures for db/poc SQL view tests.

These fixtures back `tests/sql/test_sql_view_creation.py`, which verifies that
every `db/poc/*.sql` file used by `pipeline.Pipeline.create_views()` is
syntactically valid and can be turned into a working `CREATE VIEW ...`
statement.

There is no real Postgres server available in this test environment, so we
spin up a throw-away Postgres instance with the `pgserver` pip package (a
self-contained Postgres binary, no Docker/system install required) instead
of depending on `db/docker-compose.yaml`.

`pgserver`'s bundled Postgres does NOT ship the `http`, `pg_ivm`, or
`pg_cron` extensions that `db/setting.sql` normally installs -- those are
compiled C extensions that a pure `pip install` cannot provide. However,
`Pipeline.create_views()` only needs the `custom.*` helper functions and
schemas defined in `db/setting.sql` to *exist* so the views' queries can be
parsed/analyzed -- it never actually executes `http_get()` over the network
at `CREATE VIEW` time. So we apply a *sanitized* copy of `db/setting.sql`
that skips the three `CREATE EXTENSION` statements and the two `pg_cron`-backed
`public.job`/`public.job_run_details` views, and executes everything else
(schemas, `custom.*` functions, `mcp_reader` grants) verbatim. This keeps
the test setup in sync with `db/setting.sql` automatically -- if the
`custom.*` helper functions change, tests pick that up for free.

Each skip pattern below is paired with the number of times it is expected
to match. If `db/setting.sql` changes such that a pattern's match count no
longer agrees, `_sanitize_setting_sql` raises `AssertionError` rather than
silently skipping too much/little -- update `_SKIPPED_PATTERNS` when that
happens.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from typing import List, Tuple

import psycopg
import pgserver
import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTING_SQL_PATH = os.path.join(REPO_ROOT, "db", "setting.sql")

# (regex pattern, expected match count)
_SKIPPED_PATTERNS: List[Tuple[str, int]] = [
    (r"CREATE EXTENSION IF NOT EXISTS\s+http\s*;", 1),
    (r"CREATE EXTENSION IF NOT EXISTS\s+pg_ivm\s*;", 1),
    (r"CREATE EXTENSION IF NOT EXISTS\s+pg_cron\s*;", 1),
    (
        r"CREATE\s+or\s+REPLACE\s+VIEW\s+public\.(job_run_details|job)\b.*?"
        r"GRANT SELECT ON public\.\1 TO mcp_reader;",
        2,
    ),
]

_SKIP_REPLACEMENT = "-- [pytest pgserver mock] skipped: requires an extension unavailable in pgserver"


def _sanitize_setting_sql(sql: str) -> str:
    """Strip extension-dependent statements db/setting.sql needs that the
    pgserver mock cannot provide. Raises AssertionError if db/setting.sql
    has drifted from what this function expects to find/skip.
    """
    sanitized = sql
    for pattern, expected_count in _SKIPPED_PATTERNS:
        matches = re.findall(pattern, sanitized, flags=re.IGNORECASE | re.DOTALL)
        if len(matches) != expected_count:
            raise AssertionError(
                "db/setting.sql 的內容與測試假設的片段不符："
                f"pattern={pattern!r} 預期符合 {expected_count} 次，"
                f"實際符合 {len(matches)} 次。"
                "請更新 tests/conftest.py 的 _SKIPPED_PATTERNS 以反映 db/setting.sql 的最新內容。"
            )
        sanitized = re.sub(
            pattern, _SKIP_REPLACEMENT, sanitized, flags=re.IGNORECASE | re.DOTALL
        )
    return sanitized


@pytest.fixture(scope="session")
def pg_server():
    """Session-scoped throw-away Postgres instance backed by `pgserver`."""
    pgdata = tempfile.mkdtemp(prefix="twstock_pgserver_")
    server = pgserver.get_server(pgdata)
    try:
        yield server
    finally:
        server.cleanup()
        shutil.rmtree(pgdata, ignore_errors=True)


@pytest.fixture(scope="session")
def pg_dsn(pg_server) -> str:
    """DSN for an `app_db` database with the sanitized `db/setting.sql`
    already applied."""
    pg_server.psql("CREATE DATABASE app_db;")
    dsn = pg_server.get_uri(database="app_db")

    with open(SETTING_SQL_PATH, "r", encoding="utf-8") as f:
        setting_sql = _sanitize_setting_sql(f.read())

    conn = psycopg.connect(dsn, autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(setting_sql)
    finally:
        conn.close()
    return dsn


@pytest.fixture(scope="session")
def db_tool(pg_dsn):
    """A plain `pg_tool.PostgreSQLTool` instance wired to the pgserver-
    backed mock database, for tests that exercise `pg_tool.py` directly
    (e.g. `PostgreSQLTool.get_dependent_views`) rather than going through
    `pipeline.Pipeline`. Unlike the `pipeline` fixture, this does not need
    `_pg_tool_setup_noop()` -- `PostgreSQLTool()` construction never calls
    `.setup()` itself, only `Pipeline.__init__` does."""
    import pg_tool

    tool = pg_tool.PostgreSQLTool()
    tool._dsn = pg_dsn
    return tool


@pytest.fixture(scope="session")
def pipeline(pg_dsn):
    """A real `pipeline.Pipeline` instance wired to the pgserver-backed
    mock database instead of the hard-coded `localhost:5432` DSN."""
    import pipeline as pipeline_module

    p = pipeline_module.Pipeline(setup_db=False)
    p._db_tool._dsn = pg_dsn
    return p


def pytest_generate_tests(metafunc):
    """Dynamically parametrize any test requesting `sql_path` with every
    `db/poc/*.sql` file, in the same dependency (DAG) order
    `Pipeline.create_views()` uses -- so the test ID names the exact SQL
    file under test."""
    if "sql_path" not in metafunc.fixturenames:
        return

    import pipeline as pipeline_module

    ordered_paths = pipeline_module.Pipeline(setup_db=False).ordered_sql_paths

    metafunc.parametrize("sql_path", ordered_paths, ids=ordered_paths)


def _deselect_mopsov_views(config, items):
    if os.environ.get("RUN_MOPSOV_LIVE_TESTS") == "1":
        return
    live = [i for i in items if "/tests/live_sql/" in str(i.fspath).replace(os.sep, "/")
            and "sql_path" in getattr(getattr(i, "callspec", None), "params", {})]
    if not live:
        return

    import contextlib
    import io

    import pipeline as pipeline_module

    with contextlib.redirect_stdout(io.StringIO()):  # Pipeline() prints SQL; keep `--collect-only` output clean
        blocked = pipeline_module.Pipeline(setup_db=False).on_demand_views
    from tests.ci_groups import live_sql_group

    # The openfun views are on demand too, but read OpenFun, which allows it.
    drop = [i for i in live if i.callspec.params["sql_path"][: -len(".sql")] in blocked
            and live_sql_group(i.callspec.params["sql_path"]) != "openfun"]
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = [i for i in items if i not in drop]


_live_reports: list = []


def pytest_runtest_logreport(report):
    if "tests/live_sql/" in report.nodeid or "tests/upstream/" in report.nodeid:
        _live_reports.append(report)


def pytest_terminal_summary(terminalreporter, exitstatus):
    """Say which live tests were blocked, i.e. NOT VERIFIED (tests/upstream_block.py)."""
    from tests.upstream_block import publish

    group = os.environ.get("LIVE_SQL_GROUP") or os.environ.get("UPSTREAM_GROUP")
    publish(_live_reports, int(exitstatus), group, terminalreporter.write_line, os.environ)


def pytest_collection_modifyitems(config, items):
    """Keep only one CI group of the live suites when CI asks for it.

    CI runs tests/live_sql and tests/upstream as one job per group (matrix in
    `.github/workflows/test-all.yml`, rules in `tests/ci_groups.py`), so one slow
    upstream fails only its own job. `LIVE_SQL_GROUP` / `UPSTREAM_GROUP` unset means
    every test runs, as before.

    Views that read mopsov.twse.com.tw (`Pipeline.on_demand_views` except openfun's) are left out of
    tests/live_sql unless `RUN_MOPSOV_LIVE_TESTS=1`, which CI never sets: that site
    disallows automated access. Its parsers are covered offline in tests/source.
    """
    _deselect_mopsov_views(config, items)

    from tests.ci_groups import live_sql_group, upstream_group

    live_sql_wanted = os.environ.get("LIVE_SQL_GROUP")
    upstream_wanted = os.environ.get("UPSTREAM_GROUP")
    if not (live_sql_wanted or upstream_wanted):
        return
    keep, drop = [], []
    for item in items:
        path = str(item.fspath).replace(os.sep, "/")
        group, wanted = None, None
        if live_sql_wanted and "/tests/live_sql/" in path:
            callspec = getattr(item, "callspec", None)
            if callspec is not None and "sql_path" in callspec.params:
                group, wanted = live_sql_group(callspec.params["sql_path"]), live_sql_wanted
        elif upstream_wanted and "/tests/upstream/" in path:
            group, wanted = upstream_group(item.name), upstream_wanted
        (drop if group is not None and group != wanted else keep).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep
