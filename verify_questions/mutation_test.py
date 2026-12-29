"""變異測試：故意改錯一欄的約 1% 的值，看哪些斷言會變成 FAIL。沒有一項有反應的，就是抓不到的錯。

`column_coverage.py` 只看斷言有沒有用到欄位；這支看用到之後抓不抓得到錯值。

用法（repo 根目錄，全表約 15 分鐘，請在背景執行）：
    .venv/bin/python verify_questions/mutation_test.py                        # 全部內容表
    .venv/bin/python verify_questions/mutation_test.py taifex_derivatives_daily company_valuation
    .venv/bin/python verify_questions/mutation_test.py --json out.json

唯讀，不寫資料庫：查詢前面加一個和表同名的 CTE，內容是原表、其中一欄的一部分列換成錯值，
再把斷言裡的 `pop.<表>` 換成這個 CTE。連線設 default_transaction_read_only。

每個「欄位 × 錯法」的結果：
- 抓到：至少一項斷言的違規列數比原本多，或查詢直接出錯。
- 漏掉：用到這一欄的斷言都沒有反應。
- 不明：沒有斷言抓到，但有斷言逾時或無法改寫。
限制：只改零星的列。整欄一起錯、或只錯在斷言沒看的公司與日期，結果可能不同。可以留空的欄位，NULL 漏掉不一定是缺口；
幾乎全是 0 的欄位，乘上倍數還是 0，會算成漏掉。
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from verify_questions import column_coverage, run_checks  # noqa: E402

WORKERS = 4
TIMEOUT_MS = 15_000
TARGET_ROWS, MAX_MOD = 20, 100          # 至少改 20 列有值的，最多改 1%

NUMBER = ("numeric", "double precision", "real", "integer", "bigint", "smallint")
_ERRORS = {
    "number": {"差一成": "({c} * 1.1 + {one})::{t}", "單位錯千倍": "({c} * 1000.0)::{t}", "正負號相反": "(-{c})::{t}"},
    "date": {"差七天": "({c} + interval '7 days')::{t}"},
    "text": {"換成別的字": "({c} || 'X')::{t}"},
    "boolean": {"相反": "NOT {c}"},
    "jsonb": {"變成空的": "(CASE jsonb_typeof({c}) WHEN 'object' THEN '{{}}' ELSE '[]' END)::jsonb"},
}


def errors_for(column: str, pg_type: str) -> dict[str, str]:
    """錯法 → 運算式。每一型別都加上「變成空值」。"""
    name = f'"{column}"'
    if pg_type in NUMBER:
        kind = "number"
    elif pg_type == "date" or pg_type.startswith("timestamp"):
        kind = "date"
    elif pg_type in ("boolean", "jsonb"):
        kind = pg_type
    else:
        kind = "text"
    one = "1" if "int" in pg_type else "0"            # 小整數乘 1.1 會四捨五入回原值
    found = {k: v.format(c=name, t=pg_type, one=one) for k, v in _ERRORS[kind].items()}
    return found | {"變成空值": f"NULL::{pg_type}"}


def mutated(sql: str, table: str, columns: list[str], column: str | None, expression: str | None, mod: int) -> str:
    """數違規列數的 SQL；`column` 是 None 時不改值（對照組，結果必須和原本相同）。"""
    outputs = ", ".join(
        f'CASE WHEN abs(hashtext(ctid::text)::bigint) % {mod} = 0 THEN {expression} ELSE "{c}" END AS "{c}"' if c == column else f'"{c}"'
        for c in columns)
    body = re.sub(rf"\bpop\.{table}\b", table, sql)
    return f"WITH {table} AS NOT MATERIALIZED (SELECT {outputs} FROM pop.{table})\nSELECT count(*) FROM (\n{body}\n) violations"


def verdict(results: list[tuple]) -> str:
    """`results`：每項斷言（原本的違規列數, 改值後的違規列數或錯誤名稱）；`timeout` 是逾時或無法改寫。"""
    if any(r != "timeout" if isinstance(r, str) else r > base for base, r in results):
        return "抓到"
    return "不明" if any(r == "timeout" for _, r in results) else "漏掉"


class Runner:
    def __init__(self, dsn: str):
        self.dsn, self.local = dsn, threading.local()

    def count(self, sql: str):
        import psycopg
        if not hasattr(self.local, "con"):
            self.local.con = psycopg.connect(self.dsn, autocommit=True, options=(
                f"-c default_transaction_read_only=on -c statement_timeout={TIMEOUT_MS} -c max_parallel_workers_per_gather=0"))
        try:
            return self.local.con.execute(sql.encode()).fetchone()[0]
        except psycopg.errors.QueryCanceled:
            return "timeout"
        except psycopg.Error as exc:
            return type(exc).__name__

    def map(self, function, items: list) -> list:
        jobs: queue.Queue = queue.Queue()
        out = [None] * len(items)
        for pair in enumerate(items):
            jobs.put(pair)

        def work():
            while True:
                try:
                    i, item = jobs.get_nowait()
                except queue.Empty:
                    return
                out[i] = function(item)
        threads = [threading.Thread(target=work) for _ in range(WORKERS)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return out


def column_types(srv) -> dict[str, dict[str, str]]:
    rows = srv.select("SELECT c.relname AS t, a.attname AS c, format_type(a.atttypid, NULL) AS y FROM pg_class c "
                      "JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_attribute a ON a.attrelid = c.oid "
                      "WHERE n.nspname = 'pop' AND c.relkind IN ('r', 'm', 'v') AND a.attnum > 0 AND NOT a.attisdropped "
                      "ORDER BY 1, a.attnum", limit=10_000)
    out: dict[str, dict[str, str]] = {}
    for r in rows:
        if not r["c"].startswith("__ivm"):
            out.setdefault(r["t"], {})[r["c"]] = r["y"]
    return out


def run(tables: list[str]) -> list[dict]:
    srv = run_checks._server()
    schema, types = column_coverage.load_schema(), column_types(srv)
    runner = Runner(srv._db._dsn)
    tables = tables or list(schema)
    checks = []
    for card in column_coverage.load_cards():
        for k in card["checks"]:
            sql = run_checks._clean(k["sql"])
            try:
                used = column_coverage.used_columns(sql, schema)
            except Exception:  # noqa: BLE001 - 解析不了的當成每一欄都可能用到
                used = {(t, c) for t in schema if re.search(rf"\bpop\.{t}\b", sql) for c in schema[t]}
            if any(t in tables for t, _ in used):
                checks.append({"id": f"{card['meta']['id']}-{k['id']}", "sql": sql, "used": used})

    def baseline(check):
        import time
        start = time.time()
        check["base"] = runner.count(f"SELECT count(*) FROM (\n{check['sql']}\n) violations")
        check["sec"] = time.time() - start
    runner.map(baseline, checks)

    pairs = [(c, t) for c in checks for t in {t for t, _ in c["used"]} if t in tables]
    same = runner.map(lambda p: isinstance(p[0]["base"], int) and runner.count(
        mutated(p[0]["sql"], p[1], list(types[p[1]]), None, None, 1)) == p[0]["base"], pairs)
    usable = {(c["id"], t) for (c, t), ok in zip(pairs, same) if ok}

    filled = dict(zip(tables, runner.map(lambda t: _filled(runner, t, schema[t]), tables)))
    cases = [(t, c, name, expression) for t in tables for c in schema[t] if filled[t][c]
             for name, expression in errors_for(c, types[t][c]).items()]

    def test(case):
        table, column, name, expression = case
        mod = min(MAX_MOD, max(1, filled[table][column] // TARGET_ROWS))
        results, caught = [], None
        for check in sorted((c for c in checks if (table, column) in c["used"]), key=lambda c: c["sec"]):
            if (check["id"], table) not in usable:
                results.append((0, "timeout"))
                continue
            n = runner.count(mutated(check["sql"], table, list(types[table]), column, expression, mod))
            results.append((check["base"], n))
            if verdict(results[-1:]) == "抓到":
                caught = check["id"]
                break
        return {"table": table, "column": column, "error": name, "result": verdict(results), "by": caught, "checks": len(results)}
    return runner.map(test, cases)


def _filled(runner: Runner, table: str, columns: list[str]) -> dict[str, int]:
    import psycopg
    with psycopg.connect(runner.dsn, options="-c default_transaction_read_only=on") as con:
        counts = ", ".join(f'count("{c}")' for c in columns)
        row = con.execute(f"SELECT {counts} FROM pop.{table}".encode()).fetchone()
    return dict(zip(columns, row))


def report(rows: list[dict]) -> str:
    kinds = list(dict.fromkeys(r["error"] for r in rows))
    lines = ["| 錯法 | 測試數 | 抓到 | 漏掉 | 不明 |", "| --- | ---: | ---: | ---: | ---: |"]
    for kind in kinds:
        got = [r["result"] for r in rows if r["error"] == kind]
        lines.append(f"| {kind} | {len(got)} | {got.count('抓到')}（{got.count('抓到') / len(got):.0%}） | {got.count('漏掉')} | {got.count('不明')} |")
    lines += ["", "| 表 | 漏掉的欄位（錯法） |", "| --- | --- |"]
    for table in dict.fromkeys(r["table"] for r in rows):
        missed: dict[str, list[str]] = {}
        for r in rows:
            if r["table"] == table and r["result"] == "漏掉" and r["error"] != "變成空值":
                missed.setdefault(r["column"], []).append(r["error"])
        if missed:
            lines.append(f"| `{table}` | " + "；".join(f"{c}（{'、'.join(e)}）" for c, e in missed.items()) + " |")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tables", nargs="*")
    ap.add_argument("--json", help="把每個測試的結果寫到這個檔")
    args = ap.parse_args()
    rows = run(args.tables)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
    print(report(rows))


if __name__ == "__main__":
    main()
