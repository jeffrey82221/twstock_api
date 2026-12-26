-- openfun_material_info
-- 上游：raw_openfun_material_info
-- 欄位 align OpenFunMaterialInfoItem（單日 items[] 攤平，每則公告一列），欄名與官方版 material_info 相同，方便比對
-- 主鍵：(stk_code, spoke_date, spoke_time, seq_no)
-- 來源：OpenFun 歐噴資料庫（CC-BY-4.0），原始來源 MOPS。與官方版 material_info 分開存放；兩邊都有時以官方版為準。
-- 範圍：不含 2025 年底以前下市、下櫃的公司（直接回測有存活者偏誤），2026 年才下市的公司可能缺最後幾個月；
--   也不含公司上市櫃前（例如興櫃時期）的公告。
-- 缺漏：某天漏抓的時段看 openfun_material_info_day；沒有全文的公告 has_detail=false、description 為 NULL。
-- PIT：市場得知的時間是 announced_at（發言日期＋發言時間，台北時間、不帶時區）；event_date 只是事件日。
-- 更正／補充公告是獨立的一列，原公告保留，沒有覆蓋關係。
SELECT
    item->>'stock_id' AS stk_code,
    spoke_date AS as_of,  -- seed 日期（rule 7，I004）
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
    item->>'openfun_market' AS openfun_market,
    item->>'listing_basis' AS listing_basis,
    item->>'subject' AS subject,
    item->>'correction_type' AS correction_type,
    (item->>'clause')::INT AS clause,
    custom.parse_iso_date(item->>'event_date') AS event_date,
    (item->>'has_detail')::BOOLEAN AS has_detail,
    item->>'description' AS description
FROM {{ schema }}.raw_openfun_material_info
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(material_info->'items', '[]'::jsonb)) AS item
