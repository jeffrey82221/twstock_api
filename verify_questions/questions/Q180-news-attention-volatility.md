---
id: Q180
title: 新聞量突然變多的美股，波動會變大嗎？可以用來挑選擇權標的嗎？
strategy: event
status: passing
stocks: []
window: {}
pop_tables: [finnhub_news_day, finnhub_news, us_stock_daily]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一交易日。

**決策規則**：新聞量超過近一季平均的 2 倍時，才考慮買進波動率。新聞日和交易日對不上時關聯會消失，不判斷。

## 決策 SQL
```sql
SELECT symbol, count(*) AS days, count(*) FILTER (WHERE is_capped) AS capped_days FROM pop.finnhub_news_day GROUP BY 1 ORDER BY 3 DESC, 1 LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每檔股票的新聞日連續，沒有缺日
```sql
SELECT symbol, max(news_day) - min(news_day) + 1 AS days, count(DISTINCT news_day) AS have FROM pop.finnhub_news_day GROUP BY 1 HAVING max(news_day) - min(news_day) + 1 <> count(DISTINCT news_day)
```

### C2 reasonableness — 每檔股票都是新聞越多、當天波動越大（相關大於 0.05）
```sql
WITH p AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close * split_factor AS c FROM pop.us_stock_daily WHERE trade_date >= '2025-12-01' ORDER BY symbol, trade_date, obtained_date DESC), r AS (SELECT symbol, trade_date, ln(c / lag(c) OVER (PARTITION BY symbol ORDER BY trade_date)) AS r FROM p), n AS (SELECT DISTINCT ON (symbol, news_day) symbol, news_day, article_count FROM pop.finnhub_news_day WHERE NOT is_capped ORDER BY symbol, news_day, obtained_date DESC) SELECT r.symbol, count(*) AS n, corr(ln(1 + article_count), abs(r)) AS k FROM n JOIN r ON r.symbol = n.symbol AND r.trade_date = n.news_day GROUP BY 1 HAVING corr(ln(1 + article_count), abs(r)) <= 0.05
```

### C3 uniqueness — 同一則新聞的第一版只有一列
```sql
SELECT symbol, article_id, count(DISTINCT published_at) FROM pop.finnhub_news WHERE change_type = 'first' GROUP BY 1, 2 HAVING count(*) > 1
```

### C4 point-in-time — 可得時間不早於發布時間，可得日不早於新聞日
```sql
SELECT symbol, article_id, published_at, available_at FROM pop.finnhub_news WHERE available_at < published_at OR available_date < news_day
```

## 已知限制
- 新聞量達到上限（`is_capped`）的日子不計。只公布通過與否，不公布個股結果。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-30 | 4／4 PASS | [run](../runs/2026-12-30_Q180_r160.md) | 第 160 輪：新題第一次執行 |
