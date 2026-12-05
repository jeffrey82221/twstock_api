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
