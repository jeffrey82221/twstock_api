---
id: Q059
title: 上櫃 5483、3105、3264、6488 的本益比在 11 月是否比 10 月修正超過 20%？DB 的上櫃 PER、PBR、殖利率和櫃買中心個股查詢一樣嗎？
strategy: valuation          # §5.1 估值
status: passing
stocks: ["5483", "3105", "3264", "6488"]
window: {since: 2025-12-01, until: 2026-11-30}
pop_tables: [company_valuation]
crawl:
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["5483", "3105", "3264", "6488"]}
    order_by: ["valuation_date"]
    since: 2025-12-01        # 出題時（2026-11-30）窗口內 48 列都已爬（Q024、Q030 等）
    budget: 8                # TPEx peQryDate
issues: []
last_run: 2026-11-30
---

## 決策情境
2026-11-05 的 PER 比 10-05 低 20% 以上 → 「估值修正」，等 EPS 基準換季後再評估是否進場；高 20% 以上 → 「估值擴張」，不追價；其餘不判斷。C1 FAIL 時結論不可信。

邊界案例：3264 在 11 月換成 115Q3 的 EPS 基準（「財報年季」欄），PER 下降有一部分是 EPS 上修；6488 一個月股價腰斬（[Q001](Q001-valuation-per-percentile.md) run）。

## 決策 SQL
```sql
WITH v AS (
  SELECT stk_code, as_of, per FROM pop.company_valuation
  WHERE stk_code IN ('5483','3105','3264','6488') AND as_of IN (DATE '2026-10-05', DATE '2026-11-05')
)
SELECT c.stk_code, p.per AS per_1005, c.per AS per_1105, round(100 * (c.per / p.per - 1), 1) AS change_pct,
       CASE WHEN c.per <= 0.8 * p.per THEN '估值修正' WHEN c.per >= 1.2 * p.per THEN '估值擴張' ELSE '不判斷' END AS signal
FROM v c JOIN v p ON p.stk_code = c.stk_code AND p.as_of = DATE '2026-10-05'
WHERE c.as_of = DATE '2026-11-05' ORDER BY c.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 上櫃 PER、PBR、殖利率 = 櫃買中心「上櫃股票個股本益比、殖利率、股價淨值比（依代碼查詢）」，完全相等
golden 來自 `tpex.org.tw/www/zh-tw/afterTrading/peQryStock?code=<代號>&date=<YYYY/MM/DD>`（個股月查詢），管線用的是 `afterTrading/peQryDate`（全市場日查詢，`app/valuation_source.py`）。同一份統計的不同 endpoint，驗的是 adapter（上櫃版的 [Q041](Q041-valuation-accuracy-bwibbu-stock.md)）。
```sql
WITH golden(stk_code, data_date, per, pbr, yield_pct) AS (VALUES
  ('5483', DATE '2026-09-04', 20.46, 2.20, 1.91),   -- 出處：tpex.org.tw/www/zh-tw/afterTrading/peQryStock?code=5483&date=2026/09/01（及 10、11 月），取得於 2026-11-29
  ('5483', DATE '2026-10-05', 23.91, 2.58, 1.63),
  ('5483', DATE '2026-11-05', 16.50, 1.78, 2.36),
  ('3105', DATE '2026-09-04', 52.82, 4.35, 0.44),   -- 出處：同上，code=3105
  ('3105', DATE '2026-10-05', 72.27, 5.95, 0.33),
  ('3105', DATE '2026-11-05', 53.00, 4.36, 0.44),
  ('3264', DATE '2026-09-04', 29.63, 5.48, 1.85),   -- 出處：同上，code=3264
  ('3264', DATE '2026-10-05', 31.53, 5.83, 1.74),
  ('3264', DATE '2026-11-05', 19.99, 3.61, 2.34),
  ('6488', DATE '2026-09-04', 47.62, 4.85, 0.78),   -- 出處：同上，code=6488
  ('6488', DATE '2026-10-05', 57.28, 5.83, 0.65),
  ('6488', DATE '2026-11-05', 27.38, 2.79, 1.37)
)
SELECT g.stk_code, g.data_date, g.per, v.per AS db_per, g.pbr, v.pbr AS db_pbr, g.yield_pct, v.dividend_yield_pct AS db_yield
FROM golden g
LEFT JOIN pop.company_valuation v ON v.stk_code = g.stk_code AND v.data_date = g.data_date
WHERE v.stk_code IS NULL OR v.per IS DISTINCT FROM g.per OR v.pbr IS DISTINCT FROM g.pbr OR v.dividend_yield_pct IS DISTINCT FROM g.yield_pct
```
可比對列數（預期 12）：
```sql
SELECT count(*) FROM pop.company_valuation
WHERE stk_code IN ('5483','3105','3264','6488') AND data_date IN (DATE '2026-09-04', DATE '2026-10-05', DATE '2026-11-05')
```

### C2 completeness — 4 檔每月 5 日都有一筆，且 PBR、殖利率有值（2025-12 起）
```sql
WITH expected AS (
  SELECT s.stk_code, (date_trunc('month', g) + INTERVAL '4 days')::date AS as_of
  FROM unnest(ARRAY['5483','3105','3264','6488']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2025-12-01', CURRENT_DATE, INTERVAL '1 month') AS g
)
SELECT e.stk_code, e.as_of AS missing_as_of
FROM expected e
LEFT JOIN pop.company_valuation v ON v.stk_code = e.stk_code AND v.as_of = e.as_of
WHERE e.as_of <= CURRENT_DATE AND (v.stk_code IS NULL OR v.pbr IS NULL OR v.dividend_yield_pct IS NULL)
```

### C3 uniqueness — 同一實際資料日只出現在一個 as_of（4 檔；假日回溯時相鄰取樣可能對到同一天）
```sql
SELECT stk_code, data_date, array_agg(as_of ORDER BY as_of) AS as_ofs
FROM pop.company_valuation
WHERE stk_code IN ('5483','3105','3264','6488')
GROUP BY 1, 2 HAVING count(*) > 1
```

### C4 point-in-time — 實際資料日不晚於取樣日、最多回溯 12 天（春節最長休市）
```sql
SELECT stk_code, as_of, data_date
FROM pop.company_valuation
WHERE stk_code IN ('5483','3105','3264','6488') AND as_of >= DATE '2025-12-01'
  AND (data_date IS NULL OR data_date > as_of OR data_date < as_of - 12)
```

## 已知限制
- C1 的 golden 與管線同為櫃買中心發布，驗的是 adapter，不是櫃買中心的計算。
- 個股查詢另有「股利年度」「財報年季」兩欄，`company_valuation` 沒有收（[I025](../issues/I025-valuation-drops-report-period.md)）；3264 的 PER 在 11 月因換 115Q3 基準大降，DB 看不出原因。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-30 | PASS（d） | — | 出題試跑：C1 12／12 相符，C2–C4 0 違規；4 檔都是估值修正 |
| 2026-11-30 | PASS | [run](../runs/2026-11-30_Q059.md) | 4／4 PASS；4 檔估值修正 27–52% |
| 2026-12-21 | PASS 4／4 | [r140](../runs/2026-12-21_Q059_r140.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
