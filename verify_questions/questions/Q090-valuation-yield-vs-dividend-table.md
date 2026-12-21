---
id: Q090
title: 2330、2412、2886、2603 在 2026-11-05 的殖利率有 4% 以上嗎？估值的殖利率乘收盤價，對得上股利表同一股利年度的現金股利合計嗎？股利表的息值對得上證交所除權除息計算結果表嗎？
strategy: income             # §5.1 收益
status: passing
stocks: ["2330", "2412", "2886", "2603"]
window: {since: 2025-09-01, until: 2026-11-05}
pop_tables: [company_valuation, dividend]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2330", "2412", "2886", "2603"]}
    order_by: ["valuation_date"]
    since: 2026-11-05
    until: 2026-11-05
    budget: 4                # TWSE BWIBBU_d 日檔跨股共用；2330、2886 出題時已在庫（第 89 輪補 2412、2603 2 列）
  - seed: dividend_event_list
    filters: {stk_code: ["2330", "2412", "2886", "2603"]}
    order_by: ["reference_date"]
    since: 2025-09-01
    budget: 4                # FinMind；出題時四檔都已在庫（Q077 等）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-11-05。殖利率（TWSE BWIBBU）≥ 4% → 列入高殖利率名單；否則不動作。

**品質目的**：殖利率是 TWSE 用「股利年度」的現金股利 ÷ 收盤價算的，`company_valuation.dps` 是 adapter 由收盤價 × 殖利率反推（README §7.2 已知推導欄位）。拿它和股利表（FinMind）同一股利年度的現金股利合計比，是兩個上游、兩個 adapter 的跨來源一致性；季配息的 2330 要把四季加起來，可以抓到股利年度對錯（例：只取最近一季、或把 115 年第 1 季算進 114 年）。

邊界案例：
- 2330 季配息：BWIBBU 股利年度 114 對應股利表的「114年第1季」～「114年第4季」四列（除息日 2025-09-16 ～ 2026-06-11），合計 22.0 元。
- 2603 2025 年起股利大減（113 年 32.5 元 → 114 年 16 元），用錯股利年度殖利率會差一倍。
- 殖利率到 0.01%：反推的每股股利誤差上限是收盤價 × 0.005%（2330 收盤 2,240 元時是 0.112 元）。
- TWT49U 的息值**捨去**到小數第 6 位（2330 2025-09-16：股利表 5.00001754、TWT49U 5.000017），不是四捨五入。

## 決策 SQL
```sql
SELECT s.stk_code, v.as_of, v.close_price, v.dividend_yield_pct, v.dividend_year,
       CASE WHEN v.dividend_yield_pct IS NULL THEN '資料不足' WHEN v.dividend_yield_pct >= 4 THEN '列入高殖利率名單' ELSE '不動作' END AS signal
FROM unnest(ARRAY['2330','2412','2886','2603']) AS s(stk_code)
LEFT JOIN pop.company_valuation v ON v.stk_code = s.stk_code AND v.as_of = DATE '2026-11-05'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 cross-source — 收盤價 × 殖利率 = 股利表同一股利年度的現金股利合計（誤差：收盤價 × 0.005% + 0.000001）
估值走 TWSE BWIBBU_d（`app/valuation_source.py`），股利走 FinMind TaiwanStockDividend（`app/sources.py`），兩個上游。BWIBBU 的股利年度 `114` 對股利表 `dividend_year LIKE '114年%'`（年配一列、季配四列）。
```sql
WITH v AS (
  SELECT stk_code, close_price, dividend_yield_pct, dividend_year, close_price * dividend_yield_pct / 100 AS dps_implied
  FROM pop.company_valuation WHERE stk_code IN ('2330','2412','2886','2603') AND as_of = DATE '2026-11-05'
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
可比對列數（預期 4）：
```sql
SELECT count(*) FROM pop.company_valuation v
WHERE v.stk_code IN ('2330','2412','2886','2603') AND v.as_of = DATE '2026-11-05' AND v.dividend_yield_pct IS NOT NULL
  AND EXISTS (SELECT 1 FROM pop.dividend d WHERE d.stk_code = v.stk_code AND d.dividend_year LIKE v.dividend_year || '年%')
```

### C2 accuracy — 股利表的現金股利 = 證交所除權除息計算結果表（TWT49U）的息值（誤差 0.000001，TWT49U 捨去到 6 位）
golden 取自 `twse.com.tw/rwd/zh/exRight/TWT49U?startDate=20251201&endDate=20260831&response=json` 與 `startDate=20250901&endDate=20250930`（2026-12-05 取得），依除息日對應；管線走 FinMind（README §7.1 accuracy 第 1 類）。Q014 對 2330 做過同樣比對（清空前），本題加上 2412、2886、2603 的 2026 年除息。
```sql
WITH golden(stk_code, ex_date, cash) AS (VALUES
  ('2330', DATE '2025-09-16', 5.000017), ('2330', DATE '2025-12-11', 5.000011), ('2330', DATE '2026-03-17', 6.000035),
  ('2330', DATE '2026-06-11', 6.000035), ('2603', DATE '2026-06-17', 16.0), ('2412', DATE '2026-07-09', 5.2),
  ('2886', DATE '2026-08-13', 1.75)
)
SELECT g.stk_code, g.ex_date, d.cash_dividend, g.cash AS twse
FROM golden g LEFT JOIN (SELECT DISTINCT stk_code, cash_ex_dividend_date, cash_dividend FROM pop.dividend) d
  ON d.stk_code = g.stk_code AND d.cash_ex_dividend_date = g.ex_date
WHERE d.cash_dividend IS NULL OR abs(d.cash_dividend - g.cash) >= 0.000001
```
可比對列數（預期 7）：
```sql
SELECT count(DISTINCT (stk_code, cash_ex_dividend_date)) FROM pop.dividend
WHERE (stk_code, cash_ex_dividend_date) IN (('2330', DATE '2025-09-16'), ('2330', DATE '2025-12-11'), ('2330', DATE '2026-03-17'),
  ('2330', DATE '2026-06-11'), ('2603', DATE '2026-06-17'), ('2412', DATE '2026-07-09'), ('2886', DATE '2026-08-13'))
```

### C3 completeness — 四檔在 2026-11-05 都有殖利率與股利年度；股利表有該股利年度的列（2330 四季都在）
```sql
SELECT s.stk_code, v.dividend_yield_pct, v.dividend_year,
       (SELECT count(DISTINCT d.dividend_year) FROM pop.dividend d WHERE d.stk_code = s.stk_code AND d.dividend_year LIKE v.dividend_year || '年%') AS n_div
FROM (VALUES ('2330', 4), ('2412', 1), ('2886', 1), ('2603', 1)) AS s(stk_code, expected_n)
LEFT JOIN pop.company_valuation v ON v.stk_code = s.stk_code AND v.as_of = DATE '2026-11-05'
WHERE v.dividend_yield_pct IS NULL OR v.dividend_year IS NULL
   OR (SELECT count(DISTINCT d.dividend_year) FROM pop.dividend d WHERE d.stk_code = s.stk_code AND d.dividend_year LIKE v.dividend_year || '年%') <> s.expected_n
```

### C4 point-in-time — 估值的資料日不晚於取樣日；股利年度內每一列的公告日都不晚於 T（2026-11-05）
殖利率在 T 當天才能用到 T 以前公告的股利；股利表若有公告日晚於 T 的列被算進同一股利年度，回測就用到了未來資訊。
```sql
SELECT 'valuation' AS what, v.stk_code, v.data_date AS d FROM pop.company_valuation v
WHERE v.stk_code IN ('2330','2412','2886','2603') AND v.as_of = DATE '2026-11-05' AND v.data_date > v.as_of
UNION ALL
SELECT 'dividend', d.stk_code, d.announcement_date FROM pop.dividend d
JOIN pop.company_valuation v ON v.stk_code = d.stk_code AND v.as_of = DATE '2026-11-05' AND d.dividend_year LIKE v.dividend_year || '年%'
WHERE d.announcement_date IS NULL OR d.announcement_date > DATE '2026-11-05'
```

## 已知限制
- `dps` 欄位本身是推導值（收盤價 × 殖利率），C1 不用它，直接用收盤價 × 殖利率，避免和 adapter 同一段算式比。
- 只看 4 檔、一個取樣日；股利年度切換（每年 TWSE 何時把股利年度從 113 換到 114）沒有驗。
- TWT49U 只涵蓋 2025-09 ～ 2026-08 的除息日；2330 115 年第 1 季（2026-09-16）不在 C2。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；沒有 WARN；C2 7／7 已對上（股利表已在庫）；C1 2／4 可比對、0 違規（2330 反推 21.952 vs 四季合計 22.0、2886 1.75＝1.75）；2412、2603 的 11-05 估值還沒爬，C3 2 列 FAIL；C4 0 違規；dry-run 估值 2、股利 0 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q090_r89.md) | 第一次執行（第 89 輪）：補爬估值 2 列（2412、2603）；C1 4／4 可比對（2412 161.5 × 3.22% = 5.20、2603 259 × 6.18% = 16.01 對股利表 114 年合計）；C2 7／7；2603 殖利率 6.18% → 列入高殖利率名單 |
| 2026-12-21 | PASS 4／4 | [r145](../runs/2026-12-21_Q090_r145.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 1 列 |
