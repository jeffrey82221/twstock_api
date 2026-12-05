"""Q001 C6／Q010 C2（I036，PR #85 review）：估值隱含 EPS vs MOPS 四季 EPS，只判股本不變的列。

用 run_checks 實際解析問題卡、執行斷言與可比對列數查詢（同一條路徑），在合成資料上確認：
  * 股本不變、比值不符 → FAIL；相符 → PASS
  * 股本有變動或期間股數取樣不全 → 不可判定；全部不可判定時是 INCONCLUSIVE，不是 PASS
  * 沒有候選列 → INCONCLUSIVE，不是 ERROR
可比對列數查詢必須是單列、第一欄 comparable（run_card 讀第一列）。
"""
from datetime import date
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from verify_questions import run_checks

ROOT = Path(__file__).resolve().parents[2]
CARDS = {
    "Q001": (ROOT / "verify_questions" / "questions" / "Q001-valuation-per-percentile.md", "C6"),
    "Q010": (ROOT / "verify_questions" / "questions" / "Q010-financial-holding-valuation.md", "C2"),
}


@pytest.fixture
def conn(pg_server):
    name = "question_eps_checks"
    pg_server.psql(f"DROP DATABASE IF EXISTS {name};")
    pg_server.psql(f"CREATE DATABASE {name};")
    c = psycopg.connect(pg_server.get_uri(database=name), autocommit=True, row_factory=dict_row)
    c.execute("""CREATE SCHEMA pop;
        CREATE TABLE pop.mops_quarterly_financials (stk_code text, fiscal_year numeric, quarter numeric,
                                                    eps numeric, available_date date);
        CREATE TABLE pop.company_valuation (stk_code text, as_of date, eps_ttm numeric, financial_report_period text);
        CREATE TABLE pop.foreign_ownership (stk_code text, as_of date, issued_shares numeric);
        CREATE TABLE pop.company_basic_info_list (stk_code text, paid_in_capital numeric);""")
    yield c
    c.close()
    pg_server.psql(f"DROP DATABASE IF EXISTS {name};")


def _seed(conn, code, eps_ttm, shares=lambda y, m: 1000, skip=None):
    """2024Q4–2025Q3 每季 EPS 1（合計 4）；as_of 2025-12-05、財報季 114/3；期間從 2024-01-01 起每月 5 日股數。"""
    for fy, q in [(2024, 4), (2025, 1), (2025, 2), (2025, 3)]:
        conn.execute("INSERT INTO pop.mops_quarterly_financials VALUES (%s, %s, %s, 1, %s)", (code, fy, q, date(2025, 11, 14)))
    conn.execute("INSERT INTO pop.company_valuation VALUES (%s, DATE '2025-12-05', %s, '114/3')", (code, eps_ttm))
    conn.execute("INSERT INTO pop.company_basic_info_list VALUES (%s, 10000)", (code,))   # 普通股比例 1
    for i in range(24):
        y, m = 2024 + i // 12, i % 12 + 1
        if (y, m) != skip:
            conn.execute("INSERT INTO pop.foreign_ownership VALUES (%s, %s, %s)", (code, date(y, m, 5), shares(y, m)))


def _run(conn, qid):
    path, cid = CARDS[qid]
    card = run_checks.parse_card(str(path))
    card["checks"] = [c for c in card["checks"] if c["id"] == cid]
    assert card["checks"] and card["checks"][0]["comparable_sql"], f"{qid} {cid} 沒有可比對列數查詢"

    class Server:
        def select(self, sql, limit=None):
            rows = conn.execute(sql).fetchall()
            return rows[:limit] if limit else rows

    orig = run_checks._server
    run_checks._server = lambda: Server()
    try:
        return run_checks.run_card(card)["checks"][0]
    finally:
        run_checks._server = orig


@pytest.mark.parametrize("qid, codes", [("Q001", ("2330", "2317", "6488")), ("Q010", ("2882", "2891", "2886"))])
def test_eps_check_judges_only_stable_share_rows(conn, qid, codes):
    a, b, c = codes
    # 沒有候選列 → INCONCLUSIVE（不是 ERROR）
    r = _run(conn, qid)
    assert (r["result"], r["comparable"]) == ("INCONCLUSIVE", 0), r

    # 只有不可判定的列（增資、股數缺月）→ INCONCLUSIVE（不是 PASS，也不是把代號當成數字）
    _seed(conn, a, 3.70, shares=lambda y, m: 1000 if (y, m) < (2024, 6) else 1100)
    _seed(conn, b, 3.50, skip=(2024, 7))
    r = _run(conn, qid)
    assert (r["result"], r["comparable"]) == ("INCONCLUSIVE", 0), r
    assert r["comparable_detail"]["undeterminable"] == 2

    # 股本不變、比值相符 → 可比對且 PASS
    _seed(conn, c, 4.00)
    r = _run(conn, qid)
    assert (r["result"], r["comparable"], r["violations"]) == ("PASS", 1, 0), r
    assert r["comparable_detail"]["by_stock"] == ", ".join(sorted([f"{a} 0/1", f"{b} 0/1", f"{c} 1/0"]))

    # 股本不變、比值差 12.5% → FAIL
    conn.execute("UPDATE pop.company_valuation SET eps_ttm = 3.50 WHERE stk_code = %s", (c,))
    r = _run(conn, qid)
    assert (r["result"], r["violations"]) == ("FAIL", 1), r
