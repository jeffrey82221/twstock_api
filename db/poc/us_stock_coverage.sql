-- us_stock_coverage
-- 上游：raw_us_stock_price
-- 欄位 align UsStockCoverage（每個代號、每次下載一列）
-- 主鍵：(symbol, obtained_date)；用 obtained_date 最大的一列看現況。
-- 用途：哪些代號的歷史不完整。status = 'short_history' 多半是已下市、上游移除了歷史；incomplete_days 是上游缺價格的日子；
--   excluded_ranges 是連續 20 天以上沒有成交、上游只填價格的區間，沒有收錄。
--   清單裡從來沒有下載成功的代號不在這裡，看 GET /api/us-stock/updates 的 not_downloaded。
-- PIT：下載狀況（資料品質標記，不是市場資訊），從 obtained_date 起有效。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：raw 為 NULL 時攤平 0 列；每列只解析一次 JSON。
SELECT
    symbol,
    item->>'name' AS name,
    item->>'instrument_type' AS instrument_type,
    item->>'exchange' AS exchange,
    custom.parse_iso_date(item->>'first_date') AS first_date,
    custom.parse_iso_date(item->>'last_date') AS last_date,
    (item->>'day_count')::INT AS day_count,
    (item->>'price_check_failed_days')::INT AS price_check_failed_days,
    item->>'status' AS status,
    item->'incomplete_days' AS incomplete_days,
    item->'excluded_ranges' AS excluded_ranges,
    item->'unclassified_events' AS unclassified_events,
    obtained_date
FROM {{ schema }}.raw_us_stock_price
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(us_stock_price->'coverage', '[]'::jsonb)) AS item
