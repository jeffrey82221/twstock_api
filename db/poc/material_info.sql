-- material_info
-- 上游：raw_market_material_info
-- 欄位 align MaterialInfoItem（全市場單日 items[] 攤平，每則公告一列）
-- 主鍵：(stk_code, spoke_date, spoke_time, seq_no)
-- 設計理念（rule 16）：只用 CROSS JOIN LATERAL + COALESCE；沒有公告（items=[]）或上游失敗（raw NULL）的日子攤平 0 列，
--   兩者的差別要看 raw 的 material_info 是否為 NULL。
-- 設計理念（rule 13）：不做 WHERE；興櫃、公開發行也保留，因為 market 是 MOPS 現在的歸類，下市公司會變成 pub，
--   在這裡篩市場會把它們從歷史裡刪掉（存活者偏差）。
-- PIT：市場得知的時間是 announced_at（發言日期＋發言時間，台北時間、不帶時區）；event_date 只是事件日。
-- 更正／補充公告是獨立的一列，原公告保留，沒有覆蓋關係。
SELECT
    item->>'stock_id' AS stk_code,
    spoke_date AS as_of,  -- seed 日期（rule 7，I004）
    custom.parse_iso_date(material_info->>'data_date') AS data_date,
    custom.parse_iso_date(item->>'spoke_date') AS spoke_date,
    item->>'spoke_time' AS spoke_time,
    custom.parse_iso_date(item->>'spoke_date') + make_time(
        substring(item->>'spoke_time' FROM 1 FOR 2)::INT,
        substring(item->>'spoke_time' FROM 4 FOR 2)::INT,
        substring(item->>'spoke_time' FROM 7 FOR 2)::INT
    ) AS announced_at,
    item->>'session' AS session,
    (item->>'seq_no')::INT AS seq_no,
    item->>'company_name' AS company_name,
    item->>'market' AS market,
    item->>'subject' AS subject,
    item->>'correction_type' AS correction_type,
    (item->>'clause')::INT AS clause,
    custom.parse_iso_date(item->>'event_date') AS event_date,
    item->>'description' AS description
FROM {{ schema }}.raw_market_material_info
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(material_info->'items', '[]'::jsonb)) AS item
