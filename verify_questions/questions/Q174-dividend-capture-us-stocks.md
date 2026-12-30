---
id: Q174
title: 除息前買進、除息後賣出能套利嗎？除息日的跌幅等於股利嗎？
strategy: income
status: passing
stocks: []
window: {}
pop_tables: [us_stock_daily]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一交易日。

**決策規則**：除息日跌幅平均小於股利的 90% 才值得做，否則不做。股利重複計算或除息日標錯時，會誤以為有套利空間，不判斷。

## 決策 SQL
```sql
SELECT DISTINCT symbol, trade_date AS ex_date, return_status FROM pop.us_stock_daily WHERE dividend > 0 ORDER BY trade_date DESC, symbol LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 reasonableness — 除息日開盤跌幅對股利的迴歸斜率在 0.7～1.3（理論值 1，每 3 年各算一次，每段至少 500 次除息）
```sql
WITH p AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, open, close, dividend, split_ratio FROM pop.us_stock_daily WHERE trade_date >= '2011-12-01' ORDER BY symbol, trade_date, obtained_date DESC), x AS (SELECT *, lag(close) OVER (PARTITION BY symbol ORDER BY trade_date) AS pc FROM p),
z AS (SELECT extract(year FROM trade_date)::int / 3 * 3 AS y, count(*) AS n, regr_slope((pc - open) / pc, dividend / pc) AS slope FROM x WHERE dividend > 0 AND coalesce(split_ratio, 1) IN (0, 1) AND trade_date >= '2012-01-01' GROUP BY 1)
SELECT g.y, z.n, z.slope FROM generate_series(2013, 2024, 3) AS g(y) LEFT JOIN z ON z.y = g.y WHERE coalesce(z.n, 0) < 500 OR z.slope NOT BETWEEN 0.7 AND 1.3
```

### C2 completeness — 每季配息的股票沒有單獨漏掉一季（前後都隔一季，中間隔兩季）
```sql
WITH d AS (SELECT DISTINCT symbol, trade_date FROM pop.us_stock_daily WHERE dividend > 0 AND trade_date >= '2015-01-01'), g AS (SELECT symbol, trade_date, trade_date - lag(trade_date) OVER w AS gap, lead(trade_date) OVER w - trade_date AS next, lag(trade_date) OVER w - lag(trade_date, 2) OVER w AS prev FROM d WINDOW w AS (PARTITION BY symbol ORDER BY trade_date))
SELECT symbol, trade_date, gap FROM g WHERE gap BETWEEN 150 AND 200 AND prev BETWEEN 75 AND 110 AND next BETWEEN 75 AND 110
```

### C3 internal — 含息還原係數在除息日的變動，等於股利占前一天收盤價的比例
```sql
WITH p AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close, dividend, split_ratio, split_factor, total_return_factor AS f, return_status FROM pop.us_stock_daily WHERE trade_date >= '2019-12-01' ORDER BY symbol, trade_date, obtained_date DESC), x AS (SELECT *, lag(close) OVER w AS pc, lag(split_factor) OVER w AS psf, lag(f) OVER w AS pf FROM p WINDOW w AS (PARTITION BY symbol ORDER BY trade_date))
SELECT symbol, trade_date FROM x WHERE dividend > 0 AND coalesce(split_ratio, 1) IN (0, 1) AND pf / f NOT BETWEEN (1 - dividend / pc) * 0.999 AND (1 - dividend / pc) * 1.001 AND trade_date >= '2020-01-01'
```

### C4 uniqueness — 20 天內沒有兩筆金額相同、都標為正常的股利
```sql
WITH d AS (SELECT DISTINCT symbol, trade_date, dividend, return_status, trade_date - lag(trade_date) OVER (PARTITION BY symbol ORDER BY trade_date) AS gap FROM (SELECT DISTINCT symbol, trade_date, dividend, return_status FROM pop.us_stock_daily WHERE dividend > 0) x)
SELECT a.symbol, a.trade_date, b.trade_date AS again FROM d a JOIN d b ON b.symbol = a.symbol AND b.dividend = a.dividend AND b.trade_date > a.trade_date AND b.trade_date <= a.trade_date + 20 WHERE a.return_status = 'ok' AND b.return_status = 'ok' AND coalesce(a.gap, 0) < 150
```

### C5 validity — 超過股價 20% 的配息都有標明事件種類
```sql
SELECT symbol, trade_date, event_kind FROM pop.us_stock_daily WHERE dividend > 0 AND dividend > 0.2 * close AND coalesce(event_kind, '') NOT IN ('spin_off', 'special_dividend', 'doubtful_dividend', 'corrected_dividend', 'recapitalization')
```

## 已知限制
- C4 不計前一次配息超過 150 天前的：PII 1991-02-25 補發前一季。
- C1 用開盤價，當天的市場漲跌會讓斜率上下浮動。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-30 | 5／5 PASS | [run](../runs/2026-12-30_Q174_r160.md) | 第 160 輪：新題第一次執行 |
