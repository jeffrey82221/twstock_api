---
id: Q171
title: 美股價格表裡的每一列，真的是從上游下載來的嗎？
strategy: growth              # §5.1 成長
status: passing
stocks: []
window: {}
pop_tables: [us_stock_coverage, us_stock_daily, us_stock_update_list, sec_company]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一交易日。

**品質目的**：2026-12-30 部署時，10 列測試用的假股價被載入資料庫（[I074](../issues/I074-tests-write-into-real-stores.md)）。價格格式合理、主鍵不重複，當時的斷言都沒有發現，是人工核對列數才找到。這一題檢查每一列的來歷。

## 決策 SQL
```sql
SELECT symbol, name, exchange, last_date, day_count, obtained_date FROM pop.us_stock_coverage ORDER BY obtained_date DESC, symbol LIMIT 10
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 uniqueness — 一個公司名稱只對到一個代號
```sql
SELECT name, count(DISTINCT symbol) AS symbols, min(symbol) AS first FROM pop.us_stock_coverage WHERE name IS NOT NULL GROUP BY 1 HAVING count(DISTINCT symbol) > 1
```

### C2 validity — 交易所與商品類別是上游用的代碼
```sql
SELECT symbol, exchange, instrument_type, obtained_date FROM pop.us_stock_coverage
WHERE exchange IS NULL OR exchange NOT IN ('NYSE', 'NasdaqGS', 'NasdaqGM', 'NasdaqCM', 'NYSEArca', 'NYSE American', 'Cboe US') OR instrument_type IS NULL OR instrument_type NOT IN ('EQUITY', 'ETF')
```

### C3 cross-source — 價格來源的公司名稱，和 SEC 登記的公司名稱開頭相同（同代號的任一家前身都算）
```sql
SELECT p.symbol, p.name, p.obtained_date FROM (SELECT symbol, name, obtained_date, left(regexp_replace(regexp_replace(lower(name), '^the ', ''), '[^a-z0-9]', '', 'g'), 4) AS head FROM pop.us_stock_coverage WHERE name IS NOT NULL) p
WHERE EXISTS (SELECT 1 FROM pop.sec_company s WHERE s.ticker = p.symbol)
  AND NOT EXISTS (SELECT 1 FROM pop.sec_company s WHERE s.ticker = p.symbol AND left(regexp_replace(regexp_replace(lower(s.company_name), '^the ', ''), '[^a-z0-9]', '', 'g'), 4) = p.head)
```

### C4 point-in-time — 最後一個交易日早於取得日；取得日不早於這些資料開始收集的 2026-12-26，也不晚於今天
```sql
SELECT 'coverage' AS t, symbol AS id, obtained_date FROM pop.us_stock_coverage WHERE last_date >= obtained_date OR first_date > last_date
UNION ALL SELECT 'us_stock_update_list', symbol, obtained_date FROM pop.us_stock_update_list WHERE obtained_date NOT BETWEEN '2026-12-26' AND CURRENT_DATE + 1
UNION ALL SELECT 'finnhub_news_update_list', symbol, obtained_date FROM pop.finnhub_news_update_list WHERE obtained_date NOT BETWEEN '2026-12-26' AND CURRENT_DATE + 1
UNION ALL SELECT 'sec_update_list', cik::text, obtained_date FROM pop.sec_update_list WHERE obtained_date NOT BETWEEN '2026-12-26' AND CURRENT_DATE + 1
UNION ALL SELECT 'sec_text_update_list', cik::text, obtained_date FROM pop.sec_text_update_list WHERE obtained_date NOT BETWEEN '2026-12-26' AND CURRENT_DATE + 1
UNION ALL SELECT 'sec_annual_update_list', cik::text, obtained_date FROM pop.sec_annual_update_list WHERE obtained_date NOT BETWEEN '2026-12-26' AND CURRENT_DATE + 1
UNION ALL SELECT 'us_macro_change_list', '', obtained_date FROM pop.us_macro_change_list WHERE obtained_date NOT BETWEEN '2026-12-26' AND CURRENT_DATE + 1
UNION ALL SELECT 'us_trade_change_list', '', obtained_date FROM pop.us_trade_change_list WHERE obtained_date NOT BETWEEN '2026-12-26' AND CURRENT_DATE + 1
UNION ALL SELECT 'comtrade_change_list', '', obtained_date FROM pop.comtrade_change_list WHERE obtained_date NOT BETWEEN '2026-12-26' AND CURRENT_DATE + 1
```

### C5 consistency — internal — 日線的交易日數，等於最近一次下載記錄的天數
```sql
WITH d AS MATERIALIZED (SELECT symbol, count(DISTINCT trade_date) AS n FROM pop.us_stock_daily GROUP BY 1), c AS MATERIALIZED (SELECT DISTINCT ON (symbol) symbol, day_count FROM pop.us_stock_coverage ORDER BY symbol, obtained_date DESC)
SELECT c.symbol, c.day_count, d.n FROM c LEFT JOIN d USING (symbol) WHERE d.n IS DISTINCT FROM c.day_count
```

### C6 completeness — 每次下載在清單、涵蓋表都有一列；日線的每個取得日都對得到一次下載
```sql
SELECT 'list only' AS t, symbol, obtained_date FROM pop.us_stock_update_list l WHERE NOT EXISTS (SELECT 1 FROM pop.us_stock_coverage c WHERE c.symbol = l.symbol AND c.obtained_date = l.obtained_date)
UNION ALL SELECT 'coverage only', symbol, obtained_date FROM pop.us_stock_coverage c WHERE NOT EXISTS (SELECT 1 FROM pop.us_stock_update_list l WHERE c.symbol = l.symbol AND c.obtained_date = l.obtained_date)
UNION ALL SELECT 'daily only', symbol, obtained_date FROM (SELECT DISTINCT symbol, obtained_date FROM pop.us_stock_daily) d WHERE NOT EXISTS (SELECT 1 FROM pop.us_stock_update_list l WHERE d.symbol = l.symbol AND d.obtained_date = l.obtained_date)
```

## 已知限制
- 上游沒有提供 NBIS 的公司名稱，C1、C3 跳過它。
- C2 的交易所清單依 2026-12-28 的清單加上常見的幾個；清單加入新代號而 C2 FAIL 時，先確認交易所名稱再加。
- 名稱、交易所、日期都仿真的假資料抓不到；防止寫入靠 `app/local_dirs.py`（I074）。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-30 | 6／6 PASS | [run](../runs/2026-12-30_Q171_r159.md) | 第 159 輪：新題第一次執行。混進假資料時 C1～C4 會 FAIL |
