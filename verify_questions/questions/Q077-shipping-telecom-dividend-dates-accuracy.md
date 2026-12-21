---
id: Q077
title: 長榮（2603）、中華電（2412）2026 年現金股利比 2025 年減少超過 30% 嗎？兩條股利路徑的金額、除息日、發放日對得上公司公告，公告早於除息嗎？
strategy: dividend           # §5.1 股利
status: passing
stocks: ["2603", "2412"]
window: {since: 2025-06-01, until: 2026-08-31}
pop_tables: [dividend, dividend_yfinance]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）；2412 的事件 Q068 已補
  - seed: company_finmind_list
    filters: {stk_code: ["2603"]}
    budget: 1                # FinMind 除息歷史（事件母體）
  - seed: dividend_event_list
    filters: {stk_code: ["2603", "2412"]}
    order_by: ["reference_date"]
    since: 2025-06-01
    budget: 4                # 2 檔 × 年配 2 次（FinMind 合計 5 ≤ 20）
  - seed: dividend_event_yfinance_list
    filters: {stk_code: ["2603", "2412"]}
    order_by: ["reference_date"]
    since: 2025-06-01
    budget: 4
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-08-31（兩檔 2026 年的除息都已完成）。2026 年每股現金股利比 2025 年減少 > 30% → 降低殖利率策略權重；否則不動作。

邊界案例：
- 2603（長榮）2025 年配 32.5 元、2026 年配 16 元（2025 年淨利年減約 51%），是門檻的正例；2412（中華電）5.0 → 5.2 元，是反例。
- 兩檔都是年配，一年只有一個現金事件；2603 沒有股票股利。
- 公告日：中時 2026-06-05 已報導中華電「訂 7 月 9 日除息」，FinMind 的 `announcement_date` 是 2026-06-15（晚於新聞）；公告日放晚只會讓回測晚用到，不是前視，本題不拿公告日當 golden（已知限制）。

## 決策 SQL
```sql
WITH d AS (
  SELECT stk_code, extract(year FROM cash_ex_dividend_date)::int AS y, sum(cash_dividend) AS cash
  FROM pop.dividend
  WHERE stk_code IN ('2603','2412') AND cash_ex_dividend_date BETWEEN DATE '2025-01-01' AND DATE '2026-08-31'
    AND announcement_date <= DATE '2026-08-31'
  GROUP BY 1, 2
)
SELECT b.stk_code, a.cash AS cash_2025, b.cash AS cash_2026, round(100.0 * (b.cash / a.cash - 1), 1) AS chg_pct,
       CASE WHEN b.cash < 0.7 * a.cash THEN '降低殖利率權重' ELSE '不動作' END AS signal
FROM d b LEFT JOIN d a ON a.stk_code = b.stk_code AND a.y = 2025
WHERE b.y = 2026
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — FinMind 路徑：每股現金股利、現金除息日、發放日 = 公司公告（4 個事件，金額誤差 0.000001 元）
golden（2026-12-05 取得，媒體轉載公司的除息公告）：2603 2025-06-19 32.5 元（ETtoday finance.ettoday.net/news/2971887）、2603 2026-06-17 16 元、發放日 2026-07-17（ETtoday finance.ettoday.net/news/2978785、經濟日報 money.udn.com/money/story/5710/9503307）；2412 2025-07-03 5 元、發放日 2025-08-08（中時 wantrich.chinatimes.com/news/20250703900302-420101、工商時報 ctee.com.tw/news/20250703700965-430201）、2412 2026-07-09 5.2 元、發放日 2026-08-07（中時 wantrich.chinatimes.com/news/20260605900402-420101、20260709900213-420101）。管線走 FinMind TaiwanStockDividend，golden 走公司公告（README §7.1 accuracy 第 1 類：事件）。Q014 C1 對的是證交所除息結果表的金額，本題第一次驗**發放日**；2603 2025 年的發放日沒查到，NULL 不比。
```sql
WITH golden(stk_code, ex_date, cash, pay_date) AS (VALUES
  ('2603', DATE '2025-06-19', 32.5, NULL::date), ('2603', DATE '2026-06-17', 16.0, DATE '2026-07-17'),
  ('2412', DATE '2025-07-03', 5.0, DATE '2025-08-08'), ('2412', DATE '2026-07-09', 5.2, DATE '2026-08-07')
)
SELECT g.stk_code, g.ex_date, d.cash_dividend, g.cash, d.cash_payment_date, g.pay_date
FROM golden g LEFT JOIN pop.dividend d ON d.stk_code = g.stk_code AND d.cash_ex_dividend_date = g.ex_date
WHERE d.stk_code IS NULL OR abs(d.cash_dividend - g.cash) > 0.000001
   OR (g.pay_date IS NOT NULL AND d.cash_payment_date IS DISTINCT FROM g.pay_date)
```
可比對列數（預期 4）：
```sql
SELECT count(*) FROM pop.dividend
WHERE (stk_code, cash_ex_dividend_date) IN (('2603', DATE '2025-06-19'), ('2603', DATE '2026-06-17'), ('2412', DATE '2025-07-03'), ('2412', DATE '2026-07-09'))
  AND cash_dividend IS NOT NULL
```

### C2 accuracy — yfinance 路徑：每股現金股利、現金除息日 = 公司公告（同 C1 的 4 個事件；Yahoo 給到 6 位小數）
另一條上游（Yahoo `dividends`）、另一個 adapter（`app/yfinance_source.py`）。Yahoo 沒有發放日，只比金額與日期。
```sql
WITH golden(stk_code, ex_date, cash) AS (VALUES
  ('2603', DATE '2025-06-19', 32.5), ('2603', DATE '2026-06-17', 16.0),
  ('2412', DATE '2025-07-03', 5.0), ('2412', DATE '2026-07-09', 5.2)
)
SELECT g.stk_code, g.ex_date, d.cash_dividend, g.cash
FROM golden g LEFT JOIN pop.dividend_yfinance d ON d.stk_code = g.stk_code AND d.cash_ex_dividend_date = g.ex_date
WHERE d.stk_code IS NULL OR abs(d.cash_dividend - g.cash) > 0.000001
```
可比對列數（預期 4）：
```sql
SELECT count(*) FROM pop.dividend_yfinance
WHERE (stk_code, cash_ex_dividend_date) IN (('2603', DATE '2025-06-19'), ('2603', DATE '2026-06-17'), ('2412', DATE '2025-07-03'), ('2412', DATE '2026-07-09'))
  AND cash_dividend IS NOT NULL
```

### C3 point-in-time — FinMind 事件的公告日早於除息日、除息日不晚於取樣日、發放日在除息後 60 天內（兩檔窗口內）
決策用 `announcement_date ≤ T` 篩；公告日晚於除息日代表回測會在除息後才知道要配息（不是前視，但殖利率策略會錯過除息前買進）；公告日 NULL 時決策 SQL 會整列漏掉。
```sql
SELECT stk_code, as_of, announcement_date, cash_ex_dividend_date, cash_payment_date FROM pop.dividend
WHERE stk_code IN ('2603','2412') AND cash_ex_dividend_date BETWEEN DATE '2025-06-01' AND DATE '2026-08-31'
  AND (announcement_date IS NULL OR announcement_date >= cash_ex_dividend_date OR cash_ex_dividend_date > as_of
       OR cash_payment_date IS NULL OR cash_payment_date > cash_ex_dividend_date + 60)
```

### C4 uniqueness — 年配的兩檔，每個日曆年在兩條路徑各只有一個現金事件
同一次配息被兩個 as_of 各存一次，C1 的 LEFT JOIN 會多出列、決策的年加總會加倍。
```sql
SELECT 'finmind' AS path, stk_code, extract(year FROM cash_ex_dividend_date) AS y, count(*) FROM pop.dividend
WHERE stk_code IN ('2603','2412') AND cash_dividend > 0 AND cash_ex_dividend_date BETWEEN DATE '2025-01-01' AND DATE '2026-12-31'
GROUP BY 1, 2, 3 HAVING count(*) > 1
UNION ALL
SELECT 'yfinance', stk_code, extract(year FROM cash_ex_dividend_date), count(*) FROM pop.dividend_yfinance
WHERE stk_code IN ('2603','2412') AND cash_dividend > 0 AND cash_ex_dividend_date BETWEEN DATE '2025-01-01' AND DATE '2026-12-31'
GROUP BY 1, 2, 3 HAVING count(*) > 1
```

### C5 completeness — 兩條路徑在窗口內的現金事件一一對上（FinMind 有的 yfinance 也有，反之亦然；兩檔 2025-06 ～ 2026-08）
第 70 輪執行時補（試跑漏看 `WARN §5.2`）。C1、C2 只看 golden 的 4 個事件；一邊多出 golden 以外的事件（例：同一次配息被拆成兩個日期）時，決策的年加總會錯。
```sql
WITH f AS (SELECT stk_code, cash_ex_dividend_date AS d FROM pop.dividend
           WHERE stk_code IN ('2603','2412') AND cash_dividend > 0 AND cash_ex_dividend_date BETWEEN DATE '2025-06-01' AND DATE '2026-08-31'),
y AS (SELECT stk_code, cash_ex_dividend_date AS d FROM pop.dividend_yfinance
      WHERE stk_code IN ('2603','2412') AND cash_dividend > 0 AND cash_ex_dividend_date BETWEEN DATE '2025-06-01' AND DATE '2026-08-31')
SELECT coalesce(f.stk_code, y.stk_code) AS stk_code, f.d AS finmind_date, y.d AS yfinance_date
FROM f FULL JOIN y ON y.stk_code = f.stk_code AND y.d = f.d
WHERE f.d IS NULL OR y.d IS NULL
```

## 已知限制
- golden 是新聞轉載的公司公告，每個值都有兩家以上媒體一致；2603 2025 年的發放日沒查到，C1 不比。
- 公告日不當 golden：新聞報導日（2412 2026-06-05）早於 FinMind 的 `announcement_date`（06-15），FinMind 的公告日可能是除權息公告而不是董事會決議日，兩者定義不同。
- 只驗兩檔年配；季配見 Q014、Q068（2330）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；2412 的兩個事件 Q068 已爬，C1、C2 2／2 已對上（金額與發放日）；2603 還沒爬，C1、C2 各 2 列 FAIL；C3、C4 0 違規 |
| 2026-12-05 | PASS 5／5 | [run](../runs/2026-12-05_Q077.md) | 第一次執行；補 C5 completeness（試跑漏看 WARN §5.2）；2603 −50.8% 降低殖利率權重、2412 +4.0% 不動作 |
| 2026-12-21 | PASS 5／5 | [r145](../runs/2026-12-21_Q077_r145.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 5 列 |
