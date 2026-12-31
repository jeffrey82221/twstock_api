---
id: Q193
title: 外資與投信同一天買超、股價淨值比又低的公司，可以買嗎？
strategy: 籌碼
status: passing
stocks: []
window: {since: 2004-02-11, until: 2026-12-31}
pop_tables: [institutional_net_buy_sell, institutional_monthly_list, foreign_ownership, company_valuation, ohlcv_daily, company_basic_info_list]
crawl: []                    # 第 162 輪的分層抽樣（425 家 × 4 個月），唯讀
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：取樣日收盤後。

**決策規則**：外資與投信同一天都買超、合計超過當日成交量的 5%，而且股價淨值比低於 1.5 → 買進。缺任何一個數字就不判斷。

四個數字來自三份不同的官方報表。這題確認它們是同一家公司、同一天、同一個單位。

## 決策 SQL
```sql
SELECT i.stk_code, i.trade_date, i.foreign_investors_net_buy_sell AS foreign_net, i.investment_trust_net_buy_sell AS trust_net, o.volume, v.pbr,
       CASE WHEN o.volume IS NULL OR v.pbr IS NULL THEN '資料不足' WHEN i.foreign_investors_net_buy_sell > 0 AND i.investment_trust_net_buy_sell > 0 AND i.foreign_investors_net_buy_sell + i.investment_trust_net_buy_sell > 0.05 * o.volume AND v.pbr < 1.5 THEN 'buy' ELSE 'pass' END AS verdict
FROM pop.institutional_net_buy_sell i LEFT JOIN pop.ohlcv_daily o USING (stk_code, trade_date) LEFT JOIN pop.company_valuation v ON v.stk_code = i.stk_code AND v.data_date = i.trade_date
WHERE i.trade_date IS NOT NULL ORDER BY verdict, i.trade_date DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 三大法人的取樣只落在官方有提供的日子（上市 2012-05、上櫃 2014-12 起）
```sql
SELECT s.stk_code, s.month_start_date, b.market FROM pop.institutional_monthly_list s JOIN pop.company_basic_info_list b USING (stk_code)
WHERE s.month_start_date < CASE WHEN b.market = '上櫃' THEN DATE '2014-12-01' ELSE DATE '2012-05-01' END
```

### C2 cross-source — 本益比表的收盤價，等於同一天日 K 的收盤價
```sql
SELECT v.stk_code, v.data_date FROM pop.company_valuation v JOIN pop.ohlcv_daily o ON o.stk_code = v.stk_code AND o.trade_date = v.data_date WHERE v.close_price <> o.close
```
可比對列數：
```sql
SELECT count(*) FROM pop.company_valuation v JOIN pop.ohlcv_daily o ON o.stk_code = v.stk_code AND o.trade_date = v.data_date WHERE v.close_price IS NOT NULL AND o.close IS NOT NULL
```

### C3 consistency — 估值用的股數，等於同一天外資持股表的發行股數
```sql
SELECT v.stk_code, v.data_date, v.estimated_shares, f.issued_shares FROM pop.company_valuation v JOIN pop.foreign_ownership f ON f.stk_code = v.stk_code AND f.data_date = v.data_date WHERE v.estimated_shares <> f.issued_shares
```
可比對列數：
```sql
SELECT count(*) FROM pop.company_valuation v JOIN pop.foreign_ownership f ON f.stk_code = v.stk_code AND f.data_date = v.data_date WHERE v.estimated_shares IS NOT NULL AND f.issued_shares IS NOT NULL
```

### C4 unit — 外資或投信的買賣超不超過當日成交股數（單位都是股；上櫃成交股數以千股計，容許 1,000 股）
```sql
SELECT i.stk_code, i.trade_date, i.foreign_investors_net_buy_sell, i.investment_trust_net_buy_sell, o.volume FROM pop.institutional_net_buy_sell i JOIN pop.ohlcv_daily o USING (stk_code, trade_date)
WHERE greatest(abs(i.foreign_investors_net_buy_sell), abs(i.investment_trust_net_buy_sell)) > o.volume + 1000
```

### C5 reasonableness — 官方漲跌價差不超過漲跌停（2015-06-01 前 7%，之後 10%）
```sql
SELECT stk_code, trade_date, close, change FROM pop.ohlcv_daily
WHERE close <> change AND abs(change / (close - change)) > CASE WHEN trade_date < '2015-06-01' THEN 0.0701 ELSE 0.1001 END
```

### C6 validity — 股票名稱沒有解不出來的亂碼
```sql
SELECT 'foreign_ownership' AS t, stk_code, stock_name, data_date FROM pop.foreign_ownership WHERE strpos(stock_name, chr(65533)) > 0
UNION ALL SELECT 'institutional_net_buy_sell', stk_code, stock_name, trade_date FROM pop.institutional_net_buy_sell WHERE strpos(stock_name, chr(65533)) > 0
UNION ALL SELECT 'company_valuation', stk_code, stock_name, data_date FROM pop.company_valuation WHERE strpos(stock_name, chr(65533)) > 0
```

## 已知限制
- 公司是分層抽樣，每家只有幾個月；可以檢查資料，不能當成選股回測。
- C2、C3 的兩邊來自不同報表，但都是證交所或櫃買發布，所以歸在一致性，不是準確性。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 4／6 PASS，C1、C6 FAIL | [run](../runs/2026-12-31_Q193_r162.md) | 第 162 輪：新題第一次執行 |
| 2026-12-31 | 6／6 PASS | [run](../runs/2026-12-31_Q193_r163.md) | 第 163 輪：I082、I084 修復後通過 |
