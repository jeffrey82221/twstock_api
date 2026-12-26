-- us_macro_daily
-- 上游：raw_us_macro
-- 欄位 align UsMacroChangeItem（items[] 攤平，每個版本一列）
-- 主鍵：(series_id, observation_date, available_date)；同一個資料日被上游修訂時會有多列。
-- PIT：決策日 T 只取 available_date <= T，再取每個資料日 available_date 最大的一列；value 為 NULL 的日子不是 0。
--   observation_date 是美國日期，不可當成台灣可得日。available_basis = 'assumed' 的列沒有發布時程的佐證。
-- 單位：value 的單位看 unit（percent_per_year／usd_per_barrel）；WTI 可以是負值（2020-04-20）。
-- 效能：每列只讀 item，不讀 us_macro->>…（理由同 listed_company_factory），所以 endpoint 把 unit 等固定欄位放進每個 item。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    series_id,
    custom.parse_iso_date(item->>'observation_date') AS observation_date,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    (item->>'value')::NUMERIC AS value,
    item->>'unit' AS unit,
    item->>'source_series_id' AS source_series_id,
    item->>'available_basis' AS available_basis,
    (item->>'is_estimated')::BOOLEAN AS is_estimated,
    obtained_date
FROM {{ schema }}.raw_us_macro
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(us_macro->'items', '[]'::jsonb)) AS item
