"""斷言在時間與公司上的覆蓋率。

維度矩陣（LEDGER）算「表 × 維度」，column_coverage.py 算欄位。兩者都看不出「只檢查了幾家公司、幾年」。
規則只在少數公司、少數年份上驗證過，就可能只對它們有效（I076）。這支工具對每張歷史表算：

- 時間：來源有的年份（TABLES 的起始年到今年）中，有資料的、有斷言檢查到的各有幾年。
- 公司：依「產業 × 成立年代」分格（台股是設立日期；美股是 SEC 產業別 × 第一次申報的年代）。
  一格至少有 3 家（不足 3 家的格要全部）被檢查才算覆蓋。美股的母體是 app/sec_companies.csv 的公司；
  us_history_daily 是 us_history_security 的每一家（含已下市），沒有 SEC 產業別的算「不明」。

用法（repo 根目錄，唯讀）：
    .venv/bin/python verify_questions/scope_coverage.py             # 每張表的覆蓋率與最該補的格子
    .venv/bin/python verify_questions/scope_coverage.py --json

「檢查到」：斷言的 SQL 讀了這張表，而且那一年、那家公司的列符合 SQL 裡寫死的日期與公司條件。
限制：只看同一層 WHERE／JOIN 裡以 AND 相連、和常數比較的條件；經由 JOIN、子查詢或函式縮小的範圍看不出來，所以是上限。
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import os
import re
import sys

import sqlglot
from sqlglot import exp

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from verify_questions import column_coverage, run_checks  # noqa: E402

ENOUGH = 3      # 一格要檢查幾家公司才算覆蓋
# 表: (公司欄, 日期欄, 來源最早的年份)。起始年取自 db/poc 對應種子的 SQL（股利是 raw_dividend_history 最早的年份）；美股是 SEC XBRL 與下載範圍的起點
TABLES = {
    "ohlcv_daily": ("stk_code", "trade_date", 2010),
    "institutional_net_buy_sell": ("stk_code", "trade_date", 2012),
    "foreign_ownership": ("stock_id", "data_date", 2004),
    "sbl_history": ("stock_id", "data_date", 2005),
    "company_valuation": ("stock_id", "data_date", 2017),
    "dividend": ("stock_id", "reference_date", 2007),
    "financial_analysis": ("stock_id", "available_date", 2012),
    "monthly_revenue": ("stock_id", "as_of", 2002),
    "monthly_revenue_twse": ("stock_id", "data_date", 2010),
    "mops_quarterly_financials": ("stock_id", "data_date", 2013),
    "openfun_material_info": ("stk_code", "spoke_date", 2013),
    "openfun_company_version": ("stk_code", "available_date", 2013),
    "sec_financial": ("cik", "period_end", 2009),
    "sec_filing": ("cik", "filing_date", 1993),
    "sec_event": ("cik", "filing_date", 2004),
    "us_stock_daily": ("symbol", "trade_date", 1980),
    "us_stock_valuation_daily": ("symbol", "trade_date", 2009),
    "us_history_daily": ("security_id", "trade_date", 2018),
    "finnhub_news": ("symbol", "news_day", 2025),
}
# 公司欄不是代號、但斷言也可能用代號篩選的表：代號會換公司，所以用 us_history_security 換成公司（`held`）
ALSO_SYMBOL = {"us_history_daily"}
US = {"sec_financial", "sec_filing", "sec_event", "us_stock_daily", "us_stock_valuation_daily", "us_history_daily", "finnhub_news"}
SIC = ((1000, 1499, "礦業石油"), (1500, 1799, "營建"), (2833, 2836, "製藥生技"), (3570, 3579, "電腦硬體"), (3660, 3679, "電子半導體"),
       (2000, 3999, "其他製造"), (4000, 4899, "運輸電信"), (4900, 4999, "公用事業"), (5000, 5999, "貿易零售"), (6000, 6199, "銀行"),
       (6798, 6798, "REIT"), (6200, 6799, "其他金融"), (7370, 7379, "軟體網路"), (7000, 8999, "其他服務"))


def us_industry(sic) -> str:
    n = int(sic) if str(sic or "").isdigit() else 0
    return next((name for low, high, name in SIC if low <= n <= high), "其他")


def decade(year) -> str:
    return "不明" if not year else "1980 前" if year < 1980 else f"{year // 10 * 10} 年代"


def _constant(node: exp.Expression) -> str | None:
    while isinstance(node, (exp.Cast, exp.Paren)):
        node = node.this
    return node.name if isinstance(node, exp.Literal) else None


def _year(text: str | None) -> int | None:
    found = re.match(r"((?:19|20)\d\d)-\d\d", text or "")
    return int(found[1]) if found else None


def filters(sql: str, schema: dict[str, list[str]]) -> list[tuple[str, int, int, frozenset | None]]:
    """斷言讀到的 [(表, 最早年, 最晚年, 公司或 None＝不限)]，每一層 FROM 各一筆。"""
    tree = sqlglot.parse_one(re.sub(r"\bAS\s+(NOT\s+)?MATERIALIZED\b", "AS", sql, flags=re.I), read="postgres")
    out = []
    for select in tree.find_all(exp.Select):
        sources = column_coverage._sources(select, schema)
        conditions = [select.args["where"].this] if select.args.get("where") else []
        # LEFT JOIN 的 ON 不會少掉左表的列
        conditions += [j.args["on"] for j in select.args.get("joins") or [] if j.args.get("on") and not j.args.get("side")]
        parts = [p for c in conditions for p in (c.flatten() if isinstance(c, exp.And) else [c])]
        for alias, table in sources.items():
            if table not in TABLES:
                continue
            company, day, _ = TABLES[table]
            names = [company, "symbol"] if table in ALSO_SYMBOL else [company]
            first, last, only = 0, 9999, None

            def mine(node: exp.Expression, name: str) -> bool:
                return isinstance(node, exp.Column) and node.name == name and (
                    node.table == alias or not node.table and sum(bool(t) and name in schema[t] for t in sources.values()) == 1)

            for part in parts:
                while isinstance(part, exp.Paren):
                    part = part.this
                if isinstance(part, exp.Between) and mine(part.this, day):
                    first = max(first, _year(_constant(part.args["low"])) or first)
                    last = min(last, _year(_constant(part.args["high"])) or last)
                elif isinstance(part, exp.In) and part.expressions:
                    values = [_constant(e) for e in part.expressions]
                    if any(mine(part.this, n) for n in names) and all(values):
                        only = frozenset(values) if only is None else only & frozenset(values)
                    elif mine(part.this, day) and all(map(_year, values)):
                        first, last = max(first, min(map(_year, values))), min(last, max(map(_year, values)))
                elif isinstance(part, (exp.EQ, exp.GT, exp.GTE, exp.LT, exp.LTE)):
                    left, right, kind = part.this, part.expression, type(part)
                    if _constant(left) is not None:
                        left, right = right, left
                        kind = {exp.GT: exp.LT, exp.GTE: exp.LTE, exp.LT: exp.GT, exp.LTE: exp.GTE}.get(kind, kind)
                    value = _constant(right)
                    if value is None:
                        continue
                    if kind is exp.EQ and any(mine(left, n) for n in names):
                        only = frozenset([value]) if only is None else only & {value}
                    elif mine(left, day) and (year := _year(value)):
                        if kind in (exp.EQ, exp.GT, exp.GTE):
                            first = max(first, year)
                        if kind in (exp.EQ, exp.LT, exp.LTE):
                            last = min(last, year - (kind is exp.LT and value[4:10] == "-01-01"))
            out.append((table, first, last, only))
    return out


def score(rows: list[tuple[str, int]], reads: list[tuple[int, int, frozenset | None]], group: dict[str, tuple], since: int, today: int) -> dict:
    """`rows`: 載入的 (公司, 年)；`reads`: 斷言的 (最早年, 最晚年, 公司)；`group`: 公司 -> (產業, 年代)。"""
    checked = {(c, y) for c, y in rows if any(a <= y <= b and (only is None or c in only) for a, b, only in reads)}
    span = set(range(since, today + 1))
    size = collections.Counter(group.values())

    def cells(pairs) -> dict:
        firms = {c for c, _ in pairs if c in group}
        have = collections.Counter(group[c] for c in firms)
        return {"years": len({y for _, y in pairs} & span), "companies": len(firms),
                "cells": sum(have[cell] >= min(ENOUGH, n) for cell, n in size.items()), "have": have}

    loaded, done = cells(set(rows)), cells(checked)
    missing = sorted((cell for cell, n in size.items() if done["have"][cell] < min(ENOUGH, n)), key=lambda c: (-size[c], c))
    return {"years": len(span), "years_loaded": loaded["years"], "years_checked": done["years"],
            "companies": len(group), "companies_loaded": loaded["companies"], "companies_checked": done["companies"],
            "cells": len(size), "cells_loaded": loaded["cells"], "cells_checked": done["cells"],
            "missing_cells": [f"{a}・{b}（{size[a, b]} 家）" for a, b in missing],
            "missing_years": sorted(span - {y for _, y in checked})}


def held(only: frozenset | None, symbols: dict[str, list[str]]) -> frozenset | None:
    """條件裡的公司編號或代號 -> 公司編號。"""
    return None if only is None else frozenset(sid for sid, names in symbols.items() if sid in only or only & set(names))


def history_companies(select, by_ticker: dict) -> tuple[dict, dict]:
    """us_history 的公司編號 -> (產業, 年代)，以及 -> 用過的代號。母體是收錄的每一家，含已下市的。
    SEC 只知道現在的代號，所以只有還在交易的公司對得到；其他是「不明」，不可用同代號的別家公司代替。"""
    rows = select("SELECT DISTINCT ON (security_id) security_id, symbols, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC", limit=10_000)
    rows = [r | {"symbols": json.loads(r["symbols"]) if isinstance(r["symbols"], str) else r["symbols"]} for r in rows if r["end_status"] != "removed"]
    unknown = ("不明", "不明")
    return ({r["security_id"]: by_ticker.get(r["symbols"][-1], unknown) if r["end_status"] == "trading" else unknown for r in rows},
            {r["security_id"]: r["symbols"] for r in rows})


def companies(select) -> tuple[dict, dict, dict]:
    """(台股代號, 美股 cik, 美股代號) -> (產業, 年代)。"""
    tw = {r["stock_id"]: (r["industry_name"] or "不明", decade(r["y"])) for r in select(
        "SELECT stock_id, industry_name, extract(year FROM incorporation_date)::int AS y FROM pop.company_basic_info_list WHERE stock_id IS NOT NULL", limit=10_000)}
    us = select("SELECT DISTINCT ON (c.cik) c.cik::text AS cik, c.ticker, c.sic, f.y FROM pop.sec_company c LEFT JOIN (SELECT cik, "
                "extract(year FROM min(filing_date))::int AS y FROM pop.sec_filing GROUP BY cik) f USING (cik) ORDER BY c.cik, c.obtained_date DESC", limit=10_000)
    groups = {r["cik"]: (us_industry(r["sic"]), decade(r["y"])) for r in us}
    return tw, groups, {r["ticker"]: groups[r["cik"]] for r in us if r["ticker"]}


def report() -> tuple[dict, list[str]]:
    select = run_checks._server().select
    schema, today = column_coverage.load_schema(), datetime.date.today().year
    reads, failed = collections.defaultdict(list), []
    for card in column_coverage.load_cards():
        for check in card["checks"]:
            try:
                for table, first, last, only in filters(run_checks._clean(check["sql"]), schema):
                    reads[table].append((first, last, only))
            except Exception as exc:  # noqa: BLE001 - 一句解析不了不擋其他句，但要列出來
                failed.append(f"{card['meta'].get('id')}-{check['id']}（{type(exc).__name__}）")
    tw, cik, symbol = companies(select)
    out = {}
    for table, (company, day, since) in TABLES.items():
        if table not in schema:         # 還沒部署
            failed.append(f"{table}（資料庫沒有這張表）")
            continue
        rows = select(f"SELECT DISTINCT {company}::text AS c, extract(year FROM {day})::int AS y FROM pop.{table} WHERE {day} IS NOT NULL", limit=200_000)
        group = tw if table not in US else cik if company == "cik" else symbol
        if table in ALSO_SYMBOL:
            group, symbols = history_companies(select, symbol)
            reads[table] = [(a, b, held(only, symbols)) for a, b, only in reads[table]]
        out[table] = score([(r["c"], r["y"]) for r in rows], reads[table], group, since, today)
    return out, failed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    tables, failed = report()
    if args.json:
        print(json.dumps({"tables": tables, "unparsed": failed}, ensure_ascii=False))
        return
    share = lambda part, whole: f"{part}／{whole}（{part / whole:.0%}）"  # noqa: E731
    print("| 表 | 年份：有資料 | 年份：有檢查 | 公司：有檢查／有資料／全部 | 產業 × 年代：有資料 | 產業 × 年代：有檢查 |\n| --- | ---: | ---: | ---: | ---: | ---: |")
    for t, r in sorted(tables.items(), key=lambda x: x[1]["cells_checked"] / x[1]["cells"] + x[1]["years_checked"] / x[1]["years"]):
        print(f"| `{t}` | {share(r['years_loaded'], r['years'])} | {share(r['years_checked'], r['years'])} | {r['companies_checked']}／{r['companies_loaded']}／{r['companies']} "
              f"| {share(r['cells_loaded'], r['cells'])} | {share(r['cells_checked'], r['cells'])} |")
    print("\n各表最該補的格子（公司最多的先列）與年份：\n")
    for t, r in tables.items():
        years = r["missing_years"]
        print(f"- `{t}`：{'、'.join(r['missing_cells'][:5]) or '無'}；沒檢查的年份 {f'{years[0]}～{years[-1]} 之間 {len(years)} 年' if years else '無'}")
    if failed:
        print(f"\n沒有算進去：{'、'.join(failed)}")


if __name__ == "__main__":
    main()
