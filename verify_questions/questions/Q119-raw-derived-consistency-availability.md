---
id: Q119
title: 鴻海、富邦媒 2022 年第四季單季 EPS（2023-03-31 公告期限）是正的嗎？全庫抓取紀錄裡每個 API 網址最後一次都不是 5xx、十二組 raw ↔ 正規化表對同一個鍵「有沒有資料」一致、TAIFEX 沒有資料的日子都不是證交所交易日、TAIFEX 有資料的日子日 K 也有嗎？
strategy: quality            # §5.1 全庫可取得性與 raw ↔ 正規化一致性
status: passing
stocks: ["2317", "6488"]
window: {since: 2023-03-31, until: 2023-03-31}
pop_tables: [mops_quarterly_financials, raw_mops_quarterly_financials, taifex_derivatives_daily, ohlcv_daily, company_valuation, dividend, financial_analysis, foreign_ownership, monthly_revenue_twse, product_revenue, sbl_history, institutional_net_buy_sell, ohlcv_daily_current, market_valuation_summary]
crawl:
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2317", "6488"]}
    order_by: ["as_of_date"]
    since: 2023-03-31
    until: 2023-03-31
    budget: 2                # 已在庫
issues: [I054]
last_run: 2026-12-21
---

## 決策情境
決策時點 T = 2023-03-31（2022 年報公告期限）。鴻海、富邦媒 2022 年第四季單季 EPS > 0 → 「獲利」，≤ 0 → 「虧損」；raw 沒有回應（凍結的失敗）→ 「資料不足」。決策讀 raw 與正規化表兩邊，兩邊要給同一個答案。

**品質目的**：維度矩陣的可取得性只有逐題抽樣，沒有全庫斷言；raw 與正規化表是否一致也沒有人查過。出題時（2026-12-21）`retry_failed.py` 乾跑看到 `raw_mops_quarterly_financials` 2 列 NULL，但同一個鍵在 `mops_quarterly_financials` 有資料（鴻海 EPS 2.89）：抓取紀錄同一個網址 12-19 17:49:06 回 502、17:49:14 回 200，表示一次插入對同一個網址呼叫了兩次（raw 與正規化各自評估 poc view），兩次結果不同就讓兩張表分歧。

## 決策 SQL
```sql
SELECT d.stk_code, d.as_of, d.fiscal_year, d.quarter, d.eps AS derived_eps,
       (r.quarterly_financials->'data'->>'eps')::NUMERIC AS raw_eps,
       CASE WHEN r.quarterly_financials IS NULL OR d.eps IS NULL THEN '資料不足'
            WHEN d.eps > 0 THEN '獲利' ELSE '虧損' END AS signal
FROM pop.mops_quarterly_financials d
JOIN pop.raw_mops_quarterly_financials r ON r.stk_code = d.stk_code AND r.as_of = d.as_of
WHERE d.stk_code IN ('2317', '6488') AND d.as_of = DATE '2023-03-31'
ORDER BY d.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 availability — 全庫：每個 API 網址最後一次抓取不是 5xx（失敗之後有重抓成功）
`job_control.http_log` 記錄 db 每次呼叫 API；5xx 不進 `http_cache`，最後一次是 5xx 代表這個鍵還凍結在失敗。
```sql
SELECT url, status_code, started_at FROM (
  SELECT url, status_code, started_at, success, row_number() OVER (PARTITION BY url ORDER BY started_at DESC) AS rn
  FROM job_control.http_log WHERE url LIKE 'http://host.docker.internal:5002/%') l
WHERE rn = 1 AND (status_code >= 500 OR (NOT success AND status_code IS NULL))
```

### C2 consistency — 全庫：十二組 raw ↔ 正規化表，同一個鍵 raw 有沒有回應與正規化表有沒有資料一致
raw 是 NULL（失敗或 404）而正規化表有資料，或反過來，代表兩張 IMMV 各自打了 API、拿到不同結果。`retry_failed.py` 只看 raw：正規化表 NULL 而 raw 有資料的列永遠不會被重打。
```sql
SELECT 'mops_quarterly_financials' AS derived_table, r.stk_code::TEXT AS key1, r.as_of::TEXT AS key2, (r.quarterly_financials IS NULL) AS raw_is_null FROM pop.raw_mops_quarterly_financials r JOIN pop.mops_quarterly_financials d ON r.stk_code = d.stk_code AND r.as_of = d.as_of WHERE (r.quarterly_financials IS NULL) <> (d.stock_id IS NULL)
UNION ALL
SELECT 'company_valuation' AS derived_table, r.stk_code::TEXT AS key1, r.as_of::TEXT AS key2, (r.company_valuation IS NULL) AS raw_is_null FROM pop.raw_company_valuation r JOIN pop.company_valuation d ON r.stk_code = d.stk_code AND r.as_of = d.as_of WHERE (r.company_valuation IS NULL) <> (d.data_date IS NULL)
UNION ALL
SELECT 'dividend' AS derived_table, r.stk_code::TEXT AS key1, r.as_of::TEXT AS key2, (r.dividend IS NULL) AS raw_is_null FROM pop.raw_dividend r JOIN pop.dividend d ON r.stk_code = d.stk_code AND r.as_of = d.as_of WHERE (r.dividend IS NULL) <> (d.stock_id IS NULL)
UNION ALL
SELECT 'financial_analysis' AS derived_table, r.stk_code::TEXT AS key1, r.year::TEXT AS key2, (r.financial_analysis IS NULL) AS raw_is_null FROM pop.raw_financial_analysis r JOIN pop.financial_analysis d ON r.stk_code = d.stk_code AND r.year = d.year WHERE (r.financial_analysis IS NULL) <> (d.stock_id IS NULL)
UNION ALL
SELECT 'foreign_ownership' AS derived_table, r.stk_code::TEXT AS key1, r.as_of::TEXT AS key2, (r.foreign_ownership IS NULL) AS raw_is_null FROM pop.raw_foreign_ownership r JOIN pop.foreign_ownership d ON r.stk_code = d.stk_code AND r.as_of = d.as_of WHERE (r.foreign_ownership IS NULL) <> (d.stock_id IS NULL)
UNION ALL
SELECT 'monthly_revenue_twse' AS derived_table, r.stk_code::TEXT AS key1, r.as_of::TEXT AS key2, (r.revenue IS NULL) AS raw_is_null FROM pop.raw_monthly_revenue_twse r JOIN pop.monthly_revenue_twse d ON r.stk_code = d.stk_code AND r.as_of = d.as_of WHERE (r.revenue IS NULL) <> (d.stock_id IS NULL)
UNION ALL
SELECT 'product_revenue' AS derived_table, r.stk_code::TEXT AS key1, r.ym::TEXT AS key2, (r.product_revenue IS NULL) AS raw_is_null FROM pop.raw_product_revenue r JOIN pop.product_revenue d ON r.stk_code = d.stk_code AND r.ym = d.ym AND r.report_month = d.report_month WHERE (r.product_revenue IS NULL) <> (d.stock_id IS NULL)
UNION ALL
SELECT 'sbl_history' AS derived_table, r.stk_code::TEXT AS key1, r.as_of::TEXT AS key2, (r.sbl_history IS NULL) AS raw_is_null FROM pop.raw_sbl_history r JOIN pop.sbl_history d ON r.stk_code = d.stk_code AND r.as_of = d.as_of WHERE (r.sbl_history IS NULL) <> (d.stock_id IS NULL)
UNION ALL
SELECT 'institutional_net_buy_sell' AS derived_table, r.stk_code::TEXT AS key1, r.as_of::TEXT AS key2, (r.institutional_net_buy_sell IS NULL) AS raw_is_null FROM pop.raw_institutional_net_buy_sell r JOIN pop.institutional_net_buy_sell d ON r.stk_code = d.stk_code AND r.as_of = d.as_of WHERE (r.institutional_net_buy_sell IS NULL) <> (d.market IS NULL)
UNION ALL
SELECT 'ohlcv_daily_current' AS derived_table, r.stk_code::TEXT AS key1, r.trade_date::TEXT AS key2, (r.ohlcv IS NULL) AS raw_is_null FROM pop.raw_ohlcv_current_day r JOIN pop.ohlcv_daily_current d ON r.stk_code = d.stk_code AND r.trade_date = d.trade_date WHERE (r.ohlcv IS NULL) <> (d.open IS NULL)
UNION ALL
SELECT 'taifex_derivatives_daily' AS derived_table, r.trade_date::TEXT AS key1, NULL::TEXT AS key2, (r.taifex_derivatives IS NULL) AS raw_is_null FROM pop.raw_taifex_derivatives r JOIN pop.taifex_derivatives_daily d ON r.trade_date = d.trade_date WHERE (r.taifex_derivatives IS NULL) <> (d.tx_close IS NULL)
UNION ALL
SELECT 'market_valuation_summary' AS derived_table, r.valuation_date::TEXT AS key1, NULL::TEXT AS key2, (r.market_valuation_summary IS NULL) AS raw_is_null FROM pop.raw_market_valuation_summary r JOIN pop.market_valuation_summary d ON r.valuation_date = d.valuation_date WHERE (r.market_valuation_summary IS NULL) <> (d.data_date IS NULL)
```

### C3 completeness — 全表：TAIFEX 沒有資料的日子都不是證交所交易日（台積電 2023-11 ～ 2026-11 有成交的日子，TAIFEX 也要有）
```sql
SELECT t.trade_date FROM pop.taifex_derivatives_daily t
JOIN pop.ohlcv_daily o ON o.trade_date = t.trade_date AND o.stk_code = '2330' AND o.volume > 0
WHERE t.tx_close IS NULL
```

### C4 completeness — 全表：TAIFEX 有資料的日子（2023-11 ～ 2026-11），台積電日 K 也有列（反方向）
```sql
SELECT t.trade_date FROM pop.taifex_derivatives_daily t
WHERE t.tx_close IS NOT NULL AND t.trade_date BETWEEN DATE '2023-11-01' AND DATE '2026-11-30'
  AND NOT EXISTS (SELECT 1 FROM pop.ohlcv_daily o WHERE o.trade_date = t.trade_date AND o.stk_code = '2330')
```

## 已知限制
- C1 依賴 `http_log` 保留期間；清掉的紀錄看不到。
- C2 用每張正規化表一個從 JSON 取出的欄位（多半是 `stock_id`）當「有資料」的代表；`company_business_items`（一對多）不在內。
- TAIFEX 與證交所交易日相同（颱風假兩邊同步休市）；C3、C4 只比 `ohlcv_daily` 有台積電的 2023-11 ～ 2026-11。

## 歷史
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-21 | 試跑（d） | — | 出題（第 135 輪）：SQL 都可執行、沒有 WARN §5.2；C2 FAIL 2 |
| 2026-12-21 | FAIL（C2 2） | [r135](../runs/2026-12-21_Q119_r135.md) | 第一次正式執行：raw ↔ 正規化表分歧 2 列（[I054](../issues/I054-raw-derived-diverge-on-transient-5xx.md)，S3）；C1、C3、C4 全庫 PASS |
| 2026-12-21 | PASS 4／4 | [r136](../runs/2026-12-21_Q119_r136.md) | 修復同步：I054 closed（`3c3e677`、快取重建 raw） |
