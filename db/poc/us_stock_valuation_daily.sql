-- us_stock_valuation_daily
-- 上游：raw_us_stock_valuation
-- 欄位 align UsValuationDay（items[] 攤平，每家公司、每個交易日、每個版本一列）；ETF 沒有列
-- 主鍵：(symbol, trade_date, obtained_date)
-- 算法：market_cap = 當天實際收盤價 × shares；shares 是最近一期申報的流通股數，依申報日之後的分割換算（分拆不改變股數），來源在 shares_source。
--   pb、ps_ttm = market_cap ÷ 歸屬母公司權益、近四季營收；pe_ttm = 收盤價 × 稀釋平均股數 ÷ 近四季歸屬母公司淨利（股價 ÷ 稀釋 EPS）。使用的數字在 us_stock_valuation_basis。
-- 外國公司：report_frequency = 'annual' 用最近一份年報，財報最舊可能超過一年；shares 是 ADR 單位數；財報不是美元時，市值先乘 fx_rate（一美元的當地幣別）再除。
-- 留空：算不出來是 NULL，原因在 market_cap_status、pe_status、pb_status、ps_status（'ok' 以外）；不要當成 0，也不要自行補值。
-- PIT：財報只用 available_date <= trade_date 的版本。決策日 T（台北）只取 available_date <= T，再取 obtained_date 最大的一列。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    symbol,
    custom.parse_iso_date(item->>'trade_date') AS trade_date,
    custom.parse_iso_date(item->>'basis_date') AS basis_date,
    item->>'report_frequency' AS report_frequency,
    custom.parse_iso_date(item->>'fx_date') AS fx_date,
    (item->>'fx_rate')::NUMERIC AS fx_rate,
    (item->>'shares')::NUMERIC AS shares,
    item->>'shares_source' AS shares_source,
    (item->>'market_cap')::NUMERIC AS market_cap,
    (item->>'pe_ttm')::NUMERIC AS pe_ttm,
    (item->>'pb')::NUMERIC AS pb,
    (item->>'ps_ttm')::NUMERIC AS ps_ttm,
    item->>'market_cap_status' AS market_cap_status,
    item->>'pe_status' AS pe_status,
    item->>'pb_status' AS pb_status,
    item->>'ps_status' AS ps_status,
    item->>'change_type' AS change_type,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    item->>'available_basis' AS available_basis,
    obtained_date
FROM {{ schema }}.raw_us_stock_valuation
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(us_stock_valuation->'items', '[]'::jsonb)) AS item
