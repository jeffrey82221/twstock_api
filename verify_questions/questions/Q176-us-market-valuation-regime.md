---
id: Q176
title: 美股整體本益比現在貴嗎？中位數在過去 15 年的什麼位置？
strategy: valuation
status: passing
stocks: []
window: {}
pop_tables: [us_stock_valuation_daily, us_stock_daily]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一交易日。

**決策規則**：本益比中位數高於過去 15 年的 80 百分位就降低持股，低於 20 百分位就加碼。可用的公司不到六成，或月變動大到不合理，就不判斷。

## 決策 SQL
```sql
SELECT trade_date, percentile_cont(0.5) WITHIN GROUP (ORDER BY pe_ttm) AS median_pe FROM pop.us_stock_valuation_daily WHERE trade_date IN (SELECT max(trade_date) FROM pop.us_stock_valuation_daily WHERE trade_date >= '2025-01-01' GROUP BY date_trunc('month', trade_date)) GROUP BY 1 ORDER BY 1 DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每個月底至少六成公司有本益比，沒有的都寫明原因
```sql
WITH v AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, basis_date, shares, market_cap, pe_ttm, pe_status FROM pop.us_stock_valuation_daily WHERE trade_date IN (SELECT max(trade_date) FROM pop.us_stock_daily WHERE symbol = 'SPY' AND trade_date >= '2012-01-01' GROUP BY date_trunc('month', trade_date)) ORDER BY symbol, trade_date, obtained_date DESC) SELECT trade_date, count(*) AS n, count(pe_ttm) AS usable, count(*) FILTER (WHERE pe_ttm IS NULL AND (pe_status IS NULL OR pe_status = 'ok')) AS unexplained FROM v GROUP BY 1 HAVING count(pe_ttm) < 0.6 * count(*) OR count(*) FILTER (WHERE pe_ttm IS NULL AND (pe_status IS NULL OR pe_status = 'ok')) > 0
```

### C2 accuracy — Apple、NVIDIA、Microsoft 在 5 個有報導的日子，收盤市值在報導說的兆元門檻的同一側
```sql
WITH v AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, basis_date, shares, market_cap, pe_ttm, pe_status FROM pop.us_stock_valuation_daily WHERE symbol IN ('AAPL', 'NVDA', 'MSFT') AND trade_date IN ('2018-08-01', '2018-08-02', '2023-05-30', '2025-07-09', '2025-07-31') ORDER BY symbol, trade_date, obtained_date DESC) SELECT g.symbol, g.d, g.low, g.high FROM (VALUES ('AAPL', '2018-08-01'::date, 0.95, 1.0), ('AAPL', '2018-08-02', 1.0, 1.01), ('NVDA', '2023-05-30', 0.98, 1.0), ('NVDA', '2025-07-09', 3.95, 4.0), ('MSFT', '2025-07-31', 3.9, 4.0)) AS g(symbol, d, low, high)
LEFT JOIN v ON v.symbol = g.symbol AND v.trade_date = g.d WHERE v.market_cap IS NULL OR v.market_cap / 1e12 NOT BETWEEN g.low AND g.high
```

### C3 reasonableness — 本益比中位數在 10～50，單月變動不超過 25%
```sql
WITH v AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, basis_date, shares, market_cap, pe_ttm, pe_status FROM pop.us_stock_valuation_daily WHERE trade_date IN (SELECT max(trade_date) FROM pop.us_stock_daily WHERE symbol = 'SPY' AND trade_date >= '2012-01-01' GROUP BY date_trunc('month', trade_date)) ORDER BY symbol, trade_date, obtained_date DESC), m AS (SELECT trade_date, percentile_cont(0.5) WITHIN GROUP (ORDER BY pe_ttm) AS median FROM v GROUP BY 1), g AS (SELECT *, median / lag(median) OVER (ORDER BY trade_date) - 1 AS change FROM m) SELECT trade_date, median, change FROM g WHERE median NOT BETWEEN 10 AND 50 OR abs(change) > 0.25
```

### C4 temporal — 同一份財報、同一股數時，本益比的日變動等於股價的日變動
```sql
WITH v AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, basis_date, shares, market_cap, pe_ttm, pe_status FROM pop.us_stock_valuation_daily WHERE trade_date >= '2026-06-01' ORDER BY symbol, trade_date, obtained_date DESC), p AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close, split_ratio FROM pop.us_stock_daily WHERE trade_date >= '2026-06-01' ORDER BY symbol, trade_date, obtained_date DESC), x AS (SELECT v.symbol, v.trade_date, v.pe_ttm / lag(v.pe_ttm) OVER w AS pe, p.close / lag(p.close) OVER w AS price, v.basis_date = lag(v.basis_date) OVER w AND v.shares = lag(v.shares) OVER w AS same, p.split_ratio FROM v JOIN p USING (symbol, trade_date) WHERE v.symbol NOT IN (SELECT symbol FROM pop.us_stock_valuation_daily WHERE fx_rate IS NOT NULL) WINDOW w AS (PARTITION BY v.symbol ORDER BY v.trade_date)) SELECT symbol, trade_date, pe, price FROM x WHERE same AND coalesce(split_ratio, 1) IN (0, 1) AND abs(pe / price - 1) > 0.002
```

### C5 point-in-time — 用到的財報在交易日的隔天以前就看得到
```sql
SELECT v.symbol, v.trade_date, v.basis_date FROM pop.us_stock_valuation_daily v WHERE v.trade_date >= '2025-01-01' AND (v.basis_date > v.trade_date + 1 OR v.available_date < v.basis_date)
```

## 已知限制
- 市值門檻：Apple [2018-08-02 收盤破 1 兆](https://fortune.com/2018/08/02/apple-trillion-dollar-stock-price/)；NVIDIA [2023-05-30 盤中破 1 兆、收盤未達](https://www.bloomberg.com/news/articles/2023-05-30/nvidia-set-to-become-first-1-trillion-chipmaker-in-ai-boom)、2025-07-09 盤中破 4 兆、收盤 3.97 兆；Microsoft [2025-07-31 盤中破 4 兆](https://www.nbcnews.com/business/business-news/microsoft-briefly-becomes-second-company-hit-4-trillion-market-value-rcna222357)、收盤未達。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-30 | 5／5 PASS | [run](../runs/2026-12-30_Q176_r160.md) | 第 160 輪：新題第一次執行 |
