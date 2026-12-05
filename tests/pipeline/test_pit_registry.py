"""PIT（README §13）：每張承載決策值的 view 都要在 verify_questions/pit_audit.py 的 PIT_REGISTRY 登記
事件時間、公告時間與 as_of。新加的正規化表沒有登記時這裡會失敗，逼新表在上線前先說清楚「什麼時候才看得到」。"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("pit_audit", ROOT / "verify_questions" / "pit_audit.py")
pit_audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pit_audit)


def _value_views() -> set[str]:
    names = {p.stem for p in (ROOT / "db" / "poc").glob("*.sql")}
    return {n for n in names if (not n.startswith("raw_") or n in pit_audit.PIT_REGISTRY)
            and not n.endswith(pit_audit.NON_VALUE_TABLES_SUFFIX)}


def test_every_value_view_is_pit_registered():
    missing = sorted(_value_views() - set(pit_audit.PIT_REGISTRY))
    assert not missing, f"新的正規化表要在 PIT_REGISTRY 登記 event／known／as_of：{missing}"


def test_registry_entries_are_well_formed():
    for name, spec_ in pit_audit.PIT_REGISTRY.items():
        assert spec_["kind"] in ("snapshot", "event_key", "entity"), name
        assert spec_.get("rule"), name
        if spec_["kind"] in ("snapshot", "event_key"):
            assert spec_.get("event") and spec_.get("known") and spec_.get("known_src") in ("column", "derived", "close"), name
        if spec_["kind"] == "snapshot":
            assert spec_.get("as_of"), name


def test_k3_uses_endpoint_data_availability_and_k4_counts_valid_rows():
    class Server:
        queries = []

        def select(self, sql, limit=100000):
            self.queries.append(sql)
            if "information_schema.tables" in sql:
                return []
            if "FROM job_control.http_log" in sql:
                return [{"n": 0}]
            return []

    server = Server()
    pit_audit.run(server)
    k3_sql = next(sql for sql in server.queries if "FROM job_control.fetch_record" in sql)
    k4_sql = next(sql for sql in server.queries if "FROM pop.raw_market_valuation_summary" in sql)
    assert "ep = 'product-revenue'" in k3_sql
    assert "date_trunc('month', q)" in k3_sql
    assert "COALESCE(window_end, q)" in k3_sql
    assert "v.close_price > 0 AND v.estimated_shares > 0" in k4_sql


def test_decision_raw_financials_is_included_in_pit_audit():
    class Server:
        queries = []

        def select(self, sql, limit=100000):
            self.queries.append(sql)
            if "information_schema.tables" in sql:
                return [{"table_name": "raw_yearly_financials"}]
            if "FROM pop.raw_yearly_financials" in sql:
                return [{"n": 1, "k2": 0, "k1": 0, "worst_days": None}]
            if "FROM job_control.http_log" in sql:
                return [{"n": 0}]
            return []

    server = Server()
    result = pit_audit.run(server)
    assert "raw_yearly_financials" in result["tables"]
    assert not result["unregistered"]
    assert any("table_name IN ('raw_yearly_financials')" in sql for sql in server.queries)
    assert sum("FROM pop.raw_yearly_financials" in sql for sql in server.queries) == 2


def test_finmind_raw_financial_deadline_uses_pit_rules(pg_dsn):
    from datetime import date

    import psycopg

    spec = pit_audit.PIT_REGISTRY["raw_yearly_financials"]
    conn = psycopg.connect(pg_dsn)
    try:
        rows = conn.execute(f"""
            SELECT stk_code, ({spec["known"]}) AS available_date,
                   ({spec["known"]}) > as_of AS not_yet_available
            FROM (VALUES
                ('2330', jsonb_build_object('eps', jsonb_build_object('latest_quarter_date', '2026-09-30')), DATE '2026-11-14'),
                ('2882', jsonb_build_object('eps', jsonb_build_object('latest_quarter_date', '2026-09-30')), DATE '2026-11-14')
            ) AS sample(stk_code, financials, as_of)
        """).fetchall()
        assert rows == [
            ("2330", date(2026, 11, 14), False),
            ("2882", date(2026, 11, 29), True),
        ]
    finally:
        conn.close()


def test_yfinance_holding_deadline_uses_sixty_days(pg_dsn):
    from datetime import date

    import psycopg

    conn = psycopg.connect(pg_dsn)
    try:
        for table in ("financial_quarterly_yfinance", "financial_yearly_yfinance"):
            known = pit_audit.PIT_REGISTRY[table]["known"]
            rows = conn.execute(f"""
                SELECT stk_code, latest_quarter_date, ({known}) AS available_date,
                       ({known}) > as_of AS not_yet_available
                FROM (VALUES
                    ('2882', DATE '2026-03-31', DATE '2026-05-15'),
                    ('2330', DATE '2026-03-31', DATE '2026-05-15'),
                    ('2882', DATE '2026-09-30', DATE '2026-11-14'),
                    ('2330', DATE '2026-09-30', DATE '2026-11-14')
                ) AS sample(stk_code, latest_quarter_date, as_of)
                ORDER BY latest_quarter_date, stk_code
            """).fetchall()
            assert rows == [
                ("2330", date(2026, 3, 31), date(2026, 5, 15), False),
                ("2882", date(2026, 3, 31), date(2026, 5, 30), True),
                ("2330", date(2026, 9, 30), date(2026, 11, 14), False),
                ("2882", date(2026, 9, 30), date(2026, 11, 29), True),
            ]
    finally:
        conn.close()


def test_k3_counts_year_only_financial_analysis_urls(pg_dsn):
    """財務分析 URL 只有 year（沒有 ISO 日期）；K3 要把它換成隔年 3/31 的可用日，不能整個 endpoint 被濾掉。"""
    import psycopg
    from psycopg.rows import dict_row

    base = "http://host.docker.internal:5002/api"
    urls = {
        # 年報 2024 → 2025-03-31 可用；2026-12-01 才第一次抓 → 回填
        f"{base}/v1/fundamentals/financial-analysis?stock_id=9991&year=2024": "2026-12-01 10:00+08",
        # 年報 2025 → 2026-03-31 可用；2026-04-05 抓 → 即時
        f"{base}/v1/fundamentals/financial-analysis?stock_id=9991&year=2025": "2026-04-05 10:00+08",
    }
    conn = psycopg.connect(pg_dsn, autocommit=True, row_factory=dict_row)

    class Server:
        def select(self, sql, limit=100000):
            if "FROM job_control.fetch_record" in sql and "http_log" not in sql:
                return conn.execute(sql).fetchall()
            if "FROM job_control.http_log" in sql:
                return [{"n": 0}]
            return []

    try:
        conn.execute("DELETE FROM job_control.fetch_record WHERE url LIKE %s", (f"{base}/%9991%",))
        for url, first_at in urls.items():
            conn.execute("INSERT INTO job_control.fetch_record (url, first_at, last_at) VALUES (%s, %s, %s)",
                         (url, first_at, first_at))
        k3 = {r["ep"]: r for r in pit_audit.run(Server())["k3"]}
        fa = k3["financial-analysis"]
        assert (fa["urls"], fa["backfilled"], fa["on_time"]) == (2, 1, 1)
        assert str(fa["earliest_available"]) == "2025-03-31"
        assert "v" not in k3
    finally:
        conn.execute("DELETE FROM job_control.fetch_record WHERE url LIKE %s", (f"{base}/%9991%",))
        conn.close()


def test_yfinance_quarter_deadline_applies_holding_60_days(pg_dsn):
    """I019: 上市金控 Q1／Q3 是 60 天。2882 的 2026Q3 要到 11/29 才可用；用 45 天（11/14）會讓 as_of＝11/20
    的列通過 K1，漏掉前視窗口。結果要與 app/pit.py quarterly_available_date 一致。"""
    from datetime import date

    import psycopg

    from app import pit

    cases = [("2882", date(2026, 3, 31)), ("2882", date(2026, 6, 30)), ("2882", date(2026, 9, 30)),
             ("2882", date(2026, 12, 31)), ("2330", date(2026, 3, 31)), ("2330", date(2026, 9, 30))]
    for name in ("financial_quarterly_yfinance", "financial_yearly_yfinance"):
        known = pit_audit.PIT_REGISTRY[name]["known"]
        values = ", ".join(f"('{c}', DATE '{q.isoformat()}')" for c, q in cases)
        with psycopg.connect(pg_dsn, autocommit=True) as conn:
            got = [r[0] for r in conn.execute(
                f"SELECT ({known}) FROM (VALUES {values}) AS t(stk_code, latest_quarter_date)").fetchall()]
        want = [pit.quarterly_available_date(q.year, (q.month - 1) // 3 + 1, financial=True,
                                             holding=pit.is_financial_holding(c)) for c, q in cases]
        assert got == want, name
    assert want[2] == date(2026, 11, 29) and want[5] == date(2026, 11, 14)
