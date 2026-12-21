---
id: Q048
title: 2330、2317 近 3 個月完成還券的張數是否比前 3 個月少？借券紀錄的費率、張數、價格精度與借券天數對得起來嗎？
strategy: flow               # §5.1 籌碼
status: passing
stocks: ["2330", "2317"]
window: {since: 2026-06-01, until: 2026-11-29}
pop_tables: [sbl_history]
crawl:
  - seed: sbl_history_monthly_list
    filters: {stk_code: ["2330", "2317"]}
    order_by: ["month_start_date"]
    since: 2026-05-01        # 出題時（2026-11-29）窗口內 14 列都已爬（Q009）；之後每月新增 2 列
    budget: 4                # TWSE t13sa870
issues: []
last_run: 2026-11-29
---

## 決策情境
`sbl_history` 是 t13sa870 的**已完成還券**合約，不是借券賣出餘額（README §5.1）。近 3 個取樣月（2026-09 ～ 11）完成還券的張數 < 前 3 個月（06 ～ 08）的 70% → 「借券還券降溫」，借券部位的變動變慢，暫不把借券當成籌碼面的主要訊號；> 130% → 「還券增加」，留意之前的借券賣出是否在回補；其餘不判斷。

邊界案例：議借、定價、競價三種交易方式都算；同一 as_of 內條件完全相同的多筆合約是合法的（上游沒有序號，剖析基線）。

## 決策 SQL
```sql
SELECT stk_code,
       sum(quantity_lots) FILTER (WHERE as_of >= DATE '2026-09-01') AS recent_lots,
       sum(quantity_lots) FILTER (WHERE as_of >= DATE '2026-06-01' AND as_of < DATE '2026-09-01') AS prior_lots,
       round(100.0 * sum(quantity_lots) FILTER (WHERE as_of >= DATE '2026-09-01')
             / NULLIF(sum(quantity_lots) FILTER (WHERE as_of >= DATE '2026-06-01' AND as_of < DATE '2026-09-01'), 0), 1) AS ratio_pct,
       CASE WHEN sum(quantity_lots) FILTER (WHERE as_of >= DATE '2026-09-01') < 0.7 * sum(quantity_lots) FILTER (WHERE as_of >= DATE '2026-06-01' AND as_of < DATE '2026-09-01') THEN '還券降溫'
            WHEN sum(quantity_lots) FILTER (WHERE as_of >= DATE '2026-09-01') > 1.3 * sum(quantity_lots) FILTER (WHERE as_of >= DATE '2026-06-01' AND as_of < DATE '2026-09-01') THEN '還券增加'
            ELSE '不判斷' END AS signal
FROM pop.sbl_history
WHERE stk_code IN ('2330','2317') AND as_of >= DATE '2026-06-01'
GROUP BY stk_code ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 precision — 費率最多 2 位小數、張數是整數、完成還券日收盤價落在升降單位上（全表；價格只套 4 碼股票）
出題時（2026-11-29）全表 28,926 列、0 違規（收盤價有值的 26,809 列）。上游費率公布到 0.01%，多出的位數代表被換算；張數有小數代表單位被改成股或千股。
```sql
SELECT stk_code, as_of, transaction_date, fee_rate_pct, quantity_lots, completion_close_price
FROM pop.sbl_history
WHERE fee_rate_pct * 100 <> round(fee_rate_pct * 100)
   OR quantity_lots <> round(quantity_lots)
   OR (completion_close_price IS NOT NULL AND stk_code ~ '^[1-9][0-9]{3}$'
       AND completion_close_price % CASE WHEN completion_close_price < 10 THEN 0.01 WHEN completion_close_price < 50 THEN 0.05
                                         WHEN completion_close_price < 100 THEN 0.1 WHEN completion_close_price < 500 THEN 0.5
                                         WHEN completion_close_price < 1000 THEN 1 ELSE 5 END <> 0)
```

### C2 internal — 上游的「借券天數」= 完成還券日 − 借券成交日（全表）
三個欄位都是 t13sa870 原樣解析（`app/twse_sbl_source.py` 54–75 行），adapter 沒有自己算借券天數，所以兩邊獨立：民國年轉換錯、日期欄位錯位都會讓等式不成立。出題時全表 28,926 列、0 違規。
```sql
SELECT stk_code, as_of, transaction_date, completion_date, lending_days, completion_date - transaction_date AS date_diff
FROM pop.sbl_history
WHERE lending_days IS NOT NULL AND transaction_date IS NOT NULL AND completion_date IS NOT NULL
  AND lending_days <> completion_date - transaction_date
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM pop.sbl_history
WHERE lending_days IS NOT NULL AND transaction_date IS NOT NULL AND completion_date IS NOT NULL
```

### C3 completeness — 每檔每月 5 日都有 found=true 的 raw 列（2026-05 起；沒有還券的月份正規化表可以沒有列，所以看 raw）
```sql
WITH expected AS (
  SELECT s.stk_code, (date_trunc('month', g) + INTERVAL '4 days')::date AS as_of
  FROM unnest(ARRAY['2330','2317']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2026-05-01', CURRENT_DATE, INTERVAL '1 month') AS g
)
SELECT e.stk_code, e.as_of AS missing_as_of
FROM expected e
WHERE e.as_of <= CURRENT_DATE
  AND NOT EXISTS (SELECT 1 FROM pop.raw_sbl_history r WHERE r.stk_code = e.stk_code AND r.as_of = e.as_of AND r.sbl_history->>'found' = 'true')
```

### C4 point-in-time — 完成還券日落在 (as_of − 1 個月, as_of]（全表；[I017](../issues/I017-sbl-window-overlap-duplicates.md) 修正後的取樣視窗）
早於視窗代表相鄰取樣重疊、同一筆還券被算兩次（[I017](../issues/I017-sbl-window-overlap-duplicates.md) 的失效模式）；晚於 as_of 是前視。
```sql
SELECT stk_code, as_of, completion_date
FROM pop.sbl_history
WHERE completion_date > as_of OR completion_date <= (as_of - INTERVAL '1 month')::date
```

## 已知限制
- 沒有 `accuracy`：借券完成還券只有 t13sa870 一份來源。錯值防線是 C2（上游自己的借券天數 vs 兩個日期）。
- 決策只看完成還券的量，不等於借券賣出或借券餘額；TWSE 的借券賣出餘額（TWT93U）不在管線內。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1–C4 0 違規；2317 還券降溫（53%），2330 不判斷（82%） |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q048.md) | 4／4 PASS；2317 還券降溫（53%），2330 不判斷 |
| 2026-12-21 | PASS 4／4 | [r144](../runs/2026-12-21_Q048_r144.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
