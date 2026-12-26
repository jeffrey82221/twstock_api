-- us_trade_hs4_monthly
-- 上游：raw_us_trade
-- 欄位 align UsTradeChangeItem（items[] 攤平，每個版本一列）
-- 主鍵：(flow, data_month, country_code, hs4, available_date)；同一個月被上游修正時會有多列。
-- PIT：決策日 T 只取 available_date <= T，再取每個 (flow, data_month, country_code, hs4) available_date 最大的一列。
--   available_date 是美東 8:30 公布的日期，台灣已收盤，T 當天盤中還看不到。
--   is_revised_history = true 的值含事後的年度修正；不接受時改用 vintage_date <= T。
-- 加總：country_code = '-' 是全部國家合計，'5830' 是台灣，不可相加。
-- 單位：美元。imports 的 value_usd 是一般進口（海關價格），consumption_value_usd 是消費進口；exports 是總出口（FAS）。
-- 效能：每列只讀 item，不讀 us_trade->>…（理由同 us_macro_daily），所以可得日等欄位放在每個 item。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    flow,
    data_month,
    item->>'country_code' AS country_code,
    item->>'hs4' AS hs4,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    (item->>'value_usd')::NUMERIC AS value_usd,
    (item->>'consumption_value_usd')::NUMERIC AS consumption_value_usd,
    item->>'country_name' AS country_name,
    item->>'hs4_name' AS hs4_name,
    item->>'available_basis' AS available_basis,
    custom.parse_iso_date(item->>'vintage_date') AS vintage_date,
    (item->>'is_revised_history')::BOOLEAN AS is_revised_history,
    obtained_date
FROM {{ schema }}.raw_us_trade
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(us_trade->'items', '[]'::jsonb)) AS item
