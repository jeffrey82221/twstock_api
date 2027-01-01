-- sp500_membership
-- 上游：raw_sp500
-- 欄位 align Sp500Membership（每檔成分股的每段期間一列，1996-01-02 起）
-- 主鍵：(symbol, start_date, obtained_date)；只用 obtained_date 最大的那一批。
-- 某日 D 的成分股：start_date <= D AND (end_date IS NULL OR end_date > D)。
-- 某日 D 的成分股與股價（一個查詢）：
--   決策日 T（台北，最早 D + 1）。一天的價格可能有好幾個版本，只取 T 已經知道的最新一個；直接 JOIN 會重複。
--   SELECT m.symbol, m.company, p.close FROM pop.sp500_membership m
--   LEFT JOIN LATERAL (SELECT d.close FROM pop.us_history_daily d
--     WHERE d.security_id = m.security_id AND d.trade_date = D AND d.available_date <= T ORDER BY d.obtained_date DESC LIMIT 1) p ON TRUE
--   WHERE m.start_date <= D AND (m.end_date IS NULL OR m.end_date > D) AND m.obtained_date = (SELECT MAX(obtained_date) FROM pop.sp500_membership)
-- PIT：available_date = start_date（生效日）。end_date 在那一天以前還不知道，price_days 與 security_id 是事後整理，不可當訊號。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：raw 為 NULL 時攤平 0 列。
SELECT
    item->>'symbol' AS symbol,
    item->>'company' AS company,
    custom.parse_iso_date(item->>'start_date') AS start_date,
    custom.parse_iso_date(item->>'end_date') AS end_date,
    item->>'security_id' AS security_id,
    (item->>'price_days')::INT AS price_days,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    obtained_date
FROM {{ schema }}.raw_sp500
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sp500->'membership', '[]'::jsonb)) AS item
