"""snapshot.py：每次執行一個檔，不覆寫同一天稍早的盤點（LEDGER 引用的檔名要能重現那一輪）。"""
import datetime as dt
import os

from verify_questions import snapshot


def test_snapshot_path_is_per_run_and_never_overwrites(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot, "SNAP_DIR", str(tmp_path))
    now = dt.datetime(2026, 12, 5, 9, 30, 15)
    first = snapshot.snapshot_path(now)
    assert os.path.basename(first) == "2026-12-05_0930.json"
    open(first, "w").close()
    assert os.path.basename(snapshot.snapshot_path(now)) == "2026-12-05_093015.json"


def test_legacy_daily_file_sorts_before_same_day_runs():
    names = ["2026-12-05_0930.json", "2026-12-05.json", "2026-12-04.json", "2026-12-05_1400.json"]
    assert sorted(names) == ["2026-12-04.json", "2026-12-05.json", "2026-12-05_0930.json", "2026-12-05_1400.json"]


def _snap(rows: int, raw_rows: int) -> dict:
    return {"taken_at": "t", "crawl_status": [],
            "crawl_pop_tables": [{"table_name": "company_valuation", "rows": rows}],
            "pop_raw_quality": [
                {"raw_view": "raw_a", "json_column": "a", "total_rows": raw_rows, "usable_rows": raw_rows,
                 "usable_pct": 100.0 if raw_rows else None},
                {"raw_view": "raw_b", "json_column": "b", "total_rows": 0, "usable_rows": 0, "usable_pct": None}]}


def test_summary_counts_empty_raws_and_flags_reset():
    """2026-12-05：資料庫清空後平均 usable% 只算有列的欄位，印成 100.0%；要說出 0 列的欄位並標出重建。"""
    text = snapshot.summarize(_snap(rows=10, raw_rows=0), _snap(rows=1000, raw_rows=5))
    assert "raw 平均 usable%: —（0 個有列的 json 欄位；另 2 個 0 列，不計入）" in text
    assert "資料庫被清空或重建" in text
    normal = snapshot.summarize(_snap(rows=1000, raw_rows=5), _snap(rows=990, raw_rows=5))
    assert "另 1 個 0 列" in normal and "清空" not in normal
