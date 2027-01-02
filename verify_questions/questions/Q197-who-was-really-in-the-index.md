---
id: Q197
title: 2018 年 10 月以來的任何一天，我能不能拿到當時的 S&P 500 名單，而且每一家都有價格？
strategy: 回測
status: passing
stocks: []
window: {since: 2018-01-02, until: 2026-01-28}
pop_tables: [sp500_membership, sp500_change, us_history_security, us_history_daily, us_stock_daily]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2027-01-02
---

## 決策情境
決策時點 T：2018-10 以後的任一交易日。

**決策規則**：當天的成分股九成以上有正常的價格（`price_check = 'ok'`），才可以拿來做選股回測；否則跳過那一天。只用現在還在的公司回測，會高估報酬。

## 決策 SQL
```sql
SELECT d.trade_date, count(*) AS members, count(h.close) FILTER (WHERE h.price_check = 'ok') AS priced, CASE WHEN count(h.close) FILTER (WHERE h.price_check = 'ok') >= 0.9 * count(*) THEN 'usable' ELSE 'skip' END AS verdict FROM (SELECT DISTINCT trade_date FROM pop.us_stock_daily) d JOIN pop.sp500_membership m ON m.start_date <= d.trade_date AND (m.end_date IS NULL OR m.end_date > d.trade_date) LEFT JOIN pop.us_history_daily h ON h.security_id = m.security_id AND h.trade_date = d.trade_date WHERE d.trade_date BETWEEN '2018-10-01' AND '2026-01-28' GROUP BY 1 ORDER BY 1 DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每家公司在自己的起訖日之間，缺的交易日都有登記在 missing_days
```sql
SELECT s.security_id, c.trade_date FROM (SELECT DISTINCT ON (security_id) security_id, first_date, last_date, missing_days FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) s JOIN (SELECT DISTINCT trade_date FROM pop.us_stock_daily) c ON c.trade_date BETWEEN s.first_date AND s.last_date LEFT JOIN pop.us_history_daily h ON h.security_id = s.security_id AND h.trade_date = c.trade_date WHERE h.trade_date IS NULL AND NOT s.missing_days ? c.trade_date::text
```

### C2 field — 2018-10 以後的成分股都連得到價格（在指數內至少 5 天，而且在價格資料結束以前加入）
```sql
SELECT symbol, start_date, end_date FROM pop.sp500_membership WHERE security_id IS NULL AND start_date <= (SELECT max(trade_date) FROM pop.us_history_daily) AND (end_date IS NULL OR (end_date > '2018-10-01' AND end_date - start_date >= 5))
```

### C3 uniqueness — 同一代號的在榜期間不重疊，同一家公司同一天只有一列價格
```sql
SELECT a.symbol AS who, a.start_date AS day FROM pop.sp500_membership a JOIN pop.sp500_membership b ON b.symbol = a.symbol AND b.start_date > a.start_date AND (a.end_date IS NULL OR a.end_date > b.start_date) UNION ALL SELECT security_id, trade_date FROM pop.us_history_daily GROUP BY 1, 2 HAVING count(*) > 1 UNION ALL SELECT security_id, obtained_date FROM pop.us_history_security GROUP BY 1, 2 HAVING count(*) > 1
```

### C4 accuracy — 18 筆成分股變動的生效日，和 S&P Dow Jones Indices 的公告相同
```sql
-- 出處：S&P Dow Jones Indices 新聞稿 2020-12-11、2023-05-01、2023-12-01、2024-09-06；2018-06-04 的 Twitter／Monsanto 為 CNBC 與 Fortune 的轉載。取得於 2027-01-02
SELECT g.* FROM (VALUES ('add', 'TWTR', DATE '2018-06-07'), ('remove', 'MON', DATE '2018-06-07'), ('add', 'TSLA', DATE '2020-12-21'), ('remove', 'AIV', DATE '2020-12-21'), ('add', 'AXON', DATE '2023-05-04'), ('remove', 'FRC', DATE '2023-05-04'), ('add', 'UBER', DATE '2023-12-18'), ('add', 'JBL', DATE '2023-12-18'), ('add', 'BLDR', DATE '2023-12-18'), ('remove', 'SEE', DATE '2023-12-18'), ('remove', 'ALK', DATE '2023-12-18'), ('remove', 'SEDG', DATE '2023-12-18'), ('add', 'PLTR', DATE '2024-09-23'), ('add', 'DELL', DATE '2024-09-23'), ('add', 'ERIE', DATE '2024-09-23'), ('remove', 'AAL', DATE '2024-09-23'), ('remove', 'ETSY', DATE '2024-09-23'), ('remove', 'BIO', DATE '2024-09-23')) AS g(action, symbol, day) LEFT JOIN pop.sp500_change c ON (c.action, c.symbol, c.change_date) = (g.action, g.symbol, g.day) LEFT JOIN pop.sp500_membership m ON m.symbol = g.symbol AND g.day = CASE g.action WHEN 'add' THEN m.start_date ELSE m.end_date END WHERE c.symbol IS NULL OR m.symbol IS NULL
```

可比對列數：
```sql
SELECT count(*) FROM (VALUES ('add', 'TWTR', DATE '2018-06-07'), ('remove', 'MON', DATE '2018-06-07'), ('add', 'TSLA', DATE '2020-12-21'), ('remove', 'AIV', DATE '2020-12-21'), ('add', 'AXON', DATE '2023-05-04'), ('remove', 'FRC', DATE '2023-05-04'), ('add', 'UBER', DATE '2023-12-18'), ('add', 'JBL', DATE '2023-12-18'), ('add', 'BLDR', DATE '2023-12-18'), ('remove', 'SEE', DATE '2023-12-18'), ('remove', 'ALK', DATE '2023-12-18'), ('remove', 'SEDG', DATE '2023-12-18'), ('add', 'PLTR', DATE '2024-09-23'), ('add', 'DELL', DATE '2024-09-23'), ('add', 'ERIE', DATE '2024-09-23'), ('remove', 'AAL', DATE '2024-09-23'), ('remove', 'ETSY', DATE '2024-09-23'), ('remove', 'BIO', DATE '2024-09-23')) AS g(action, symbol, day) JOIN (SELECT DISTINCT symbol FROM pop.sp500_change) c USING (symbol)
```

### C5 internal — 2018 年以後，變動紀錄的每一筆加入與剔除，都等於在榜期間的起日與訖日
```sql
SELECT c.action, c.symbol, c.change_date FROM pop.sp500_change c WHERE c.change_date >= '2018-01-01' AND NOT EXISTS (SELECT 1 FROM pop.sp500_membership m WHERE m.symbol = c.symbol AND c.change_date = CASE c.action WHEN 'add' THEN m.start_date ELSE m.end_date END)
```

可比對列數：
```sql
SELECT count(*) FROM pop.sp500_change WHERE change_date >= '2018-01-01'
```

### C6 reasonableness — 2018 年以後每天的成分股在 500 到 510 檔之間（500 家公司，少數有兩種股票）
```sql
SELECT d.trade_date, count(m.symbol) AS n FROM (SELECT trade_date FROM (SELECT DISTINCT trade_date FROM pop.us_stock_daily) x WHERE trade_date >= '2018-01-02') d LEFT JOIN pop.sp500_membership m ON m.start_date <= d.trade_date AND (m.end_date IS NULL OR m.end_date > d.trade_date) GROUP BY 1 HAVING count(m.symbol) NOT BETWEEN 500 AND 510
```

### C7 point-in-time — 成分股資訊不早於生效日，價格是交易日的隔天
```sql
SELECT symbol AS who, start_date AS day FROM pop.sp500_membership WHERE available_date IS DISTINCT FROM start_date UNION ALL SELECT symbol, change_date FROM pop.sp500_change WHERE available_date IS DISTINCT FROM change_date UNION ALL SELECT security_id, trade_date FROM pop.us_history_daily WHERE available_date IS DISTINCT FROM trade_date + 1
```

### C8 availability — 每一檔股票與成分股名單的原始回應都拿得到
```sql
SELECT security_id AS who FROM pop.raw_us_history_price WHERE us_history_price IS NULL OR jsonb_array_length(us_history_price->'items') = 0 OR us_history_price->>'found' = 'false' UNION ALL SELECT 'sp500' FROM pop.raw_sp500 WHERE sp500 IS NULL OR sp500->>'found' = 'false'
```

## 已知限制
- 2018 年 1 月到 9 月有二十多家後來被併購的公司沒有價格，回測從 2018-10 開始。
- 有 8 個交易日來源整天沒有資料，另有十多天缺一成以內的公司，都登記在 `missing_days`，決策 SQL 會跳過不到九成的日子。
- 2018-11-01、2018-11-06、2018-12-27、2019-02-14 有大量收盤價是前一天的舊值（`stale_close`）；2021-05-05、2023-06-05 有大量收盤價不在當天高低價之間（`bad_range`）。這 6 天也會跳過，1,841 個交易日共跳過 14 天。
- C2 排除在榜不到 5 天的 4 列，是分拆或換代號當週的過渡列。
- 資料到 2026-01-28 為止，來源之後沒有更新。紀錄只寫通過與否，不放價格。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2027-01-02 | 8／8 PASS | [run](../runs/2027-01-02_Q197_r166.md) | 第 166 輪：新題第一次執行；審查後修正決策 SQL（只算正常的價格），斷言結果不變 |
| 2027-01-02 | 8／8 PASS | [run](../runs/2027-01-02_Q197_r167.md) | 第 167 輪：重新載入後重跑 |
