---
id: Q130
title: 用美國 HS4 進口回測時，會不會在公布前就用到當月的值，或把事後的年度修正當成當年看得到的值？
strategy: macro              # §5.1 總經
status: passing
stocks: []
window: {since: 2010-01-01}
pop_tables: [raw_us_trade, us_trade_hs4_monthly]
crawl:
  - seed: us_trade_change_list
    filters: {}
    order_by: ["obtained_date", "data_month", "flow"]
    since: 2026-12-26
    budget: 404
issues: []
last_run: 2026-12-29
---

## 決策情境
決策時點 T：8 個台灣日期，含公布日前一天與當天，以及 2013、2018–2019、2025 年美國政府停擺造成的延後公布。每個 T 只能用 `available_date <= T` 的最新版本；不接受事後修正時，再加上 `vintage_date <= T`。

**品質目的**：10 月的資料到 12 月初才公布，停擺時更晚。用 `data_month <= T` 會偷看一到三個多月；回填的歷史值又含最多五年的年度修正。

## 決策 SQL
```sql
SELECT t.t, max(d.data_month) AS newest_month, max(d.available_date) AS available_date,
       max(d.data_month) FILTER (WHERE d.vintage_date <= t.t) AS newest_month_without_later_revision,
       (max(d.data_month) + INTERVAL '1 month')::date AS month_ended, t.t - (max(d.data_month) + INTERVAL '1 month')::date AS age_days
FROM unnest(ARRAY['2010-03-11', '2013-10-31', '2019-01-31', '2024-11-12', '2025-11-10', '2026-11-04', '2026-12-07', '2026-12-08']::date[]) AS t(t)
JOIN pop.us_trade_hs4_monthly d ON d.available_date <= t.t AND d.flow = 'imports' AND d.hs4 = '8542'
GROUP BY t.t ORDER BY t.t
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 point-in-time — 可得日在資料月份結束之後，而且不晚於本系統取得日
```sql
SELECT flow, data_month, hs4, available_date, obtained_date FROM pop.us_trade_hs4_monthly
WHERE available_date < data_month + INTERVAL '1 month' OR available_date > obtained_date
```

### C2 point-in-time — 官方公布日落在資料月結束後 30 到 85 天（最晚的是政府停擺），而且是美國的平日
```sql
SELECT DISTINCT data_month, available_date FROM pop.us_trade_hs4_monthly
WHERE available_basis = 'official_release'
  AND (available_date - (data_month + INTERVAL '1 month')::date NOT BETWEEN 30 AND 85 OR EXTRACT(ISODOW FROM available_date) > 5)
```

### C3 point-in-time — 每個月只有一個官方公布日，而且晚於前一個月的公布日
```sql
SELECT data_month, first_day, last_day, previous FROM (
  SELECT data_month, min(available_date) AS first_day, max(available_date) AS last_day,
         lag(max(available_date)) OVER (ORDER BY data_month) AS previous
  FROM pop.us_trade_hs4_monthly WHERE available_basis = 'official_release' GROUP BY data_month) AS s
WHERE first_day <> last_day OR first_day <= previous
```

### C4 point-in-time — 公布日前一天看不到新月份（日期取自 FT-900 報告）
```sql
SELECT e.t, e.newest, max(d.data_month) AS got
FROM (VALUES (DATE '2010-03-10', NULL::date), (DATE '2010-03-11', DATE '2010-01-01'), (DATE '2013-11-13', DATE '2013-08-01'),
             (DATE '2019-02-05', DATE '2018-10-01'), (DATE '2019-02-06', DATE '2018-11-01'), (DATE '2025-11-18', DATE '2025-07-01'),
             (DATE '2025-11-19', DATE '2025-08-01'), (DATE '2026-12-07', DATE '2026-09-01'), (DATE '2026-12-08', DATE '2026-10-01')) AS e(t, newest)
LEFT JOIN pop.us_trade_hs4_monthly d ON d.available_date <= e.t
GROUP BY e.t, e.newest HAVING max(d.data_month) IS DISTINCT FROM e.newest
```

### C5 point-in-time — 事後修正的標示和日期一致，版本日期介於可得日與取得日之間
```sql
SELECT flow, data_month, hs4, available_date, vintage_date, obtained_date, is_revised_history FROM pop.us_trade_hs4_monthly
WHERE vintage_date NOT BETWEEN available_date AND obtained_date OR is_revised_history IS DISTINCT FROM (vintage_date > available_date)
```

### C6 point-in-time — 第一次取得時，已過一次年度修正（隔年 6 月）的月份都標示為含事後修正
```sql
SELECT DISTINCT data_month, vintage_date FROM pop.us_trade_hs4_monthly
WHERE available_basis = 'official_release' AND NOT is_revised_history
  AND obtained_date >= make_date(EXTRACT(YEAR FROM data_month)::int + 1, 7, 1)
```

### C7 point-in-time — 之後的修正版本，可得日就是取得日，而且晚於前一個版本
```sql
SELECT flow, data_month, country_code, hs4, previous, available_date, available_basis FROM (
  SELECT *, lag(available_date) OVER (PARTITION BY flow, data_month, country_code, hs4 ORDER BY obtained_date) AS previous
  FROM pop.us_trade_hs4_monthly) AS s
WHERE previous IS NOT NULL AND (available_basis <> 'obtained' OR available_date <> obtained_date OR available_date <= previous)
```

可比對列數（同一鍵有兩個以上版本的列；第一次載入後是 0，結果為 INCONCLUSIVE）：
```sql
SELECT count(*) - count(DISTINCT (flow, data_month, country_code, hs4)) AS comparable FROM pop.us_trade_hs4_monthly
```

## 已知限制
- 第一次取得以前的修正看不到：`is_revised_history = true` 的值是修正後的值，當年首次公布的 HS4 值上游不提供。
- 美東 8:30 公布，台灣是同日 20:30 或 21:30，已收盤：`available_date = T` 的值要到下一個交易日才能用來下單。
- 年度修正的範圍以五年計（指南寫三年，2019 年起的公告是五年），`vintage_date` 寧可偏晚。
- 目前只有一次取得，C7 還沒有可比對的列（INCONCLUSIVE，不算通過）；修正的行為由 `tests/source/test_us_trade_source.py` 用虛構資料檢查。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-29 | 6／7 PASS，C7 INCONCLUSIVE | [run](../runs/2026-12-29_Q130_r150.md) | 第 150 輪第一次正式執行 |
