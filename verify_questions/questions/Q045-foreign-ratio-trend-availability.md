---
id: Q045
title: 2330、2317、2454、2882、1101 外資持股比近 6 個月是加碼還是減碼？外資持股的 raw 都拿得到、月變動合理、股本對得起來嗎？
strategy: flow               # §5.1 籌碼
status: passing
stocks: ["2330", "2317", "2454", "2882", "1101"]
window: {since: 2025-12-01, until: 2026-11-29}
pop_tables: [foreign_ownership, company_basic_info_list]
crawl:
  - seed: foreign_ownership_monthly_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["month_start_date"]
    since: 2025-12-01        # 出題時（2026-11-29）窗口內 60 列都已爬；之後每月新增 5 列
    budget: 10               # TWSE MI_QFIIS
issues: []
last_run: 2026-11-29
---

## 決策情境
2026-11-05 的外資持股比比 2026-05-05 高 1 個百分點以上 → 「外資加碼」，列入觀察；低 1 個百分點以上 → 「外資減碼」，暫不加碼；其餘不判斷。C5 FAIL 時（股本對不上，比率的分母可疑）結論不可信。

邊界案例：2882、1101 有特別股，公司基本資料的實收資本額含特別股，外資持股表的發行股數只有普通股。

## 決策 SQL
```sql
WITH f AS (
  SELECT stk_code, as_of, foreign_investment_ratio_pct AS r FROM pop.foreign_ownership
  WHERE stk_code IN ('2330','2317','2454','2882','1101') AND as_of IN (DATE '2026-05-05', DATE '2026-11-05')
)
SELECT c.stk_code, p.r AS ratio_0505, c.r AS ratio_1105, c.r - p.r AS change_pt,
       CASE WHEN c.r - p.r >= 1 THEN '外資加碼' WHEN c.r - p.r <= -1 THEN '外資減碼' ELSE '不判斷' END AS signal
FROM f c JOIN f p ON p.stk_code = c.stk_code AND p.as_of = DATE '2026-05-05'
WHERE c.as_of = DATE '2026-11-05' ORDER BY c.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 availability — 窗口內的外資持股 raw 都是 found=true，沒有 source_errors
```sql
SELECT stk_code, as_of, foreign_ownership->>'found' AS found, foreign_ownership ? 'source_errors' AS has_errors
FROM pop.raw_foreign_ownership
WHERE stk_code IN ('2330','2317','2454','2882','1101') AND as_of >= DATE '2025-12-01'
  AND (foreign_ownership IS NULL OR foreign_ownership->>'found' <> 'true' OR foreign_ownership ? 'source_errors')
```

### C2 completeness — 每檔每月 5 日都有一筆，且持股比率與發行股數有值（2025-12 起）
```sql
WITH expected AS (
  SELECT s.stk_code, (date_trunc('month', g) + INTERVAL '4 days')::date AS as_of
  FROM unnest(ARRAY['2330','2317','2454','2882','1101']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2025-12-01', CURRENT_DATE, INTERVAL '1 month') AS g
)
SELECT e.stk_code, e.as_of AS missing_as_of, f.foreign_investment_ratio_pct, f.issued_shares
FROM expected e
LEFT JOIN pop.foreign_ownership f ON f.stk_code = e.stk_code AND f.as_of = e.as_of
WHERE e.as_of <= CURRENT_DATE AND (f.stk_code IS NULL OR f.foreign_investment_ratio_pct IS NULL OR f.issued_shares IS NULL)
```

### C3 reasonableness — 發行股數不變時，上市股相鄰兩個月的外資持股比變動 ≤ 5 個百分點
門檻理由：全表 148 組相鄰月份中，超過 5 個百分點的 8 組都是上櫃股（3105、3264、5483、6488：上櫃半導體外資進出大，最大 12.5 個百分點），或是發行股數改變（6488 2026-11 增資 4.78 → 5.28 億股）。上市股 0 組。本題 5 檔都是上市股；比率單位錯（例：0.7 vs 70）或欄位錯位會超過門檻。
```sql
WITH f AS (
  SELECT stk_code, as_of, foreign_investment_ratio_pct AS r, issued_shares,
         lag(foreign_investment_ratio_pct) OVER w AS prev_r, lag(issued_shares) OVER w AS prev_shares, lag(as_of) OVER w AS prev_as_of
  FROM pop.foreign_ownership
  WHERE stk_code IN ('2330','2317','2454','2882','1101')
  WINDOW w AS (PARTITION BY stk_code ORDER BY as_of)
)
SELECT stk_code, prev_as_of, as_of, prev_r, r, r - prev_r AS change_pt
FROM f
WHERE prev_as_of >= as_of - 35 AND issued_shares = prev_shares AND abs(r - prev_r) > 5
```

### C4 freshness — 最新一筆是最近一個已過的 5 日（台北時間）
```sql
SELECT s.stk_code, max(f.as_of) AS latest_as_of,
       (date_trunc('month', (now() AT TIME ZONE 'Asia/Taipei')::date - 4) + INTERVAL '4 days')::date AS expected_as_of
FROM unnest(ARRAY['2330','2317','2454','2882','1101']) AS s(stk_code)
LEFT JOIN pop.foreign_ownership f ON f.stk_code = s.stk_code AND f.foreign_investment_ratio_pct IS NOT NULL
GROUP BY s.stk_code
HAVING max(f.as_of) IS DISTINCT FROM (date_trunc('month', (now() AT TIME ZONE 'Asia/Taipei')::date - 4) + INTERVAL '4 days')::date
```

### C5 cross-source — 實收資本額（公司基本資料）= (普通股發行股數（外資持股表）＋ 特別股股數) × 10 元（誤差 0.5%）
兩個不同來源：基本資料（TWSE OpenAPI，`company_list` → `raw_company_info`）vs MI_QFIIS 的發行股數。特別股股數不在 DB，取自 MI_QFIIS 的特別股代號列。比對範圍與 [Q017](Q017-basic-info-capital-listing.md) C2 不同（[Q017](Q017-basic-info-capital-listing.md) 沒有 2882、1101，也沒處理特別股）。0.5% 容許可轉債轉換造成的小幅差（2317 實測 0.34%）。
```sql
WITH pref(stk_code, pref_shares) AS (VALUES
  ('2330', 0), ('2317', 0), ('2454', 0),
  ('2882', 1533300000),   -- 出處：twse.com.tw/rwd/zh/fund/MI_QFIIS?date=20261105&selectType=ALLBUT0999：2882A 國泰特 833,300,000 股＋2882B 國泰金乙特 700,000,000 股，取得於 2026-11-29
  ('1101', 200000000)     -- 出處：同上，1101B 台泥乙特 200,000,000 股
), f AS (
  SELECT DISTINCT ON (stk_code) stk_code, data_date, issued_shares FROM pop.foreign_ownership
  WHERE stk_code IN ('2330','2317','2454','2882','1101') AND issued_shares > 0 ORDER BY stk_code, as_of DESC
)
SELECT b.stk_code, b.paid_in_capital, f.issued_shares, p.pref_shares, f.data_date,
       round(b.paid_in_capital / ((f.issued_shares + p.pref_shares) * 10), 4) AS ratio
FROM pop.company_basic_info_list b JOIN f USING (stk_code) JOIN pref p USING (stk_code)
WHERE abs(b.paid_in_capital / ((f.issued_shares + p.pref_shares) * 10) - 1) > 0.005
```
可比對列數（預期 5）：
```sql
SELECT count(DISTINCT b.stk_code) FROM pop.company_basic_info_list b
JOIN pop.foreign_ownership f ON f.stk_code = b.stk_code AND f.issued_shares > 0
WHERE b.stk_code IN ('2330','2317','2454','2882','1101')
```

## 已知限制
- 沒有 `accuracy`：TWSE 的外資持股只有 MI_QFIIS（管線來源）一份逐檔資料；前二十名表（`MI_QFIIS_sort_20`）與類股表（`MI_QFIIS_cat`）都不含這 5 檔的逐檔值。錯值防線是 C5（不同來源的股本）。
- C3 只對上市股、發行股數不變的月份有效；上櫃股的外資持股比單月變動可以超過 10 個百分點。
- 特別股股數是 2026-11-05 的值；特別股收回或轉換時要更新 C5 的 VALUES。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1–C5 0 違規，C5 可比對 5 檔 |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q045.md) | 5／5 PASS；2882、2317 外資加碼（抽查 4 值相符），其餘減碼 |
| 2026-12-21 | PASS 5／5 | [r141](../runs/2026-12-21_Q045_r141.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
