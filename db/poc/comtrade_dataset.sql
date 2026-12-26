-- comtrade_dataset
-- 上游：raw_comtrade
-- 欄位 align ComtradeDataset（datasets[] 攤平）：每個國家每一期的申報狀態，用來分辨「缺報」和「沒有貿易」
-- 主鍵：(frequency, period, reporter_code, obtained_date)
-- PIT：決策日 T 取 available_date <= T、obtained_date 最大的一列；沒有列或 status <> 'released' 就是 T 當天看不到。
--   available_basis = 'official_revision'：重新釋出過，first_available_date 到 available_date 之間的數值看不到。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    frequency,
    period,
    custom.parse_iso_date(item->>'period_end') AS period_end,
    (item->>'reporter_code')::INTEGER AS reporter_code,
    item->>'reporter_name' AS reporter_name,
    item->>'status' AS status,
    item->>'hs_edition' AS hs_edition,
    custom.parse_iso_date(item->>'first_released_date') AS first_released_date,
    custom.parse_iso_date(item->>'last_released_date') AS last_released_date,
    custom.parse_iso_date(item->>'first_available_date') AS first_available_date,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    item->>'available_basis' AS available_basis,
    obtained_date
FROM {{ schema }}.raw_comtrade
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(comtrade->'datasets', '[]'::jsonb)) AS item
