---
id: Q149
title: 用新資料來源（美股、SEC、歐噴、貿易、總經）計數或加總時，會不會有事實被算兩次？查不到時是真的沒有，還是當初抓取失敗？
strategy: event              # §5.1 事件（資料品質）
status: passing
stocks: []
window: {since: 1998-07-21}
pop_tables: [us_stock_daily, us_stock_coverage, us_stock_valuation_daily, us_stock_valuation_basis, sec_company, sec_filing, sec_filing_scan, sec_financial, sec_event, sec_business, sec_agreement, sec_tw_mention, sec_subsidiary_exhibit, sec_subsidiary, openfun_material_info, openfun_material_info_day, openfun_company, openfun_company_version, openfun_company_board_seat, finnhub_news, finnhub_news_day, comtrade_dataset, comtrade_trade, us_trade_hs4_monthly, us_macro_daily, taiwan_vix_estimate, listed_company_factory, material_info, taifex_derivatives_daily, raw_us_stock_price, raw_us_stock_valuation, raw_us_macro, raw_us_trade, raw_comtrade, raw_finnhub_news, raw_openfun_company, raw_openfun_material_info, raw_market_material_info, raw_factory_registry, raw_taifex_derivatives, raw_taiwan_vix_estimate, raw_sec_company, raw_sec_filing, raw_sec_financial, raw_sec_filing_scan, raw_sec_tw_mention, raw_sec_agreement, raw_sec_business, raw_sec_subsidiary]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run: 2026-12-29
---

## 決策情境
決策時點 T：任一天。策略用「沒有公告」「沒有申報」「沒有報價」當訊號時，抓取失敗會被當成沒有事件。

**品質目的**：API 失敗時 `raw_*` 存成 NULL，下游表就少一列，從下游表看不出原因。主鍵又只寫在 `db/poc/README.md`，資料庫沒有唯一索引（IMMV），重複列會直接放大訊號。這題確認 27 張新表的主鍵唯一，以及 2026-12-24 以後新增的 20 張 `raw_*` 沒有被凍結的失敗。

## 決策 SQL
```sql
SELECT extract(year FROM trade_date)::int AS year, count(*) FILTER (WHERE taifex_derivatives IS NULL) AS days_without_market
FROM pop.raw_taifex_derivatives GROUP BY 1 ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 uniqueness — 美股與美股新聞：同一檔、同一天（或同一則）、同一次取得只有一列
```sql
SELECT 'us_stock_daily' AS table_name, concat_ws(' ', symbol,trade_date,obtained_date) AS key, count(*) AS n FROM pop.us_stock_daily GROUP BY symbol,trade_date,obtained_date HAVING count(*) > 1
UNION ALL
SELECT 'us_stock_coverage' AS table_name, concat_ws(' ', symbol,obtained_date) AS key, count(*) AS n FROM pop.us_stock_coverage GROUP BY symbol,obtained_date HAVING count(*) > 1
UNION ALL
SELECT 'us_stock_valuation_daily' AS table_name, concat_ws(' ', symbol,trade_date,obtained_date) AS key, count(*) AS n FROM pop.us_stock_valuation_daily GROUP BY symbol,trade_date,obtained_date HAVING count(*) > 1
UNION ALL
SELECT 'us_stock_valuation_basis' AS table_name, concat_ws(' ', symbol,basis_date,obtained_date) AS key, count(*) AS n FROM pop.us_stock_valuation_basis GROUP BY symbol,basis_date,obtained_date HAVING count(*) > 1
UNION ALL
SELECT 'finnhub_news' AS table_name, concat_ws(' ', symbol,article_id,obtained_date) AS key, count(*) AS n FROM pop.finnhub_news GROUP BY symbol,article_id,obtained_date HAVING count(*) > 1
UNION ALL
SELECT 'finnhub_news_day' AS table_name, concat_ws(' ', symbol,news_day,obtained_date) AS key, count(*) AS n FROM pop.finnhub_news_day GROUP BY symbol,news_day,obtained_date HAVING count(*) > 1
```

### C2 uniqueness — SEC：每份申報、每個數字的每個版本、每個事件、每句提及只有一列
```sql
SELECT 'sec_company' AS table_name, concat_ws(' ', cik,obtained_date) AS key, count(*) AS n FROM pop.sec_company GROUP BY cik,obtained_date HAVING count(*) > 1
UNION ALL
SELECT 'sec_filing' AS table_name, concat_ws(' ', cik,accession_number) AS key, count(*) AS n FROM pop.sec_filing GROUP BY cik,accession_number HAVING count(*) > 1
UNION ALL
SELECT 'sec_filing_scan' AS table_name, concat_ws(' ', cik,accession_number) AS key, count(*) AS n FROM pop.sec_filing_scan GROUP BY cik,accession_number HAVING count(*) > 1
UNION ALL
SELECT 'sec_financial' AS table_name, concat_ws(' ', cik,metric,unit,period_start,period_end,accession_number) AS key, count(*) AS n FROM pop.sec_financial GROUP BY cik,metric,unit,period_start,period_end,accession_number HAVING count(*) > 1
UNION ALL
SELECT 'sec_event' AS table_name, concat_ws(' ', cik,accession_number,item_code) AS key, count(*) AS n FROM pop.sec_event GROUP BY cik,accession_number,item_code HAVING count(*) > 1
UNION ALL
SELECT 'sec_business' AS table_name, concat_ws(' ', cik,accession_number) AS key, count(*) AS n FROM pop.sec_business GROUP BY cik,accession_number HAVING count(*) > 1
UNION ALL
SELECT 'sec_agreement' AS table_name, concat_ws(' ', cik,accession_number) AS key, count(*) AS n FROM pop.sec_agreement GROUP BY cik,accession_number HAVING count(*) > 1
UNION ALL
SELECT 'sec_tw_mention' AS table_name, concat_ws(' ', cik,accession_number,document,stock_id,evidence_number) AS key, count(*) AS n FROM pop.sec_tw_mention GROUP BY cik,accession_number,document,stock_id,evidence_number HAVING count(*) > 1
UNION ALL
SELECT 'sec_subsidiary_exhibit' AS table_name, concat_ws(' ', cik,accession_number) AS key, count(*) AS n FROM pop.sec_subsidiary_exhibit GROUP BY cik,accession_number HAVING count(*) > 1
UNION ALL
SELECT 'sec_subsidiary' AS table_name, concat_ws(' ', cik,accession_number,subsidiary_number) AS key, count(*) AS n FROM pop.sec_subsidiary GROUP BY cik,accession_number,subsidiary_number HAVING count(*) > 1
```

### C3 uniqueness — 歐噴、貿易、總經、VIX 試算、工廠名錄：每個鍵的每個版本只有一列
```sql
SELECT 'openfun_material_info' AS table_name, concat_ws(' ', stk_code,spoke_date,spoke_time,seq_no) AS key, count(*) AS n FROM pop.openfun_material_info GROUP BY stk_code,spoke_date,spoke_time,seq_no HAVING count(*) > 1
UNION ALL
SELECT 'openfun_material_info_day' AS table_name, concat_ws(' ', spoke_date) AS key, count(*) AS n FROM pop.openfun_material_info_day GROUP BY spoke_date HAVING count(*) > 1
UNION ALL
SELECT 'openfun_company' AS table_name, concat_ws(' ', stk_code) AS key, count(*) AS n FROM pop.openfun_company GROUP BY stk_code HAVING count(*) > 1
UNION ALL
SELECT 'openfun_company_version' AS table_name, concat_ws(' ', stk_code,version_no) AS key, count(*) AS n FROM pop.openfun_company_version GROUP BY stk_code,version_no HAVING count(*) > 1
UNION ALL
SELECT 'openfun_company_board_seat' AS table_name, concat_ws(' ', stk_code,version_no,seat_no) AS key, count(*) AS n FROM pop.openfun_company_board_seat GROUP BY stk_code,version_no,seat_no HAVING count(*) > 1
UNION ALL
SELECT 'comtrade_dataset' AS table_name, concat_ws(' ', frequency,period,reporter_code,obtained_date) AS key, count(*) AS n FROM pop.comtrade_dataset GROUP BY frequency,period,reporter_code,obtained_date HAVING count(*) > 1
UNION ALL
SELECT 'comtrade_trade' AS table_name, concat_ws(' ', frequency,period,reporter_code,partner_code,commodity,flow,available_date) AS key, count(*) AS n FROM pop.comtrade_trade GROUP BY frequency,period,reporter_code,partner_code,commodity,flow,available_date HAVING count(*) > 1
UNION ALL
SELECT 'us_trade_hs4_monthly' AS table_name, concat_ws(' ', flow,data_month,country_code,hs4,available_date) AS key, count(*) AS n FROM pop.us_trade_hs4_monthly GROUP BY flow,data_month,country_code,hs4,available_date HAVING count(*) > 1
UNION ALL
SELECT 'us_macro_daily' AS table_name, concat_ws(' ', series_id,observation_date,available_date) AS key, count(*) AS n FROM pop.us_macro_daily GROUP BY series_id,observation_date,available_date HAVING count(*) > 1
UNION ALL
SELECT 'taiwan_vix_estimate' AS table_name, concat_ws(' ', trade_date) AS key, count(*) AS n FROM pop.taiwan_vix_estimate GROUP BY trade_date HAVING count(*) > 1
UNION ALL
SELECT 'listed_company_factory' AS table_name, concat_ws(' ', available_date,stk_code,factory_id) AS key, count(*) AS n FROM pop.listed_company_factory GROUP BY available_date,stk_code,factory_id HAVING count(*) > 1
```

### C4 completeness — 清單上的每個鍵都剛好有一筆回應，回應也都在清單上
```sql
SELECT 'raw_us_stock_price' AS raw_table, concat_ws(' ', symbol,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT symbol,obtained_date, 1 AS src FROM pop.us_stock_update_list UNION ALL SELECT symbol,obtained_date, 2 FROM pop.raw_us_stock_price) x GROUP BY symbol,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_us_stock_valuation' AS raw_table, concat_ws(' ', symbol,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT symbol,obtained_date, 1 AS src FROM pop.us_stock_update_list UNION ALL SELECT symbol,obtained_date, 2 FROM pop.raw_us_stock_valuation) x GROUP BY symbol,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_us_macro' AS raw_table, concat_ws(' ', series_id,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT series_id,obtained_date, 1 AS src FROM pop.us_macro_change_list UNION ALL SELECT series_id,obtained_date, 2 FROM pop.raw_us_macro) x GROUP BY series_id,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_us_trade' AS raw_table, concat_ws(' ', flow,data_month,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT flow,data_month,obtained_date, 1 AS src FROM pop.us_trade_change_list UNION ALL SELECT flow,data_month,obtained_date, 2 FROM pop.raw_us_trade) x GROUP BY flow,data_month,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_comtrade' AS raw_table, concat_ws(' ', frequency,period,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT frequency,period,obtained_date, 1 AS src FROM pop.comtrade_change_list UNION ALL SELECT frequency,period,obtained_date, 2 FROM pop.raw_comtrade) x GROUP BY frequency,period,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_finnhub_news' AS raw_table, concat_ws(' ', symbol,news_month,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT symbol,news_month,obtained_date, 1 AS src FROM pop.finnhub_news_update_list UNION ALL SELECT symbol,news_month,obtained_date, 2 FROM pop.raw_finnhub_news) x GROUP BY symbol,news_month,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_openfun_company' AS raw_table, concat_ws(' ', stk_code) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT stk_code, 1 AS src FROM pop.openfun_company_list UNION ALL SELECT stk_code, 2 FROM pop.raw_openfun_company) x GROUP BY stk_code HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_openfun_material_info' AS raw_table, concat_ws(' ', spoke_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT spoke_date, 1 AS src FROM pop.openfun_material_info_day_list UNION ALL SELECT spoke_date, 2 FROM pop.raw_openfun_material_info) x GROUP BY spoke_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_market_material_info' AS raw_table, concat_ws(' ', spoke_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT spoke_date, 1 AS src FROM pop.market_material_info_day_list UNION ALL SELECT spoke_date, 2 FROM pop.raw_market_material_info) x GROUP BY spoke_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_factory_registry' AS raw_table, concat_ws(' ', available_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT available_date, 1 AS src FROM pop.factory_registry_snapshot_list UNION ALL SELECT available_date, 2 FROM pop.raw_factory_registry) x GROUP BY available_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_taifex_derivatives' AS raw_table, concat_ws(' ', trade_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT trade_date, 1 AS src FROM pop.taifex_derivatives_day_list UNION ALL SELECT trade_date, 2 FROM pop.raw_taifex_derivatives) x GROUP BY trade_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_taiwan_vix_estimate' AS raw_table, concat_ws(' ', trade_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT trade_date, 1 AS src FROM pop.taiwan_vix_estimate_day_list UNION ALL SELECT trade_date, 2 FROM pop.raw_taiwan_vix_estimate) x GROUP BY trade_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_sec_company' AS raw_table, concat_ws(' ', cik,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT cik,obtained_date, 1 AS src FROM pop.sec_update_list UNION ALL SELECT cik,obtained_date, 2 FROM pop.raw_sec_company) x GROUP BY cik,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_sec_filing' AS raw_table, concat_ws(' ', cik,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT cik,obtained_date, 1 AS src FROM pop.sec_update_list UNION ALL SELECT cik,obtained_date, 2 FROM pop.raw_sec_filing) x GROUP BY cik,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_sec_financial' AS raw_table, concat_ws(' ', cik,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT cik,obtained_date, 1 AS src FROM pop.sec_update_list UNION ALL SELECT cik,obtained_date, 2 FROM pop.raw_sec_financial) x GROUP BY cik,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_sec_filing_scan' AS raw_table, concat_ws(' ', cik,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT cik,obtained_date, 1 AS src FROM pop.sec_text_update_list UNION ALL SELECT cik,obtained_date, 2 FROM pop.raw_sec_filing_scan) x GROUP BY cik,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_sec_tw_mention' AS raw_table, concat_ws(' ', cik,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT cik,obtained_date, 1 AS src FROM pop.sec_text_update_list UNION ALL SELECT cik,obtained_date, 2 FROM pop.raw_sec_tw_mention) x GROUP BY cik,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_sec_agreement' AS raw_table, concat_ws(' ', cik,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT cik,obtained_date, 1 AS src FROM pop.sec_text_update_list UNION ALL SELECT cik,obtained_date, 2 FROM pop.raw_sec_agreement) x GROUP BY cik,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_sec_business' AS raw_table, concat_ws(' ', cik,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT cik,obtained_date, 1 AS src FROM pop.sec_annual_update_list UNION ALL SELECT cik,obtained_date, 2 FROM pop.raw_sec_business) x GROUP BY cik,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
UNION ALL
SELECT 'raw_sec_subsidiary' AS raw_table, concat_ws(' ', cik,obtained_date) AS key, count(*) FILTER (WHERE src = 1) AS in_list, count(*) FILTER (WHERE src = 2) AS in_raw FROM (SELECT cik,obtained_date, 1 AS src FROM pop.sec_annual_update_list UNION ALL SELECT cik,obtained_date, 2 FROM pop.raw_sec_subsidiary) x GROUP BY cik,obtained_date HAVING count(*) FILTER (WHERE src = 1) <> 1 OR count(*) FILTER (WHERE src = 2) <> 1
```

### C5 availability — 沒有存成 NULL 的失敗回應（休市日與公司登記另外檢查）
```sql
SELECT 'raw_us_stock_price' AS raw_table, concat_ws(' ', symbol,obtained_date) AS key FROM pop.raw_us_stock_price WHERE us_stock_price IS NULL
UNION ALL
SELECT 'raw_us_stock_valuation' AS raw_table, concat_ws(' ', symbol,obtained_date) AS key FROM pop.raw_us_stock_valuation WHERE us_stock_valuation IS NULL
UNION ALL
SELECT 'raw_us_macro' AS raw_table, concat_ws(' ', series_id,obtained_date) AS key FROM pop.raw_us_macro WHERE us_macro IS NULL
UNION ALL
SELECT 'raw_us_trade' AS raw_table, concat_ws(' ', flow,data_month,obtained_date) AS key FROM pop.raw_us_trade WHERE us_trade IS NULL
UNION ALL
SELECT 'raw_comtrade' AS raw_table, concat_ws(' ', frequency,period,obtained_date) AS key FROM pop.raw_comtrade WHERE comtrade IS NULL
UNION ALL
SELECT 'raw_finnhub_news' AS raw_table, concat_ws(' ', symbol,news_month,obtained_date) AS key FROM pop.raw_finnhub_news WHERE finnhub_news IS NULL
UNION ALL
SELECT 'raw_openfun_material_info' AS raw_table, concat_ws(' ', spoke_date) AS key FROM pop.raw_openfun_material_info WHERE material_info IS NULL
UNION ALL
SELECT 'raw_market_material_info' AS raw_table, concat_ws(' ', spoke_date) AS key FROM pop.raw_market_material_info WHERE material_info IS NULL
UNION ALL
SELECT 'raw_factory_registry' AS raw_table, concat_ws(' ', available_date) AS key FROM pop.raw_factory_registry WHERE factory_registry IS NULL
UNION ALL
SELECT 'raw_sec_company' AS raw_table, concat_ws(' ', cik,obtained_date) AS key FROM pop.raw_sec_company WHERE sec_company IS NULL
UNION ALL
SELECT 'raw_sec_filing' AS raw_table, concat_ws(' ', cik,obtained_date) AS key FROM pop.raw_sec_filing WHERE sec_filing IS NULL
UNION ALL
SELECT 'raw_sec_financial' AS raw_table, concat_ws(' ', cik,obtained_date) AS key FROM pop.raw_sec_financial WHERE sec_financial IS NULL
UNION ALL
SELECT 'raw_sec_filing_scan' AS raw_table, concat_ws(' ', cik,obtained_date) AS key FROM pop.raw_sec_filing_scan WHERE sec_filing_scan IS NULL
UNION ALL
SELECT 'raw_sec_tw_mention' AS raw_table, concat_ws(' ', cik,obtained_date) AS key FROM pop.raw_sec_tw_mention WHERE sec_tw_mention IS NULL
UNION ALL
SELECT 'raw_sec_agreement' AS raw_table, concat_ws(' ', cik,obtained_date) AS key FROM pop.raw_sec_agreement WHERE sec_agreement IS NULL
UNION ALL
SELECT 'raw_sec_business' AS raw_table, concat_ws(' ', cik,obtained_date) AS key FROM pop.raw_sec_business WHERE sec_business IS NULL
UNION ALL
SELECT 'raw_sec_subsidiary' AS raw_table, concat_ws(' ', cik,obtained_date) AS key FROM pop.raw_sec_subsidiary WHERE sec_subsidiary IS NULL
```

### C6 availability — 期交所空的日子都是「查無資料」（404）的休市日：同一天沒有任何個股日 K
```sql
SELECT r.trade_date FROM pop.raw_taifex_derivatives r
WHERE r.taifex_derivatives IS NULL
  AND (EXISTS (SELECT 1 FROM pop.ohlcv_daily o WHERE o.trade_date = r.trade_date)
       OR NOT EXISTS (SELECT 1 FROM job_control.http_log l
                      WHERE l.url LIKE '%/api/market-derivatives-summary?date=' || to_char(r.trade_date, 'YYYY-MM-DD') || '%' AND l.status_code = 404))
```

### C7 availability — VIX 試算空的日子，期交所也沒有行情
```sql
SELECT v.trade_date FROM pop.raw_taiwan_vix_estimate v
LEFT JOIN pop.raw_taifex_derivatives r USING (trade_date)
WHERE v.taiwan_vix_estimate IS NULL AND r.taifex_derivatives IS NOT NULL
```

## 已知限制
- 只檢查主鍵；同一筆事實有多個版本是正常的，查詢要取 T 當時最新的版本。同一則新聞掛在多家公司不算重複。
- `sec_financial.period_start` 在時點型數字是 NULL；`GROUP BY` 把 NULL 視為相同，仍抓得到重複。
- `raw_openfun_company` 的 NULL 由 Q143 C1 檢查（I062）。
- 只看已載入的清單；上游之後新增、還沒補爬的資料不在範圍內。
- 回應正常但上游漏資料的情形看各來源自己的題目（例：Q135 的歐噴缺漏標記）。
- C6 的日 K 只有已補爬的股票與月份（2010-02 起），更早的日子只靠 404 判斷。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-29 | 7／7 PASS | [run](../runs/2026-12-29_Q149_r151.md) | 第 151 輪出題並第一次執行 |
