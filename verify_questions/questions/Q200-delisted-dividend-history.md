---
id: Q200
title: 用歷史日線算高股息策略，股利有沒有漏、金額對不對？
strategy: 股利
status: passing
stocks: []
window: {since: 2018-01-02, until: 2026-01-28}
pop_tables: [us_history_daily, us_stock_daily]
crawl: []                    # 唯讀：只用已載入的列
issues: [I088]
last_run: 2027-01-02
---

## 決策情境
決策時點 T：2026-01-28 收盤後，隔天成交。

**決策規則**：過去一年的股利合計除以 T 的股價，排前 20% → 買進。漏一次股利或金額差一倍，殖利率排名和含息報酬都會錯。

## 決策 SQL
```sql
WITH h AS (SELECT security_id, trade_date, close, dividend, split_factor, price_check, return_status FROM pop.us_history_daily WHERE trade_date BETWEEN DATE '2026-01-28' - 365 AND DATE '2026-01-28'), p AS (SELECT DISTINCT ON (security_id) security_id, close, split_factor FROM h WHERE price_check = 'ok' AND trade_date >= DATE '2026-01-28' - 7 ORDER BY security_id, trade_date DESC), y AS (SELECT h.security_id, count(h.dividend) AS payments, sum(h.dividend * h.split_factor / p.split_factor) / max(p.close) AS yield FROM h JOIN p ON p.security_id = h.security_id GROUP BY 1 HAVING count(h.dividend) >= 3 AND bool_and(h.return_status = 'ok')), g AS (SELECT y.*, ntile(5) OVER (ORDER BY yield DESC) AS fifth FROM y) SELECT security_id, payments, round((yield * 100)::numeric, 2) AS yield_pct FROM g WHERE fifth = 1 ORDER BY yield DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — Yahoo 有的股利，DoltHub 前後 12 天內也有，或那一天標成 dividend_gap
```sql
WITH t AS (SELECT security_id, trim(both '"' FROM jsonb_path_query_first(symbols, '$[last]')::text) AS now FROM (SELECT DISTINCT ON (security_id) security_id, symbols, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) q WHERE end_status = 'trading'),
b AS (SELECT t.now AS symbol, h.trade_date, h.dividend, h.return_status FROM pop.us_history_daily h JOIN t USING (security_id)),
k AS (SELECT symbol, min(trade_date) AS first_day, max(trade_date) AS last_day FROM pop.us_stock_daily GROUP BY 1),
bd AS (SELECT b.* FROM b JOIN k ON k.symbol = b.symbol AND b.trade_date BETWEEN k.first_day AND k.last_day WHERE b.dividend IS NOT NULL),
a AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, dividend, close, return_status FROM pop.us_stock_daily WHERE trade_date BETWEEN '2018-01-02' AND '2026-01-28' AND dividend IS NOT NULL ORDER BY symbol, trade_date, obtained_date DESC)
SELECT a.symbol, a.trade_date FROM a JOIN b USING (symbol, trade_date) LEFT JOIN bd ON bd.symbol = a.symbol AND bd.trade_date BETWEEN a.trade_date - 12 AND a.trade_date + 12 WHERE a.return_status = 'ok' AND b.return_status = 'ok' AND bd.symbol IS NULL
```

### C2 cross-source — 同一天的股利，兩個來源相差不超過 10%（外幣股利換算的匯率不同，差在 10% 以內）
```sql
WITH t AS (SELECT security_id, trim(both '"' FROM jsonb_path_query_first(symbols, '$[last]')::text) AS now FROM (SELECT DISTINCT ON (security_id) security_id, symbols, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) q WHERE end_status = 'trading'),
b AS (SELECT t.now AS symbol, h.trade_date, h.dividend, h.return_status FROM pop.us_history_daily h JOIN t USING (security_id)),
k AS (SELECT symbol, min(trade_date) AS first_day, max(trade_date) AS last_day FROM pop.us_stock_daily GROUP BY 1),
bd AS (SELECT b.* FROM b JOIN k ON k.symbol = b.symbol AND b.trade_date BETWEEN k.first_day AND k.last_day WHERE b.dividend IS NOT NULL),
a AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, dividend, close, return_status FROM pop.us_stock_daily WHERE trade_date BETWEEN '2018-01-02' AND '2026-01-28' AND dividend IS NOT NULL ORDER BY symbol, trade_date, obtained_date DESC)
SELECT a.symbol, a.trade_date, round(b.dividend / a.dividend, 3) AS ratio FROM a JOIN bd b USING (symbol, trade_date) WHERE a.return_status = 'ok' AND b.return_status = 'ok' AND abs(b.dividend / a.dividend - 1) > 0.10
```

可比對列數：
```sql
WITH t AS (SELECT security_id, trim(both '"' FROM jsonb_path_query_first(symbols, '$[last]')::text) AS now FROM (SELECT DISTINCT ON (security_id) security_id, symbols, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) q WHERE end_status = 'trading'),
b AS (SELECT t.now AS symbol, h.trade_date, h.dividend, h.return_status FROM pop.us_history_daily h JOIN t USING (security_id)),
k AS (SELECT symbol, min(trade_date) AS first_day, max(trade_date) AS last_day FROM pop.us_stock_daily GROUP BY 1),
bd AS (SELECT b.* FROM b JOIN k ON k.symbol = b.symbol AND b.trade_date BETWEEN k.first_day AND k.last_day WHERE b.dividend IS NOT NULL),
a AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, dividend, close, return_status FROM pop.us_stock_daily WHERE trade_date BETWEEN '2018-01-02' AND '2026-01-28' AND dividend IS NOT NULL ORDER BY symbol, trade_date, obtained_date DESC)
SELECT count(*) FROM a JOIN bd b USING (symbol, trade_date) WHERE a.return_status = 'ok' AND b.return_status = 'ok'
```

### C3 temporal — 沒有多出來的股利：DoltHub 有的，Yahoo 前後 12 天內也有
```sql
WITH t AS (SELECT security_id, trim(both '"' FROM jsonb_path_query_first(symbols, '$[last]')::text) AS now FROM (SELECT DISTINCT ON (security_id) security_id, symbols, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) q WHERE end_status = 'trading'),
b AS (SELECT t.now AS symbol, h.trade_date, h.dividend, h.return_status FROM pop.us_history_daily h JOIN t USING (security_id)),
k AS (SELECT symbol, min(trade_date) AS first_day, max(trade_date) AS last_day FROM pop.us_stock_daily GROUP BY 1),
bd AS (SELECT b.* FROM b JOIN k ON k.symbol = b.symbol AND b.trade_date BETWEEN k.first_day AND k.last_day WHERE b.dividend IS NOT NULL),
a AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, dividend, close, return_status FROM pop.us_stock_daily WHERE trade_date BETWEEN '2018-01-02' AND '2026-01-28' AND dividend IS NOT NULL ORDER BY symbol, trade_date, obtained_date DESC)
SELECT bd.symbol, bd.trade_date FROM bd LEFT JOIN a ON a.symbol = bd.symbol AND a.trade_date BETWEEN bd.trade_date - 12 AND bd.trade_date + 12 WHERE a.symbol IS NULL
```

可比對列數：
```sql
WITH t AS (SELECT security_id, trim(both '"' FROM jsonb_path_query_first(symbols, '$[last]')::text) AS now FROM (SELECT DISTINCT ON (security_id) security_id, symbols, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) q WHERE end_status = 'trading'),
b AS (SELECT t.now AS symbol, h.trade_date, h.dividend, h.return_status FROM pop.us_history_daily h JOIN t USING (security_id)),
k AS (SELECT symbol, min(trade_date) AS first_day, max(trade_date) AS last_day FROM pop.us_stock_daily GROUP BY 1),
bd AS (SELECT b.* FROM b JOIN k ON k.symbol = b.symbol AND b.trade_date BETWEEN k.first_day AND k.last_day WHERE b.dividend IS NOT NULL),
a AS (SELECT DISTINCT ON (symbol, trade_date) symbol, trade_date, dividend, close, return_status FROM pop.us_stock_daily WHERE trade_date BETWEEN '2018-01-02' AND '2026-01-28' AND dividend IS NOT NULL ORDER BY symbol, trade_date, obtained_date DESC)
SELECT count(*) FROM bd
```

### C4 validity — 股利大於 0，而且低於前一天的股價
```sql
SELECT * FROM (SELECT security_id, trade_date, dividend, lag(close) OVER (PARTITION BY security_id ORDER BY trade_date) AS before FROM pop.us_history_daily) x WHERE dividend <= 0 OR (dividend >= before)
```

### C5 uniqueness — 同一家公司 12 天內沒有兩筆一樣的股利
```sql
SELECT * FROM (SELECT security_id, trade_date, dividend, lag(dividend) OVER w AS d0, lag(trade_date) OVER w AS t0 FROM pop.us_history_daily WHERE dividend IS NOT NULL WINDOW w AS (PARTITION BY security_id ORDER BY trade_date)) x WHERE dividend = d0 AND trade_date - t0 <= 12
```

### C6 accuracy — 3 筆股利等於公司公告的金額（HD、F 含特別股利、QCOM）
```sql
-- 出處：Home Depot 2021-11-18、Ford 2025-02-05、Qualcomm 2018-10-23 新聞稿，取得於 2027-01-02
SELECT g.symbol, g.ex_date FROM (VALUES ('HD', DATE '2021-12-01', 1.65), ('F', DATE '2025-02-18', 0.30), ('QCOM', DATE '2018-12-06', 0.62)) AS g(symbol, ex_date, amount) LEFT JOIN pop.us_history_daily h ON h.symbol = g.symbol AND h.trade_date = g.ex_date WHERE h.dividend IS NULL OR abs(h.dividend - g.amount) > 0.005
```

可比對列數：
```sql
SELECT count(*) FROM (VALUES ('HD', DATE '2021-12-01', 1.65), ('F', DATE '2025-02-18', 0.30), ('QCOM', DATE '2018-12-06', 0.62)) AS g(symbol, ex_date, amount) JOIN pop.us_history_daily h ON h.symbol = g.symbol AND h.trade_date = g.ex_date
```

### C7 consistency — 股利和上游原值不同時都有依據
```sql
SELECT security_id, trade_date, dividend, dividend_listed, dividend_basis FROM pop.us_history_daily WHERE (dividend IS NOT NULL OR dividend_listed IS NOT NULL) AND NOT coalesce(CASE dividend_basis WHEN 'listed' THEN dividend = dividend_listed WHEN 'confirmed' THEN dividend = dividend_listed WHEN 'second_source' THEN dividend > 0 WHEN 'split_basis' THEN dividend > 0 AND dividend <> dividend_listed WHEN 'duplicate' THEN dividend IS NULL AND dividend_listed > 0 WHEN 'not_paid' THEN dividend IS NULL AND dividend_listed > 0 END, FALSE)
```

### C8 accuracy — 沒有 Yahoo 可比的公司，分割前後的股利等於公司公告、當天股數基準的金額（ODFL、TECH、WRB、TJX）
```sql
-- 出處：Old Dominion 2024-02、Bio-Techne 2022-10 的 8-K 附件，W. R. Berkley 2022-02-25 新聞稿（以上是分割前的股利）；TJX 2018 年公告（分割前 0.39，分割後除息，依公告換成 0.195）。取得於 2027-01-02
SELECT g.symbol, g.ex_date FROM (VALUES ('ODFL', DATE '2024-03-05', 0.52), ('TECH', DATE '2022-11-10', 0.32), ('WRB', DATE '2022-03-08', 0.13), ('TJX', DATE '2018-11-14', 0.195)) AS g(symbol, ex_date, amount) LEFT JOIN pop.us_history_daily h ON h.symbol = g.symbol AND h.trade_date = g.ex_date WHERE h.dividend IS NULL OR abs(h.dividend - g.amount) > 0.005
```

可比對列數：
```sql
SELECT count(*) FROM (VALUES ('ODFL', DATE '2024-03-05', 0.52), ('TECH', DATE '2022-11-10', 0.32), ('WRB', DATE '2022-03-08', 0.13), ('TJX', DATE '2018-11-14', 0.195)) AS g(symbol, ex_date, amount) JOIN pop.us_history_daily h ON h.symbol = g.symbol AND h.trade_date = g.ex_date
```

## 已知限制
- 股利先換成 T 的股數基準再加總。一年內配息不到 3 次，或有任何一天報酬標示不正常的公司不排名。
- C1～C3 的對照是 Yahoo，而股利的修正也用了 Yahoo，所以它們檢查的是修正有沒有套用。獨立的對照是 C6、C8 的公司公告。
- 只有 229 檔同時有兩個來源，已下市的公司沒有對照，`dividend_basis` 標成 `listed`。
- 資料到 2026-01-28 為止，來源之後沒有更新。紀錄只寫通過與否，不放價格。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2027-01-02 | 1／6 PASS | [run](../runs/2027-01-02_Q200_r166.md) | 第 166 輪：新題第一次執行；審查後修正決策 SQL（改用 T 的股價、取前 20%），斷言結果不變 |
| 2027-01-02 | 8／8 PASS | [run](../runs/2027-01-02_Q200_r167.md) | 第 167 輪：I088 部署後重跑；新增 C7（修正有依據）、C8（公司公告） |
