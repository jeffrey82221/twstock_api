---
id: Q063
title: 上櫃 6488、3105 的 2026Q3 EPS 比上一季加速還是轉弱？上櫃公司的季營收、季 EPS、毛利率和公司公布的一樣嗎？
strategy: growth             # §5.1 成長
status: passing
stocks: ["6488", "3105", "5483", "3264"]
window: {since: 2026-01-01, until: 2026-09-30}
pop_tables: [mops_quarterly_financials]
crawl:                       # 2026-12-05 資料庫清空後改成自足（README §10.7）；母體由 crawl_card.py 自動補
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["6488", "3105", "5483", "3264"]}
    order_by: ["quarter_end"]
    since: 2026-01-01
    budget: 12               # 3 季 × 4 檔（MOPS 上限 60）
issues: []
last_run: 2026-12-05
---

## 決策情境
2026Q3 單季 EPS 比 Q2 高 20% 以上 → 「獲利加速」，列入觀察；低 20% 以上 → 「獲利轉弱」；其餘不判斷。C1 FAIL 時結論不可信。

邊界案例：6488 2026Q2 有業外的世創評價收益（基期偏高）；3105 有聯茂的權益法收益；過去季報 accuracy 只驗過上市股（[Q012](Q012-annual-eps-accuracy.md)、[Q034](Q034-tsmc-quarterly-accuracy.md)、[Q037](Q037-foxconn-ytd-eps-accuracy.md)、[Q039](Q039-mediatek-q3-accuracy.md)、[Q050](Q050-gross-margin-accuracy-reasonableness.md)），這是第一次驗上櫃（MOPS 的 otc 頁）。

## 決策 SQL
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps FROM pop.mops_quarterly_financials
  WHERE stk_code IN ('6488','3105','5483','3264') AND fiscal_year = 2026 AND quarter IN (2, 3)
)
SELECT c.stk_code, p.eps AS eps_q2, c.eps AS eps_q3, round(100 * (c.eps / p.eps - 1), 1) AS qoq_pct,
       CASE WHEN c.eps >= 1.2 * p.eps THEN '獲利加速' WHEN c.eps <= 0.8 * p.eps THEN '獲利轉弱' ELSE '不判斷' END AS signal
FROM q c JOIN q p ON p.stk_code = c.stk_code AND p.quarter = 2
WHERE c.quarter = 3 ORDER BY c.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 上櫃 2026Q3 的季營收、季 EPS、毛利率 = 公司公布值（容許值依來源精度；EPS 0.015：Q2–Q4 是累計相減，[I001](../issues/I001-mops-quarterly-financials-ytd.md)）
管線的季報來自 MOPS t163sb04／06 的上櫃頁（`app/mops_quarterly_financials.py`），golden 是公司法說會、新聞稿的轉載，不經過 MOPS。3105 的 EPS：公司公布 4.55、DB 4.56（前三季累計 8.12 − 上半年 3.56，相減的捨入，同 README §7.1 的 2454 例子）。
```sql
WITH golden(stk_code, metric, value, tol) AS (VALUES
  ('6488', 'revenue_millions', 14870, 5),   -- 出處：科技新報 finance.technews.tw/2026/11/04/globalwafers-eps-reached-nt15-in-the-first-three-quarters/（合併營收 148.7 億元，精度 0.1 億），取得於 2026-11-30
  ('6488', 'eps', 3.13, 0.015),            -- 出處：同上；自由時報 ec.ltn.com.tw/article/breakingnews/5628085（每股盈餘 3.13 元）
  ('3105', 'revenue_millions', 5859, 0.5), -- 出處：優分析 uanalyze.com.tw/articles/3490457893（營收 58.59 億元），取得於 2026-11-30
  ('3105', 'eps', 4.55, 0.015),            -- 出處：自由時報 ec.ltn.com.tw/article/breakingnews/5621623（EPS 4.55 元）
  ('3105', 'gross_margin_pct', 37.4, 0.05) -- 出處：優分析 uanalyze.com.tw/articles/5313758733（合併毛利率 37.4%）
), m AS (
  SELECT DISTINCT stk_code, revenue_millions, eps, gross_margin_pct FROM pop.mops_quarterly_financials
  WHERE stk_code IN ('6488','3105') AND fiscal_year = 2026 AND quarter = 3
), d AS (
  SELECT g.*, CASE g.metric WHEN 'revenue_millions' THEN m.revenue_millions WHEN 'eps' THEN m.eps ELSE m.gross_margin_pct END AS db
  FROM golden g LEFT JOIN m USING (stk_code)
)
SELECT stk_code, metric, value AS golden, db FROM d WHERE db IS NULL OR abs(db - value) > tol
```
可比對列數（預期 2 家）：
```sql
SELECT count(*) FROM (SELECT DISTINCT stk_code FROM pop.mops_quarterly_financials
                      WHERE stk_code IN ('6488','3105') AND fiscal_year = 2026 AND quarter = 3 AND eps IS NOT NULL) m
```

### C2 completeness — 4 檔 2026Q1–Q3 每季都有營收與 EPS
```sql
SELECT s.stk_code, q
FROM unnest(ARRAY['6488','3105','5483','3264']) AS s(stk_code) CROSS JOIN generate_series(1, 3) AS q
WHERE NOT EXISTS (SELECT 1 FROM pop.mops_quarterly_financials m WHERE m.stk_code = s.stk_code AND m.fiscal_year = 2026 AND m.quarter = q
                  AND m.revenue_millions IS NOT NULL AND m.eps IS NOT NULL)
```

### C3 uniqueness — 同一季只出現在一個 as_of（4 檔；[I019](../issues/I019-financial-q3-frozen-as-previous-quarter.md) 的失效模式）
```sql
SELECT stk_code, fiscal_year, quarter, array_agg(as_of ORDER BY as_of) AS as_ofs
FROM pop.mops_quarterly_financials
WHERE stk_code IN ('6488','3105','5483','3264') AND fiscal_year IS NOT NULL
GROUP BY 1, 2, 3 HAVING count(*) > 1
```

### C4 point-in-time — 可得日不晚於取樣日（4 檔）
```sql
SELECT stk_code, as_of, fiscal_year, quarter, available_date
FROM pop.mops_quarterly_financials
WHERE stk_code IN ('6488','3105','5483','3264') AND (available_date IS NULL OR available_date > as_of)
```

## 已知限制
- 5483、3264 沒有找到可信的 2026Q3 公司公布值（搜尋結果只有預估或 2025 年數字），不放進 golden。
- 6488 有「排除業外與擴產專案」的毛利率口徑（33.9%），和一般認列的 19.99% 定義不同，不放進 golden（README §7.1）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-30 | PASS（d） | — | 出題試跑：C1 5 個值相符（3105 EPS 差 0.01，相減捨入），C2–C4 0 違規 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q063.md) | 資料庫清空後重爬 12 列；3105、3264 獲利加速（3264 EPS 3.10 抽查相符） |
| 2026-12-21 | PASS 4／4 | [r143](../runs/2026-12-21_Q063_r143.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
