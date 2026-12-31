-- company_valuation
-- 上游：raw_company_valuation
-- 欄位 align CompanyValuationResponse + MarketValuationConstituent
-- 主鍵：(stk_code, as_of)
-- financial_report_period／dividend_year（I025，2026-12-01）：BWIBBU 的「財報年/季」「股利年度」，用來區分
--   PER／PBR 換季跳動與錯值。使用者決定就地加欄（rule 18 的「與使用方確認」），IMMV 重建時重打 API。
-- 設計理念（rule 13）：不做 WHERE 過濾，保留 raw 母體所有 rows（含 found=false 的非交易日列）。
-- 主鍵（rule 7）：as_of 取 raw 的 seed 日期，不取回應 JSON；回應失敗（NULL）時主鍵才不會變成 NULL（I004）。
--   成功列的回應 date 與 seed 日期全部相同（2026-11-25 實測 0 列不同），值不變。
SELECT
    stk_code,
    as_of,
    custom.parse_iso_date(company_valuation->>'data_date') AS data_date,
    company_valuation->>'stock_id' AS stock_id,
    company_valuation->>'reason' AS reason,
    company_valuation->>'calculation_method' AS calculation_method,
    company_valuation->'constituent'->>'stock_name' AS stock_name,
    (company_valuation->'constituent'->>'close_price')::NUMERIC AS close_price,
    (company_valuation->'constituent'->>'per')::NUMERIC AS per,
    (company_valuation->'constituent'->>'pbr')::NUMERIC AS pbr,
    (company_valuation->'constituent'->>'dividend_yield_pct')::NUMERIC AS dividend_yield_pct,
    (company_valuation->'constituent'->>'estimated_shares')::NUMERIC AS estimated_shares,
    (company_valuation->'constituent'->>'market_cap')::NUMERIC AS market_cap,
    (company_valuation->'constituent'->>'eps_ttm')::NUMERIC AS eps_ttm,
    (company_valuation->'constituent'->>'bvps')::NUMERIC AS bvps,
    (company_valuation->'constituent'->>'dps')::NUMERIC AS dps,
    company_valuation->'constituent'->>'financial_report_period' AS financial_report_period,
    company_valuation->'constituent'->>'dividend_year' AS dividend_year,
    -- I087：三個比率的每股基準能不能用；'ok' 以外都要先查證（官方原值不改）
    custom.parse_iso_date(TRIM('"' FROM (company_valuation->'constituent'->>'basis_reference_date'))) AS basis_reference_date,
    (company_valuation->'constituent'->>'shares_change_ratio')::NUMERIC AS shares_change_ratio,
    company_valuation->'constituent'->>'shares_status' AS shares_status,
    company_valuation->'constituent'->>'per_basis_status' AS per_basis_status,
    company_valuation->'constituent'->>'pbr_basis_status' AS pbr_basis_status,
    company_valuation->'constituent'->>'dividend_yield_basis_status' AS dividend_yield_basis_status
FROM {{ schema }}.raw_company_valuation
