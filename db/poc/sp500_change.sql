-- sp500_change
-- 上游：raw_sp500
-- 欄位 align Sp500Change（每次加入或移除一列，1996 年起）
-- 主鍵：(change_date, action, symbol, obtained_date)；只用 obtained_date 最大的那一批。
-- PIT：available_date = change_date（生效日）。實際公告通常早幾天。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：raw 為 NULL 時攤平 0 列。
SELECT
    custom.parse_iso_date(item->>'change_date') AS change_date,
    item->>'action' AS action,
    item->>'symbol' AS symbol,
    item->>'company' AS company,
    item->>'reason' AS reason,
    item->>'related_symbol' AS related_symbol,
    item->>'note' AS note,
    item->>'source_url' AS source_url,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    obtained_date
FROM {{ schema }}.raw_sp500
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sp500->'changes', '[]'::jsonb)) AS item
