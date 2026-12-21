---
id: Q055
title: 2330、2317、2454 年初的近四季營業利益率是否比一年前高？FinMind 財報的精度、範圍合理、季 EPS 與 MOPS 一致、MOPS 季報都拿得到嗎？
strategy: quality            # §5.1 體質
status: passing
stocks: ["2330", "2317", "2454"]
window: {since: 2025-01-01, until: 2026-01-01}
pop_tables: [raw_yearly_financials, mops_quarterly_financials]
crawl:                       # 出題時（2026-11-29）FinMind 7 列、MOPS 季報都已爬（Q012、Q035）；FinMind 額度留給別題；2026-12-21 依 §10.7 第 6 條改成自足（清空前假設資料已在庫）
  - seed: financial_year_list
    filters: {stk_code: ["2330", "2317", "2454"]}
    order_by: ["year_start_date"]
    since: 2025-01-01
    budget: 6               # FinMind；2025-01-01、2026-01-01
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2330", "2317", "2454"]}
    order_by: ["quarter_end"]
    since: 2024-07-01
    budget: 27               # MOPS；年初快照最新一季（2024Q3、2025Q3）起
issues: []
last_run: 2026-11-30
---

## 決策情境
FinMind 年度財報 2026-01-01 的營業利益率（`operating_margin_pct`，以近四季計）比 2025-01-01 高 1 個百分點以上 → 「本業獲利改善」；低 1 個百分點以上 → 「本業轉弱」；其餘不判斷。

邊界案例：2317 的營業利益率只有 3% 左右（代工），1 個百分點相對變動很大。

## 決策 SQL
```sql
WITH r AS (
  SELECT stk_code, as_of, (financials->>'operating_margin_pct')::numeric AS om
  FROM pop.raw_yearly_financials
  WHERE stk_code IN ('2330','2317','2454') AND as_of IN (DATE '2025-01-01', DATE '2026-01-01')
)
SELECT c.stk_code, round(p.om, 2) AS om_2025_01, round(c.om, 2) AS om_2026_01, round(c.om - p.om, 2) AS change_pt,
       CASE WHEN c.om - p.om >= 1 THEN '本業改善' WHEN c.om - p.om <= -1 THEN '本業轉弱' ELSE '不判斷' END AS signal
FROM r c JOIN r p ON p.stk_code = c.stk_code AND p.as_of = DATE '2025-01-01'
WHERE c.as_of = DATE '2026-01-01' ORDER BY c.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 precision — 最新一季 EPS 最多 2 位小數、最新一季淨利是整數元（全表）
出題時全表 104 列 found=true、0 違規。EPS 多出位數代表被換算（例：由淨利 ÷ 股數自己算），淨利有小數代表單位被改成千元或百萬元。
```sql
SELECT stk_code, as_of, financials->'eps'->>'latest_quarter_value' AS eps_q, financials->'net_income'->>'latest_quarter_value' AS ni_q
FROM pop.raw_yearly_financials
WHERE (financials->'eps'->>'latest_quarter_value')::numeric * 100 <> round((financials->'eps'->>'latest_quarter_value')::numeric * 100)
   OR (financials->'net_income'->>'latest_quarter_value')::numeric <> round((financials->'net_income'->>'latest_quarter_value')::numeric)
```

### C2 reasonableness — 營業利益率在 ±100% 內、近四季營收為正、近四季淨利的絕對值不超過營收的 1.5 倍（全表）
門檻理由：季報曾出現單季純益率 146%（1103 處分利益，[Q050](Q050-gross-margin-accuracy-reasonableness.md) 已知限制），但 FinMind 有 TTM 的 22 列都在 1.5 倍內；營收與淨利的單位不一致（元 vs 千元）會差 1,000 倍。
```sql
SELECT stk_code, as_of, financials->>'operating_margin_pct' AS om,
       financials->>'revenue_ttm_from_financial_statements' AS revenue_ttm, financials->'net_income'->>'ttm' AS ni_ttm
FROM pop.raw_yearly_financials
WHERE (financials->>'operating_margin_pct')::numeric NOT BETWEEN -100 AND 100
   OR (financials->>'revenue_ttm_from_financial_statements')::numeric <= 0
   OR abs((financials->'net_income'->>'ttm')::numeric) > 1.5 * (financials->>'revenue_ttm_from_financial_statements')::numeric
```

### C3 cross-source — FinMind 最新一季單季 EPS = MOPS 同一季單季 EPS（全表，誤差 0.015：MOPS 的 Q2–Q4 是累計相減，[I001](../issues/I001-mops-quarterly-financials-ytd.md)）
兩個不同上游（FinMind TaiwanStockFinancialStatements vs MOPS t163sb04）。出題時 24 組可比對（都是 Q3）、最大差 0.01。
```sql
WITH f AS (
  SELECT stk_code, as_of, (financials->'eps'->>'latest_quarter_date')::date AS qd, (financials->'eps'->>'latest_quarter_value')::numeric AS eps
  FROM pop.raw_yearly_financials WHERE financials->'eps'->>'latest_quarter_value' IS NOT NULL
), m AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps FROM pop.mops_quarterly_financials WHERE eps IS NOT NULL
)
SELECT f.stk_code, f.qd, f.eps AS finmind, m.eps AS mops
FROM f JOIN m ON m.stk_code = f.stk_code AND m.fiscal_year = extract(year FROM f.qd) AND m.quarter = extract(quarter FROM f.qd)
WHERE abs(f.eps - m.eps) > 0.015
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
WITH f AS (
  SELECT stk_code, (financials->'eps'->>'latest_quarter_date')::date AS qd FROM pop.raw_yearly_financials
  WHERE financials->'eps'->>'latest_quarter_value' IS NOT NULL
)
SELECT count(*) FROM f JOIN (SELECT DISTINCT stk_code, fiscal_year, quarter FROM pop.mops_quarterly_financials WHERE eps IS NOT NULL) m
  ON m.stk_code = f.stk_code AND m.fiscal_year = extract(year FROM f.qd) AND m.quarter = extract(quarter FROM f.qd)
```

### C4 availability — 3 檔的 MOPS 季報 raw 都是 found=true，沒有 source_errors
C3 的另一邊；`mops_quarterly_financials` 過去只有剖析看可取得性。
```sql
SELECT stk_code, as_of, quarterly_financials->>'found' AS found, quarterly_financials ? 'source_errors' AS has_errors
FROM pop.raw_mops_quarterly_financials
WHERE stk_code IN ('2330','2317','2454')
  AND (quarterly_financials IS NULL OR quarterly_financials->>'found' <> 'true' OR quarterly_financials ? 'source_errors')
```

### C5 completeness — 3 檔在 2025-01-01、2026-01-01 都有 FinMind 列且營業利益率有值（決策的兩個時點）
```sql
SELECT s.stk_code, v.d AS as_of
FROM unnest(ARRAY['2330','2317','2454']) AS s(stk_code) CROSS JOIN (VALUES (DATE '2025-01-01'), (DATE '2026-01-01')) AS v(d)
WHERE NOT EXISTS (SELECT 1 FROM pop.raw_yearly_financials r WHERE r.stk_code = s.stk_code AND r.as_of = v.d
                  AND r.financials->>'operating_margin_pct' IS NOT NULL)
```

## 已知限制
- 沒有寫「近四季 EPS × 發行股數 ≈ 近四季淨利」：FinMind 的淨利含少數股權，2317 比值 1.117，而且只有 3 列可比。
- 營業利益率沒有 golden；季報的三率 accuracy 由 [Q050](Q050-gross-margin-accuracy-reasonableness.md) C1 負責。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1–C5 0 違規，C3 可比對 24 組 |
| 2026-11-30 | PASS | [run](../runs/2026-11-30_Q055.md) | 5／5 PASS；2330 本業改善（MOPS 重算 49.48% 相同），2454 轉弱 |
| 2026-12-21 | PASS 5／5 | [r146](../runs/2026-12-21_Q055_r146.md) | §10.7 第 6 條：原本 `crawl: []`（清空前資料已在庫），本輪寫成自足的 crawl 區塊後重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
