---
id: Q173
title: 美股公布業績後股價大動，隔天追進還有利潤嗎？公布日標對了嗎？
strategy: event
status: passing
stocks: []
window: {}
pop_tables: [sec_event, sec_filing, us_stock_daily, sec_company]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一交易日。

**決策規則**：業績公布後第一個交易日的漲跌超過平常的 2 倍，而且之後 3 天同方向，才考慮追進。公布日標錯一天，回測會變成「公布前就買進」，不判斷。

## 決策 SQL
```sql
SELECT c.ticker, e.filing_date, e.available_date FROM pop.sec_event e JOIN (SELECT DISTINCT cik, ticker FROM pop.sec_company) c USING (cik) WHERE e.item_code = '2.02' ORDER BY e.available_date DESC, c.ticker LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 一年有 4 份定期報告的公司，每年至少 95% 有 3 次以上的業績公布（8-K Item 2.02）
```sql
WITH q AS (SELECT cik, extract(year FROM filing_date)::int AS y, count(*) AS n FROM (SELECT DISTINCT cik, accession_number, filing_date FROM pop.sec_filing WHERE form IN ('10-Q', '10-K') AND filing_date BETWEEN '2019-01-01' AND '2025-12-31') f GROUP BY 1, 2),
e AS (SELECT cik, extract(year FROM filing_date)::int AS y, count(DISTINCT accession_number) AS n FROM pop.sec_event WHERE item_code = '2.02' GROUP BY 1, 2)
SELECT q.y, count(*) AS companies, count(*) FILTER (WHERE e.n >= 3) AS with_results FROM q LEFT JOIN e USING (cik, y) WHERE q.n = 4 GROUP BY 1 HAVING count(*) FILTER (WHERE e.n >= 3) < 0.95 * count(*)
```

### C2 uniqueness — 同一份 8-K 的業績公布只有一列、一個可得時間
```sql
SELECT cik, accession_number, item_code, count(*) FROM (SELECT cik, accession_number, item_code, available_at FROM pop.sec_event WHERE item_code = '2.02') x GROUP BY 1, 2, 3 HAVING count(DISTINCT available_at) > 1 OR count(*) > 1
```

### C3 point-in-time — 股價在可得日當天的反應最大，是前後 3 天任何一天的 1.5 倍以上（每年各算一次）
```sql
WITH e AS (SELECT DISTINCT c.ticker AS symbol, e.cik, e.available_date AS d, e.filing_date FROM pop.sec_event e JOIN (SELECT DISTINCT cik, ticker FROM pop.sec_company) c USING (cik) WHERE e.item_code = '2.02' AND e.filing_date >= '2019-01-01'), p AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close * split_factor AS c FROM pop.us_stock_daily WHERE trade_date >= '2018-12-01' ORDER BY symbol, trade_date, obtained_date DESC), r AS (SELECT symbol, trade_date, ln(c / lag(c) OVER (PARTITION BY symbol ORDER BY trade_date)) AS r FROM p), n AS (SELECT symbol, trade_date, abs(r) AS a, row_number() OVER (PARTITION BY symbol ORDER BY trade_date) AS n FROM r), k AS (SELECT e.symbol, e.d, min(n.n) AS n FROM e JOIN n ON n.symbol = e.symbol AND n.trade_date >= e.d AND n.trade_date < e.d + 7 GROUP BY 1, 2),
o AS (SELECT extract(year FROM k.d)::int AS y, n.n - k.n AS day, avg(n.a) AS a FROM k JOIN n ON n.symbol = k.symbol AND n.n BETWEEN k.n - 3 AND k.n + 3 GROUP BY 1, 2)
SELECT y, max(a) FILTER (WHERE day = 0) AS on_day, max(a) FILTER (WHERE day <> 0) AS other_days FROM o GROUP BY 1 HAVING max(a) FILTER (WHERE day = 0) < 1.5 * max(a) FILTER (WHERE day <> 0)
```

### C4 accuracy — NVIDIA 5 次業績公布的日期和公司公告相同，而且在美東收盤後
```sql
SELECT g.d FROM (VALUES ('2024-02-21'::date), ('2024-05-22'), ('2025-02-26'), ('2025-05-28'), ('2025-08-27')) AS g(d)
WHERE NOT EXISTS (SELECT 1 FROM pop.sec_event e WHERE e.cik = 1045810 AND e.item_code = '2.02' AND e.filing_date = g.d AND (e.available_at AT TIME ZONE 'Asia/Taipei' AT TIME ZONE 'America/New_York')::time BETWEEN '16:00' AND '18:00')
```

### C5 reasonableness — 每年至少 93% 的定期報告，在業績公布的同時或之後才申報
```sql
WITH f AS MATERIALIZED (SELECT DISTINCT cik, accession_number, report_date, filing_date, available_at FROM pop.sec_filing WHERE form IN ('10-Q', '10-K') AND filing_date BETWEEN '2019-06-01' AND '2026-11-30'), e AS MATERIALIZED (SELECT DISTINCT cik, filing_date, available_at FROM pop.sec_event WHERE item_code = '2.02' AND filing_date >= '2019-01-01'),
z AS (SELECT f.accession_number, f.filing_date, f.available_at, min(e.available_at) AS first FROM f JOIN e ON e.cik = f.cik AND e.filing_date BETWEEN f.report_date AND f.filing_date + 10 GROUP BY 1, 2, 3)
SELECT extract(year FROM filing_date)::int AS y, count(*) AS n, count(*) FILTER (WHERE first <= available_at) AS in_order FROM z GROUP BY 1 HAVING count(*) FILTER (WHERE first <= available_at) < 0.93 * count(*)
```

## 已知限制
- NVIDIA 公布日：[法說會公告](https://investor.nvidia.com/news/press-release-details/2024/NVIDIA-Sets-Conference-Call-for-Fourth-Quarter-Financial-Results/default.aspx)等 5 則。
- C1 不要求 100%：少數公司用 Item 7.01 或 9.01 公布業績（例如 UCTT 2024 年前三季）。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-30 | 5／5 PASS | [run](../runs/2026-12-30_Q173_r160.md) | 第 160 輪：新題第一次執行 |
