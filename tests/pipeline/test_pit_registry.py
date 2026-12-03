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
    return {n for n in names if not n.startswith("raw_") and not n.endswith(pit_audit.NON_VALUE_TABLES_SUFFIX)}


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
