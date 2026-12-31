---
id: Q191
title: 回測的股票池有沒有包含後來下市的公司？今天的名單和行情是最新的嗎？
strategy: 市場
status: passing
stocks: []
window: {}
pop_tables: [delisted_company_list, listed_company_list, ohlcv_daily_current, ohlcv_daily, company_basic_info_list]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：建立回測股票池的那一天。

**決策規則**：股票池＝當時還沒下市的公司，加上現在仍在交易的公司。下市日當天起不再交易。

## 決策 SQL
```sql
SELECT market, extract(year FROM delisting_date)::int AS y, count(*) AS delisted FROM pop.delisted_company_list WHERE delisting_date >= DATE '2017-01-01' GROUP BY 1, 2 ORDER BY 2 DESC, 1 LIMIT 24
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 2005 年起，上市與上櫃每年都有下市的公司
```sql
SELECT m.market, y FROM (VALUES ('上市'), ('上櫃')) AS m(market) CROSS JOIN generate_series(2005, 2026) AS y WHERE NOT EXISTS (SELECT 1 FROM pop.delisted_company_list d WHERE d.market = m.market AND extract(year FROM d.delisting_date) = y)
```

### C2 uniqueness — 下市名單和現行名單都是一家公司一列
```sql
SELECT 'delisted' AS list, market || stk_code AS k FROM pop.delisted_company_list GROUP BY 1, 2 HAVING count(*) > 1 UNION ALL SELECT 'listed', stk_code FROM pop.listed_company_list GROUP BY 1, 2 HAVING count(*) > 1 UNION ALL SELECT 'quote', stk_code || trade_date FROM pop.ohlcv_daily_current GROUP BY 1, 2 HAVING count(*) > 1
```

### C3 accuracy — 矽品 2018-04-30、台揚 2026-12-21 終止上市
```sql
-- 出處：矽品：時報新聞與日月光投控掛牌日。台揚：數位時代 article/93582 與 TVBS money/4048991 轉載的證交所公告。讀取於 2026-12-31
WITH golden(stk_code, d) AS (VALUES ('2325', DATE '2018-04-30'), ('2314', DATE '2026-12-21'))
SELECT g.stk_code, g.d, x.delisting_date FROM golden g LEFT JOIN pop.delisted_company_list x USING (stk_code) WHERE x.delisting_date IS DISTINCT FROM g.d
```

可比對列數：
```sql
SELECT count(*) AS comparable FROM pop.delisted_company_list WHERE stk_code IN ('2325', '2314')
```

### C4 accuracy — 除權息前一個交易日的收盤價，和證交所除權息計算結果表的「前收盤價」相同
```sql
-- 出處：證交所 rwd/zh/exRight/TWT49U 2026-12-01～12-18（管線用的是個股日成交，不是這張表），讀取於 2026-12-31
WITH golden(stk_code, ex_date, close_before) AS (VALUES ('1437', DATE '2026-12-03', 30.05), ('2345', DATE '2026-12-04', 1720), ('3701', DATE '2026-12-04', 66.80), ('2330', DATE '2026-12-10', 2120))
SELECT g.*, o.close FROM golden g LEFT JOIN LATERAL (SELECT close FROM pop.ohlcv_daily_current c WHERE c.stk_code = g.stk_code AND c.trade_date < g.ex_date ORDER BY c.trade_date DESC LIMIT 1) o ON true WHERE o.close IS DISTINCT FROM g.close_before
```

可比對列數：
```sql
SELECT count(DISTINCT stk_code) AS comparable FROM pop.ohlcv_daily_current WHERE stk_code IN ('1437', '2345', '3701', '2330')
```

### C5 point-in-time — 下市日之後沒有行情，名單也沒有還沒到的下市日
```sql
SELECT d.stk_code, d.delisting_date, max(o.trade_date) AS last_trade FROM pop.delisted_company_list d LEFT JOIN pop.ohlcv_daily o ON o.stk_code = d.stk_code AND o.trade_date >= d.delisting_date GROUP BY 1, 2 HAVING count(o.trade_date) > 0 OR d.delisting_date > (now() AT TIME ZONE 'Asia/Taipei')::date
```

### C6 cross-source — 現行名單的每家公司在公司基本資料都查得到，名稱相同
```sql
SELECT l.stk_code, l.company_name, b.short_name AS basic FROM pop.listed_company_list l LEFT JOIN pop.company_basic_info_list b USING (stk_code) WHERE b.stk_code IS NULL OR b.short_name <> l.company_name
```

### C7 timeliness — 下市超過 7 天的公司已經從現行名單移除
```sql
SELECT l.stk_code, l.company_name, d.delisting_date FROM pop.listed_company_list l JOIN pop.delisted_company_list d USING (stk_code) JOIN pop.company_basic_info_list b USING (stk_code) WHERE d.delisting_date < (now() AT TIME ZONE 'Asia/Taipei')::date - 7 AND b.listing_date < d.delisting_date
```

### C8 validity — 代號四碼（存託憑證是 91 開頭的六碼）、有公司名稱，行情沒有空值
```sql
SELECT 'delisted' AS list, stk_code FROM pop.delisted_company_list WHERE stk_code !~ '^([0-9]{4}|91[0-9]{4})$' OR coalesce(company_name, '') = '' OR market NOT IN ('上市', '上櫃') UNION ALL SELECT 'listed', stk_code FROM pop.listed_company_list WHERE stk_code !~ '^([0-9]{4}|91[0-9]{4})$' OR coalesce(company_name, '') = '' UNION ALL SELECT 'quote', stk_code FROM pop.ohlcv_daily_current WHERE close IS NULL OR volume IS NULL OR trade_value IS NULL
```

### C9 reasonableness — 當日行情的最高、最低價合理，漲跌不超過 10%
```sql
SELECT stk_code, trade_date, open, high, low, close, change FROM pop.ohlcv_daily_current WHERE high < greatest(open, close, low) OR low > least(open, close) OR (change IS NOT NULL AND close - change > 0 AND abs(change) > 0.10 * (close - change) + 0.01)
```

### C10 precision — 當日行情的收盤價都落在升降單位上
```sql
SELECT stk_code, trade_date, close FROM pop.ohlcv_daily_current WHERE close % CASE WHEN close < 10 THEN 0.01 WHEN close < 50 THEN 0.05 WHEN close < 100 THEN 0.1 WHEN close < 500 THEN 0.5 WHEN close < 1000 THEN 1 ELSE 5 END <> 0
```

### C11 availability — 當日行情的原始回應都有內容
```sql
SELECT stk_code, trade_date FROM pop.raw_ohlcv_current_day WHERE ohlcv IS NULL OR ohlcv->>'error' IS NOT NULL
```

### C12 freshness — 行情涵蓋到目標清單的最後一個交易日
```sql
SELECT max(l.trade_date) AS wanted, (SELECT max(trade_date) FROM pop.ohlcv_daily_current) AS loaded FROM pop.ohlcv_current_day_list l HAVING max(l.trade_date) > (SELECT max(trade_date) FROM pop.ohlcv_daily_current) + 4
```

## 已知限制
- 下市名單與現行名單是純文字與日期的清單，沒有數值，所以沒有精確性可以檢查。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 11／12 PASS，C7 FAIL | [run](../runs/2026-12-31_Q191_r161.md) | 第 161 輪：新題第一次執行；I079 |
| 2026-12-31 | 11／12 PASS，C6 FAIL | [run](../runs/2026-12-31_Q191_r162.md) | 第 162 輪：C7 通過（I079 關閉）；C6 → I081 |
| 2026-12-31 | 12／12 PASS | [run](../runs/2026-12-31_Q191_r163.md) | 第 163 輪：I081 更新後通過；C6 改比官方簡稱 |
