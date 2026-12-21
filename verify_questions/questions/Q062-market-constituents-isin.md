---
id: Q062
title: 上市公司家數一年內是否增加超過 3%（IPO 熱潮）？大盤估值的總列數和 TWSE ISIN 的上市股票數一樣嗎？取樣日唯一、資料日不超前嗎？
strategy: market             # §5.1 市場
status: passing
stocks: []
window: {since: 2025-11-01, until: 2026-11-30}
pop_tables: [market_valuation_summary]
crawl:
  - seed: market_valuation_date_list
    filters: {}
    order_by: ["valuation_date"]
    since: 2025-11-01
    until: yesterday         # 今天的取樣日不補（I037 同類：當天的取樣日還沒定案）
    budget: 13               # 2025-11-05 ～ 2026-11-05（TWSE BWIBBU_d＋股數；2026-12-05 清空後自足，§10.7 第 6 步）
issues: []
last_run: 2026-12-05
---

## 決策情境
最新取樣日的成分股家數比一年前多 3% 以上 → 「IPO 熱潮」，新掛牌股的供給增加，大盤資金被分散，大型權值股的估值溢價要打折；< 3% → 不判斷。C1 FAIL 時（總列數和 ISIN 對不上，BWIBBU_d 可能被截斷）結論不可信。

邊界案例：創新板（31 家）也在 BWIBBU_d 與 ISIN `strMode=2` 裡；`total_rows − constituent_count` 是沒有收盤價或股數的股票。

## 決策 SQL
```sql
SELECT c.as_of, c.constituent_count AS now_count, p.constituent_count AS year_ago_count,
       round(100.0 * (c.constituent_count::numeric / p.constituent_count - 1), 1) AS growth_pct,
       CASE WHEN c.constituent_count >= 1.03 * p.constituent_count THEN 'IPO 熱潮' ELSE '不判斷' END AS signal
FROM pop.market_valuation_summary c
JOIN pop.market_valuation_summary p ON p.as_of = DATE '2025-11-05'
WHERE c.as_of = DATE '2026-11-05'
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 2026-11-05 的總列數（BWIBBU_d 當天的股票數）和 TWSE ISIN 上市股票數相差 ≤ 1%
golden 來自 `isin.twse.com.tw/isin/C_public.jsp?strMode=2`（CFI 代碼 ESVUFR 的股票：上市 1,056 家＋創新板 31 家 = 1,087，2026-11-29 取得），管線的總列數來自 BWIBBU_d（`app/valuation_source.py`）。兩個不同系統；ISIN 晚 3 週取得，期間新掛牌與下市的家數在 1% 內。BWIBBU_d 某天頁面不完整時（[I023](../issues/I023-mops-revenue-page-truncated.md) 類），總列數會少一截。
```sql
SELECT as_of, total_rows, 1087 AS isin_listed_equities   -- 出處：isin.twse.com.tw/isin/C_public.jsp?strMode=2（ESVUFR 1,087 筆），取得於 2026-11-29
FROM pop.market_valuation_summary
WHERE as_of = DATE '2026-11-05' AND abs(total_rows - 1087) > 0.01 * 1087
```
可比對列數（預期 1）：
```sql
SELECT count(*) FROM pop.market_valuation_summary WHERE as_of = DATE '2026-11-05' AND total_rows IS NOT NULL
```

### C2 uniqueness — 每個取樣日一列、每個實際資料日也只對應一個取樣日（全表）
假日回溯時相鄰兩個取樣日可能對到同一個資料日，同一天的大盤就被算兩次。出題時全表 115 列、115 個 as_of、115 個資料日。
```sql
SELECT 'as_of' AS key_type, as_of::text AS k, count(*) AS n FROM pop.market_valuation_summary GROUP BY as_of HAVING count(*) > 1
UNION ALL
SELECT 'data_date', data_date::text, count(*) FROM pop.market_valuation_summary GROUP BY data_date HAVING count(*) > 1
```

### C3 point-in-time — 實際資料日不晚於取樣日、最多回溯 12 天（全表）
```sql
SELECT as_of, data_date FROM pop.market_valuation_summary
WHERE data_date IS NULL OR data_date > as_of OR data_date < as_of - 12
```

### C4 completeness — 2025-11 起每月 5 日（到台北昨天為止）都有一列，且成分股家數有值
今天的取樣日不期待（I037：當天還沒結束；2026-12-05 第 61 輪改，原本是 `<= CURRENT_DATE`）。
```sql
SELECT (date_trunc('month', g) + INTERVAL '4 days')::date AS missing_as_of
FROM generate_series(DATE '2025-11-01', CURRENT_DATE, INTERVAL '1 month') AS g
WHERE (date_trunc('month', g) + INTERVAL '4 days')::date < (now() AT TIME ZONE 'Asia/Taipei')::date
  AND NOT EXISTS (SELECT 1 FROM pop.market_valuation_summary m
                  WHERE m.as_of = (date_trunc('month', g) + INTERVAL '4 days')::date AND m.constituent_count IS NOT NULL)
```

## 已知限制
- C1 只驗家數，不驗市值或估值；大盤 PER、PBR、殖利率仍沒有管線外的權威值（[Q006](Q006-market-per-percentile.md)、[Q047](Q047-market-yield-availability.md) 已知限制）。
- ISIN 是取得當天的快照，不是 2026-11-05 的歷史值；下次執行如果 ISIN 已變動，要重新取得 golden。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-30 | PASS（d） | — | 出題試跑：C1 總列數 1,087 = ISIN 1,087，C2–C4 0 違規；家數一年 +3.4% → IPO 熱潮 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q062.md) | 第一次正式執行（清空後自足重爬 13 列）；C1 1,087 = ISIN 1,087；家數 +3.1% → IPO 熱潮（試跑 +3.4% 是 I033 修前） |
| 2026-12-21 | PASS 4／4 | [r144](../runs/2026-12-21_Q062_r144.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
