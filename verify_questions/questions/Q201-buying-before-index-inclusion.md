---
id: Q201
title: 股票被加入 S&P 500 前後，還有沒有價差可以賺？
strategy: 事件
status: passing
stocks: []
window: {since: 2018-01-02, until: 2026-01-28}
pop_tables: [sp500_membership, sp500_change, us_history_daily]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2027-01-02
---

## 決策情境
決策時點 T：加入生效日的前一個交易日收盤。

**決策規則**：加入後 20 天的平均超額報酬（相對 SPY）大於 1%，而且超過一半的個案為正 → 值得研究；否則不做。生效日錯一天，結果就會反過來。

## 決策 SQL
```sql
WITH d AS (SELECT security_id, symbol, trade_date, close * total_return_factor AS v, lag(close * total_return_factor, 10) OVER w AS b10, lead(close * total_return_factor, 20) OVER w AS a20, lead(trade_date) OVER w AS next_day FROM pop.us_history_daily WINDOW w AS (PARTITION BY security_id ORDER BY trade_date)), e AS (SELECT extract(year FROM m.start_date)::int AS year, d.v / d.b10 - s.v / s.b10 AS before_excess, d.a20 / d.v - s.a20 / s.v AS after_excess FROM pop.sp500_membership m JOIN d ON d.security_id = m.security_id AND d.trade_date < m.start_date AND d.next_day >= m.start_date JOIN d s ON s.symbol = 'SPY' AND s.trade_date = d.trade_date WHERE m.start_date >= '2018-04-01') SELECT coalesce(year::text, 'all') AS year, count(*) AS added, round(avg(before_excess)::numeric, 4) AS before_10_days, count(after_excess) AS after_cases, round(avg(after_excess)::numeric, 4) AS after_20_days, round(avg((after_excess > 0)::int)::numeric, 2) AS after_positive_share FROM e GROUP BY GROUPING SETS ((year), ()) ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 2018 到 2025 每一年都有加入和剔除的紀錄，而且兩邊家數相差不超過 2
```sql
SELECT y, count(c.symbol) FILTER (WHERE c.action = 'add') AS added, count(c.symbol) FILTER (WHERE c.action = 'remove') AS removed FROM generate_series(2018, 2025) AS y LEFT JOIN pop.sp500_change c ON extract(year FROM c.change_date) = y GROUP BY 1 HAVING count(c.symbol) FILTER (WHERE c.action = 'add') < 10 OR abs(count(c.symbol) FILTER (WHERE c.action = 'add') - count(c.symbol) FILTER (WHERE c.action = 'remove')) > 2
```

### C2 reasonableness — 加入生效日的前一個交易日，成交量至少是平時的 1.5 倍（指數基金在那天收盤買進）
```sql
WITH d AS (SELECT security_id, trade_date, volume, avg(volume) OVER w AS usual, count(*) OVER w AS n, lead(trade_date) OVER (PARTITION BY security_id ORDER BY trade_date) AS next_day FROM pop.us_history_daily WINDOW w AS (PARTITION BY security_id ORDER BY trade_date ROWS BETWEEN 65 PRECEDING AND 6 PRECEDING)),
e AS (SELECT m.symbol, m.start_date, d.volume / d.usual AS times FROM pop.sp500_change c JOIN pop.sp500_membership m ON m.symbol = c.symbol AND m.start_date = c.change_date JOIN d ON d.security_id = m.security_id AND d.trade_date < c.change_date AND d.next_day >= c.change_date WHERE c.action = 'add' AND d.n = 60 AND m.start_date >= '2018-04-01' AND NOT EXISTS (SELECT 1 FROM pop.sp500_membership p WHERE p.security_id = m.security_id AND p.end_date BETWEEN m.start_date - 5 AND m.start_date))
SELECT * FROM e WHERE times < 1.5
```

可比對列數：
```sql
WITH d AS (SELECT security_id, trade_date, volume, avg(volume) OVER w AS usual, count(*) OVER w AS n, lead(trade_date) OVER (PARTITION BY security_id ORDER BY trade_date) AS next_day FROM pop.us_history_daily WINDOW w AS (PARTITION BY security_id ORDER BY trade_date ROWS BETWEEN 65 PRECEDING AND 6 PRECEDING)),
e AS (SELECT m.symbol, m.start_date, d.volume / d.usual AS times FROM pop.sp500_change c JOIN pop.sp500_membership m ON m.symbol = c.symbol AND m.start_date = c.change_date JOIN d ON d.security_id = m.security_id AND d.trade_date < c.change_date AND d.next_day >= c.change_date WHERE c.action = 'add' AND d.n = 60 AND m.start_date >= '2018-04-01' AND NOT EXISTS (SELECT 1 FROM pop.sp500_membership p WHERE p.security_id = m.security_id AND p.end_date BETWEEN m.start_date - 5 AND m.start_date))
SELECT count(*) FROM e
```

### C3 uniqueness — 同一天、同一代號、同一動作只有一筆變動
```sql
SELECT change_date, symbol, action, count(*) FROM pop.sp500_change GROUP BY 1, 2, 3 HAVING count(*) > 1
```

### C4 validity — 變動原因是已知的幾種，日期是交易日，必要欄位有值
```sql
SELECT change_date, symbol, action, reason FROM pop.sp500_change WHERE action NOT IN ('add', 'remove') OR reason IS NULL OR reason NOT IN ('replacement', 'acquired', 'market cap', 'rename', 'spin-off', 'domicile', 'bankruptcy') OR symbol IS NULL OR company IS NULL OR (change_date BETWEEN '2018-01-02' AND '2026-01-28' AND change_date NOT IN (SELECT trade_date FROM pop.us_stock_daily)) UNION ALL SELECT start_date, symbol, 'member', company FROM pop.sp500_membership WHERE symbol !~ '^[A-Z]+([.][A-Z])?$' OR company IS NULL OR end_date <= start_date
```

### C5 internal — 在榜公司的收錄標記和在榜期間一致，price_days 等於期間內實際的價格列數
```sql
WITH n AS (SELECT m.symbol, m.start_date, m.price_days, count(h.trade_date) AS n FROM pop.sp500_membership m LEFT JOIN pop.us_history_daily h ON h.security_id = m.security_id AND h.trade_date >= m.start_date AND (m.end_date IS NULL OR h.trade_date < m.end_date) GROUP BY 1, 2, 3) SELECT symbol AS who, start_date::text AS detail FROM n WHERE price_days IS DISTINCT FROM n.n UNION ALL SELECT security_id, 'sp500_member' FROM (SELECT DISTINCT ON (security_id) security_id, sp500_member FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) s WHERE sp500_member <> EXISTS (SELECT 1 FROM pop.sp500_membership m WHERE m.security_id = s.security_id)
```

可比對列數：
```sql
SELECT count(*) FROM pop.sp500_membership WHERE security_id IS NOT NULL
```

### C6 precision — 價格最多到美分的小數 2 位
```sql
SELECT security_id, trade_date FROM pop.us_history_daily WHERE greatest(scale(trim_scale(open)), scale(trim_scale(high)), scale(trim_scale(low)), scale(trim_scale(close))) > 2
```

### C7 timeliness — 成分股名單跟得上：最近一次變動在取得日的 100 天內（S&P 每季調整一次）
```sql
SELECT 'sp500_change' AS t, max(change_date) AS latest, max(obtained_date) AS obtained FROM pop.sp500_change WHERE change_date <= obtained_date HAVING max(change_date) < max(obtained_date) - 100 OR max(change_date) IS NULL UNION ALL SELECT 'sp500_membership', max(start_date), max(obtained_date) FROM pop.sp500_membership WHERE start_date <= obtained_date HAVING max(start_date) < max(obtained_date) - 100 OR max(start_date) IS NULL
```

## 已知限制
- 加入後不滿 20 個交易日的公司只算進 `added`，不算進報酬；實際樣本數看 `after_cases`。
- 全期 157 個案例的平均超額報酬是 −1.3%，48% 為正，兩個條件都沒過 → 不做。
- C2 不看改名、合併後沿用名額的公司，它們原本就在指數裡，不會有買盤。
- 公告日不在資料裡，所以算不出「公告當天買進」的報酬。
- 資料到 2026-01-28 為止，來源之後沒有更新。紀錄只寫通過與否，不放價格。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2027-01-02 | 7／7 PASS | [run](../runs/2027-01-02_Q201_r166.md) | 第 166 輪：新題第一次執行；審查後修正決策 SQL（補上正報酬比例和全期合計），斷言結果不變 |
| 2027-01-02 | 7／7 PASS | [run](../runs/2027-01-02_Q201_r167.md) | 第 167 輪：重新載入後重跑 |
