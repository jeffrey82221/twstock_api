-- comtrade_trade
-- 上游：raw_comtrade
-- 欄位 align ComtradeChangeItem（items[] 攤平，每個版本一列）
-- 主鍵：(frequency, period, reporter_code, partner_code, commodity, flow, available_date)；修訂過的數值會有多列。
-- PIT：決策日 T 只取 available_date <= T，再取 available_date 最大的一列。不要用 period 的月底當可得日。
-- 缺值：value_usd 為 NULL 時看 status（not_listed 沒有紀錄、code_not_in_edition 當時的 HS 沒有這個代碼），都不是 0；
--   國家整期沒有申報時這裡沒有列，看 comtrade_dataset。
-- 加總：partner_code = 0 是全世界；六位碼含在四位碼；X 含 RX。這些列不可以相加。
-- 台灣是 490（Other Asia, nes），只有年資料；月資料看夥伴國申報（reporter_code <> 490、partner_code = 490、flow = 'M'）。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    frequency,
    period,
    (item->>'reporter_code')::INTEGER AS reporter_code,
    (item->>'partner_code')::INTEGER AS partner_code,
    item->>'partner_name' AS partner_name,
    item->>'commodity' AS commodity,
    item->>'flow' AS flow,
    item->>'status' AS status,
    (item->>'value_usd')::NUMERIC AS value_usd,
    (item->>'cif_usd')::NUMERIC AS cif_usd,
    (item->>'fob_usd')::NUMERIC AS fob_usd,
    (item->>'is_reported')::BOOLEAN AS is_reported,
    (item->>'is_aggregate')::BOOLEAN AS is_aggregate,
    item->>'hs_edition' AS hs_edition,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    item->>'available_basis' AS available_basis,
    obtained_date
FROM {{ schema }}.raw_comtrade
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(comtrade->'items', '[]'::jsonb)) AS item
