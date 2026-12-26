-- sec_company
-- 上游：raw_sec_company
-- 欄位 align SecUpdateProfile（items[] 攤平，基本資料有變才有新的一列）
-- 主鍵：(cik, obtained_date)
-- PIT：上游只有現值。每一列只從 obtained_date 起有效，不可套用到更早的日期（代號、交易所、SIC、會計年度都可能變過）。
--   決策日 T 早於第一列時，視為不知道，不要用最早的一列回填。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    cik,
    obtained_date,
    item->>'scope_ticker' AS ticker,
    item->>'scope_group' AS scope_group,
    item->>'name' AS company_name,
    item->'tickers' AS tickers,
    item->>'sic' AS sic,
    item->>'sic_description' AS sic_description,
    item->>'fiscal_year_end' AS fiscal_year_end,
    item->>'state_of_incorporation' AS state_of_incorporation,
    item->>'filer_category' AS filer_category,
    item->'former_names' AS former_names
FROM {{ schema }}.raw_sec_company
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sec_company->'items', '[]'::jsonb)) AS item
