"""Verify every `db/poc/*.sql` file can be turned into a working
`CREATE VIEW` statement -- the same check `pipeline.Pipeline.create_views()`
performs when it (re)builds the whole `poc` schema.

Unlike `Pipeline.create_views()`, which executes all views in one loop and
stops at the first exception, this test creates one view per test case (in
the same dependency/DAG order) so a broken SQL file is pinpointed by its own
test ID and the exact failing SQL/DB error, instead of only surfacing the
first failure and hiding the rest.

See `tests/conftest.py` for how the mock Postgres database (via the
`pgserver` pip package) is set up, and why `db/setting.sql` is applied in a
sanitized form.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def poc_schema(pipeline):
    """Reset the `poc` schema once per test module. Individual
    `test_view_can_be_created` cases then build up the schema in
    dependency order, mirroring `Pipeline.create_views()` but issuing one
    `CREATE VIEW` per test."""
    pipeline._db_tool.execute_query("DROP SCHEMA IF EXISTS poc CASCADE;")
    pipeline._db_tool.execute_query("CREATE SCHEMA poc;")
    return pipeline



def test_create_view_all(poc_schema):
    """`db/poc/{sql_path}` must produce a valid `CREATE VIEW` statement.

    Views are created in the same dependency order `Pipeline.create_views()`
    uses. If an upstream view already failed in an earlier test case, a
    downstream view referencing it will fail too (e.g. "relation ... does
    not exist") -- when several consecutive test IDs fail, check the first
    one for the actual root cause.
    """
    poc_schema.create_views()
    

def test_view_can_be_created(poc_schema, sql_path):
    """`db/poc/{sql_path}` must produce a valid `CREATE VIEW` statement.

    Views are created in the same dependency order `Pipeline.create_views()`
    uses. If an upstream view already failed in an earlier test case, a
    downstream view referencing it will fail too (e.g. "relation ... does
    not exist") -- when several consecutive test IDs fail, check the first
    one for the actual root cause.
    """
    create_sql = poc_schema.view_create_sqls[sql_path]
    try:
        poc_schema._db_tool.execute_query(create_sql)
    except Exception as exc:  # noqa: BLE001 - surface exact SQL + DB error per file
        pytest.fail(
            f"db/poc/{sql_path} 無法建立 view：{type(exc).__name__}: {exc}\n\n"
            f"執行的 SQL：\n{create_sql}",
            pytrace=False,
        )


def test_sbl_history_drops_records_from_overlapping_window(pipeline):
    """Regular monthly samples and a final pre-delisting sample must not overlap."""
    schema = "test_sbl_history_overlap"
    pipeline._db_tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    pipeline._db_tool.execute_query(f"CREATE SCHEMA {schema};")

    def resp(as_of: str, completions: list[str]) -> str:
        records = ",".join(
            '{"transaction_date": "2025-03-27", "transaction_type": "議借", "quantity_lots": 432, '
            f'"fee_rate_pct": 0.35, "completion_close_price": 100, "completion_date": "{c}", "lending_days": 1}}'
            for c in completions
        )
        return f'{{"stock_id": "2317", "as_of": "{as_of}", "data_date": "{completions[-1]}", "records": [{records}]}}'

    try:
        pipeline._db_tool.execute_query(
            f"CREATE TABLE {schema}.raw_sbl_history (stk_code TEXT, as_of DATE, sbl_history JSONB);"
        )
        # A regular sample and the final pre-delisting sample share the April 5 boundary.
        pipeline._db_tool.execute_query(
            f"INSERT INTO {schema}.raw_sbl_history VALUES "
            f"('2317', DATE '2025-04-05', '{resp('2025-04-05', ['2025-03-06', '2025-04-05'])}'), "
            f"('2317', DATE '2025-04-29', '{resp('2025-04-29', ['2025-04-05', '2025-04-06', '2025-04-29'])}');"
        )
        pipeline._db_tool.execute_query(
            pipeline._get_view_create_sql(schema, "sbl_history.sql", target_schema=schema)
        )
        rows = pipeline._db_tool.fetch_all(
            f"SELECT as_of, completion_date FROM {schema}.sbl_history ORDER BY as_of, completion_date;"
        )
        assert [(a.isoformat(), c.isoformat()) for a, c in rows] == [
            ("2025-04-05", "2025-03-06"),
            ("2025-04-05", "2025-04-05"),
            ("2025-04-29", "2025-04-06"),
            ("2025-04-29", "2025-04-29"),
        ]
    finally:
        pipeline._db_tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


def test_sbl_history_filter_is_immutable_for_pg_ivm(pipeline):
    """pop.sbl_history 是 pg_ivm 的 IMMV：WHERE 裡只能有 IMMUTABLE 運算。`date_trunc('month', <date>)`
    會把 DATE 隱式轉成 timestamptz、選到 STABLE overload，pg_ivm 建 IMMV 時會拒絕。測試用的 Postgres 沒有
    pg_ivm，改用同一個 contain_mutable_functions 檢查的索引運算式：把 view 的 WHERE 原樣建成索引。"""
    schema = "test_sbl_history_immutable"
    sql = pipeline._get_matview_select_sqls(schema, "sbl_history.sql")
    where = sql.rsplit("\nWHERE ", 1)[1]
    pipeline._db_tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    pipeline._db_tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        pipeline._db_tool.execute_query(f"CREATE TABLE {schema}.t (as_of DATE, record JSONB);")
        pipeline._db_tool.execute_query(f"CREATE INDEX ON {schema}.t (({where}));")
    finally:
        pipeline._db_tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


def test_sbl_history_monthly_list_adds_final_delisted_sample(pipeline):
    schema = "test_sbl_history_final_sample"
    pipeline._db_tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    pipeline._db_tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        pipeline._db_tool.execute_query(
            f"CREATE TABLE {schema}.company_basic_info_list "
            "(stk_code TEXT, listing_date DATE);"
        )
        pipeline._db_tool.execute_query(
            f"CREATE TABLE {schema}.delisted_company_list (stk_code TEXT, delisting_date DATE);"
        )
        pipeline._db_tool.execute_query(
            f"INSERT INTO {schema}.delisted_company_list "
            "VALUES ('2325', DATE '2018-04-30');"
        )
        pipeline._db_tool.execute_query(
            pipeline._get_view_create_sql(
                schema, "sbl_history_monthly_list.sql", target_schema=schema,
            )
        )
        rows = pipeline._db_tool.fetch_all(
            f"SELECT month_start_date FROM {schema}.sbl_history_monthly_list "
            "WHERE stk_code = '2325' ORDER BY month_start_date DESC LIMIT 2;"
        )
        assert [row[0].isoformat() for row in rows] == ["2018-04-29", "2018-04-05"]
    finally:
        pipeline._db_tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


def test_foreign_ownership_monthly_samples_respect_supported_date(pipeline):
    schema = "test_foreign_ownership_monthly_list"
    pipeline._db_tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    pipeline._db_tool.execute_query(f"CREATE SCHEMA {schema};")

    try:
        pipeline._db_tool.execute_query(
            f"CREATE TABLE {schema}.company_basic_info_list "
            "(stk_code TEXT, listing_date DATE, market TEXT);"
        )
        pipeline._db_tool.execute_query(
            f"INSERT INTO {schema}.company_basic_info_list "
            "VALUES ('TEST', DATE '2000-01-01', '上市'), ('OTC', DATE '2000-01-01', '上櫃');"
        )
        # I034: delisted companies get 2017-05-05 .. the month before delisting; delisted before 2017-05 → none
        pipeline._db_tool.execute_query(
            f"CREATE TABLE {schema}.delisted_company_list (stk_code TEXT, company_name TEXT, market TEXT, delisting_date DATE);"
        )
        pipeline._db_tool.execute_query(
            f"INSERT INTO {schema}.delisted_company_list VALUES "
            "('DEL', '矽品', '上市', DATE '2018-04-30'), ('OLD', '國豐', '上市', DATE '2001-01-20');"
        )
        pipeline._db_tool.execute_query(
            pipeline._get_view_create_sql(
                schema,
                "foreign_ownership_monthly_list.sql",
                target_schema=schema,
            )
        )

        samples = pipeline._db_tool.fetch_all(
            f"SELECT month_start_date FROM {schema}.foreign_ownership_monthly_list "
            "WHERE stk_code = 'TEST' ORDER BY month_start_date LIMIT 2;"
        )

        assert [row[0].isoformat() for row in samples] == [
            "2004-02-11",
            "2004-03-05",
        ]
        # I006: OTC stocks use TPEx qfii, which starts 2007-05-02
        otc = pipeline._db_tool.fetch_all(
            f"SELECT min(month_start_date) FROM {schema}.foreign_ownership_monthly_list WHERE stk_code = 'OTC';"
        )
        assert otc[0][0].isoformat() == "2007-05-05"
        delisted = pipeline._db_tool.fetch_all(
            f"SELECT stk_code, min(month_start_date), max(month_start_date), count(*) FROM {schema}.foreign_ownership_monthly_list "
            "WHERE stk_code IN ('DEL', 'OLD') GROUP BY 1;"
        )
        assert [(r[0], r[1].isoformat(), r[2].isoformat(), r[3]) for r in delisted] == [("DEL", "2017-05-05", "2018-04-05", 12)]
    finally:
        pipeline._db_tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


def test_ohlcv_monthly_list_excludes_current_month_and_day_list_covers_it(pipeline):
    """I021: the month row of an unfinished month froze the day it was inserted. The monthly seed must
    stop at last month; the current month comes from ohlcv_current_day_list (weekdays from the earlier of
    the 1st and 7 days ago, up to yesterday)."""
    from datetime import date, timedelta

    schema = "test_ohlcv_current_month"
    pipeline._db_tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    pipeline._db_tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        pipeline._db_tool.execute_query(
            f"CREATE TABLE {schema}.company_basic_info_list (stk_code TEXT, listing_date DATE, market TEXT);"
        )
        pipeline._db_tool.execute_query(
            f"INSERT INTO {schema}.company_basic_info_list VALUES "
            "('TEST', DATE '2020-01-15', '上市'), ('DUAL', DATE '2010-03-15', '上市');"
        )
        pipeline._db_tool.execute_query(
            f"CREATE TABLE {schema}.delisted_company_list (stk_code TEXT, company_name TEXT, market TEXT, delisting_date DATE);"
        )
        pipeline._db_tool.execute_query(
            f"INSERT INTO {schema}.delisted_company_list VALUES "
            "('DEL', '矽品', '上市', DATE '2018-04-30'), "
            "('DUAL', '重複公司', '上市', DATE '2020-12-31');"
        )
        for sql_file in ("ohlcv_monthly_list.sql", "ohlcv_current_day_list.sql"):
            pipeline._db_tool.execute_query(pipeline._get_view_create_sql(schema, sql_file, target_schema=schema))

        today = pipeline._db_tool.fetch_all("SELECT CURRENT_DATE;")[0][0]
        first_of_month = today.replace(day=1)
        last_month = (first_of_month - timedelta(days=1)).replace(day=1)
        months = pipeline._db_tool.fetch_all(
            f"SELECT min(month_start_date), max(month_start_date) FROM {schema}.ohlcv_monthly_list WHERE stk_code = 'TEST';"
        )[0]
        assert months[0] == date(2020, 1, 1) and months[1] == last_month
        # I034: delisted company — 2017-05 .. the month containing the day before delisting
        dm = pipeline._db_tool.fetch_all(
            f"SELECT min(month_start_date), max(month_start_date), count(*), count(listing_date) FROM {schema}.ohlcv_monthly_list WHERE stk_code = 'DEL';"
        )[0]
        assert dm == (date(2017, 5, 1), date(2018, 4, 1), 12, 12)   # listing_date = crawl start (seed columns must be non-NULL)
        dual = pipeline._db_tool.fetch_all(
            f"SELECT count(*), count(DISTINCT month_start_date), min(listing_date), max(listing_date) "
            f"FROM {schema}.ohlcv_monthly_list WHERE stk_code = 'DUAL';"
        )[0]
        assert dual[0] == dual[1] and dual[2:] == (date(2010, 3, 15), date(2010, 3, 15))

        days = [r[0] for r in pipeline._db_tool.fetch_all(
            f"SELECT trade_date FROM {schema}.ohlcv_current_day_list WHERE stk_code = 'TEST' ORDER BY 1;"
        )]
        start = min(first_of_month, today - timedelta(days=7))
        expected = [start + timedelta(days=i) for i in range((today - start).days)]
        assert days == [d for d in expected if d.isoweekday() < 6]
        assert len(days) >= 5                     # never empty, even on the 1st of a month
    finally:
        pipeline._db_tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


def test_product_revenue_filer_scope_stops_at_last_month_past_deadline(pipeline):
    """I038: the scope ran up to the current month. MOPS filer lists grow until the deadline (the 10th of
    the next month) and future months answer an empty list; raw_product_revenue_filers freezes the first
    answer, so a list fetched before the deadline (2026-12-05: 11511 sii 13 filers vs 143 for 11510)
    loses every late filer for good. The scope must end at the last month whose deadline has passed."""
    from datetime import date, timedelta

    schema = "test_product_revenue_scope"
    pipeline._db_tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
    pipeline._db_tool.execute_query(f"CREATE SCHEMA {schema};")
    try:
        pipeline._db_tool.execute_query(
            pipeline._get_view_create_sql(schema, "product_revenue_filer_scope_list.sql", target_schema=schema)
        )
        today = pipeline._db_tool.fetch_all("SELECT CURRENT_DATE;")[0][0]

        def deadline(month: date) -> date:          # custom.revenue_available_date: month end + 10 days
            next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
            return next_month - timedelta(days=1) + timedelta(days=10)

        month = today.replace(day=1)
        while deadline(month) >= today:
            month = (month - timedelta(days=1)).replace(day=1)
        expected_last = f"{month.year - 1911:03d}{month.month:02d}"

        rows = pipeline._db_tool.fetch_all(
            f"SELECT market, min(ym), max(ym), count(*), count(DISTINCT ym) FROM {schema}.product_revenue_filer_scope_list GROUP BY 1 ORDER BY 1;"
        )
        assert [r[0] for r in rows] == ["otc", "sii"]
        for market, lo, hi, n, n_distinct in rows:
            assert hi == expected_last, (market, hi, expected_last)
            assert n == n_distinct
            start = date(today.year - 5, today.month, 1)
            assert lo == f"{start.year - 1911:03d}{start.month:02d}"
    finally:
        pipeline._db_tool.execute_query(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


def test_no_incremental_table_casts_json_text_to_a_date(sql_path):
    """pg_ivm 拒絕非 IMMUTABLE 的運算，文字直接轉 DATE／TIMESTAMP 就是其中一種；測試用的 Postgres 沒有 pg_ivm，
    建 view 會成功，部署時才失敗（I087）。種子（*_list）不是增量更新表，不受限。日期一律用 custom.parse_iso_date()。"""
    if sql_path.endswith("_list.sql"):
        pytest.skip("seed table")
    code = "\n".join(line.split("--")[0] for line in
                     (REPO_ROOT / "db" / "poc" / sql_path).read_text(encoding="utf-8").splitlines())
    casts = re.findall(r"[^\n]*>>\s*'[^']*'\s*\)*\s*::\s*(?:DATE|TIMESTAMP|TIMESTAMPTZ|TIME|INTERVAL)\b", code, re.I)
    assert not casts, casts
