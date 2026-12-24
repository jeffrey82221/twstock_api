import pytest
from psycopg import OperationalError

import pipeline


def test_pipeline_setup_errors_propagate(monkeypatch):
    error = OperationalError("database unavailable")

    def fail_setup(self):
        raise error

    monkeypatch.setattr(pipeline.PostgreSQLTool, "setup", fail_setup)

    with pytest.raises(OperationalError) as raised:
        pipeline.Pipeline()

    assert raised.value is error


def test_pipeline_can_skip_database_setup(monkeypatch):
    def fail_setup(self):
        pytest.fail("database setup should be skipped")

    monkeypatch.setattr(pipeline.PostgreSQLTool, "setup", fail_setup)

    pipeline.Pipeline(setup_db=False)


def test_setup_schedules_skips_on_demand_seeds(monkeypatch, tmp_path):
    """Which days of 重大訊息 to crawl is decided per analysis: a routine schedule setup must not fill the history."""
    monkeypatch.chdir(tmp_path)  # no throughput_config.json / batch_size.json
    pipe = pipeline.Pipeline.__new__(pipeline.Pipeline)
    monkeypatch.setattr(pipeline.Pipeline, "seed_tables", ["company_list", *pipeline.ON_DEMAND_SEEDS])
    scheduled = []
    monkeypatch.setattr(pipe, "schedule_seed_table_refresh", lambda table, **_: scheduled.append(table))
    pipe.setup_schedules()
    assert scheduled == ["company_list"]
    assert "market_material_info_day_list" in pipeline.ON_DEMAND_SEEDS
