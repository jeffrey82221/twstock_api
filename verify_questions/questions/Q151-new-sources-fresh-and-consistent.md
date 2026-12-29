---
id: Q151
title: 今天要用美股、總經、貿易與 SEC 資料做判斷時，每個來源都夠新、彼此對得起來嗎？
strategy: macro              # §5.1 總經
status: passing
stocks: []
window: {since: 1977-02-15}
pop_tables: [us_macro_daily, us_trade_hs4_monthly, taifex_derivatives_daily, taiwan_vix_estimate, listed_company_factory, openfun_material_info_day, openfun_company, finnhub_news_day, comtrade_dataset, sec_filing, sec_business, sec_event, sec_agreement, sec_tw_mention, sec_subsidiary_exhibit, sec_filing_scan, sec_subsidiary, us_stock_daily, us_stock_valuation_daily]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run: 2026-12-29
---

## 決策情境
決策時點 T：今天。模型同時讀美股估值、公債殖利率、油價、美國進口、台指期、公司公告與 SEC 申報。

**品質目的**：這些來源多半要手動更新，任何一個停更都不會報錯，只會用舊資料算出看似正常的結果。這題檢查時效、跨來源是否一致、有沒有不合理的跳動。

## 決策 SQL
```sql
SELECT DISTINCT ON (series_id) series_id, observation_date, value, available_date FROM pop.us_macro_daily ORDER BY series_id, observation_date DESC, obtained_date DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 freshness — 每個新來源的最新資料，離今天不超過它的發布週期
```sql
WITH latest(source, last_day, allowed) AS (
SELECT 'us_macro_daily', max(observation_date) FILTER (WHERE series_id <> 'WTI'), 10 FROM pop.us_macro_daily
  UNION ALL SELECT 'us_macro_daily（WTI）', max(observation_date) FILTER (WHERE series_id = 'WTI'), 14 FROM pop.us_macro_daily
  UNION ALL SELECT 'us_trade_hs4_monthly', max(data_month), 100 FROM pop.us_trade_hs4_monthly
  UNION ALL SELECT 'taifex_derivatives_daily', max(data_date), 7 FROM pop.taifex_derivatives_daily
  UNION ALL SELECT 'taiwan_vix_estimate', max(data_date), 7 FROM pop.taiwan_vix_estimate
  UNION ALL SELECT 'listed_company_factory', max(available_date), 35 FROM pop.listed_company_factory
  UNION ALL SELECT 'openfun_material_info_day', max(spoke_date), 7 FROM pop.openfun_material_info_day
  UNION ALL SELECT 'finnhub_news_day', max(news_day), 7 FROM pop.finnhub_news_day
  UNION ALL SELECT 'sec_filing', max(filing_date), 7 FROM pop.sec_filing
  UNION ALL SELECT 'us_stock_daily', max(trade_date), 7 FROM pop.us_stock_daily
  UNION ALL SELECT 'us_stock_valuation_daily', max(trade_date), 7 FROM pop.us_stock_valuation_daily
  UNION ALL SELECT 'openfun_company', max(fetched_at)::date, 35 FROM pop.openfun_company
  UNION ALL SELECT 'comtrade_dataset', max(period_end), 100 FROM pop.comtrade_dataset
)
SELECT source, last_day, CURRENT_DATE - last_day AS days, allowed FROM latest WHERE last_day IS NULL OR CURRENT_DATE - last_day > allowed
```

### C2 cross-source — 工廠名錄（經濟部）和公司登記（歐噴）的統一編號相同
```sql
SELECT DISTINCT f.stk_code, f.tax_id AS factory_tax_id, o.tax_id AS registry_tax_id
FROM pop.listed_company_factory f JOIN pop.openfun_company o USING (stk_code) WHERE f.tax_id IS DISTINCT FROM o.tax_id AND o.tax_id IS NOT NULL
```

### C3 consistency — internal — SEC 各子表的表格與可得日，和申報清單相同，而且申報一定存在
```sql
SELECT 'sec_business' AS table_name, x.cik, x.accession_number, x.available_date, s.available_date AS filing_available_date FROM pop.sec_business x LEFT JOIN pop.sec_filing s USING (cik, accession_number) WHERE s.cik IS NULL OR x.available_date <> s.available_date OR x.form <> s.form
UNION ALL
SELECT 'sec_event' AS table_name, x.cik, x.accession_number, x.available_date, s.available_date AS filing_available_date FROM pop.sec_event x LEFT JOIN pop.sec_filing s USING (cik, accession_number) WHERE s.cik IS NULL OR x.available_date <> s.available_date OR x.form <> s.form
UNION ALL
SELECT 'sec_agreement' AS table_name, x.cik, x.accession_number, x.available_date, s.available_date AS filing_available_date FROM pop.sec_agreement x LEFT JOIN pop.sec_filing s USING (cik, accession_number) WHERE s.cik IS NULL OR x.available_date <> s.available_date OR x.form <> s.form
UNION ALL
SELECT 'sec_tw_mention' AS table_name, x.cik, x.accession_number, x.available_date, s.available_date AS filing_available_date FROM pop.sec_tw_mention x LEFT JOIN pop.sec_filing s USING (cik, accession_number) WHERE s.cik IS NULL OR x.available_date <> s.available_date OR x.form <> s.form
UNION ALL
SELECT 'sec_subsidiary_exhibit' AS table_name, x.cik, x.accession_number, x.available_date, s.available_date AS filing_available_date FROM pop.sec_subsidiary_exhibit x LEFT JOIN pop.sec_filing s USING (cik, accession_number) WHERE s.cik IS NULL OR x.available_date <> s.available_date OR x.form <> s.form
UNION ALL
SELECT 'sec_filing_scan' AS table_name, x.cik, x.accession_number, x.available_date, s.available_date AS filing_available_date FROM pop.sec_filing_scan x LEFT JOIN pop.sec_filing s USING (cik, accession_number) WHERE s.cik IS NULL OR x.available_date <> s.available_date OR x.form <> s.form
UNION ALL
SELECT 'sec_subsidiary' AS table_name, x.cik, x.accession_number, x.available_date, s.available_date AS filing_available_date FROM pop.sec_subsidiary x LEFT JOIN pop.sec_filing s USING (cik, accession_number) WHERE s.cik IS NULL OR x.available_date <> s.available_date OR x.form <> s.form
```

### C4 reasonableness — 殖利率一天不變動超過 1 個百分點；油價一天不變動超過五成（2020 年負油價前後除外）
```sql
WITH v AS (
  SELECT series_id, observation_date, value, lag(value) OVER (PARTITION BY series_id ORDER BY observation_date) AS before
  FROM (SELECT DISTINCT ON (series_id, observation_date) * FROM pop.us_macro_daily ORDER BY series_id, observation_date, obtained_date DESC) m
)
SELECT series_id, observation_date, before, value FROM v
WHERE (series_id <> 'WTI' AND abs(value - before) > 1)
   OR (series_id = 'WTI' AND abs(value - before) > 0.5 * abs(before) AND observation_date NOT BETWEEN '2020-04-17' AND '2020-05-08')
```

### C5 reasonableness — 美國對全世界的月進出口總額，和前一個月相差不超過四成
```sql
WITH m AS (
  SELECT flow, data_month, sum(value_usd) AS value FROM (
    SELECT DISTINCT ON (flow, data_month, country_code, hs4) * FROM pop.us_trade_hs4_monthly WHERE country_code = '-'
    ORDER BY flow, data_month, country_code, hs4, available_date DESC, obtained_date DESC) d GROUP BY 1, 2
), c AS (SELECT *, lag(value) OVER (PARTITION BY flow ORDER BY data_month) AS before FROM m)
SELECT flow, data_month, before, value FROM c WHERE value / before NOT BETWEEN 0.6 AND 1.4
```

### C6 reasonableness — 試算的 VIX 一天內不會變成 2.5 倍以上，或不到 0.35 倍
```sql
WITH v AS (SELECT trade_date, vix_estimate AS value, lag(vix_estimate) OVER (ORDER BY trade_date) AS before FROM pop.taiwan_vix_estimate WHERE vix_estimate IS NOT NULL)
SELECT trade_date, before, value FROM v WHERE value / before > 2.5 OR value / before < 0.35
```

### C7 precision — 數字沒有浮點雜訊：殖利率、VIX 最多 2 位小數，油價 3 位，估值倍數 4 位，貿易額是整數
```sql
SELECT 'us_macro_daily' AS table_name, series_id || ' ' || observation_date AS key, value FROM pop.us_macro_daily WHERE value <> round(value, CASE series_id WHEN 'WTI' THEN 3 ELSE 2 END)
UNION ALL SELECT 'taiwan_vix_estimate', trade_date::text, vix_estimate FROM pop.taiwan_vix_estimate WHERE vix_estimate <> round(vix_estimate, 2)
UNION ALL SELECT 'us_trade_hs4_monthly', flow || ' ' || data_month || ' ' || country_code || ' ' || hs4, value_usd FROM pop.us_trade_hs4_monthly WHERE value_usd <> round(value_usd)
UNION ALL SELECT 'us_stock_valuation_daily', symbol || ' ' || trade_date, pe_ttm::numeric FROM pop.us_stock_valuation_daily
WHERE pe_ttm::numeric <> round(pe_ttm::numeric, 4) OR pb::numeric <> round(pb::numeric, 4) OR ps_ttm::numeric <> round(ps_ttm::numeric, 4) OR market_cap::numeric <> round(market_cap::numeric)
```

### C8 completeness — 公司從第一筆估值到最後一筆估值，每個有股價的日子都有估值列
```sql
WITH p AS (SELECT symbol, trade_date FROM (SELECT symbol, trade_date FROM pop.us_stock_daily OFFSET 0) d GROUP BY 1, 2),
v AS (SELECT symbol, trade_date FROM pop.us_stock_valuation_daily GROUP BY 1, 2),
s AS (SELECT symbol, min(trade_date) AS a, max(trade_date) AS b FROM v GROUP BY 1)
SELECT p.symbol, p.trade_date FROM p JOIN s USING (symbol) LEFT JOIN v USING (symbol, trade_date)
WHERE p.trade_date BETWEEN s.a AND s.b AND v.symbol IS NULL
```

## 已知限制
- C7：EIA 的 Excel 原檔有 11 天的油價是 3 位小數（2004、2014 年），網頁顯示的是四捨五入後的 2 位；保留原檔的值。
- C1 用執行當天比較，資料停更就會 FAIL；處理方式是更新來源，不是放寬天數。天數依各來源的發布週期訂：貿易資料約晚兩個月，工廠名錄與公司登記每月更新。
- C2 只比對兩邊都有的公司。
- C4～C6 的門檻只抓量級錯誤。1980 年代殖利率單日變動近 0.9 個百分點是真實行情。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-29 | 8／8 PASS | [run](../runs/2026-12-29_Q151_r152.md) | 第 152 輪：第一次執行 C7 有 11 列違規：EIA 的 Excel 原檔本來就有 3 位小數的油價，不是雜訊；油價改為允許 3 位後 PASS，另補 C8。 |
