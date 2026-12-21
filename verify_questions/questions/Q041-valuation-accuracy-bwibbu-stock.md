---
id: Q041
title: 2330、2317、2454、2882、1101 誰符合「殖利率 ≥ 3% 且 PBR ≤ 1.5」的存股條件？DB 的 PER、PBR、殖利率和 TWSE 個股月查詢一樣嗎？
strategy: valuation          # §5.1 估值
status: passing
stocks: ["2330", "2317", "2454", "2882", "1101"]
window: {since: 2025-12-01, until: 2026-11-29}
pop_tables: [company_valuation]
crawl:
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["valuation_date"]
    since: 2025-12-01        # 出題時（2026-11-29）窗口內 60 列都已爬；之後每月新增 5 列
    budget: 15               # TWSE BWIBBU_d；第 137 輪：重建後窗口內缺 15 列（2454 等），一次補齊
issues: []
last_run: 2026-12-21
---

## 決策情境
最新取樣日（2026-11-05）殖利率 ≥ 3% 且 PBR ≤ 1.5、且 PER 不是 NULL（沒有虧損）→ 列入存股觀察；PER 為 NULL → 排除（虧損期間不存股）。C1 FAIL 時結論不可信。

邊界案例：1101 近期虧損，TWSE 的 PER 是「-」，DB 應為 NULL（不是 0，也不是缺列）；2882 是金控。

## 決策 SQL
```sql
SELECT stk_code, as_of, per, pbr, dividend_yield_pct,
       CASE WHEN per IS NULL THEN '排除（虧損）'
            WHEN dividend_yield_pct >= 3 AND pbr <= 1.5 THEN '存股觀察'
            ELSE '不列入' END AS signal
FROM pop.company_valuation
WHERE stk_code IN ('2330','2317','2454','2882','1101') AND as_of = DATE '2026-11-05'
ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — PER、PBR、殖利率 = TWSE 個股日本益比、殖利率及股價淨值比（以個股月查詢），完全相等（兩邊都是 2 位小數）
golden 來自 `rwd/zh/afterTrading/BWIBBU?stockNo=<代號>`（個股月查詢），管線用的是 `exchangeReport/BWIBBU_d`（全市場日查詢，`app/valuation_source.py`）。兩者是 TWSE 同一份統計的不同 endpoint，所以抓的是 adapter 的錯（欄位錯位、取樣日回溯取錯日、「-」轉成 0），不是 TWSE 算錯。golden 的 PER「-」寫成 NULL。
```sql
WITH golden(stk_code, data_date, per, pbr, yield_pct) AS (VALUES
  ('2330', DATE '2026-09-04', 27.94,  9.72, 0.91),   -- 出處：twse.com.tw/rwd/zh/afterTrading/BWIBBU?date=20260901&stockNo=2330（及 10、11 月），取得於 2026-11-29
  ('2330', DATE '2026-10-05', 29.85, 10.38, 0.85),
  ('2330', DATE '2026-11-05', 25.96,  9.03, 0.98),
  ('2317', DATE '2026-09-04', 16.88,  1.88, 2.80),   -- 出處：同上，stockNo=2317
  ('2317', DATE '2026-10-05', 16.74,  1.87, 2.82),
  ('2317', DATE '2026-11-05', 15.49,  1.73, 3.05),
  ('2454', DATE '2026-09-04', 72.91, 16.61, 1.21),   -- 出處：同上，stockNo=2454
  ('2454', DATE '2026-10-05', 85.30, 19.43, 1.04),
  ('2454', DATE '2026-11-05', 57.14, 13.02, 1.55),
  ('2882', DATE '2026-09-04', 13.56,  1.66, 3.04),   -- 出處：同上，stockNo=2882
  ('2882', DATE '2026-10-05', 13.15,  1.61, 3.14),
  ('2882', DATE '2026-11-05', 13.21,  1.61, 3.13),
  ('1101', DATE '2026-09-04', NULL::numeric, 0.80, 3.25),   -- 出處：同上，stockNo=1101；本益比欄為「-」
  ('1101', DATE '2026-10-05', NULL::numeric, 0.81, 3.20),
  ('1101', DATE '2026-11-05', NULL::numeric, 0.88, 2.94)
)
SELECT g.stk_code, g.data_date, g.per, v.per AS db_per, g.pbr, v.pbr AS db_pbr, g.yield_pct, v.dividend_yield_pct AS db_yield
FROM golden g
LEFT JOIN pop.company_valuation v ON v.stk_code = g.stk_code AND v.data_date = g.data_date
WHERE v.stk_code IS NULL
   OR v.per IS DISTINCT FROM g.per
   OR v.pbr IS DISTINCT FROM g.pbr
   OR v.dividend_yield_pct IS DISTINCT FROM g.yield_pct
```
可比對列數（預期 15）：
```sql
SELECT count(*) FROM pop.company_valuation
WHERE stk_code IN ('2330','2317','2454','2882','1101')
  AND data_date IN (DATE '2026-09-04', DATE '2026-10-05', DATE '2026-11-05')
```

### C2 completeness — 每檔每月 5 日都有一筆，且 PBR、殖利率有值（2025-12 起；PER 虧損時可為 NULL）
```sql
WITH expected AS (
  SELECT s.stk_code, (date_trunc('month', g) + INTERVAL '4 days')::date AS as_of
  FROM unnest(ARRAY['2330','2317','2454','2882','1101']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2025-12-01', CURRENT_DATE, INTERVAL '1 month') AS g
)
SELECT e.stk_code, e.as_of AS missing_as_of, v.pbr, v.dividend_yield_pct
FROM expected e
LEFT JOIN pop.company_valuation v ON v.stk_code = e.stk_code AND v.as_of = e.as_of
WHERE e.as_of <= CURRENT_DATE AND (v.stk_code IS NULL OR v.pbr IS NULL OR v.dividend_yield_pct IS NULL)
```

### C3 precision — PER、PBR、殖利率都是 2 位小數（全表；TWSE 與 TPEx 都公布到 0.01，多出的位數代表被換算或混入浮點誤差）
出題時（2026-11-29）全表 1,798 列、0 違規。
```sql
SELECT stk_code, as_of, per, pbr, dividend_yield_pct
FROM pop.company_valuation
WHERE per * 100 <> round(per * 100) OR pbr * 100 <> round(pbr * 100)
   OR dividend_yield_pct * 100 <> round(dividend_yield_pct * 100)
```

### C4 point-in-time — 實際資料日不晚於取樣日
```sql
SELECT stk_code, as_of, data_date
FROM pop.company_valuation
WHERE stk_code IN ('2330','2317','2454','2882','1101') AND (data_date IS NULL OR data_date > as_of)
```

## 已知限制
- C1 的 golden 與管線同為 TWSE 發布，驗的是 adapter，不是 TWSE 的計算。TWSE 的 PER 用的 EPS 基準（「財報年/季」）由 [Q001](Q001-valuation-per-percentile.md) C6 和 MOPS 比。
- 個股月查詢另有「財報年/季」「股利年度」兩欄，`company_valuation` 沒有收（[I025](../issues/I025-valuation-drops-report-period.md)）；2330 在 2026-11-13 由 115/2 換成 115/3，PER 從 27.12 跳到 23.92。
- 只驗上市股；上櫃的 PER 來自 TPEx peQryDate，不在本題範圍。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1 15／15 相符，C2–C4 0 違規 |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q041.md) | 4／4 PASS；沒有一檔符合存股條件 |
| 2026-12-21 | PASS 4／4 | [r137](../runs/2026-12-21_Q041_r137.md) | 重建後重跑：budget 10 補不完缺口（C2 先 FAIL 5），改 15 補齊；沒有一檔符合存股條件 |
