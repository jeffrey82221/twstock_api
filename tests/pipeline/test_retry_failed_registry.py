"""retry_failed.py（重打 seed 凍結的上游失敗）：每張 raw_* 都要登記，沒登記的 raw 遇到 5xx 就永遠是 NULL。

PR #85 自查：大盤估值在 MI_QFIIS 失敗或空日檔時回 502、註解寫「讓 retry_failed 重試」，但 raw_market_valuation_summary
沒有登記在 RAW，失敗列永遠不會重打。
"""
import importlib.util
import itertools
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
    groups = rf.group_rows(rows)
    assert list(groups) == [()]
    assert rf.retry_filters(keys, groups[()]) == {"valuation_date": ["2026-11-05", "2026-12-05"]}
    stock_keys = rf.RAW["raw_sbl_history"][2]
    assert rf.retry_filters(stock_keys, [{"stk_code": "2330", "month_start_date": "2026-11-05"}]) == {
        "stk_code": "2330", "month_start_date": ["2026-11-05"]}


def test_a_batch_deletes_only_failed_rows():
    """各欄的 IN 是獨立條件：(AAA, 日期1)、(BBB, 日期2) 放同一批會連 (AAA, 日期2) 一起刪掉，而且不會補回。"""
    rf = _load()
    for raw, (_col, _seed, keys) in rf.RAW.items():
        rows = [{c: f"{c}{(n >> i) & 1}" for i, c in enumerate(keys)} for n in (0, 2 ** len(keys) - 1, 1)][:2 ** len(keys)]
        deleted = []
        for group in rf.group_rows(rows).values():
            values = [v if isinstance(v, list) else [v] for v in rf.retry_filters(keys, group).values()]
            deleted += [dict(zip(keys, x)) for x in itertools.product(*values)]
        unique = [dict(x) for x in {tuple(r.items()) for r in rows}]
        assert sorted({tuple(d.items()) for d in deleted}) == sorted(tuple(r.items()) for r in unique), raw


def test_derived_registry_matches_poc_sql():
    """I054：DERIVED 的正規化表要以該 raw 為上游，且正規化欄位真的是從 raw JSON 的那個頂層鍵取出。"""
    rf = _load()
    for raw, (derived, dcol, jkey) in rf.DERIVED.items():
        assert raw in rf.RAW
        col = rf.RAW[raw][0]
        sql = (ROOT / "db" / "poc" / f"{derived}.sql").read_text(encoding="utf-8")
        assert re.search(r"\{\{\s*schema\s*\}\}\." + raw + r"\b", sql), f"{derived} 的上游不是 {raw}"
        assert re.search(rf"{col}->>'{jkey}'\)?(::\w+)?\s+AS\s+{dcol}\b", sql), f"{derived}.{dcol} 不是 {col}->>'{jkey}'"


def test_failed_keys_sql_includes_derived_mismatch():
    rf = _load()

    class Cur:
        description = [("stk_code",), ("as_of_date",)]

        def execute(self, sql):
            self.sql = sql

        def fetchall(self):
            return []

    cur = Cur()
    rf.failed_keys(cur, "raw_mops_quarterly_financials")
    assert 'r."quarterly_financials" IS NULL' in cur.sql
    assert 'NOT EXISTS (SELECT 1 FROM pop."mops_quarterly_financials" d WHERE d."stk_code" = r."stk_code" AND d."as_of" = r."as_of"' in cur.sql
    cur2 = Cur()
    rf.failed_keys(cur2, "raw_sbl_history")          # 一對多不登記
    assert "NOT EXISTS" not in cur2.sql
    cur3 = Cur()
    rf.failed_keys(cur3, "raw_ohlcv_monthly", include_not_found=True)
    assert 'r."ohlcv"' in cur3.sql and ' "ohlcv"->' not in cur3.sql


def test_retry_everything_leaves_out_on_demand_sources():
    """mopsov 只按需爬取：不指名的 --apply 不可重打，指名才可以（README §8.4）。"""
    rf = _load()
    on_demand = {raw for raw, (_col, seed, _keys) in rf.RAW.items() if seed in rf.ON_DEMAND_SEEDS}
    assert on_demand == {"raw_financial_analysis", "raw_market_material_info", "raw_openfun_material_info", "raw_monthly_revenue_twse",
                         "raw_mops_quarterly_financials", "raw_product_revenue"}
    assert {raw for raw in rf.RAW if rf.may_apply(raw, [])} == set(rf.RAW) - on_demand
    assert all(rf.may_apply(raw, [raw]) for raw in rf.RAW)
