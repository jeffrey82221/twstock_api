---
id: Q177
title: 前一晚美股大跌，隔天開盤前該不該用臺指期避險？VIX 試算值能當訊號嗎？
strategy: market
status: passing
stocks: []
window: {}
pop_tables: [taifex_derivatives_daily, taiwan_vix_estimate, us_stock_daily]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一交易日。

**決策規則**：前一晚 SPY 跌超過 2%，而且臺指期夜盤跌超過 1.5%，就在日盤開盤避險。台美日期對錯一天，等於偷看當晚的美股，不判斷。VIX 試算值在履約價截斷的日子不當訊號。

## 決策 SQL
```sql
SELECT t.trade_date, t.tx_after_hours_close, t.tx_close, v.vix_estimate, v.strikes_truncated FROM pop.taifex_derivatives_daily t LEFT JOIN pop.taiwan_vix_estimate v USING (trade_date) ORDER BY t.trade_date DESC LIMIT 10
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 2010 年以後，臺指期有收盤價的每一天都有 VIX 試算列
```sql
SELECT t.trade_date FROM (SELECT DISTINCT trade_date FROM pop.taifex_derivatives_daily WHERE trade_date >= '2010-01-01' AND tx_close > 0) t LEFT JOIN (SELECT DISTINCT trade_date FROM pop.taiwan_vix_estimate) v USING (trade_date) WHERE v.trade_date IS NULL
```

### C2 reasonableness — VIX 試算值和臺指期反向變動，相關在 -0.4 以下（2007 年以後，每年各算一次，不含截斷的日子）
```sql
WITH t AS (SELECT DISTINCT ON (trade_date) trade_date, tx_close, tx_after_hours_close, tx_settlement_price FROM pop.taifex_derivatives_daily WHERE tx_close > 0 ORDER BY trade_date, as_of DESC), v AS (SELECT DISTINCT ON (trade_date) trade_date, vix_estimate, strikes_truncated FROM pop.taiwan_vix_estimate WHERE vix_estimate IS NOT NULL ORDER BY trade_date, as_of DESC), j AS (SELECT t.trade_date, ln(tx_close / lag(tx_close) OVER w) AS r, vix_estimate - lag(vix_estimate) OVER w AS dv, strikes_truncated OR lag(strikes_truncated) OVER w AS cut FROM t JOIN v USING (trade_date) WINDOW w AS (ORDER BY trade_date))
SELECT extract(year FROM trade_date)::int AS y, count(*) AS n, corr(r, dv) AS k FROM j WHERE NOT cut AND trade_date >= '2007-01-01' GROUP BY 1 HAVING corr(r, dv) > -0.4
```

### C3 point-in-time — 臺指期跟著前一晚的 SPY 走，相關高於同日期的 SPY（每 3 年各算一次）
```sql
WITH t AS (SELECT DISTINCT ON (trade_date) trade_date, tx_close, tx_after_hours_close, tx_settlement_price FROM pop.taifex_derivatives_daily WHERE tx_close > 0 ORDER BY trade_date, as_of DESC), r AS (SELECT trade_date, ln(tx_close / lag(tx_close) OVER (ORDER BY trade_date)) AS r FROM t), p AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close * split_factor AS c FROM pop.us_stock_daily WHERE symbol = 'SPY' AND trade_date >= '2010-01-01' ORDER BY symbol, trade_date, obtained_date DESC), s AS (SELECT trade_date, ln(c / lag(c) OVER (ORDER BY trade_date)) AS s, lead(trade_date) OVER (ORDER BY trade_date) AS next FROM p)
SELECT extract(year FROM r.trade_date)::int / 3 * 3 AS y, corr(r, a.s) AS night_before, corr(r, b.s) AS same_date FROM r JOIN s a ON a.trade_date < r.trade_date AND a.next >= r.trade_date JOIN s b ON b.trade_date = r.trade_date GROUP BY 1 HAVING corr(r, a.s) <= corr(r, b.s) OR corr(r, a.s) < 0.25
```

### C4 cross-source — 臺指期夜盤的漲跌和同一晚的 SPY 相關在 0.5 以上（2018 年以後，每年各算一次）
```sql
WITH t AS (SELECT DISTINCT ON (trade_date) trade_date, tx_close, tx_after_hours_close, tx_settlement_price FROM pop.taifex_derivatives_daily WHERE tx_close > 0 ORDER BY trade_date, as_of DESC), a AS (SELECT trade_date, ln(tx_after_hours_close / lag(tx_close) OVER (ORDER BY trade_date)) AS r FROM t WHERE trade_date >= '2018-01-01'), p AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close * split_factor AS c FROM pop.us_stock_daily WHERE symbol = 'SPY' AND trade_date >= '2017-12-01' ORDER BY symbol, trade_date, obtained_date DESC), s AS (SELECT trade_date, ln(c / lag(c) OVER (ORDER BY trade_date)) AS s, lead(trade_date) OVER (ORDER BY trade_date) AS next FROM p)
SELECT extract(year FROM a.trade_date)::int AS y, count(*) AS n, corr(a.r, s.s) AS k FROM a JOIN s ON s.trade_date < a.trade_date AND s.next >= a.trade_date GROUP BY 1 HAVING corr(a.r, s.s) < 0.5
```

## 已知限制
- 2008～2009 年約六成的日子履約價被截斷，試算值和期貨的反向關係很弱，不能當恐慌指標。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-30 | 4／4 PASS | [run](../runs/2026-12-30_Q177_r160.md) | 第 160 輪：新題第一次執行 |
