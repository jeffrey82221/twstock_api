---
id: Q162
title: 台股的 ROE、週轉率、三大法人合計、產品營收與公司基本資料，互相驗算對得起來嗎？
strategy: quality              # §5.1 基本面
status: passing
stocks: []
window: {}
pop_tables: [financial_analysis, institutional_net_buy_sell, market_valuation_summary, financial_quarterly_yfinance, product_revenue, taifex_derivatives_daily, company_basic_info_list, openfun_company_version, dividend, dividend_yfinance, chain_info_list, listed_company_list]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run:
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：變異測試發現：ROE、週轉率、法人選擇權部位、資本額改錯時，原本的斷言沒有反應。

## 決策 SQL
```sql
SELECT stk_code, year, roe, roa, total_asset_turnover FROM pop.financial_analysis ORDER BY year DESC, roe DESC LIMIT 10
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 cross-source — ROE、負債比、純益率和查核報告算出的相差在 1% 以內，或已列在不一致清單
```sql
SELECT stk_code, year, roe, roe_audited, debt_ratio, debt_ratio_audited, audited_mismatch_fields FROM pop.financial_analysis
WHERE audited_status = 'ok' AND ((abs(roe - roe_audited) > greatest(0.02, 0.01 * abs(roe_audited)) AND NOT audited_mismatch_fields ? 'roe')
   OR (abs(debt_ratio - debt_ratio_audited) > greatest(0.02, 0.01 * abs(debt_ratio_audited)) AND NOT audited_mismatch_fields ? 'debt_ratio')
   OR (abs(net_profit_margin - net_profit_margin_audited) > greatest(0.02, 0.01 * abs(net_profit_margin_audited)) AND NOT audited_mismatch_fields ? 'net_profit_margin'))
```

### C2 accuracy — 比率互相驗算：ROA 接近純益率 × 總資產週轉率；ROE 接近 ROA ÷（1 − 負債比）；週轉天數等於 365 ÷ 週轉率（金控 2882 不比）
```sql
SELECT stk_code, year, roa, net_profit_margin, total_asset_turnover, fixed_asset_turnover, roe, debt_ratio FROM pop.financial_analysis
WHERE stk_code <> '2882' AND (roa - net_profit_margin * total_asset_turnover NOT BETWEEN -0.3 - 0.03 * abs(roa) AND 2 + 0.03 * abs(roa) OR abs(roe - (net_profit_margin * total_asset_turnover) / (1 - debt_ratio / 100)) > 0.2 * abs(roe) + 2
   OR fixed_asset_turnover < total_asset_turnover OR abs(ar_turnover * avg_collection_days / 365 - 1) > 0.01 OR abs(inventory_turnover * avg_sales_days / 365 - 1) > 0.01)
```

### C3 reasonableness — 利息保障倍數、現金流量允當比率、固定資產週轉率、長期資金比率，同一家公司相鄰兩年不超過 20 倍
```sql
SELECT a.stk_code, a.year, a.interest_coverage, b.interest_coverage AS p FROM pop.financial_analysis a JOIN pop.financial_analysis b ON b.stk_code = a.stk_code AND b.year = a.year - 1
WHERE a.fixed_asset_turnover / nullif(b.fixed_asset_turnover, 0) NOT BETWEEN 0.05 AND 20 OR a.lt_fund_to_ppe_ratio / nullif(b.lt_fund_to_ppe_ratio, 0) NOT BETWEEN 0.05 AND 20 OR (a.interest_coverage > 2000 AND a.interest_coverage > 10 * b.interest_coverage)
UNION ALL SELECT stk_code, year, lt_fund_to_ppe_ratio, cash_flow_adequacy_ratio FROM pop.financial_analysis WHERE lt_fund_to_ppe_ratio > 20000 OR fixed_asset_turnover > 200 OR interest_coverage > 100000 OR abs(cash_flow_adequacy_ratio) > 2000
```

### C4 accuracy — 三大法人合計等於外資＋投信＋自營商，自營商等於自行買賣＋避險；大盤估值的家數相加相符
```sql
SELECT stk_code, trade_date::text AS d FROM pop.institutional_net_buy_sell WHERE total_institutional_net_buy_sell <> foreign_investors_net_buy_sell + investment_trust_net_buy_sell + dealers_net_buy_sell OR dealers_net_buy_sell <> dealers_proprietary_net_buy_sell + dealers_hedge_net_buy_sell OR abs(foreign_dealers_net_buy_sell) > abs(foreign_investors_net_buy_sell) + 1000000
UNION ALL SELECT 'market', as_of::text FROM pop.market_valuation_summary WHERE excluded_count <> excluded_no_price + excluded_no_shares OR constituent_count <> total_rows - excluded_count OR per_included NOT BETWEEN 0.6 * constituent_count AND 0.95 * constituent_count OR pbr_included NOT BETWEEN 0.95 * constituent_count AND constituent_count
   OR yield_included NOT BETWEEN 0.95 * constituent_count AND constituent_count OR shares_from_current_basic NOT BETWEEN 0 AND 60 OR not_in_current_list NOT BETWEEN 0 AND 100
```

### C5 accuracy — 產品營收：各產品相加減去退回等於合計，占比等於金額 ÷ 合計；Yahoo 近四季淨利是最新一季的 1–12 倍，營業利益率高於 −100%
```sql
SELECT stk_code, report_month::text AS d FROM pop.product_revenue GROUP BY stk_code, report_month, available_date HAVING abs(sum(amount) - coalesce(max(sales_return), 0) - max(total_revenue)) > 1000 * count(*) OR max(sales_return) < 0
UNION ALL SELECT stk_code, report_month::text FROM pop.product_revenue WHERE abs(amount) > 1.5 * abs(total_revenue)
UNION ALL SELECT stk_code, latest_quarter_date::text FROM pop.financial_quarterly_yfinance WHERE net_income_ttm / nullif(latest_quarter_net_income, 0) NOT BETWEEN 1 AND 12 OR eps_ttm / nullif(latest_quarter_eps, 0) NOT BETWEEN 1 AND 12 OR abs((net_income_ttm / nullif(latest_quarter_net_income, 0)) / nullif(eps_ttm / nullif(latest_quarter_eps, 0), 0) - 1) > 0.08 OR operating_margin_pct NOT BETWEEN -100 AND 100 OR abs(operating_margin_pct - 100 * net_income_ttm / nullif(revenue_ttm, 0)) > 15
```

### C6 reasonableness — 期交所：總成交量和總未平倉量不低於近月，前後兩個交易日不超過 8 倍（前一日是跌停、量不到 6,000 口的除外）；最高最低價差在 13% 內；法人選擇權淨部位不超過未平倉量
```sql
SELECT * FROM (SELECT trade_date, tx_high, tx_low, tx_volume, tx_after_hours_volume, tx_total_volume, tx_total_open_interest, txo_call_volume, foreign_txo_call_net_oi, txo_call_open_interest, lag(tx_total_volume) OVER w AS p_volume, lag(tx_total_open_interest) OVER w AS p_oi, lag(tx_after_hours_volume) OVER w AS p_night
  FROM pop.taifex_derivatives_daily WHERE tx_close IS NOT NULL AND trade_date >= '2002-01-01' WINDOW w AS (ORDER BY trade_date)) x
WHERE tx_total_volume < tx_volume OR (tx_total_volume > 8 * p_volume AND p_volume > 6000) OR tx_total_open_interest NOT BETWEEN p_oi / 3.0 AND 3 * p_oi OR tx_high > 1.13 * tx_low + (CASE WHEN trade_date = '2008-10-28' THEN 100 ELSE 0 END) OR tx_after_hours_volume < 0 OR tx_after_hours_volume > 40 * p_night OR txo_call_volume < 0 OR abs(foreign_txo_call_net_oi) > txo_call_open_interest
```

### C7 cross-source — 公司基本資料和公司登記的最新版本：資本額相差 15% 以內，統一編號相同；設立日至少有九成相同；上市日不早於設立日
```sql
WITH v AS (SELECT DISTINCT ON (stk_code) * FROM pop.openfun_company_version ORDER BY stk_code, version_no DESC), j AS (SELECT b.stk_code, b.tax_id, v.tax_id AS v_tax, b.paid_in_capital, v.paid_in_capital AS v_paid, b.incorporation_date, v.setup_date, b.listing_date FROM pop.company_basic_info_list b JOIN v USING (stk_code))
SELECT stk_code, paid_in_capital::text AS a, v_paid::text AS b FROM j WHERE v_tax <> tax_id OR abs(paid_in_capital - v_paid) > 0.15 * paid_in_capital OR listing_date < incorporation_date
UNION ALL SELECT 'all', count(*)::text, count(*) FILTER (WHERE incorporation_date <> setup_date)::text FROM j HAVING count(*) FILTER (WHERE incorporation_date <> setup_date) > 0.05 * count(*)
```

### C8 completeness — 產業代號與名稱一對一，市場別只有上市、上櫃；產業鏈與上市櫃清單的代號都查得到公司；股利的日期次序正確，和 Yahoo 同一除息日的金額相同
```sql
SELECT 'industry' AS k, industry_code AS code FROM pop.company_basic_info_list GROUP BY 2 HAVING count(DISTINCT industry_name) <> 1
UNION ALL SELECT 'name', industry_name FROM pop.company_basic_info_list GROUP BY 2 HAVING count(DISTINCT industry_code) > 1
UNION ALL SELECT 'market', stk_code FROM pop.company_basic_info_list WHERE market NOT IN ('上市', '上櫃') OR stock_id <> stk_code OR company_name IS NULL OR address IS NULL OR chairman IS NULL
UNION ALL SELECT 'listed', stk_code FROM pop.listed_company_list l WHERE NOT EXISTS (SELECT 1 FROM pop.company_basic_info_list b WHERE b.stk_code = l.stk_code)
UNION ALL SELECT 'chain', stk_code FROM pop.chain_info_list c WHERE stk_code !~ '^[0-9]{4,6}[A-Z]?$'
UNION ALL SELECT 'dividend', stk_code FROM pop.dividend WHERE cash_payment_date < cash_ex_dividend_date OR announcement_date > cash_ex_dividend_date OR as_of <> reference_date OR stock_id <> stk_code
UNION ALL SELECT 'yahoo', a.stk_code FROM pop.dividend a JOIN pop.dividend_yfinance b ON b.stk_code = a.stk_code AND b.cash_ex_dividend_date = a.cash_ex_dividend_date WHERE abs(a.cash_dividend - b.cash_dividend) > 0.005 * a.cash_dividend + 0.001 OR b.stock_dividend < 0
```

## 已知限制
- 由 `mutation_test.py`（第 156 輪）找出的缺口補的。
- C2：分母用期初期末平均，和期末值算的有差，所以門檻較寬；差一成的錯只有一部分抓得到。金控 2882 的報表格式不同，不比。
- C3：2454 幾乎沒有利息支出，利息保障倍數 2–7 萬是真的。
- C6：2004-03-22、2008-10-16 是跌停日，成交量只有平常的一成。法人選擇權淨部位沒有第二來源，差一成抓不到。
- C7：設立日約 4% 和登記不同，多半是改制或合併（2881 1961 年 vs 2001 年成立控股公司），兩邊都是官方值。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-29 | 8／8 PASS | [run](../runs/2026-12-29_Q162_r156.md) | 第 156 輪：新題第一次執行。 |
| 2026-12-31 | 7／8 PASS，C8 FAIL | [run](../runs/2026-12-31_Q162_r162.md) | 第 162 輪：更新名單後 4 家查不到 → I081 |
| 2026-12-31 | 8／8 PASS | [run](../runs/2026-12-31_Q162_r163.md) | 第 163 輪：I081 更新後通過 |
