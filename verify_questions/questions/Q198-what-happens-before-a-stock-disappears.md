---
id: Q198
title: 公司下市前的報酬長什麼樣？被併購和破產差多少？
strategy: 事件
status: passing
stocks: []
window: {since: 2018-01-02, until: 2026-01-28}
pop_tables: [us_history_security, us_history_daily, sp500_change, sp500_membership]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2027-01-02
---

## 決策情境
決策時點 T：最後交易日之後，用來估計持有到下市的損益。

**決策規則**：被併購 → 用最後收盤價結算；破產 → 最後收盤價不可當成拿得回來的錢，損失算到接近全部；原因不明 → 不列入統計。

## 決策 SQL
```sql
SELECT s.end_status, count(*) AS companies, round(percentile_cont(0.5) WITHIN GROUP (ORDER BY z.v / a.v - 1)::numeric, 3) AS median_last_60_days FROM (SELECT DISTINCT ON (security_id) security_id, last_date, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) s JOIN LATERAL (SELECT close * total_return_factor AS v FROM pop.us_history_daily h WHERE h.security_id = s.security_id AND h.trade_date = s.last_date) z ON true JOIN LATERAL (SELECT close * total_return_factor AS v FROM pop.us_history_daily h WHERE h.security_id = s.security_id AND h.trade_date BETWEEN s.last_date - 95 AND s.last_date - 85 ORDER BY h.trade_date LIMIT 1) a ON true WHERE s.end_status <> 'trading' GROUP BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 價格在資料結束前就停止的公司，每一家都有原因和出處
```sql
SELECT security_id, last_date, end_status FROM (SELECT DISTINCT ON (security_id) security_id, last_date, end_status, end_source FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) s WHERE (last_date < (SELECT max(trade_date) FROM pop.us_history_daily)) AND (end_status = 'trading' OR end_status = 'ended_unknown' OR end_source IS NULL)
```

### C2 accuracy — 60 家被併購的公司，最後一筆價格在 SEC Form 25（下市申報）之前 0 到 5 天（LLL 的價格提早結束，另列限制）
```sql
-- 出處：SEC EDGAR 每季申報索引 2018Q1 到 2026Q2 的 Form 25 與 25-NSE，讀取於 2027-01-02，管線沒有用到
WITH g(security_id, filed) AS (VALUES ('EVHC-20180907', DATE '2018-10-11'), ('CA-20180907', DATE '2018-11-05'), ('COL-20180907', DATE '2018-11-27'), ('AET-20180907', DATE '2018-11-29'), ('ESRX-20180907', DATE '2018-12-21'), ('SCG-20180907', DATE '2019-01-02'), ('P-20180907', DATE '2019-02-01'), ('NFX-20180907', DATE '2019-02-14'), ('FOX-20180907', DATE '2019-03-20'), ('FOXA-20180907', DATE '2019-03-20'), ('BMS-20180907', DATE '2019-06-11'), ('LLL-20180907', DATE '2019-07-01'), ('RHT-20180907', DATE '2019-07-09'), ('APC-20180723', DATE '2019-08-09'), ('TSS-20180605', DATE '2019-09-18'), ('CELG-20180226', DATE '2019-11-20'), ('VIAB-20180116', DATE '2019-12-04'), ('STI-20180116', DATE '2019-12-09'), ('WCG-20180116', DATE '2020-01-24'), ('RTN-20180116', DATE '2020-04-03'), ('AGN-20180116', DATE '2020-05-11'), ('ETFC-20180116', DATE '2020-10-02'), ('NBL-20180116', DATE '2020-10-05'), ('TIF-20180102', DATE '2021-01-07'), ('CXO-20180102', DATE '2021-01-19'), ('VAR-20180102', DATE '2021-04-15'), ('FLIR-20180102', DATE '2021-05-14'), ('ALXN-20180102', DATE '2021-07-21'), ('MXIM-20180102', DATE '2021-08-26'), ('XEC-20180102', DATE '2021-10-01'), ('KSU-20180102', DATE '2021-12-14'), ('XLNX-20180102', DATE '2022-02-14'), ('INFO-20180102', DATE '2022-02-28'), ('PBCT-20180102', DATE '2022-04-04'), ('DISCK-20180102', DATE '2022-04-08'), ('CERN-20180102', DATE '2022-06-08'), ('COHR-20180102', DATE '2022-07-01'), ('CTXS-20180102', DATE '2022-09-30'), ('DRE-20180102', DATE '2022-10-03'), ('NLSN-20180102', DATE '2022-10-12'), ('TWTR-20180102', DATE '2022-10-28'), ('ABMD-20180102', DATE '2022-12-22'), ('ARNC-20200401', DATE '2023-08-18'), ('ATVI-20180102', DATE '2023-10-13'), ('DISH-20180102', DATE '2023-12-29'), ('PXD-20180102', DATE '2024-05-03'), ('WRK-20180102', DATE '2024-07-08'), ('SRCL-20180102', DATE '2024-11-04'), ('MRO-20180102', DATE '2024-11-22'), ('CTLT-20180102', DATE '2024-12-18'), ('PDCO-20180102', DATE '2025-04-17'), ('DFS-20180102', DATE '2025-05-19'), ('JWN-20180102', DATE '2025-05-21'), ('JNPR-20180102', DATE '2025-07-02'), ('ANSS-20180102', DATE '2025-07-17'), ('HES-20180102', DATE '2025-07-18'), ('WBA-20180102', DATE '2025-08-28'), ('FL-20180102', DATE '2025-09-08'), ('IPG-20180102', DATE '2025-11-28'), ('HBI-20180102', DATE '2025-12-01'), ('K-20180102', DATE '2025-12-11')) SELECT g.*, s.last_date, s.end_status FROM g LEFT JOIN (SELECT DISTINCT ON (security_id) security_id, last_date, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) s USING (security_id) WHERE g.security_id <> 'LLL-20180907' AND (s.end_status IS DISTINCT FROM 'acquired' OR g.filed - s.last_date NOT BETWEEN 0 AND 5)
```

可比對列數：
```sql
WITH g(security_id, filed) AS (VALUES ('EVHC-20180907', DATE '2018-10-11'), ('CA-20180907', DATE '2018-11-05'), ('COL-20180907', DATE '2018-11-27'), ('AET-20180907', DATE '2018-11-29'), ('ESRX-20180907', DATE '2018-12-21'), ('SCG-20180907', DATE '2019-01-02'), ('P-20180907', DATE '2019-02-01'), ('NFX-20180907', DATE '2019-02-14'), ('FOX-20180907', DATE '2019-03-20'), ('FOXA-20180907', DATE '2019-03-20'), ('BMS-20180907', DATE '2019-06-11'), ('LLL-20180907', DATE '2019-07-01'), ('RHT-20180907', DATE '2019-07-09'), ('APC-20180723', DATE '2019-08-09'), ('TSS-20180605', DATE '2019-09-18'), ('CELG-20180226', DATE '2019-11-20'), ('VIAB-20180116', DATE '2019-12-04'), ('STI-20180116', DATE '2019-12-09'), ('WCG-20180116', DATE '2020-01-24'), ('RTN-20180116', DATE '2020-04-03'), ('AGN-20180116', DATE '2020-05-11'), ('ETFC-20180116', DATE '2020-10-02'), ('NBL-20180116', DATE '2020-10-05'), ('TIF-20180102', DATE '2021-01-07'), ('CXO-20180102', DATE '2021-01-19'), ('VAR-20180102', DATE '2021-04-15'), ('FLIR-20180102', DATE '2021-05-14'), ('ALXN-20180102', DATE '2021-07-21'), ('MXIM-20180102', DATE '2021-08-26'), ('XEC-20180102', DATE '2021-10-01'), ('KSU-20180102', DATE '2021-12-14'), ('XLNX-20180102', DATE '2022-02-14'), ('INFO-20180102', DATE '2022-02-28'), ('PBCT-20180102', DATE '2022-04-04'), ('DISCK-20180102', DATE '2022-04-08'), ('CERN-20180102', DATE '2022-06-08'), ('COHR-20180102', DATE '2022-07-01'), ('CTXS-20180102', DATE '2022-09-30'), ('DRE-20180102', DATE '2022-10-03'), ('NLSN-20180102', DATE '2022-10-12'), ('TWTR-20180102', DATE '2022-10-28'), ('ABMD-20180102', DATE '2022-12-22'), ('ARNC-20200401', DATE '2023-08-18'), ('ATVI-20180102', DATE '2023-10-13'), ('DISH-20180102', DATE '2023-12-29'), ('PXD-20180102', DATE '2024-05-03'), ('WRK-20180102', DATE '2024-07-08'), ('SRCL-20180102', DATE '2024-11-04'), ('MRO-20180102', DATE '2024-11-22'), ('CTLT-20180102', DATE '2024-12-18'), ('PDCO-20180102', DATE '2025-04-17'), ('DFS-20180102', DATE '2025-05-19'), ('JWN-20180102', DATE '2025-05-21'), ('JNPR-20180102', DATE '2025-07-02'), ('ANSS-20180102', DATE '2025-07-17'), ('HES-20180102', DATE '2025-07-18'), ('WBA-20180102', DATE '2025-08-28'), ('FL-20180102', DATE '2025-09-08'), ('IPG-20180102', DATE '2025-11-28'), ('HBI-20180102', DATE '2025-12-01'), ('K-20180102', DATE '2025-12-11')) SELECT count(*) FROM g JOIN (SELECT DISTINCT ON (security_id) security_id FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) s USING (security_id) WHERE g.security_id <> 'LLL-20180907'
```

### C3 internal — 收錄的起訖日、天數、收盤價過時天數和股利缺漏天數，等於日線實際的列
```sql
SELECT s.security_id FROM (SELECT DISTINCT ON (security_id) security_id, first_date, last_date, day_count, stale_close_days, dividend_gap_days FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) s LEFT JOIN (SELECT security_id, min(trade_date) AS a, max(trade_date) AS b, count(*) AS n, count(*) FILTER (WHERE price_check = 'stale_close') AS st, count(*) FILTER (WHERE return_status = 'dividend_gap') AS gaps FROM pop.us_history_daily GROUP BY 1) d USING (security_id) WHERE (s.first_date, s.last_date, s.day_count::bigint, s.stale_close_days::bigint, jsonb_array_length(s.dividend_gap_days)::bigint) IS DISTINCT FROM (d.a, d.b, d.n, d.st, d.gaps)
```

可比對列數：
```sql
SELECT count(*) FROM (SELECT DISTINCT ON (security_id) security_id FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) s
```

### C4 temporal — 價格結束的公司，指數在 25 天內就把它剔除；記下的剔除日和在榜期間的訖日相差不超過 1 天
```sql
SELECT s.security_id, s.last_date, m.end_date FROM (SELECT DISTINCT ON (security_id) security_id, last_date, end_status, end_index_date FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) s JOIN pop.sp500_membership m USING (security_id) WHERE s.end_status IN ('acquired', 'bankruptcy') AND (m.end_date IS NULL OR m.end_date > s.last_date + 25 OR (abs(m.end_date - s.last_date) <= 25 AND abs(s.end_index_date - m.end_date) > 1))
```

可比對列數：
```sql
SELECT count(DISTINCT s.security_id) FROM (SELECT DISTINCT ON (security_id) security_id, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) s JOIN pop.sp500_membership m USING (security_id) WHERE s.end_status IN ('acquired', 'bankruptcy')
```

### C5 reasonableness — 被併購的公司最後 5 個交易日幾乎不動，含息後每日漲跌不超過 10%
```sql
SELECT * FROM (SELECT s.security_id, h.trade_date, h.close * h.total_return_factor / lag(h.close * h.total_return_factor) OVER (PARTITION BY s.security_id ORDER BY h.trade_date) - 1 AS r, row_number() OVER (PARTITION BY s.security_id ORDER BY h.trade_date DESC) AS k FROM (SELECT DISTINCT ON (security_id) security_id, last_date, end_status FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) s JOIN pop.us_history_daily h USING (security_id) WHERE s.end_status = 'acquired' AND h.trade_date > s.last_date - 20) x WHERE k <= 5 AND abs(r) > 0.10
```

### C6 validity — 結束狀態只有已知的幾種，還在交易的公司沒有下市日期
```sql
SELECT security_id, end_status FROM (SELECT DISTINCT ON (security_id) security_id, first_date, last_date, end_status, last_trade_date, end_index_date FROM pop.us_history_security ORDER BY security_id, obtained_date DESC) s WHERE end_status NOT IN ('trading', 'acquired', 'bankruptcy', 'symbol_changed', 'ended_unknown') OR (end_status = 'trading' AND (last_trade_date IS NOT NULL OR end_index_date IS NOT NULL)) OR first_date > last_date
```

## 已知限制
- LLL 的價格在 2019-06-14 結束，合併在 06-29 完成，來源少了最後兩週。
- SVB、第一共和、Signature 的股票停牌後改在店頭市場交易，來源只有停牌前的價格，真正的損失比資料顯示的大。
- 變動紀錄的退出原因不能單獨用來判斷下市：AAP、GT、XEC 寫「併購」，但退出時公司仍在交易；WLTW、DISCA 是合併後繼續交易。要看 `end_status`。
- 資料到 2026-01-28 為止，來源之後沒有更新。紀錄只寫通過與否，不放價格。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2027-01-02 | 6／6 PASS | [run](../runs/2027-01-02_Q198_r166.md) | 第 166 輪：新題第一次執行 |
| 2027-01-02 | 6／6 PASS | [run](../runs/2027-01-02_Q198_r167.md) | 第 167 輪：重新載入後重跑 |
