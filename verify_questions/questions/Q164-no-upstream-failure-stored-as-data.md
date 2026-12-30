---
id: Q164
title: 爬取時上游失敗的列，有沒有被當成「沒有資料」存進資料庫？
strategy: risk              # §5.1 風險
status: passing
stocks: []
window: {}
pop_tables: [raw_company_info, raw_company_valuation, raw_market_valuation_summary, raw_ohlcv_monthly, raw_institutional_net_buy_sell, raw_foreign_ownership, raw_sbl_history, raw_monthly_revenue_twse, raw_financial_analysis, raw_dividend]
crawl: []                    # 唯讀：只檢查已載入的列
issues: [I070]
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：從零建庫的人第一次全量爬取，一定會遇到限流與 5xx。失敗要留在重試清單，不能變成永久的空值（I070）。

## 決策 SQL
```sql
SELECT seed, count(*) AS waiting, max(attempts) AS attempts, max(error) AS error FROM job_control.seed_failure GROUP BY 1 ORDER BY 2 DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 已入庫的回應都沒有上游錯誤（`source_errors`）
```sql
SELECT 'raw_company_valuation' AS t, count(*) AS n FROM pop.raw_company_valuation WHERE company_valuation ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_market_valuation_summary' AS t, count(*) AS n FROM pop.raw_market_valuation_summary WHERE market_valuation_summary ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_ohlcv_monthly' AS t, count(*) AS n FROM pop.raw_ohlcv_monthly WHERE ohlcv ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_ohlcv_current_day' AS t, count(*) AS n FROM pop.raw_ohlcv_current_day WHERE ohlcv ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_institutional_net_buy_sell' AS t, count(*) AS n FROM pop.raw_institutional_net_buy_sell WHERE institutional_net_buy_sell ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_foreign_ownership' AS t, count(*) AS n FROM pop.raw_foreign_ownership WHERE foreign_ownership ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_sbl_history' AS t, count(*) AS n FROM pop.raw_sbl_history WHERE sbl_history ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_monthly_revenue' AS t, count(*) AS n FROM pop.raw_monthly_revenue WHERE revenue ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_monthly_revenue_twse' AS t, count(*) AS n FROM pop.raw_monthly_revenue_twse WHERE revenue ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_mops_quarterly_financials' AS t, count(*) AS n FROM pop.raw_mops_quarterly_financials WHERE quarterly_financials ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_financial_analysis' AS t, count(*) AS n FROM pop.raw_financial_analysis WHERE financial_analysis ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_dividend' AS t, count(*) AS n FROM pop.raw_dividend WHERE dividend ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_dividend_history' AS t, count(*) AS n FROM pop.raw_dividend_history WHERE dividend_history ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_dividend_history_yfinance' AS t, count(*) AS n FROM pop.raw_dividend_history_yfinance WHERE dividend_history ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_dividend_yfinance' AS t, count(*) AS n FROM pop.raw_dividend_yfinance WHERE dividend ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_yearly_financials' AS t, count(*) AS n FROM pop.raw_yearly_financials WHERE financials ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_quarterly_financials_yfinance' AS t, count(*) AS n FROM pop.raw_quarterly_financials_yfinance WHERE financials ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_finmind_news' AS t, count(*) AS n FROM pop.raw_finmind_news WHERE finmind_news ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_product_revenue' AS t, count(*) AS n FROM pop.raw_product_revenue WHERE product_revenue ? 'source_errors' HAVING count(*) > 0
UNION ALL SELECT 'raw_company_info' AS t, count(*) AS n FROM pop.raw_company_info WHERE basic ? 'source_errors' HAVING count(*) > 0
```

### C2 completeness — 最後一次請求是 5xx 或逾時的網址，那一列都在重試清單裡（同一列可能這次換另一個網址失敗；母體清單每次重讀，不算）
```sql
SELECT l.url, l.status_code, l.started_at FROM (SELECT DISTINCT ON (url) url, status_code, success, started_at FROM job_control.http_log ORDER BY url, started_at DESC) l
WHERE NOT l.success AND (l.status_code >= 500 OR l.status_code IS NULL) AND l.url !~ '/(changes|updates|text-updates|annual-updates|snapshots)([?]|$)'
  AND NOT EXISTS (SELECT 1 FROM job_control.seed_failure f WHERE f.url = l.url OR regexp_replace(f.url, '/[^/]*$', '') = regexp_replace(l.url, '/[^/]*$', '') AND l.url ~ '/[0-9]{4,6}[A-Z]?/[^/]*$')
```

### C3 timeliness — 重試清單裡沒有失敗超過 7 天還沒解決的列
```sql
SELECT seed, key, attempts, first_failed_at, error FROM job_control.seed_failure WHERE first_failed_at < now() - interval '7 days'
```

### C4 consistency — internal — 每個 seed 和它一對一的 raw 表列數相同
```sql
SELECT 'company_list' AS seed, (SELECT count(*) FROM pop.company_list) AS seed_rows, (SELECT count(*) FROM pop.raw_company_info) AS raw_rows WHERE (SELECT count(*) FROM pop.company_list) <> (SELECT count(*) FROM pop.raw_company_info)
UNION ALL SELECT 'market_valuation_date_list' AS seed, (SELECT count(*) FROM pop.market_valuation_date_list) AS seed_rows, (SELECT count(*) FROM pop.raw_market_valuation_summary) AS raw_rows WHERE (SELECT count(*) FROM pop.market_valuation_date_list) <> (SELECT count(*) FROM pop.raw_market_valuation_summary)
UNION ALL SELECT 'company_valuation_monthly_list' AS seed, (SELECT count(*) FROM pop.company_valuation_monthly_list) AS seed_rows, (SELECT count(*) FROM pop.raw_company_valuation) AS raw_rows WHERE (SELECT count(*) FROM pop.company_valuation_monthly_list) <> (SELECT count(*) FROM pop.raw_company_valuation)
UNION ALL SELECT 'ohlcv_monthly_list' AS seed, (SELECT count(*) FROM pop.ohlcv_monthly_list) AS seed_rows, (SELECT count(*) FROM pop.raw_ohlcv_monthly) AS raw_rows WHERE (SELECT count(*) FROM pop.ohlcv_monthly_list) <> (SELECT count(*) FROM pop.raw_ohlcv_monthly)
UNION ALL SELECT 'ohlcv_current_day_list' AS seed, (SELECT count(*) FROM pop.ohlcv_current_day_list) AS seed_rows, (SELECT count(*) FROM pop.raw_ohlcv_current_day) AS raw_rows WHERE (SELECT count(*) FROM pop.ohlcv_current_day_list) <> (SELECT count(*) FROM pop.raw_ohlcv_current_day)
UNION ALL SELECT 'institutional_monthly_list' AS seed, (SELECT count(*) FROM pop.institutional_monthly_list) AS seed_rows, (SELECT count(*) FROM pop.raw_institutional_net_buy_sell) AS raw_rows WHERE (SELECT count(*) FROM pop.institutional_monthly_list) <> (SELECT count(*) FROM pop.raw_institutional_net_buy_sell)
UNION ALL SELECT 'foreign_ownership_monthly_list' AS seed, (SELECT count(*) FROM pop.foreign_ownership_monthly_list) AS seed_rows, (SELECT count(*) FROM pop.raw_foreign_ownership) AS raw_rows WHERE (SELECT count(*) FROM pop.foreign_ownership_monthly_list) <> (SELECT count(*) FROM pop.raw_foreign_ownership)
UNION ALL SELECT 'sbl_history_monthly_list' AS seed, (SELECT count(*) FROM pop.sbl_history_monthly_list) AS seed_rows, (SELECT count(*) FROM pop.raw_sbl_history) AS raw_rows WHERE (SELECT count(*) FROM pop.sbl_history_monthly_list) <> (SELECT count(*) FROM pop.raw_sbl_history)
UNION ALL SELECT 'financial_month_list' AS seed, (SELECT count(*) FROM pop.financial_month_list) AS seed_rows, (SELECT count(*) FROM pop.raw_monthly_revenue) AS raw_rows WHERE (SELECT count(*) FROM pop.financial_month_list) <> (SELECT count(*) FROM pop.raw_monthly_revenue)
UNION ALL SELECT 'financial_month_twse_list' AS seed, (SELECT count(*) FROM pop.financial_month_twse_list) AS seed_rows, (SELECT count(*) FROM pop.raw_monthly_revenue_twse) AS raw_rows WHERE (SELECT count(*) FROM pop.financial_month_twse_list) <> (SELECT count(*) FROM pop.raw_monthly_revenue_twse)
UNION ALL SELECT 'mops_quarterly_financials_quarter_list' AS seed, (SELECT count(*) FROM pop.mops_quarterly_financials_quarter_list) AS seed_rows, (SELECT count(*) FROM pop.raw_mops_quarterly_financials) AS raw_rows WHERE (SELECT count(*) FROM pop.mops_quarterly_financials_quarter_list) <> (SELECT count(*) FROM pop.raw_mops_quarterly_financials)
UNION ALL SELECT 'financial_analysis_year_list' AS seed, (SELECT count(*) FROM pop.financial_analysis_year_list) AS seed_rows, (SELECT count(*) FROM pop.raw_financial_analysis) AS raw_rows WHERE (SELECT count(*) FROM pop.financial_analysis_year_list) <> (SELECT count(*) FROM pop.raw_financial_analysis)
UNION ALL SELECT 'dividend_event_list' AS seed, (SELECT count(*) FROM pop.dividend_event_list) AS seed_rows, (SELECT count(*) FROM pop.raw_dividend) AS raw_rows WHERE (SELECT count(*) FROM pop.dividend_event_list) <> (SELECT count(*) FROM pop.raw_dividend)
UNION ALL SELECT 'company_basic_info_list' AS seed, (SELECT count(*) FROM pop.company_basic_info_list) AS seed_rows, (SELECT count(*) FROM pop.raw_dividend_history_yfinance) AS raw_rows WHERE (SELECT count(*) FROM pop.company_basic_info_list) <> (SELECT count(*) FROM pop.raw_dividend_history_yfinance)
UNION ALL SELECT 'taifex_derivatives_day_list' AS seed, (SELECT count(*) FROM pop.taifex_derivatives_day_list) AS seed_rows, (SELECT count(*) FROM pop.raw_taifex_derivatives) AS raw_rows WHERE (SELECT count(*) FROM pop.taifex_derivatives_day_list) <> (SELECT count(*) FROM pop.raw_taifex_derivatives)
UNION ALL SELECT 'us_macro_change_list' AS seed, (SELECT count(*) FROM pop.us_macro_change_list) AS seed_rows, (SELECT count(*) FROM pop.raw_us_macro) AS raw_rows WHERE (SELECT count(*) FROM pop.us_macro_change_list) <> (SELECT count(*) FROM pop.raw_us_macro)
UNION ALL SELECT 'us_trade_change_list' AS seed, (SELECT count(*) FROM pop.us_trade_change_list) AS seed_rows, (SELECT count(*) FROM pop.raw_us_trade) AS raw_rows WHERE (SELECT count(*) FROM pop.us_trade_change_list) <> (SELECT count(*) FROM pop.raw_us_trade)
UNION ALL SELECT 'comtrade_change_list' AS seed, (SELECT count(*) FROM pop.comtrade_change_list) AS seed_rows, (SELECT count(*) FROM pop.raw_comtrade) AS raw_rows WHERE (SELECT count(*) FROM pop.comtrade_change_list) <> (SELECT count(*) FROM pop.raw_comtrade)
UNION ALL SELECT 'sec_update_list' AS seed, (SELECT count(*) FROM pop.sec_update_list) AS seed_rows, (SELECT count(*) FROM pop.raw_sec_financial) AS raw_rows WHERE (SELECT count(*) FROM pop.sec_update_list) <> (SELECT count(*) FROM pop.raw_sec_financial)
UNION ALL SELECT 'us_stock_update_list' AS seed, (SELECT count(*) FROM pop.us_stock_update_list) AS seed_rows, (SELECT count(*) FROM pop.raw_us_stock_price) AS raw_rows WHERE (SELECT count(*) FROM pop.us_stock_update_list) <> (SELECT count(*) FROM pop.raw_us_stock_price)
```

### C5 validity — 重試清單的次數、時間與原因都合理
```sql
SELECT seed, key, attempts, last_failed_at, next_retry_at FROM job_control.seed_failure WHERE attempts < 1 OR next_retry_at <= last_failed_at OR next_retry_at > last_failed_at + interval '25 hours' OR first_failed_at > last_failed_at OR error = ''
```

## 已知限制
- 需要 `job_control.seed_failure`（I070），上線前在共用資料庫執行會出錯。第 157 輪在用修復分支新建的測試資料庫上驗證。
- 重建 IMMV（`pop_update_mat_views`）遇到失敗仍會存成 NULL；C1 抓不到整列是 NULL 的情況，要用 `retry_failed.py`。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-30 | 5／5 PASS | [run](../runs/2026-12-30_Q164_r157.md) | 第 157 輪：新題第一次執行，在用修復分支新建的測試資料庫上（四分之一請求回 502），不是共用資料庫。上線後才在共用資料庫執行 → [I070](../issues/I070-upstream-failure-stored-as-null.md)。 |
| 2026-12-30 | 5／5 PASS | 部署後回歸，I065～I073 |
