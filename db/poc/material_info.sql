-- material_info
-- 上游：raw_market_material_info
-- 欄位 align MaterialInfoItem（items[] 攤平，每則公告一列）
-- 主鍵：(market, stk_code, spoke_date, spoke_time, announcement_id)；OpenAPI 沒有發言序號，用內容雜湊分辨。
-- 設計理念（rule 16）：只用 CROSS JOIN LATERAL + COALESCE。
-- PIT：市場得知的時間是 announced_at（發言日期＋發言時間，台北時間、不帶時區）；fetched_at 是本系統第一次存下的時間；
--   event_date 只是事件日。
-- 更正／補充公告是獨立的一列，原公告保留，沒有覆蓋關係。
-- 沒有收錄的日子在本表也是 0 列：下「沒有公告」的結論前，先確認 market_material_info_day_list 有那一天。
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
    custom.parse_iso_date(item->>'fetched_at') + make_time(
        substring(item->>'fetched_at' FROM 12 FOR 2)::INT,
        substring(item->>'fetched_at' FROM 15 FOR 2)::INT,
        substring(item->>'fetched_at' FROM 18 FOR 2)::INT
    ) AS fetched_at,
    snapshot_no,
    item->>'announcement_id' AS announcement_id,
    item->>'session' AS session,
    item->>'company_name' AS company_name,
    market,
    item->>'subject' AS subject,
    item->>'correction_type' AS correction_type,
    (item->>'clause')::INT AS clause,
    custom.parse_iso_date(item->>'event_date') AS event_date,
    item->>'description' AS description
FROM {{ schema }}.raw_market_material_info
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(material_info->'items', '[]'::jsonb)) AS item
