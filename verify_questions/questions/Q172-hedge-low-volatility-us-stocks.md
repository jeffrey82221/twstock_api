---
id: Q172
title: 要降低組合波動，哪些美股近半年波動最低、和大盤連動最小？該留多少 SPY 避險？
strategy: risk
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

**決策規則**：波動度排在最低的 20 檔，而且和 SPY 的相關低於 0.3，才列入「防禦部位」。任何一檔交易日有缺或日期錯位就不判斷：錯一天，相關會變成零，股票會被誤認為低連動。

## 決策 SQL
```sql
WITH d AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close * split_factor AS c FROM pop.us_stock_daily WHERE trade_date >= CURRENT_DATE - 180 ORDER BY symbol, trade_date, obtained_date DESC), r AS (SELECT symbol, trade_date, ln(c / lag(c) OVER (PARTITION BY symbol ORDER BY trade_date)) AS r FROM d)
SELECT a.symbol, round(stddev(a.r)::numeric * 16, 2) AS yearly_volatility, round(corr(a.r, s.r)::numeric, 2) AS with_spy FROM r a JOIN r s ON s.symbol = 'SPY' AND s.trade_date = a.trade_date WHERE a.symbol <> 'SPY' GROUP BY 1 ORDER BY 2 LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 2024-06 以後，SPY 有交易的每一天，每檔在自己的上市期間內都有價格
```sql
WITH d AS (SELECT DISTINCT symbol, trade_date FROM pop.us_stock_daily WHERE trade_date >= '2024-06-01'), s AS (SELECT symbol, min(trade_date) AS a, max(trade_date) AS b FROM d GROUP BY 1)
SELECT s.symbol, k.trade_date FROM s JOIN d k ON k.symbol = 'SPY' AND k.trade_date BETWEEN s.a AND s.b LEFT JOIN d ON d.symbol = s.symbol AND d.trade_date = k.trade_date WHERE d.symbol IS NULL
```

### C2 reasonableness — 2020 年以後，個股和 SPY 的相關在同一天最高，不是前一天或後一天（日期沒有錯位）
```sql
WITH p AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close * split_factor AS c FROM pop.us_stock_daily WHERE trade_date >= '2020-01-01' ORDER BY symbol, trade_date, obtained_date DESC), r AS (SELECT symbol, trade_date, ln(c / lag(c) OVER (PARTITION BY symbol ORDER BY trade_date)) AS r FROM p), m AS (SELECT trade_date, r AS m, lag(r) OVER w AS before, lead(r) OVER w AS after FROM r WHERE symbol = 'SPY' WINDOW w AS (ORDER BY trade_date))
SELECT r.symbol, corr(r.r, m) AS same, corr(r.r, before) AS before, corr(r.r, after) AS after FROM r JOIN m USING (trade_date) WHERE r.symbol <> 'SPY' GROUP BY 1 HAVING count(*) >= 250 AND corr(r.r, m) <= greatest(corr(r.r, before), corr(r.r, after))
```

### C3 internal — 用收盤價和用當日高低價算出的波動度，比值在 0.7～2.5
```sql
WITH p AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, high, low, close * split_factor AS c FROM pop.us_stock_daily WHERE trade_date >= '2024-06-01' ORDER BY symbol, trade_date, obtained_date DESC), r AS (SELECT symbol, ln(c / lag(c) OVER (PARTITION BY symbol ORDER BY trade_date)) AS r, ln(high / low) AS hl FROM p)
SELECT symbol, stddev(r) AS by_close, sqrt(avg(hl * hl) / (4 * ln(2))) AS by_range FROM r GROUP BY 1 HAVING count(*) >= 60 AND stddev(r) / sqrt(avg(hl * hl) / (4 * ln(2))) NOT BETWEEN 0.7 AND 2.5
```

### C4 accuracy — SPY 的年度含息報酬和 S&P 500 含息指數公布值相差 0.4 個百分點以內（2018、2019、2022、2023、2024）
```sql
WITH p AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close * total_return_factor AS tr FROM pop.us_stock_daily WHERE symbol = 'SPY' AND trade_date >= '2017-12-01' ORDER BY symbol, trade_date, obtained_date DESC), y AS (SELECT DISTINCT ON (extract(year FROM trade_date)) extract(year FROM trade_date)::int AS y, tr FROM p ORDER BY extract(year FROM trade_date), trade_date DESC), z AS (SELECT y, 100 * (tr / lag(tr) OVER (ORDER BY y) - 1) AS pct FROM y)
SELECT g.y, g.pct AS index_pct FROM (VALUES (2018, -4.38), (2019, 31.49), (2022, -18.11), (2023, 26.29), (2024, 25.02)) AS g(y, pct) LEFT JOIN z USING (y) WHERE z.pct IS NULL OR abs(z.pct - g.pct) > 0.4
```

### C5 point-in-time — 收盤價最早在交易日的隔天才看得到
```sql
SELECT symbol, trade_date, available_date FROM pop.us_stock_daily WHERE trade_date >= '2024-06-01' AND (available_date <= trade_date OR (available_basis = 'us_close' AND available_date <> trade_date + 1))
```

### C6 uniqueness — 兩個代號不會連續多天收盤價與成交量都相同
```sql
WITH d AS (SELECT DISTINCT symbol, trade_date, close, volume FROM pop.us_stock_daily WHERE trade_date >= '2026-06-01' AND volume > 0)
SELECT a.symbol, b.symbol AS twin, count(*) AS days FROM d a JOIN d b ON b.trade_date = a.trade_date AND b.close = a.close AND b.volume = a.volume AND b.symbol > a.symbol GROUP BY 1, 2 HAVING count(*) >= 2
```

## 已知限制
- S&P 500 含息指數年報酬：[Slickcharts](https://www.slickcharts.com/sp500/returns)、[馬里蘭大學 Kass 教授整理](https://blog.umd.edu/davidkass/?p=2676)。SPY 有費用，差距門檻 0.4 個百分點。
- 2024 年以後 T、VZ 和大盤幾乎不連動，所以 C2 從 2020 年算起。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-30 | 6／6 PASS | [run](../runs/2026-12-30_Q172_r160.md) | 第 160 輪：新題第一次執行 |
