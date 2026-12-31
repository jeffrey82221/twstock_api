---
id: Q196
title: 這檔台股的流動性夠不夠？日 K 的價格真的買得到嗎？
strategy: 技術
status: passing
stocks: []
window: {since: 2005-03-01, until: 2026-12-18}
pop_tables: [ohlcv_daily, ohlcv_monthly_list, raw_ohlcv_monthly]
crawl: []                    # 第 162 輪的分層抽樣，唯讀
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：取樣月結束後。

**決策規則**：月平均每日成交金額超過 5,000 萬元，而且沒有任何一天零成交 → 可以交易；否則跳過。

回測常假設可以用收盤價成交，所以價格必須是交易所真的能掛出的價格。

## 決策 SQL
```sql
SELECT stk_code, date_trunc('month', trade_date)::date AS month, round(avg(trade_value)) AS avg_value, count(*) FILTER (WHERE volume = 0) AS zero_days,
       CASE WHEN avg(trade_value) > 50000000 AND count(*) FILTER (WHERE volume = 0) = 0 THEN 'tradable' ELSE 'skip' END AS verdict
FROM pop.ohlcv_daily GROUP BY 1, 2 ORDER BY 2 DESC, 3 DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每個取樣月都有日 K（來源明確回答整個月沒有交易的除外，例如減資停牌）
```sql
SELECT s.stk_code, s.month_start_date FROM pop.ohlcv_monthly_list s WHERE NOT EXISTS (SELECT 1 FROM pop.ohlcv_daily o WHERE o.stk_code = s.stk_code AND o.trade_date >= s.month_start_date AND o.trade_date < s.month_start_date + INTERVAL '1 month')
  AND NOT EXISTS (SELECT 1 FROM pop.raw_ohlcv_monthly r WHERE r.stk_code = s.stk_code AND r.month_start_date = s.month_start_date AND r.ohlcv->>'found' = 'true' AND r.ohlcv->'rows' = '[]'::jsonb)
```

### C2 precision — 2005-03 以後，開高低收都是合法的升降單位（普通股）
```sql
SELECT stk_code, trade_date, p FROM pop.ohlcv_daily CROSS JOIN LATERAL (VALUES (open), (high), (low), (close)) v(p)
WHERE trade_date >= '2005-03-01' AND stk_code ~ '^[1-9][0-9]{3}$' AND p > 0
  AND mod(p, CASE WHEN p < 10 THEN 0.01 WHEN p < 50 THEN 0.05 WHEN p < 100 THEN 0.1 WHEN p < 500 THEN 0.5 WHEN p < 1000 THEN 1 ELSE 5 END) <> 0
```
可比對列數：
```sql
SELECT count(*) FROM pop.ohlcv_daily WHERE trade_date >= '2005-03-01' AND stk_code ~ '^[1-9][0-9]{3}$' AND close > 0
```

### C3 reasonableness — 成交均價在當日高低價的上下 10% 之內（成交 100 張以上）
```sql
SELECT stk_code, trade_date, volume FROM pop.ohlcv_daily WHERE volume >= 100000 AND high IS NOT NULL AND (trade_value / volume > high * 1.1 OR trade_value / volume < low * 0.9)
```

### C4 validity — 成交筆數不超過成交股數，有成交金額就有成交股數
```sql
SELECT stk_code, trade_date FROM pop.ohlcv_daily WHERE (volume > 2000 AND transaction_count > volume) OR (volume = 0 AND trade_value > 100000)
```

### C5 uniqueness — 同一檔同一天只有一列
```sql
SELECT stk_code, trade_date, count(*) FROM pop.ohlcv_daily GROUP BY 1, 2 HAVING count(*) > 1
```

## 已知限制
- 上櫃的成交股數以千股計，小量交易的均價誤差大，所以 C3 只看 100 張以上。
- C3 的 10% 取自現行漲跌停幅度。有 38 列的均價超出當日高低價（最多 8.9%），推測是盤後與鉅額交易，還沒對照官方明細。
- 2005-03 以前的升降單位不同，C2 不檢查。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 5／5 PASS | [run](../runs/2026-12-31_Q196_r164.md) | 第 164 輪：新題第一次執行 |
