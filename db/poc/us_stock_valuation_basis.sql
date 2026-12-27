-- us_stock_valuation_basis
-- 上游：raw_us_stock_valuation
-- 欄位 align UsValuationBasis（bases[] 攤平，每次財報數字改變一列）
-- 主鍵：(symbol, basis_date, obtained_date)。us_stock_valuation_daily 用 (symbol, basis_date) 對應。
-- 內容：從 basis_date 起使用的近四季淨利、營收、權益與股數，都是當天已公開的版本，不含之後的重編。
--   net_income_basis = 'eps_x_shares'：公司沒有申報歸屬母公司淨利，用同一份申報的稀釋 EPS × 稀釋股數。
--   shares 是申報的原值，還沒依分割換算。
-- PIT：available_date 是申報的台北可得日；period_end 是會計期間，不可當成可得日。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    symbol,
    custom.parse_iso_date(item->>'basis_date') AS basis_date,
    custom.parse_iso_date(item->>'period_end') AS period_end,
    (item->>'net_income_ttm')::NUMERIC AS net_income_ttm,
    item->>'net_income_method' AS net_income_method,
    item->>'net_income_basis' AS net_income_basis,
    (item->>'revenue_ttm')::NUMERIC AS revenue_ttm,
    item->>'revenue_method' AS revenue_method,
    (item->>'equity')::NUMERIC AS equity,
    custom.parse_iso_date(item->>'equity_date') AS equity_date,
    (item->>'shares')::NUMERIC AS shares,
    custom.parse_iso_date(item->>'shares_period_start') AS shares_period_start,
    custom.parse_iso_date(item->>'shares_period_end') AS shares_period_end,
    custom.parse_iso_date(item->>'shares_filing_date') AS shares_filing_date,
    item->>'newest_accession' AS newest_accession,
    item->>'newest_form' AS newest_form,
    item->>'net_income_status' AS net_income_status,
    item->>'revenue_status' AS revenue_status,
    item->>'equity_status' AS equity_status,
    item->>'shares_status' AS shares_status,
    item->>'change_type' AS change_type,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    obtained_date
FROM {{ schema }}.raw_us_stock_valuation
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(us_stock_valuation->'bases', '[]'::jsonb)) AS item
