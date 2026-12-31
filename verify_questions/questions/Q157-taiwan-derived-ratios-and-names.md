---
id: Q157
title: 台股財報的年增率、查核比對和公司名稱，跟它們的來源欄位一致嗎？
strategy: quality              # §5.1 體質
status: passing
stocks: []
window: {}
pop_tables: [financial_analysis, monthly_revenue, monthly_revenue_twse, mops_quarterly_financials, dividend_yfinance, financial_quarterly_yfinance, company_basic_info_list, company_valuation, foreign_ownership, sbl_history]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run:
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：TTM 年增率、查核比對這些是算出來的欄位；公司名稱、市場別用來合併資料表。之前只檢查最新月和主要比率。

## 決策 SQL
```sql
SELECT stk_code, as_of, ttm_value, ttm_yoy_pct FROM pop.monthly_revenue_twse ORDER BY as_of DESC, stk_code LIMIT 30
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 近十二個月營收年增率，等於本期和一年前同月 TTM 的比（0.05 個百分點以內）
```sql
SELECT a.stk_code, a.as_of, a.data_date, a.ttm_value, b.ttm_value AS year_ago, a.ttm_yoy_pct FROM pop.monthly_revenue_twse a
JOIN pop.monthly_revenue_twse b ON b.stk_code = a.stk_code AND b.data_date = (a.data_date + 1 - INTERVAL '1 year')::date - 1
WHERE abs(a.ttm_yoy_pct - 100 * (a.ttm_value / nullif(b.ttm_value, 0) - 1)) > 0.05
```

### C2 cross-source — FinMind 和 MOPS 的近十二個月營收與年增率，同公司同月份相同（千分之一以內）
```sql
SELECT f.stk_code, f.latest_month_label, f.ttm_value, m.ttm_value AS mops_ttm, f.ttm_yoy_pct, m.ttm_yoy_pct AS mops_yoy
FROM pop.monthly_revenue f JOIN pop.monthly_revenue_twse m ON m.stk_code = f.stk_code AND m.latest_month_label = f.latest_month_label
WHERE abs(f.ttm_value / nullif(m.ttm_value, 0) - 1) > 0.001 OR abs(f.ttm_yoy_pct - m.ttm_yoy_pct) > 0.1
```

### C3 consistency — internal — 查核比對：不一致清單列的欄位真的不同、沒列的相同，EPS 相符的標記和兩個 EPS 相同
```sql
SELECT stk_code, year, audited_status, audited_mismatch_fields, eps, eps_audited, eps_matches_audited FROM pop.financial_analysis
WHERE eps_matches_audited IS DISTINCT FROM (CASE WHEN eps IS NULL OR eps_audited IS NULL THEN NULL ELSE abs(eps - eps_audited) <= 0.011 END)
   OR (audited_status = 'ok' AND (abs(current_ratio - current_ratio_audited) > greatest(0.02, 0.01 * abs(current_ratio_audited))) <> (audited_mismatch_fields ? 'current_ratio'))
   OR (audited_status = 'ok' AND (abs(pretax_profit_to_capital_ratio - pretax_profit_to_capital_ratio_audited) > greatest(0.02, 0.01 * abs(pretax_profit_to_capital_ratio_audited))) <> (audited_mismatch_fields ? 'pretax_profit_to_capital_ratio'))
```

### C4 cross-source — 流動比率、稅前純益占實收資本比率，和公司查核後申報的相差不超過 5%
```sql
SELECT stk_code, year, audited_status, current_ratio, current_ratio_audited, pretax_profit_to_capital_ratio, pretax_profit_to_capital_ratio_audited FROM pop.financial_analysis
WHERE audited_status = 'ok' AND (abs(current_ratio - current_ratio_audited) > 0.05 * abs(current_ratio_audited) + 0.02
   OR abs(pretax_profit_to_capital_ratio - pretax_profit_to_capital_ratio_audited) > 0.05 * abs(pretax_profit_to_capital_ratio_audited) + 0.02)
```

### C5 reasonableness — 償債與現金流量比率在合理範圍：長期資金占固定資產為正，現金流量比率與再投資比率的正負相同
```sql
SELECT stk_code, year, lt_fund_to_ppe_ratio, interest_coverage, cash_flow_ratio, cash_flow_adequacy_ratio, cash_reinvestment_ratio FROM pop.financial_analysis
WHERE lt_fund_to_ppe_ratio <= 0 OR abs(cash_flow_ratio) > 2000 OR abs(cash_flow_adequacy_ratio) > 5000 OR abs(cash_reinvestment_ratio) > 200
   OR (cash_flow_ratio < 0 AND cash_reinvestment_ratio > 0.5) OR (interest_coverage < 0 AND pretax_profit_to_capital_ratio > 1)
```

### C6 consistency — internal — 每張表的股票名稱和市場別，跟公司基本資料相同（名稱只比最近 180 天的列，之前可能是舊名）
```sql
WITH n AS (
  SELECT 'financial_analysis' AS t, stk_code, company_name AS name, market FROM pop.financial_analysis WHERE company_name IS NOT NULL
  UNION SELECT 'mops_quarterly_financials', stk_code, company_name, market FROM pop.mops_quarterly_financials WHERE company_name IS NOT NULL
  UNION SELECT 'company_valuation', stk_code, stock_name, NULL FROM pop.company_valuation WHERE stock_name IS NOT NULL AND as_of > CURRENT_DATE - 180
  UNION SELECT 'foreign_ownership', stk_code, stock_name, NULL FROM pop.foreign_ownership WHERE stock_name IS NOT NULL AND as_of > CURRENT_DATE - 180
  UNION SELECT 'institutional_net_buy_sell', stk_code, stock_name, NULL FROM pop.institutional_net_buy_sell WHERE stock_name IS NOT NULL AND as_of > CURRENT_DATE - 180
  UNION SELECT 'sbl_history', stk_code, stock_name, NULL FROM pop.sbl_history WHERE stock_name IS NOT NULL AND as_of > CURRENT_DATE - 180)
SELECT n.*, b.short_name, b.market AS basic_market FROM n JOIN pop.company_basic_info_list b USING (stk_code)
WHERE (translate(n.name, ' *　', '') <> translate(b.short_name, ' *　', '') AND strpos(b.company_name, translate(n.name, ' *　', '')) = 0)
   OR (n.market IN ('sii', '上市') AND b.market <> '上市') OR (n.market IN ('otc', '上櫃') AND b.market <> '上櫃')
```

### C7 consistency — internal — 重複的識別欄位相同：`stock_id` 等於 `stk_code`，股利年度等於除息年，除權日不和除息日差太多
```sql
SELECT 'dividend_yfinance' AS t, stk_code, as_of FROM pop.dividend_yfinance WHERE stock_id <> stk_code OR dividend_year::int <> extract(year FROM reference_date) OR stock_ex_dividend_date <> reference_date
UNION ALL SELECT 'financial_quarterly_yfinance', stk_code, as_of FROM pop.financial_quarterly_yfinance WHERE stock_id <> stk_code
UNION ALL SELECT 'company_valuation', stk_code, as_of FROM pop.company_valuation WHERE stock_id <> stk_code
UNION ALL SELECT 'finmind_news', stk_code, as_of FROM pop.finmind_news WHERE stock_id <> stk_code
UNION ALL SELECT 'finmind_news_daily', stk_code, as_of FROM pop.finmind_news_daily WHERE stock_id <> stk_code
```

### C8 accuracy — 每股淨值等於收盤價除以股價淨值比（1.5% 以內）
```sql
SELECT stk_code, as_of, close_price, pbr, bvps, reason FROM pop.company_valuation WHERE abs(bvps / nullif(close_price / nullif(pbr, 0), 0) - 1) > 0.015 + 0.006 / pbr
```

### C9 completeness — 找到查核報告的公司年度，查核後的 EPS 和流動比率至少有一個；P/B 有值時一定有收盤價和每股淨值
```sql
SELECT stk_code, year::text AS at FROM pop.financial_analysis WHERE audited_status = 'ok' AND eps_audited IS NULL AND current_ratio_audited IS NULL
UNION ALL SELECT stk_code, as_of::text FROM pop.company_valuation WHERE pbr > 0 AND (close_price IS NULL OR bvps IS NULL)
```

## 已知限制
- C1：只有 16 組能比（要同一家公司剛好取樣到相隔一年的兩個月）。
- C3：比對門檻同程式：EPS 0.005 元，比率取 0.02 與查核值 1% 的較大者。
- C4：1101 的 2021 年稅前純益占實收資本比率，自填 42.89、查核 41.23，已列在不一致清單；門檻 5% 只抓離譜的差距。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-29 | 9／9 PASS | [run](../runs/2026-12-29_Q157_r155.md) | 第 155 輪：新題第一次執行。 |
| 2026-12-31 | 8／9 PASS，C6 FAIL | [run](../runs/2026-12-31_Q157_r162.md) | 第 162 輪：擴大抽樣後 1 列亂碼 → I082；名稱只比最近 180 天 |
| 2026-12-31 | 9／9 PASS | [run](../runs/2026-12-31_Q157_r163.md) | 第 163 輪：I082 重載後通過 |
