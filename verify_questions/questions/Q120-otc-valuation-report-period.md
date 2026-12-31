---
id: Q120
title: 環球晶 2026-12-04 的本益比 32.55 倍，高於 2025 年以來自己的中位數嗎（以 TPEx 公布的財報基準季判讀）？上櫃估值有沒有存 TPEx 公布的「財報年/季」（2025-01-02 起）、格式和上市一樣、值等於 TPEx 網頁，全表財報基準季落後資料日 1 ～ 3 季？
strategy: valuation          # §5.1 估值（上櫃本益比分位；上櫃估值財報基準）
status: passing
stocks: ["6488", "5314", "5904", "6548", "8932"]
window: {since: 2025-01-02, until: 2026-12-04}
pop_tables: [company_valuation, company_basic_info_list]
crawl:
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["6488", "5314", "5904", "6548", "8932"]}
    order_by: ["valuation_date"]
    since: 2025-01-01
    until: 2026-12-05
    budget: 92               # 第 136 輪：重建後 5 檔 2025-01 起缺 92 列（卡片原寫「已在庫」錯了），本輪先補 30；修復後補齊
issues: [I055]
last_run: 2026-12-31
---

## 決策情境
決策時點 T = 2026-12-04。環球晶（6488，上櫃）當天本益比高於 2025-01 以來每月取樣本益比的中位數 → 「偏貴」，否則「不貴」；當天的財報基準季（TPEx「財報年/季」）沒有值 → 只能判讀本益比數字、不知道用的是哪一季 EPS，標「基準不明」。

**品質目的**：[I025](../issues/I025-valuation-drops-report-period.md) 為上市（TWSE BWIBBU_d）補了「財報年/季」，當時 TPEx peQryDate 沒有這欄，`app/valuation_source.py` 把上櫃的 `financial_report_period` 固定成 None。2026-12-21 直接讀 TPEx：**2025-01-02 起** peQryDate 多了第 8 欄「財報年/季」（例 `115Q3`；2024-12-30 還是 7 欄）。出題時上櫃 42 列（其中 2025-01-02 起 28 列）全部 NULL、上市 116 列全部有值。

## 決策 SQL
```sql
WITH v AS (SELECT DISTINCT stk_code, data_date, per, financial_report_period FROM pop.company_valuation
           WHERE stk_code = '6488' AND data_date BETWEEN DATE '2025-01-02' AND DATE '2026-12-04' AND per IS NOT NULL)
SELECT t.data_date, t.per, t.financial_report_period,
       (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY per) FROM v) AS median_per,
       CASE WHEN t.financial_report_period IS NULL THEN '基準不明'
            WHEN t.per > (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY per) FROM v) THEN '偏貴' ELSE '不貴' END AS signal
FROM v t WHERE t.data_date = DATE '2026-12-04'
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 全表：上櫃 2025-01-02 起（TPEx peQryDate 有「財報年/季」）每列都有財報基準季
```sql
SELECT DISTINCT v.stk_code, v.data_date FROM pop.company_valuation v JOIN pop.company_basic_info_list b USING (stk_code)
WHERE b.market = '上櫃' AND v.data_date >= DATE '2025-01-02' AND v.per IS NOT NULL AND v.financial_report_period IS NULL
```

### C2 consistency — 全表：上市、上櫃的財報基準季格式一樣（民國年／季，例 `115/3`）
```sql
SELECT DISTINCT stk_code, data_date, financial_report_period FROM pop.company_valuation
WHERE financial_report_period IS NOT NULL AND financial_report_period !~ '^[0-9]{2,3}/[1-4]$'
```

### C3 accuracy — 三天的本益比、淨值比、殖利率、股利年度、財報基準季 = TPEx peQryDate 網頁（2026-12-21 讀）
golden：6488 2026-11-05 27.38／2.79／1.37／114／115Q2；6488 2026-12-04 32.55／2.09／1.33／114／115Q3；5314 2026-12-04 23.18／13.51／154.99／114／115Q3（殖利率 154.99% 是 TPEx 公布值，見已知限制）。
```sql
WITH g(stk_code, data_date, per, pbr, yld, dy, period) AS (VALUES
  ('6488', DATE '2026-11-05', 27.38, 2.79, 1.37, '114', '115/2'),
  ('6488', DATE '2026-12-04', 32.55, 2.09, 1.33, '114', '115/3'),
  ('5314', DATE '2026-12-04', 23.18, 13.51, 154.99, '114', '115/3'))
SELECT g.*, v.per AS db_per, v.pbr AS db_pbr, v.dividend_yield_pct AS db_yld, v.dividend_year AS db_dy, v.financial_report_period AS db_period
FROM g LEFT JOIN (SELECT DISTINCT stk_code, data_date, per, pbr, dividend_yield_pct, dividend_year, financial_report_period FROM pop.company_valuation) v
  ON v.stk_code = g.stk_code AND v.data_date = g.data_date
WHERE v.stk_code IS NULL OR v.per IS DISTINCT FROM g.per OR v.pbr IS DISTINCT FROM g.pbr OR v.dividend_yield_pct IS DISTINCT FROM g.yld
   OR v.dividend_year IS DISTINCT FROM g.dy OR v.financial_report_period IS DISTINCT FROM g.period
```

### C4 reasonableness — 全表：財報基準季落後資料日 1 ～ 3 季（不會用到還沒結束的季、也不會舊超過一年；沒有本益比也沒有淨值比的列，官方表印的是舊季別，不檢查）
```sql
SELECT DISTINCT stk_code, data_date, financial_report_period FROM pop.company_valuation
WHERE financial_report_period ~ '^[0-9]{2,3}/[1-4]$' AND (per IS NOT NULL OR pbr IS NOT NULL)
  AND ((EXTRACT(YEAR FROM data_date) * 4 + EXTRACT(QUARTER FROM data_date))
       - ((split_part(financial_report_period, '/', 1)::INT + 1911) * 4 + split_part(financial_report_period, '/', 2)::INT)) NOT BETWEEN 1 AND 3
```

## 已知限制
- 5314 世紀*（面額 0.5 元）2026-12-04 殖利率 154.99%、每股股利 31.62 元是 TPEx 公布值（L0），本題照存、不判斷。
- TPEx 2024-12-30 以前沒有「財報年/季」，上櫃那段 NULL 是正確的（C1 只查 2025-01-02 起）。

## 歷史
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-21 | 試跑（d） | — | 出題（第 136 輪）：SQL 都可執行、沒有 WARN §5.2；C1 FAIL 28、C3 FAIL 3 |
| 2026-12-21 | FAIL（C1 57、C3 3） | [r136](../runs/2026-12-21_Q120_r136.md) | 第一次正式執行：上櫃 2025-01-02 起財報基準季全 NULL（[I055](../issues/I055-otc-valuation-drops-tpex-report-period.md)，S3）；補爬 30 列重建後缺的取樣月 |
| 2026-12-21 | PASS 4／4 | [r137](../runs/2026-12-21_Q120_r137.md) | 修復同步：I055 closed（`1892475`） |
| 2026-12-31 | 4／4 PASS | [run](../runs/2026-12-31_Q120_r162.md) | 第 162 輪：C4 不檢查沒有本益比也沒有淨值比的列 |
