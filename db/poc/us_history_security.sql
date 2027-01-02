-- us_history_security
-- 上游：raw_us_history_price
-- 欄位 align UsHistorySecurity（每家公司、每次更新一列）
-- 主鍵：(security_id, obtained_date)；用 obtained_date 最大的一列看現況。
-- 用途：價格為什麼停止。end_status = 'ended_unknown' 代表原因不明，可能是資料缺漏；last_trade_date 只在有公告證實時才有值。
-- PIT：整列都是取得日才知道的事（哪天下市、為什麼），回測的決策不可使用。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：raw 為 NULL 時攤平 0 列；每列只解析一次 JSON。
SELECT
    security_id,
    item->>'name' AS name,
    item->'symbols' AS symbols,
    (item->>'sp500_member')::BOOLEAN AS sp500_member,
    custom.parse_iso_date(item->>'first_date') AS first_date,
    custom.parse_iso_date(item->>'last_date') AS last_date,
    (item->>'day_count')::INT AS day_count,
    item->>'end_status' AS end_status,
    custom.parse_iso_date(item->>'last_trade_date') AS last_trade_date,
    custom.parse_iso_date(item->>'end_index_date') AS end_index_date,
    item->>'end_source' AS end_source,
    item->'missing_days' AS missing_days,
    (item->>'stale_close_days')::INT AS stale_close_days,
    item->'dividend_gap_days' AS dividend_gap_days,
    custom.parse_iso_date(item->>'dividends_checked_after') AS dividends_checked_after,
    custom.parse_iso_date(item->>'dividends_checked_until') AS dividends_checked_until,
    item->'rejected_splits' AS rejected_splits,
    obtained_date
FROM {{ schema }}.raw_us_history_price
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(us_history_price->'coverage', '[]'::jsonb)) AS item
