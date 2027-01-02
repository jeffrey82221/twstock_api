---
id: Q199
title: 把已下市的公司算進去，過去一年漲最多的股票接下來還會贏嗎？
strategy: 動能
status: passing
stocks: []
window: {since: 2018-01-02, until: 2026-01-28}
pop_tables: [us_history_daily, us_stock_daily, sp500_membership]
crawl: []                    # 唯讀：只用已載入的列
issues: [I089]
last_run: 2027-01-02
---

## 決策情境
決策時點 T：每月最後一個交易日。

**決策規則**：只看當時在 S&P 500 名單裡的公司，過去 12 個月（不含最近 1 個月）含息報酬排前 20% → 下個月持有。價格有錯、分割沒還原或日期錯位時，排名會被少數錯值主導。

## 決策 SQL
```sql
WITH m AS (SELECT DISTINCT ON (security_id, date_trunc('month', trade_date)) security_id, trade_date, date_trunc('month', trade_date)::date AS month, close * total_return_factor AS v FROM pop.us_history_daily WHERE price_check = 'ok' ORDER BY security_id, date_trunc('month', trade_date), trade_date DESC), r AS (SELECT security_id, trade_date, month, lag(v) OVER w / lag(v, 12) OVER w - 1 AS past, lag(month, 12) OVER w AS first_month, lead(v) OVER w / v - 1 AS next_month FROM m WINDOW w AS (PARTITION BY security_id ORDER BY month)), g AS (SELECT r.month, ntile(5) OVER (PARTITION BY r.month ORDER BY r.past) AS bucket, r.next_month FROM r WHERE r.past IS NOT NULL AND r.first_month = r.month - INTERVAL '12 months' AND EXISTS (SELECT 1 FROM pop.sp500_membership s WHERE s.security_id = r.security_id AND s.start_date <= r.trade_date AND (s.end_date IS NULL OR s.end_date > r.trade_date))) SELECT bucket, count(next_month) AS stock_months, round(avg(next_month)::numeric, 4) AS average_next_month FROM g GROUP BY 1 ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 field — 每一列都有收盤價、成交量、兩個還原因子和狀態
```sql
SELECT security_id, trade_date FROM pop.us_history_daily WHERE close IS NULL OR open IS NULL OR high IS NULL OR volume IS NULL OR split_factor IS NULL OR total_return_factor IS NULL OR return_status IS NULL OR price_check IS NULL OR (low IS NULL AND price_check = 'ok')
```

### C2 cross-source — 仍在交易的公司，收盤價和 Yahoo 相差不超過 1%（229 檔，兩邊成交量相差 5% 以內而且超過 1 萬股的日子）
```sql
WITH c AS (SELECT h.symbol, h.trade_date, h.close AS hc, s.close AS sc FROM pop.us_history_daily h JOIN (SELECT DISTINCT ON (security_id) security_id, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) t ON t.security_id = h.security_id AND t.end_status = 'trading' JOIN (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close, volume FROM pop.us_stock_daily WHERE trade_date BETWEEN '2018-01-02' AND '2026-01-28' ORDER BY symbol, trade_date, obtained_date DESC) s ON s.symbol = h.symbol AND s.trade_date = h.trade_date WHERE h.price_check = 'ok' AND h.volume > 10000 AND abs(h.volume - s.volume) <= 0.05 * s.volume) SELECT symbol, trade_date FROM c WHERE abs(hc - sc) > greatest(0.011, 0.01 * sc)
```

可比對列數：
```sql
WITH c AS (SELECT h.symbol, h.trade_date, h.close AS hc, s.close AS sc FROM pop.us_history_daily h JOIN (SELECT DISTINCT ON (security_id) security_id, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) t ON t.security_id = h.security_id AND t.end_status = 'trading' JOIN (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, close, volume FROM pop.us_stock_daily WHERE trade_date BETWEEN '2018-01-02' AND '2026-01-28' ORDER BY symbol, trade_date, obtained_date DESC) s ON s.symbol = h.symbol AND s.trade_date = h.trade_date WHERE h.price_check = 'ok' AND h.volume > 10000 AND abs(h.volume - s.volume) <= 0.05 * s.volume) SELECT count(*) FROM c
```

### C3 accuracy — SPY 的年度含息報酬和 S&P 500 含息指數公布值相差 0.4 個百分點以內（2019、2022、2023、2024）
```sql
-- 出處同 Q172 C4
WITH y AS (SELECT DISTINCT ON (extract(year FROM trade_date)) extract(year FROM trade_date)::int AS y, close * total_return_factor AS tr FROM pop.us_history_daily WHERE symbol = 'SPY' ORDER BY extract(year FROM trade_date), trade_date DESC), z AS (SELECT y, 100 * (tr / lag(tr) OVER (ORDER BY y) - 1) AS pct FROM y) SELECT g.y, g.pct AS index_pct FROM (VALUES (2019, 31.49), (2022, -18.11), (2023, 26.29), (2024, 25.02)) AS g(y, pct) LEFT JOIN z USING (y) WHERE z.pct IS NULL OR abs(z.pct - g.pct) > 0.4
```

可比對列數：
```sql
SELECT count(DISTINCT extract(year FROM trade_date)) FROM pop.us_history_daily WHERE symbol = 'SPY' AND extract(year FROM trade_date) IN (2019, 2022, 2023, 2024)
```

### C4 internal — 分割因子與含息因子的每一步，等於當天的分割比例與股利
```sql
WITH x AS (SELECT security_id, trade_date, close, dividend, split_ratio, split_factor AS sf, total_return_factor AS tf, lag(close) OVER w AS pc, lag(split_factor) OVER w AS psf, lag(total_return_factor) OVER w AS ptf FROM pop.us_history_daily WINDOW w AS (PARTITION BY security_id ORDER BY trade_date))
SELECT security_id, trade_date FROM x WHERE ptf IS NOT NULL AND (abs(sf / psf / coalesce(split_ratio, 1) - 1) > 1e-6 OR (coalesce(dividend, 0) < pc / coalesce(split_ratio, 1) AND abs(tf / ptf / (coalesce(split_ratio, 1) / (1 - coalesce(dividend, 0) * coalesce(split_ratio, 1) / pc)) - 1) > 1e-6))
```

可比對列數：
```sql
SELECT count(*) FROM pop.us_history_daily WHERE dividend IS NOT NULL OR split_ratio IS NOT NULL
```

### C5 temporal — Yahoo 有的每一次股票分割，5 天內都有同樣比例的分割（代號改過的公司也算）
```sql
WITH h AS (SELECT security_id, trade_date, split_ratio FROM pop.us_history_daily WHERE split_ratio IS NOT NULL), p AS (SELECT t.security_id, s.symbol, s.trade_date, s.split_ratio FROM (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, split_ratio, event_kind FROM pop.us_stock_daily WHERE trade_date BETWEEN '2018-01-02' AND '2026-01-28' AND split_ratio IS NOT NULL ORDER BY symbol, trade_date, obtained_date DESC) s JOIN (SELECT DISTINCT ON (security_id) security_id, symbols, first_date, last_date, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) t ON trim(both '"' FROM jsonb_path_query_first(t.symbols, '$[last]')::text) = s.symbol AND t.end_status = 'trading' AND s.trade_date BETWEEN t.first_date + 1 AND t.last_date WHERE s.event_kind = 'share_split') SELECT p.symbol, p.trade_date, p.split_ratio FROM p WHERE NOT EXISTS (SELECT 1 FROM h WHERE h.security_id = p.security_id AND h.split_ratio = p.split_ratio AND h.trade_date BETWEEN p.trade_date AND p.trade_date + 5)
```

可比對列數：
```sql
WITH h AS (SELECT security_id, trade_date, split_ratio FROM pop.us_history_daily WHERE split_ratio IS NOT NULL), p AS (SELECT t.security_id, s.symbol, s.trade_date, s.split_ratio FROM (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, split_ratio, event_kind FROM pop.us_stock_daily WHERE trade_date BETWEEN '2018-01-02' AND '2026-01-28' AND split_ratio IS NOT NULL ORDER BY symbol, trade_date, obtained_date DESC) s JOIN (SELECT DISTINCT ON (security_id) security_id, symbols, first_date, last_date, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) t ON trim(both '"' FROM jsonb_path_query_first(t.symbols, '$[last]')::text) = s.symbol AND t.end_status = 'trading' AND s.trade_date BETWEEN t.first_date + 1 AND t.last_date WHERE s.event_kind = 'share_split') SELECT count(*) FROM p
```

### C6 reasonableness — 標示正常的列，開盤與收盤在當日高低價之間，價格大於 0，最高價和最低價離開收盤價不到一倍
```sql
SELECT security_id, trade_date FROM pop.us_history_daily WHERE price_check = 'ok' AND (least(open, high, low, close) <= 0 OR high < greatest(open, close) - 1e-6 OR low > least(open, close) + 1e-6 OR high > 2 * greatest(open, close) OR low < 0.5 * least(open, close))
```

### C7 uniqueness — 兩家公司不會同一天收盤價與成交量都相同（2 天以上）
```sql
SELECT a.security_id, b.security_id AS twin, count(*) AS days FROM pop.us_history_daily a JOIN pop.us_history_daily b ON b.trade_date = a.trade_date AND b.close = a.close AND b.volume = a.volume AND b.security_id > a.security_id WHERE a.volume > 0 GROUP BY 1, 2 HAVING count(*) >= 2
```

### C8 validity — 代號屬於這家公司；事件、狀態都是已知的幾種；有分割比例就有事件；間隔天數等於中間的交易日數
```sql
WITH k AS (SELECT trade_date, row_number() OVER (ORDER BY trade_date) AS i FROM (SELECT DISTINCT trade_date FROM pop.us_stock_daily WHERE trade_date >= '2018-01-02') q), x AS (SELECT h.security_id, h.trade_date, h.symbol, h.event_kind, h.split_ratio, h.return_status, h.price_check, h.available_basis, h.change_type, h.days_since_previous, k.i - lag(k.i) OVER (PARTITION BY h.security_id ORDER BY h.trade_date) AS gap FROM pop.us_history_daily h LEFT JOIN k USING (trade_date)) SELECT x.security_id, x.trade_date FROM x LEFT JOIN (SELECT DISTINCT ON (security_id) security_id, symbols FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) t USING (security_id) WHERE (t.symbols ? x.symbol) IS NOT TRUE OR event_kind NOT IN ('share_split', 'spin_off', 'different_security') OR (split_ratio IS NOT NULL AND event_kind IS NULL) OR return_status NOT IN ('ok', 'dividend_gap', 'value_missing', 'unclassified', 'dividend_doubtful') OR price_check NOT IN ('ok', 'stale_close', 'bad_range') OR available_basis <> 'us_close' OR change_type NOT IN ('first', 'revised') OR days_since_previous IS DISTINCT FROM gap
```

## 已知限制
- 決策的母體是每月最後交易日當時的成分股。781 家是「曾經或後來」在指數裡的公司，不過濾的話，最好那一組的月報酬會高估約 0.8 個百分點（2.00% 對 1.16%）。
- 下個月整月都沒有價格的公司，算排名但不算報酬。報酬從當月最後交易日收盤起算，真的下單是隔天。
- C2 只比仍在交易的公司：COHR、META、P 的代號後來換了公司，同代號不是同一家。
- BELFA 每天常只成交幾百股，33 天的收盤價和 Yahoo 差 0.2% 到 4%。另有 5 天差 0.2% 到 0.8%，5 天兩邊成交量差很多（多半是 Yahoo 為 0），都不在 C2 的範圍。
- 已下市的公司沒有第二個來源，價格只能由 C3、C4、C6、C8 檢查。
- C4 的兩邊用同一個公式，抓得到存錯或漏乘，抓不到公式本身錯；公式由 C3 對照指數公布值驗證。
- 資料到 2026-01-28 為止，來源之後沒有更新。紀錄只寫通過與否，不放價格。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2027-01-02 | 7／8 PASS | [run](../runs/2027-01-02_Q199_r166.md) | 第 166 輪：新題第一次執行；審查後修正決策 SQL（只用當時的成分股），斷言結果不變 |
| 2027-01-02 | 8／8 PASS | [run](../runs/2027-01-02_Q199_r167.md) | 第 167 輪：I089 部署後重跑，3 天都已標示 |
