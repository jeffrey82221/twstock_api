"""指令 3 補爬：依問題卡 front matter 的 crawl 區塊，對每個 seed 先 dry run 再分批 insert。

用法（repo 根目錄，API 須在 port 5002）：
    .venv/bin/python verify_questions/crawl_card.py Q002            # 實際補爬
    .venv/bin/python verify_questions/crawl_card.py Q002 --dry-run  # 只看 pending

每個 seed 最多 insert `budget` 列，單次 row_cnt 依 README §8.3 的上游上限，
逾時（整批 rollback）時 row_cnt 減半重試。印出的表格可直接貼進 run 紀錄。
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import glob
import json
import os
import re
import sys
import time

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

# README §8.3：單次 row_cnt 上限（依上游資料源）
ROW_CNT_CAP = {
    "company_list": 20, "company_basic_info_list": 20,
    "company_finmind_list": 5, "dividend_event_list": 5, "financial_year_list": 5,
    "financial_month_list": 5, "finmind_news_monthly_list": 5,
    "ohlcv_monthly_list": 12, "company_valuation_monthly_list": 12, "market_valuation_date_list": 12,
    "institutional_monthly_list": 12, "foreign_ownership_monthly_list": 12, "sbl_history_monthly_list": 12,
    "mops_quarterly_financials_quarter_list": 8, "financial_analysis_year_list": 8,
    "financial_month_twse_list": 8, "product_revenue_filer_list": 8,
    "financial_year_yfinance_list": 20, "financial_quarter_yfinance_list": 20,
    "dividend_event_yfinance_list": 20,
}


def load_crawl(qid: str) -> list[dict]:
    (path,) = glob.glob(os.path.join(HERE, "questions", f"{qid}-*.md"))
    front = re.match(r"---\n(.*?)\n---\n", open(path, encoding="utf-8").read(), re.DOTALL).group(1)
    return yaml.safe_load(front).get("crawl") or []


def _lit(v) -> str:
    return "'" + str(v).replace("'", "''") + "'"


def _since_filter(server, seed: str, filters: dict, column: str, since, until=None) -> list:
    """`since`：crawl_insert_filtered 的 filters 只有 = 與 IN，沒有範圍。先從 hidden.<seed> 列出
    時間欄 >= since 的值，轉成 IN 清單；否則 budget 會被窗口以外（較舊）的 pending 列吃掉（Q009）。
    `until`（選填，含當天）：不補時間欄 > until 的列。取樣日是今天、當天還沒結束的資料（例：當天的新聞數）
    insert 後就凍結成半天的值，問題卡可以寫 `until: yesterday`（台北時間的昨天）或固定日期。"""
    where = [f'"{column}" >= {_lit(since)}']
    if until is not None:
        if str(until) == "yesterday":
            until = (dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date() - dt.timedelta(days=1)).isoformat()
        where.append(f'"{column}" <= {_lit(until)}')
    for k, v in filters.items():
        vals = v if isinstance(v, list) else [v]
        where.append(f'"{k}" IN ({", ".join(_lit(x) for x in vals)})')
    rows = server.select(f'SELECT DISTINCT "{column}"::text AS v FROM hidden."{seed}" WHERE {" AND ".join(where)}',
                         limit=5000)
    return sorted(r["v"] for r in rows)


POC_DIR = os.path.join(os.path.dirname(HERE), "db", "poc")
BASE_SEEDS = ["company_list", "company_basic_info_list"]   # README §8.1：主題 seed 的母體


def _upstreams(table: str) -> set[str]:
    """db/poc/<table>.sql 直接讀的 poc 表（`{{ schema }}.<name>`；註解提到的不算）。"""
    path = os.path.join(POC_DIR, f"{table}.sql")
    if not os.path.exists(path):
        return set()
    sql = re.sub(r"--[^\n]*", "", open(path, encoding="utf-8").read())
    return set(re.findall(r"\{\{\s*schema\s*\}\}\.(\w+)", sql))


def _reads(seed: str, upstream: str) -> bool:
    """seed 是否直接或經由中間表（raw IMMV 等）讀 upstream（seed 之間的相依，README §8.1）。"""
    seen, todo = set(), [seed]
    while todo:
        t = todo.pop()
        ups = _upstreams(t) - seen
        if upstream in ups:
            return True
        seen |= ups
        todo.extend(ups)
    return False


def _reads_base(seed: str) -> bool:
    return _reads(seed, "company_basic_info_list")


def with_base_steps(steps: list[dict]) -> list[dict]:
    """問題卡只寫主題 seed；母體（company_list → company_basic_info_list）沒有該股時，主題 seed 的
    pending 是 0（§8.1）。2026-12-05 資料庫清空後每張卡都會碰到，所以這裡自動補上：取所有讀
    company_basic_info_list 的 step 的 stk_code，卡片沒寫母體 step 時，在最前面加上（budget＝檔數）。
    已在母體的股票 pending 是 0，不會多打 API。"""
    have = {s["seed"] for s in steps}
    codes: list[str] = []
    for s in steps:
        if not _reads_base(s["seed"]):
            continue
        v = (s.get("filters") or {}).get("stk_code")
        for c in (v if isinstance(v, list) else [v] if v else []):
            if str(c) not in codes:
                codes.append(str(c))
    out = list(steps)
    pos = 0   # 依 §8.1 的順序：缺的母體 seed 插在前一個母體 seed 之後
    for b in BASE_SEEDS:
        if b in have:
            pos = next(i for i, s in enumerate(out) if s["seed"] == b) + 1
        elif codes:
            out.insert(pos, {"seed": b, "filters": {"stk_code": codes}, "budget": len(codes), "auto": True})
            pos += 1
    return out


def crawl(qid: str, dry_run: bool) -> list[dict]:
    with contextlib.redirect_stdout(sys.stderr):
        import server
    out = []
    upstream_pending = {}  # dry run：前面的 seed 還沒 insert；只有讀它的 seed 的 pending 會低估
    for step in with_base_steps(load_crawl(qid)):
        seed, filters, budget = step["seed"], dict(step["filters"]), int(step["budget"])
        order_by = step.get("order_by")
        short = sum(n for up, n in upstream_pending.items() if _reads(seed, up))
        low = f"（可能低估：它讀的 seed 還有 {short} 列沒 insert）" if dry_run and short else ""
        if step.get("since") is not None:
            column = step.get("since_column") or order_by[0].split()[0]
            values = _since_filter(server, seed, filters, column, step["since"], step.get("until"))
            if not values:
                print(f"{seed:40s} pending=    0 inserted=   0    0.0s {low}（hidden 沒有 {column} >= {step['since']} 的列）",
                      flush=True)
                out.append({"seed": seed, "filters": filters, "pending_before": 0, "inserted": 0,
                            "seconds": 0.0, "errors": []})
                continue
            filters[column] = values
        probe = server.crawl_insert_filtered(seed, filters, row_cnt=1, order_by=order_by, dry_run=True)
        rec = {"seed": seed, "filters": filters, "pending_before": probe["pending_matching"],
               "inserted": 0, "seconds": 0.0, "errors": []}
        cap = ROW_CNT_CAP.get(seed, 5)
        remaining = min(budget, probe["pending_matching"])
        t0 = time.perf_counter()
        while remaining > 0 and not dry_run:
            n = min(cap, remaining)
            try:
                r = server.crawl_insert_filtered(seed, filters, row_cnt=n, order_by=order_by,
                                                 dry_run=False, timeout_seconds=300)
            except Exception as e:  # timeout → whole batch rolled back; retry smaller
                rec["errors"].append(f"row_cnt={n}: {type(e).__name__}: {str(e)[:160]}")
                if cap == 1 or len(rec["errors"]) >= 4:
                    break
                cap = max(1, cap // 2)
                continue
            if r["failed"]:      # those rows stay out of pop and are not picked again before their retry time
                rec["errors"].append(f"{r['failed']} 列上游失敗：{r['last_error'][:160]}")
                if len(rec["errors"]) >= 4:
                    break
            if r["inserted"] == 0:
                if r["failed"]:
                    continue
                break
            rec["inserted"] += r["inserted"]
            remaining -= r["inserted"]
        rec["seconds"] = round(time.perf_counter() - t0, 1)
        notes = list(rec["errors"])
        if step.get("auto"):
            notes.insert(0, "（自動補母體，§8.1）")
        if low:
            notes.insert(0, low)
        if dry_run and rec["pending_before"]:
            upstream_pending[seed] = rec["pending_before"]
        out.append(rec)
        print(f"{seed:40s} pending={rec['pending_before']:5d} inserted={rec['inserted']:4d} "
              f"{rec['seconds']:6.1f}s {'; '.join(notes)}", flush=True)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("qid")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = crawl(args.qid, args.dry_run)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
