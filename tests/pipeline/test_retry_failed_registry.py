"""retry_failed.py（重打 seed 凍結的上游失敗）：每張 raw_* 都要登記，沒登記的 raw 遇到 5xx 就永遠是 NULL。

PR #85 自查：大盤估值在 MI_QFIIS 失敗或空日檔時回 502、註解寫「讓 retry_failed 重試」，但 raw_market_valuation_summary
沒有登記在 RAW，失敗列永遠不會重打。
"""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("retry_failed_mod", ROOT / "verify_questions" / "retry_failed.py")


def _load():
    # retry_failed 在 import 時載入 pipeline／pg_tool（不連 DB），直接載入模組即可
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_raw_view_is_registered():
    rf = _load()
    raws = {p.stem for p in (ROOT / "db" / "poc").glob("raw_*.sql")}
    missing = sorted(raws - set(rf.RAW) - set(rf.NOT_RETRIED))
    assert not missing, f"raw view 沒登記在 retry_failed.RAW 或 NOT_RETRIED：{missing}"
    assert not set(rf.RAW) & set(rf.NOT_RETRIED)


def test_registry_matches_raw_sql():
    """RAW 的 seed 與 raw 欄位要和 db/poc/raw_*.sql 一致（寫錯 seed 會刪掉別的表的列）。"""
    rf = _load()
    for raw, (col, seed, keys) in rf.RAW.items():
        sql = (ROOT / "db" / "poc" / f"{raw}.sql").read_text(encoding="utf-8")
        assert re.search(r"\{\{\s*schema\s*\}\}\." + seed + r"\b", sql), f"{raw} 的上游不是 {seed}"
        assert re.search(rf"\bAS\s+{col}\b", sql, re.I), f"{raw} 沒有 JSON 欄 {col}"
        seed_sql = (ROOT / "db" / "poc" / f"{seed}.sql").read_text(encoding="utf-8")
        for seed_col in keys:
            assert re.search(rf"\b{seed_col}\b", seed_sql), f"{seed} 沒有欄位 {seed_col}"


def test_seed_without_stock_code_is_one_batch():
    rf = _load()
    keys = rf.RAW["raw_market_valuation_summary"][2]
    rows = [{"valuation_date": "2026-11-05"}, {"valuation_date": "2026-12-05"}]
    groups = rf.group_by_stock(rows)
    assert list(groups) == [None]
    assert rf.retry_filters(keys, None, groups[None]) == {"valuation_date": ["2026-11-05", "2026-12-05"]}
    stock_keys = rf.RAW["raw_sbl_history"][2]
    assert rf.retry_filters(stock_keys, "2330", [{"stk_code": "2330", "month_start_date": "2026-11-05"}]) == {
        "stk_code": "2330", "month_start_date": ["2026-11-05"]}
