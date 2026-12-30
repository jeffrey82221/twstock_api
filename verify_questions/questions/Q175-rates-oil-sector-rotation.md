---
id: Q175
title: 公債殖利率倒掛結束、油價上漲時，該不該換到公用事業或能源類股？
strategy: macro
status: passing
stocks: []
window: {}
pop_tables: [us_macro_daily, us_stock_daily]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一交易日。

**決策規則**：2 年與 10 年期利差由負轉正時減碼金融與公用事業；油價 20 日漲超過 10% 時加碼能源。利率、油價和股價的日期對不上就不判斷。

## 決策 SQL
```sql
SELECT a.observation_date, a.value - b.value AS spread FROM pop.us_macro_daily a JOIN pop.us_macro_daily b ON b.series_id = 'US2Y' AND b.observation_date = a.observation_date WHERE a.series_id = 'US10Y' ORDER BY 1 DESC LIMIT 10
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 1976-06 以後，2 年期和 10 年期殖利率每一天都成對
```sql
WITH m AS (SELECT DISTINCT ON (series_id, observation_date) series_id, observation_date AS d, value, available_date FROM pop.us_macro_daily ORDER BY series_id, observation_date, obtained_date DESC) SELECT a.d, b.k AS missing FROM m a CROSS JOIN (VALUES ('US2Y')) AS b(k) WHERE a.series_id = 'US10Y' AND a.d >= '1976-06-01' AND NOT EXISTS (SELECT 1 FROM m WHERE m.series_id = b.k AND m.d = a.d) UNION ALL SELECT a.d, 'US10Y' FROM m a WHERE a.series_id = 'US2Y' AND NOT EXISTS (SELECT 1 FROM m WHERE m.series_id = 'US10Y' AND m.d = a.d)
```

### C2 reasonableness — 公用事業在殖利率上升時落後大盤、能源在油價上漲時領先大盤，而且在同一天最明顯（每 3 年各算一次）
```sql
WITH p AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close * split_factor AS c FROM pop.us_stock_daily WHERE symbol IN ('SPY', 'XLU', 'XLE') AND trade_date >= '2010-01-01' ORDER BY symbol, trade_date, obtained_date DESC), r AS (SELECT symbol, trade_date, ln(c / lag(c) OVER (PARTITION BY symbol ORDER BY trade_date)) AS r FROM p), m AS (SELECT DISTINCT ON (series_id, observation_date) series_id, observation_date AS d, value, available_date FROM pop.us_macro_daily ORDER BY series_id, observation_date, obtained_date DESC), v AS (SELECT series_id, d, value - lag(value) OVER (PARTITION BY series_id ORDER BY d) AS dv FROM m WHERE d >= '2009-12-15'),
j AS (SELECT r.symbol, extract(year FROM r.trade_date)::int / 3 * 3 AS y, CASE WHEN r.symbol = 'XLU' THEN s.r - r.r ELSE r.r - s.r END AS x, v.dv, lag(v.dv) OVER w AS before, lead(v.dv) OVER w AS after FROM r JOIN r s ON s.symbol = 'SPY' AND s.trade_date = r.trade_date JOIN v ON v.d = r.trade_date AND v.series_id = CASE r.symbol WHEN 'XLU' THEN 'US10Y' WHEN 'XLE' THEN 'WTI' END WINDOW w AS (PARTITION BY r.symbol ORDER BY r.trade_date))
SELECT symbol, y, corr(x, dv) AS same, corr(x, before) AS before, corr(x, after) AS after FROM j GROUP BY 1, 2 HAVING corr(x, dv) < 0.1 OR corr(x, dv) <= greatest(corr(x, before), corr(x, after))
```

### C3 accuracy — 2022-07-06～2024-08-23 持續倒掛，2023-07 最深 -1.08，2024-09-06 已轉正
```sql
WITH m AS (SELECT DISTINCT ON (series_id, observation_date) series_id, observation_date AS d, value, available_date FROM pop.us_macro_daily ORDER BY series_id, observation_date, obtained_date DESC), s AS (SELECT a.d, a.value - b.value AS s FROM m a JOIN m b ON b.d = a.d AND b.series_id = 'US2Y' WHERE a.series_id = 'US10Y')
SELECT 'inverted' AS t, min(d) AS d, max(s) AS s FROM s WHERE d BETWEEN '2022-07-06' AND '2024-08-23' HAVING max(s) >= 0 OR count(*) < 500
UNION ALL SELECT 'deepest', NULL, min(s) FROM s WHERE d BETWEEN '2023-07-01' AND '2023-07-31' HAVING round(min(s)::numeric, 2) IS DISTINCT FROM -1.08
UNION ALL SELECT 'normal again', NULL, max(s) FROM s WHERE d = '2024-09-06' HAVING max(s) IS NULL OR max(s) <= 0
```

### C4 point-in-time — 每個值都在資料日之後才看得到
```sql
SELECT series_id, observation_date, available_date FROM pop.us_macro_daily WHERE available_date <= observation_date
```

### C5 timeliness — 最新的資料日不早於取得日前 10 天
```sql
SELECT series_id, max(observation_date) AS last, max(obtained_date) AS obtained FROM pop.us_macro_daily GROUP BY 1 HAVING max(obtained_date) - max(observation_date) > 10
```

## 已知限制
- 倒掛期間：[S&P Global](https://www.spglobal.com/market-intelligence/en/news-insights/articles/2024/9/treasury-yield-curve-inches-towards-normalcy-as-bond-market-readies-for-fed-cuts-83193170)、[Benzinga](https://benzinga.com/z/40773576)、[WisdomTree](https://www.wisdomtree.com/us/insights/blog/the-yield-curve-un-inverts-well-sort-of)。2024-08 底到 9 月初各家說法不同，不列入。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-30 | 5／5 PASS | [run](../runs/2026-12-30_Q175_r160.md) | 第 160 輪：新題第一次執行 |
