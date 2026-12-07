-- financial_analysis
-- 上游：raw_financial_analysis
-- 欄位 align FinancialAnalysisResponse + FinancialAnalysisData（t51sb02 21 欄財務比率）
-- 主鍵：(stk_code, year)
-- 設計理念（rule 13）：不做 WHERE 過濾，保留 raw 母體的所有 rows（含 found=false 的列）。
-- 型別安全：numeric 欄位一律走 `->>`（回傳 text）再 `::NUMERIC`，jsonb null 安全轉為 SQL NULL。
-- 自填 vs 查核（verify_questions I041、I046）：debt_ratio … cash_reinvestment_ratio 是公司在 MOPS 自填、未經查核的值，原樣保留。
--   `<欄位>_audited` 是用會計師查核過的年報彙總表（t163sb04 損益表、t163sb05 資產負債表）依證券發行人財務報告編製準則重算的值，
--   決策請用 `_audited` 欄；`audited_mismatch_fields` 列出兩者差超過捨入的欄位（JSONB 陣列）。
--   rule 18：就地附加欄位（2026-12-07 使用者決定方案 A）：既有 23 列的 raw JSON 沒有查核值，本來就要全部重爬；
--   另開 _v2 會讓舊表繼續只提供未經查核的值，違反 README §7.4「資料要盡量真實」。
SELECT
    stk_code,
    year,
    financial_analysis->>'stock_id' AS stock_id,
    financial_analysis->>'reason' AS reason,
    financial_analysis->'data'->>'company_name' AS company_name,
    financial_analysis->'data'->>'market' AS market,
    (financial_analysis->'data'->>'debt_ratio')::NUMERIC AS debt_ratio,
    (financial_analysis->'data'->>'lt_fund_to_ppe_ratio')::NUMERIC AS lt_fund_to_ppe_ratio,
    (financial_analysis->'data'->>'current_ratio')::NUMERIC AS current_ratio,
    (financial_analysis->'data'->>'quick_ratio')::NUMERIC AS quick_ratio,
    (financial_analysis->'data'->>'interest_coverage')::NUMERIC AS interest_coverage,
    (financial_analysis->'data'->>'ar_turnover')::NUMERIC AS ar_turnover,
    (financial_analysis->'data'->>'avg_collection_days')::NUMERIC AS avg_collection_days,
    (financial_analysis->'data'->>'inventory_turnover')::NUMERIC AS inventory_turnover,
    (financial_analysis->'data'->>'avg_sales_days')::NUMERIC AS avg_sales_days,
    (financial_analysis->'data'->>'fixed_asset_turnover')::NUMERIC AS fixed_asset_turnover,
    (financial_analysis->'data'->>'total_asset_turnover')::NUMERIC AS total_asset_turnover,
    (financial_analysis->'data'->>'roa')::NUMERIC AS roa,
    (financial_analysis->'data'->>'roe')::NUMERIC AS roe,
    (financial_analysis->'data'->>'pretax_profit_to_capital_ratio')::NUMERIC AS pretax_profit_to_capital_ratio,
    (financial_analysis->'data'->>'net_profit_margin')::NUMERIC AS net_profit_margin,
    (financial_analysis->'data'->>'eps')::NUMERIC AS eps,
    (financial_analysis->'data'->>'cash_flow_ratio')::NUMERIC AS cash_flow_ratio,
    (financial_analysis->'data'->>'cash_flow_adequacy_ratio')::NUMERIC AS cash_flow_adequacy_ratio,
    (financial_analysis->'data'->>'cash_reinvestment_ratio')::NUMERIC AS cash_reinvestment_ratio,
    -- 查核財報重算（I041、I046）
    (financial_analysis->'data'->>'debt_ratio_audited')::NUMERIC AS debt_ratio_audited,
    (financial_analysis->'data'->>'current_ratio_audited')::NUMERIC AS current_ratio_audited,
    (financial_analysis->'data'->>'roe_audited')::NUMERIC AS roe_audited,
    (financial_analysis->'data'->>'pretax_profit_to_capital_ratio_audited')::NUMERIC AS pretax_profit_to_capital_ratio_audited,
    (financial_analysis->'data'->>'net_profit_margin_audited')::NUMERIC AS net_profit_margin_audited,
    (financial_analysis->'data'->>'eps_audited')::NUMERIC AS eps_audited,
    financial_analysis->'data'->>'audited_status' AS audited_status,
    financial_analysis->'data'->'audited_mismatch_fields' AS audited_mismatch_fields,
    (financial_analysis->'data'->>'eps_matches_audited')::BOOLEAN AS eps_matches_audited,
    -- PIT（I032）：year 年度的財務分析在年報期限（隔年 3/31）才公開
    custom.annual_report_available_date(year) AS available_date
FROM {{ schema }}.raw_financial_analysis
