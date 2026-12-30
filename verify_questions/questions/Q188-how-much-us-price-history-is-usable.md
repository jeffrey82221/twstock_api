---
id: Q188
title: 這檔美股的歷史夠長、夠完整，可以拿來回測嗎？
strategy: 技術
status: passing
stocks: []
window: {}
pop_tables: [us_stock_coverage, us_stock_daily, sec_company]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：回測開始之前，挑選可以用的股票。

**決策規則**：至少 10 年歷史、沒有核對失敗的日子才納入。有排除區間的，從排除區間之後開始算。

## 決策 SQL
```sql
SELECT symbol, first_date, last_date, day_count, CASE WHEN day_count >= 2500 AND price_check_failed_days = 0 THEN 'usable' ELSE '資料不足' END AS verdict FROM (SELECT DISTINCT ON (symbol) * FROM pop.us_stock_coverage ORDER BY symbol, obtained_date DESC) c ORDER BY day_count, symbol LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 名單內的每家美國公司都有涵蓋紀錄
```sql
SELECT c.ticker FROM pop.sec_company c WHERE NOT EXISTS (SELECT 1 FROM pop.us_stock_coverage v WHERE v.symbol = c.ticker)
```

### C2 accuracy — 12 家公司的第一個交易日，和它們年報寫的上市日相差不超過 1 天
```sql
-- 出處：各公司 2026 年 10-K 原文「… listed on … since <日期>」，SEC EDGAR，讀取於 2026-12-31。NXT 的年報寫的是定價日，早一天
WITH golden(symbol, listed) AS (VALUES ('ALAB', DATE '2024-03-20'), ('AOSL', DATE '2010-04-29'), ('CDW', DATE '2013-06-27'), ('ENPH', DATE '2012-03-30'), ('FOXF', DATE '2013-08-08'), ('LEVI', DATE '2019-03-21'), ('MBLY', DATE '2022-10-26'), ('MTSI', DATE '2012-03-15'), ('NXT', DATE '2023-02-08'), ('PI', DATE '2016-07-21'), ('RIVN', DATE '2021-11-10'), ('UCTT', DATE '2004-03-25'))
SELECT g.symbol, g.listed, v.first_date FROM golden g LEFT JOIN (SELECT DISTINCT ON (symbol) * FROM pop.us_stock_coverage ORDER BY symbol, obtained_date DESC) v USING (symbol) WHERE v.first_date IS NULL OR abs(v.first_date - g.listed) > 1
```

可比對列數：
```sql
WITH golden(symbol, listed) AS (VALUES ('ALAB', DATE '2024-03-20'), ('AOSL', DATE '2010-04-29'), ('CDW', DATE '2013-06-27'), ('ENPH', DATE '2012-03-30'), ('FOXF', DATE '2013-08-08'), ('LEVI', DATE '2019-03-21'), ('MBLY', DATE '2022-10-26'), ('MTSI', DATE '2012-03-15'), ('NXT', DATE '2023-02-08'), ('PI', DATE '2016-07-21'), ('RIVN', DATE '2021-11-10'), ('UCTT', DATE '2004-03-25')) SELECT count(*) AS comparable FROM golden JOIN (SELECT DISTINCT symbol FROM pop.us_stock_coverage) v USING (symbol)
```

### C3 precision — 起訖日都是真的有交易的那一天，不是月初或年初的約略日期
```sql
SELECT v.symbol, v.first_date, v.last_date FROM (SELECT DISTINCT ON (symbol) * FROM pop.us_stock_coverage ORDER BY symbol, obtained_date DESC) v WHERE NOT EXISTS (SELECT 1 FROM pop.us_stock_daily d WHERE d.symbol = v.symbol AND d.trade_date = v.first_date) OR NOT EXISTS (SELECT 1 FROM pop.us_stock_daily d WHERE d.symbol = v.symbol AND d.trade_date = v.last_date)
```

### C4 reasonableness — 沒有排除區間的股票，平均每年 249～254 個交易日
```sql
SELECT symbol, day_count, round(day_count / ((last_date - first_date) / 365.25), 1) AS per_year FROM (SELECT DISTINCT ON (symbol) * FROM pop.us_stock_coverage ORDER BY symbol, obtained_date DESC) v WHERE last_date - first_date > 1000 AND jsonb_array_length(excluded_ranges) = 0 AND day_count / ((last_date - first_date) / 365.25) NOT BETWEEN 249 AND 254
```

### C5 consistency — 涵蓋紀錄的起訖日與天數，等於日線表實際的列
```sql
SELECT v.symbol, v.day_count, d.n FROM (SELECT DISTINCT ON (symbol) * FROM pop.us_stock_coverage ORDER BY symbol, obtained_date DESC) v LEFT JOIN (SELECT symbol, min(trade_date) AS a, max(trade_date) AS z, count(DISTINCT trade_date) AS n FROM pop.us_stock_daily GROUP BY 1) d USING (symbol) WHERE (v.first_date, v.last_date, v.day_count::bigint) IS DISTINCT FROM (d.a, d.z, d.n)
```

## 已知限制
- 名單是現在還在交易的公司，已下市的美股不在內，回測會有存活者偏差。
- 紀錄只寫通過與否，不放價格。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 5／5 PASS | [run](../runs/2026-12-31_Q188_r161.md) | 第 161 輪：新題第一次執行 |
