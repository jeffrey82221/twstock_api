"""mopsov.twse.com.tw disallows automated access (robots.txt "Disallow: /"), so it is read only when research
needs it (up to the whole market): every seed that feeds it is in pipeline.ON_DEMAND_SEEDS, nothing fills those seeds
by itself, CI never calls the site, and naming a seed (crawl_insert_filtered) still works."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

import pipeline
from tests.ci_groups import upstream_groups

ROOT = Path(__file__).resolve().parents[2]
# API paths (as written in db/poc/raw_*.sql) whose handler reads mopsov. A new one goes here and its seeds
# into ON_DEMAND_SEEDS; test_app_modules_reading_mopsov_are_known fails when a new module names the site.
MOPSOV_API = re.compile(r"/quarterly-financials|/fundamentals/financial-analysis|/revenue/twse|/product-revenue"
                        r"|/market-material-information|/material-information")
MOPSOV_MODULES = {
    "main.py",                       # descriptions only
    "mops_annual_statements.py",     # /fundamentals/financial-analysis
    "mops_financial_analysis.py",    # /fundamentals/financial-analysis
    "mops_material_info_source.py",  # /market-material-information, /material-information
    "mops_quarterly_financials.py",  # /quarterly-financials
    "mops_tls.py",                   # TLS context only
    "mopsov_client.py",              # the only module that sends the requests
    "openfun_announcements_source.py",  # OpenFun's host and index are named after it; mopsov itself is not read
    "schemas.py",                    # descriptions only
    "service.py",                    # /revenue/twse
    "sources.py",                    # /revenue/twse, /product-revenue
}


@pytest.fixture
def pipe():
    return pipeline.Pipeline(setup_db=False)


def _code(name):
    sql = (ROOT / "db" / "poc" / f"{name}.sql").read_text(encoding="utf-8")
    return re.sub(r"--[^\n]*|/\*.*?\*/", "", sql, flags=re.S)


def _mopsov_raw_views():
    return {p.stem for p in (ROOT / "db" / "poc").glob("*.sql") if MOPSOV_API.search(_code(p.stem))}


def test_every_seed_feeding_mopsov_is_on_demand(pipe):
    raws = _mopsov_raw_views()
    assert len(raws) == 7, raws
    direct = {seed for raw in raws for seed in pipe.get_upstream_seed_tables(raw)}
    assert direct == set(pipeline.ON_DEMAND_SEEDS)
    assert pipeline.ON_DEMAND_SEEDS <= set(pipe.seed_tables)


def test_on_demand_views_are_the_mopsov_views_and_everything_built_on_them(pipe):
    assert _mopsov_raw_views() <= pipe.on_demand_views
    assert pipe.on_demand_views == {
        "raw_financial_analysis", "financial_analysis",
        "raw_market_material_info", "material_info",
        "raw_openfun_material_info", "openfun_material_info", "openfun_material_info_day",
        "raw_monthly_revenue_twse", "monthly_revenue_twse",
        "raw_mops_quarterly_financials", "mops_quarterly_financials",
        "raw_product_revenue_filers", "product_revenue_filer_list", "raw_product_revenue", "product_revenue",
    }


def test_no_routine_seed_depends_on_an_on_demand_seed(pipe):
    for seed in set(pipe.seed_tables) - pipeline.ON_DEMAND_SEEDS:
        assert not pipeline.ON_DEMAND_SEEDS & set(pipe.get_upstream_seed_tables(seed)), seed


def test_app_modules_reading_mopsov_are_known():
    found = {str(p.relative_to(ROOT / "app")) for p in (ROOT / "app").rglob("*.py")
             if "mopsov" in p.read_text(encoding="utf-8")}
    assert found == MOPSOV_MODULES


def test_every_mopsov_request_goes_through_the_shared_interval():
    """A module that names the site must not open its own client: that request would skip the interval and the block."""
    files = [p for d in ("app", "tools", "verify_questions") for p in (ROOT / d).glob("*.py")
             if re.search(r"mopsov|MOPS_HISTORY_BASE|MOPS_T05ST08_URL", p.read_text(encoding="utf-8"))]
    own_client = {p.name: re.findall(r"MOPS_SSL_CONTEXT|httpx\.(?:get|post|Client)\(", p.read_text(encoding="utf-8"))
                  for p in files if p.name not in ("mopsov_client.py", "mops_tls.py")}
    assert {name for name, found in own_client.items() if found} == set()
    # `sources.py` also reads other sites with its own client; no function may do that for a MOPS URL.
    text = (ROOT / "app" / "sources.py").read_text(encoding="utf-8")
    for node in ast.parse(text).body:
        code = ast.get_source_segment(text, node) or ""
        if "httpx.AsyncClient(" in code:
            assert not re.search(r"MOPS_[A-Z]+_|mopsov", code), node.name


# ---- nothing fills them by itself ----

def test_setup_schedules_skips_on_demand_seeds(pipe, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # no throughput_config.json / batch_size.json
    scheduled = []
    monkeypatch.setattr(pipe, "schedule_seed_table_refresh", lambda table, **_: scheduled.append(table))
    pipe.setup_schedules()
    assert set(scheduled) == set(pipe.seed_tables) - pipeline.ON_DEMAND_SEEDS - pipeline.MANUAL_SEEDS
    assert pipeline.MANUAL_SEEDS <= set(pipe.seed_tables)
    assert pipeline.TODAY_ONLY_SEEDS <= set(scheduled)


def test_setup_schedules_skips_them_even_with_a_measured_config(pipe, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    entry = {"max_throughput": {"period_seconds": 10, "row_cnt": 9}}
    (tmp_path / "throughput_config.json").write_text(json.dumps({s: entry for s in pipe.seed_tables}))
    (tmp_path / "batch_size.json").write_text(json.dumps({s: 9 for s in pipe.seed_tables}))
    scheduled = []
    monkeypatch.setattr(pipe, "schedule_seed_table_refresh", lambda table, **_: scheduled.append(table))
    pipe.setup_schedules()
    assert scheduled and not set(scheduled) & (pipeline.ON_DEMAND_SEEDS | pipeline.MANUAL_SEEDS)


def test_probe_all_skips_on_demand_seeds(pipe, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    probed = []
    monkeypatch.setattr(pipe, "probe_seed_insert_limit", lambda table, **_: probed.append(table) or 1)
    monkeypatch.setattr(pipeline.time, "sleep", lambda *_: None)
    pipe.probe_all()
    assert set(probed) == set(pipe.seed_tables) - pipeline.ON_DEMAND_SEEDS


def test_probe_all_throughput_skips_on_demand_seeds(pipe, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    probed = []
    monkeypatch.setattr(pipe, "probe_seed_insert_throughput", lambda table, **_: probed.append(table) or {})
    pipe.probe_all_throughput()
    assert set(probed) == set(pipe.seed_tables) - pipeline.ON_DEMAND_SEEDS


class _RecordingDb:
    def __init__(self):
        self.sql = []

    def execute_query(self, sql, *_):
        self.sql.append(sql)


def test_test_insert_skips_on_demand_seeds(pipe, monkeypatch):
    monkeypatch.setattr(pipe, "_build_seed_tick_sql", lambda table, **_: [table])
    pipe._db_tool = _RecordingDb()
    pipe._insert_few_rows_to_seed_tables()
    assert set(pipe._db_tool.sql) == set(pipe.seed_tables) - pipeline.ON_DEMAND_SEEDS


def test_view_speed_check_does_not_query_mopsov_views(pipe):
    pipe._db_tool = _RecordingDb()
    pipe.check_view_run_speed()
    queried = {re.search(r"FROM poc\.(\w+)", sql).group(1) for sql in pipe._db_tool.sql}
    assert queried == {p[: -len(".sql")] for p in pipe.ordered_sql_paths} - pipe.on_demand_views


# ---- naming a seed still works ----

@pytest.fixture
def pipe_with_columns(pipe):
    """The INSERT builder reads column names and types from information_schema; answer without a database."""
    class Columns:
        def fetch_all(self, sql, params):
            typed = "data_type" in sql
            return [("stk_code", "text"), ("as_of", "date")] if typed else [("stk_code",), ("as_of",)]
    pipe._db_tool = Columns()
    return pipe


@pytest.mark.parametrize("seed", sorted(pipeline.ON_DEMAND_SEEDS))
def test_named_crawl_still_builds_its_insert(pipe_with_columns, seed):
    pipe = pipe_with_columns
    sql = pipe._build_seed_insert_sql(seed, row_cnt=3)[-1]
    assert sql.startswith(f"INSERT INTO pop.{seed} ") and f"hidden.{seed}" in sql and "LIMIT 3" in sql


@pytest.mark.parametrize("seed", sorted(pipeline.ON_DEMAND_SEEDS))
def test_named_crawl_can_cover_the_whole_market_in_batches(pipe_with_columns, seed):
    """filters={} restricts nothing; EXCEPT drops the rows already stored, so repeated batches walk through all."""
    pipe = pipe_with_columns
    sql = pipe._build_seed_insert_sql(seed, row_cnt=500, filters={}, order_by=pipe._default_seed_order_by(seed))[-1]
    where = sql.split(" WHERE ", 1)[1].split(" EXCEPT ", 1)[0]
    assert all(cond.endswith(" IS NOT NULL") for cond in where.split(" AND "))
    assert f"EXCEPT SELECT * FROM pop.{seed} ORDER BY " in sql and sql.endswith(" DESC LIMIT 500;")


# ---- CI never calls the site ----

def test_ci_runs_no_mopsov_test():
    workflows = "".join(p.read_text(encoding="utf-8") for p in (ROOT / ".github" / "workflows").glob("*.yml"))
    assert "RUN_MOPSOV_LIVE_TESTS" not in workflows and "mopsov_local" not in workflows
    assert "mops" not in upstream_groups()
    for path in (ROOT / "tests" / "upstream").rglob("*.py"):
        code = path.read_text(encoding="utf-8").split('"""', 2)[2]
        named = re.findall(r"https?://mops|MOPS_\w+|app\.mops_\w+|import mops_\w+|material_info_source|product_revenue", code)
        assert not named, f"{path.name}: {named}"
