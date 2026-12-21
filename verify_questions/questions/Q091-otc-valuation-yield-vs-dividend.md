---
id: Q091
title: 環球晶、世界、穩懋（上櫃）在 2026-11-05 的殖利率有 3% 以上嗎？櫃買中心估值的殖利率乘收盤價，對得上股利表同一股利年度的現金股利合計（半年配要兩次相加）嗎？股利表的息值對得上櫃買中心除權除息計算結果表嗎？
strategy: income             # §5.1 收益
status: passing
stocks: ["6488", "5347", "3105"]
window: {since: 2025-06-01, until: 2026-11-05}
pop_tables: [company_valuation, dividend]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["6488", "5347", "3105"]}
    order_by: ["valuation_date"]
    since: 2026-11-05
    until: 2026-11-05
    budget: 3                # TPEx peQryDate 日檔跨股共用
  - seed: company_finmind_list
    filters: {stk_code: ["6488", "5347", "3105"]}
    budget: 3                # FinMind 股利歷史（raw_dividend_history），dividend_event_list 的母體
  - seed: dividend_event_list
    filters: {stk_code: ["6488", "5347", "3105"]}
    order_by: ["reference_date"]
    since: 2025-06-01
    budget: 7                # FinMind；6488 半年配 3 次、5347 與 3105 年配各 2 次（FinMind 合計 10 ≤ 20）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-11-05。殖利率（TPEx peQryDate）≥ 3% → 列入高殖利率名單；否則不動作。

**品質目的**：Q090 的上櫃版。上櫃估值走 TPEx `peQryDate`（`app/valuation_source.py` 的上櫃分支），股利走 FinMind，兩個上游；6488 環球晶半年配，股利年度 114 要把兩次配息相加，可以抓到股利年度對錯（只取最近一次、或把 113 年下半年算進來）。

邊界案例：
- 6488 半年配（TPEx exDailyQ）：2025-07-16 6.0 元、2025-12-31 2.0 元、2026-07-16 5.7 元。**推測**（出題時沒有股利表的列可看）：2025-12-31 的 2.0 是 114 年上半年、2026-07-16 的 5.7 是 114 年下半年，股利年度 114 合計 7.7 元；執行時以股利表的 `dividend_year` 確認。
- 5347 年配，息值帶 6 位小數（4.473773），是盈餘轉增資或股數調整後的實際配發率。
- 殖利率到 0.01%：反推的每股股利誤差上限是收盤價 × 0.005%。

## 決策 SQL
```sql
SELECT s.stk_code, v.as_of, v.close_price, v.dividend_yield_pct, v.dividend_year,
       CASE WHEN v.dividend_yield_pct IS NULL THEN '資料不足' WHEN v.dividend_yield_pct >= 3 THEN '列入高殖利率名單' ELSE '不動作' END AS signal
FROM unnest(ARRAY['6488','5347','3105']) AS s(stk_code)
LEFT JOIN pop.company_valuation v ON v.stk_code = s.stk_code AND v.as_of = DATE '2026-11-05'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 cross-source — 收盤價 × 殖利率 = 股利表同一股利年度的現金股利合計（誤差：收盤價 × 0.005% + 0.000001）
TPEx 的股利年度 `114` 對股利表 `dividend_year LIKE '114年%'`（年配一列、半年配兩列）。
```sql
WITH v AS (
  SELECT stk_code, close_price, dividend_yield_pct, dividend_year, close_price * dividend_yield_pct / 100 AS dps_implied
  FROM pop.company_valuation WHERE stk_code IN ('6488','5347','3105') AND as_of = DATE '2026-11-05'
), d AS (
  SELECT v.stk_code, sum(x.cash_dividend) AS cash_sum, count(x.*) AS n
  FROM v LEFT JOIN (SELECT DISTINCT stk_code, dividend_year, cash_dividend, cash_ex_dividend_date FROM pop.dividend) x
    ON x.stk_code = v.stk_code AND x.dividend_year LIKE v.dividend_year || '年%'
  GROUP BY v.stk_code
)
SELECT v.stk_code, v.dividend_year, v.close_price, v.dividend_yield_pct, round(v.dps_implied::numeric, 4) AS dps_implied, d.cash_sum, d.n
FROM v JOIN d USING (stk_code)
WHERE d.cash_sum IS NULL OR abs(v.dps_implied - d.cash_sum) > v.close_price * 0.00005 + 0.000001
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.company_valuation v
WHERE v.stk_code IN ('6488','5347','3105') AND v.as_of = DATE '2026-11-05' AND v.dividend_yield_pct IS NOT NULL
  AND EXISTS (SELECT 1 FROM pop.dividend d WHERE d.stk_code = v.stk_code AND d.dividend_year LIKE v.dividend_year || '年%')
```

### C2 accuracy — 股利表的現金股利 = 櫃買中心除權除息計算結果表的息值（誤差 0.000001）
golden 取自 `tpex.org.tw/www/zh-tw/bulletin/exDailyQ?startDate=2025/06/01&endDate=2026/10/31&response=json`（2026-12-05 取得），依除息日對應；管線走 FinMind（README §7.1 accuracy 第 1 類）。
```sql
WITH golden(stk_code, ex_date, cash) AS (VALUES
  ('3105', DATE '2025-06-13', 1.0), ('3105', DATE '2026-06-11', 2.0),
  ('5347', DATE '2025-07-04', 4.498203), ('5347', DATE '2026-07-06', 4.473773),
  ('6488', DATE '2025-07-16', 6.0), ('6488', DATE '2025-12-31', 2.0), ('6488', DATE '2026-07-16', 5.7)
)
SELECT g.stk_code, g.ex_date, d.cash_dividend, g.cash AS tpex
FROM golden g LEFT JOIN (SELECT DISTINCT stk_code, cash_ex_dividend_date, cash_dividend FROM pop.dividend) d
  ON d.stk_code = g.stk_code AND d.cash_ex_dividend_date = g.ex_date
WHERE d.cash_dividend IS NULL OR abs(d.cash_dividend - g.cash) >= 0.000001
```
可比對列數（預期 7）：
```sql
SELECT count(DISTINCT (stk_code, cash_ex_dividend_date)) FROM pop.dividend
WHERE (stk_code, cash_ex_dividend_date) IN (('3105', DATE '2025-06-13'), ('3105', DATE '2026-06-11'), ('5347', DATE '2025-07-04'),
  ('5347', DATE '2026-07-06'), ('6488', DATE '2025-07-16'), ('6488', DATE '2025-12-31'), ('6488', DATE '2026-07-16'))
```

### C3 completeness — 三檔在 2026-11-05 都有殖利率與股利年度；股利表有該股利年度的列（6488 兩列）
```sql
SELECT s.stk_code, v.dividend_yield_pct, v.dividend_year,
       (SELECT count(DISTINCT d.dividend_year) FROM pop.dividend d WHERE d.stk_code = s.stk_code AND d.dividend_year LIKE v.dividend_year || '年%') AS n_div
FROM (VALUES ('6488', 2), ('5347', 1), ('3105', 1)) AS s(stk_code, expected_n)
LEFT JOIN pop.company_valuation v ON v.stk_code = s.stk_code AND v.as_of = DATE '2026-11-05'
WHERE v.dividend_yield_pct IS NULL OR v.dividend_year IS NULL
   OR (SELECT count(DISTINCT d.dividend_year) FROM pop.dividend d WHERE d.stk_code = s.stk_code AND d.dividend_year LIKE v.dividend_year || '年%') <> s.expected_n
```

### C4 point-in-time — 估值的資料日不晚於取樣日；股利年度內每一列的公告日都不晚於 T（2026-11-05）
```sql
SELECT 'valuation' AS what, v.stk_code, v.data_date AS d FROM pop.company_valuation v
WHERE v.stk_code IN ('6488','5347','3105') AND v.as_of = DATE '2026-11-05' AND v.data_date > v.as_of
UNION ALL
SELECT 'dividend', d.stk_code, d.announcement_date FROM pop.dividend d
JOIN pop.company_valuation v ON v.stk_code = d.stk_code AND v.as_of = DATE '2026-11-05' AND d.dividend_year LIKE v.dividend_year || '年%'
WHERE d.announcement_date IS NULL OR d.announcement_date > DATE '2026-11-05'
```

## 已知限制
- 6488 的股利年度歸屬是推測（見邊界案例），C3 的期待列數 2 以此為準；執行時若股利表的年度標示不同，先確認再改斷言。
- 只看 3 檔、一個取樣日；股利年度切換時點沒有驗。
- exDailyQ 的息值是捨去還是四捨五入未確認；門檻 0.000001 兩種都容得下。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；沒有 WARN；估值、股利都還沒爬：C1、C2 INCONCLUSIVE，C3 3 列 FAIL，C4 0 列（空集合）；dry-run 估值 3、FinMind 股利歷史 3（股利事件要等歷史進來才算得出，第一次 dry-run 漏了 company_finmind_list） |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q091_r91.md) | 第一次執行（第 91 輪）：補爬估值 2、FinMind 股利歷史 3、股利事件 7 列；C1 3／3 可比對、C2 7／7；5347 殖利率 3.55% → 列入高殖利率名單 |
| 2026-12-21 | PASS 4／4 | [r145](../runs/2026-12-21_Q091_r145.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 4 列 |
