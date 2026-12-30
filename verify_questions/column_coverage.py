"""欄位層級的斷言覆蓋率：哪些 pop 欄位沒有被任何問題卡的斷言檢查。

維度矩陣（LEDGER）只算「表 × 維度」：一張 38 欄的表檢查了一欄就算覆蓋。這支工具看每個欄位。

用法（repo 根目錄）：
    .venv/bin/python verify_questions/column_coverage.py            # 每張表的覆蓋率與沒檢查的欄位
    .venv/bin/python verify_questions/column_coverage.py --json

「有檢查」的定義：欄位出現在斷言 SQL 的條件、JOIN、分組，或輸出後被外層拿去用的子查詢／CTE。
只列在最外層 SELECT（含 UNION 的每一支）或 ORDER BY（給人看的）不算，子查詢輸出後沒人用的也不算。整列一起用（`to_jsonb(t)`、`t::text`、`row(t.*)`）算每個欄位都有。
限制：看的是有沒有用到，不是檢查得好不好：只拿來 JOIN 或當篩選條件的欄位也算。所以是上限。
raw_*、*_list 的 seed 表不列（內容在正規化表檢查）；欄位清單讀資料庫的 information_schema，唯讀。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

import sqlglot
from sqlglot import exp

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from verify_questions import run_checks  # noqa: E402

# `_list` 多半是取樣用的 seed（公司 × 日期）；這幾張 `_list` 本身就是內容。
_CONTENT_LISTS = {"chain_info_list", "company_basic_info_list", "delisted_company_list", "listed_company_list", "sec_tw_alias_list"}


def is_content_table(name: str) -> bool:
    return not name.startswith("raw_") and (not name.endswith("_list") or name in _CONTENT_LISTS)


def _sources(select: exp.Expression, schema: dict) -> dict[str, str | None]:
    """這一層 FROM／JOIN 的 alias → pop 表名；CTE 與子查詢是 None。"""
    found: dict[str, str | None] = {}
    nodes = [select.args["from"]] if select.args.get("from") else []
    nodes += (select.args.get("joins") or []) + (select.args.get("laterals") or [])
    for node in nodes:
        for item in node.find_all(exp.Table, exp.Subquery):
            if item.find_ancestor(exp.Select) is not select:
                continue
            if isinstance(item, exp.Table):
                pop = item.name if item.text("db") == "pop" and item.name in schema else None
                found[item.alias or item.name] = pop
            elif item.alias:
                found[item.alias] = None
    return found


def _is_output(select: exp.Select) -> bool:
    """最外層的 SELECT，或最外層 UNION 的一支。"""
    node = select.parent
    while isinstance(node, (exp.Union, exp.Paren)):
        node = node.parent
    return node is None


def _display(tree: exp.Expression) -> set[int]:
    """只是列出來、沒有拿來比較的欄位節點：最外層的輸出與排序；子查詢、CTE 輸出後沒有人用的欄位。"""
    display: set[int] = set()
    selects = list(tree.find_all(exp.Select))
    for select in selects:
        if _is_output(select):
            for e in select.expressions + ([select.args["order"]] if select.args.get("order") else []):
                display.update(id(c) for c in e.find_all(exp.Column) if c.find_ancestor(exp.Select) is select)
    changed = True
    while changed:                                                # 一層一層往內：外層沒用到，內層的輸出就不算
        changed = False
        live = [c for c in tree.find_all(exp.Column) if id(c) not in display]
        for select in selects:
            if _is_output(select) or not isinstance(_holder(select), (exp.Subquery, exp.CTE)) or select.args.get("distinct"):
                continue
            holder = _holder(select)
            if isinstance(holder, exp.CTE):                       # 用到這個 CTE 的那幾層
                readers = [t for t in tree.find_all(exp.Table) if t.name == holder.alias and not t.text("db")]
            else:
                readers = [holder]
            layers = [r.find_ancestor(exp.Select) for r in readers]
            alias = {r.alias or r.name for r in readers}
            inside, reading = {id(c) for c in select.find_all(exp.Column)}, set()
            for layer in layers:
                ctes = {id(c) for w in [layer.args.get("with")] if w for c in w.find_all(exp.Column)}
                reading.update(id(c) for c in layer.find_all(exp.Column) if id(c) not in ctes)
            names = {c.name for c in live if id(c) in reading and id(c) not in inside} | {
                i.name for layer in layers for join in layer.args.get("joins") or [] for i in join.args.get("using") or []}
            whole = bool(alias & names)                           # to_jsonb(t)、t::text：整列都用到
            for e in select.expressions:
                if whole or e.alias_or_name in names:
                    continue
                for c in e.find_all(exp.Column):
                    if c.find_ancestor(exp.Select) is select and id(c) not in display:
                        display.add(id(c))
                        changed = True
    return display


def _holder(select: exp.Select) -> exp.Expression | None:
    """包住這個 SELECT 的節點；FROM／JOIN 的子查詢是 Subquery，純量子查詢與 IN 回傳別的節點（輸出一定有用到）。"""
    node = select.parent
    while isinstance(node, (exp.Union, exp.Paren)):
        node = node.parent
    if isinstance(node, exp.Subquery) and not isinstance(node.parent, (exp.From, exp.Join, exp.Lateral)):
        return None
    return node


def used_columns(sql: str, schema: dict[str, list[str]]) -> set[tuple[str, str]]:
    """斷言檢查到的 (pop 表, 欄位)。"""
    # 這一版 sqlglot 不認得 AS MATERIALIZED；它只影響執行方式，不影響用到的欄位
    tree = sqlglot.parse_one(re.sub(r"\bAS\s+(NOT\s+)?MATERIALIZED\b", "AS", sql, flags=re.I), read="postgres")
    display = _display(tree)
    used: set[tuple[str, str]] = set()
    cache: dict[int, dict] = {}

    def scopes(node):
        select = node.find_ancestor(exp.Select)
        while select is not None:
            if id(select) not in cache:
                cache[id(select)] = _sources(select, schema)
            yield cache[id(select)]
            select = select.find_ancestor(exp.Select)

    for col in tree.find_all(exp.Column):
        if id(col) in display:
            continue
        name, table = col.name, col.table
        for scope in scopes(col):
            if table:
                if table in scope:
                    pop = scope[table]
                    if pop:
                        used.update((pop, c) for c in schema[pop] if name in (c, "*"))
                    break
            elif name in scope:                                   # 整列：to_jsonb(t)、t::text
                if scope[name]:
                    used.update((scope[name], c) for c in schema[scope[name]])
                break
            else:
                hits = [p for p in scope.values() if p and name in schema[p]]
                if hits:
                    used.update((p, name) for p in hits)
                    break
                if None in scope.values():                        # 可能來自 CTE；內層已經算過
                    break
    for join in tree.find_all(exp.Join):
        for ident in join.args.get("using") or []:
            select = join.find_ancestor(exp.Select)
            used.update((p, ident.name) for p in _sources(select, schema).values() if p and ident.name in schema[p])
    return used


def collect(cards: list[dict], schema: dict[str, list[str]]) -> tuple[dict, list[str]]:
    """({(表, 欄): [題號-Cn]}, 無法解析的斷言)。`cards` 是 run_checks.parse_card 的結果。"""
    seen: dict[tuple[str, str], list[str]] = {}
    failed = []
    for card in cards:
        for check in card["checks"]:
            name = f"{card['meta'].get('id')}-{check['id']}"
            try:
                hits = used_columns(run_checks._clean(check["sql"]), schema)
            except Exception as exc:  # noqa: BLE001 - 一句解析不了不擋其他句，但要列出來
                failed.append(f"{name}（{type(exc).__name__}）")
                continue
            for key in hits:
                seen.setdefault(key, []).append(name)
    return seen, failed


def load_cards() -> list[dict]:
    return [run_checks.parse_card(p) for p in sorted(glob.glob(os.path.join(HERE, "questions", "Q*.md")))]


def load_schema() -> dict[str, list[str]]:
    rows = run_checks._server().select(
        "SELECT c.relname AS t, a.attname AS c FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped "
        "WHERE n.nspname = 'pop' AND c.relkind IN ('r', 'm', 'v') ORDER BY 1, a.attnum", limit=10_000)
    schema: dict[str, list[str]] = {}
    for r in rows:
        if not r["c"].startswith("__ivm") and is_content_table(r["t"]):
            schema.setdefault(r["t"], []).append(r["c"])
    return schema


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    schema = load_schema()
    seen, failed = collect(load_cards(), schema)
    report = {t: {"columns": len(cols), "checked": sum((t, c) in seen for c in cols),
                  "unchecked": [c for c in cols if (t, c) not in seen]} for t, cols in sorted(schema.items())}
    if args.json:
        print(json.dumps({"tables": report, "unparsed": failed}, ensure_ascii=False))
        return
    total, done = sum(r["columns"] for r in report.values()), sum(r["checked"] for r in report.values())
    print(f"{len(report)} 張表、{total} 欄，{done} 欄有斷言（{done / total:.0%}）\n")
    print("| 表 | 有斷言／全部 | 沒有斷言的欄位 |\n| --- | ---: | --- |")
    for t, r in sorted(report.items(), key=lambda x: -len(x[1]["unchecked"])):
        if r["unchecked"]:
            print(f"| `{t}` | {r['checked']}／{r['columns']} | {'、'.join(r['unchecked'])} |")
    if failed:
        print(f"\n無法解析（沒有算進去）：{'、'.join(failed)}")


if __name__ == "__main__":
    main()
