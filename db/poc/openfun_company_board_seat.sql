-- openfun_company_board_seat
-- 上游：raw_openfun_company
-- 欄位 align CompanyBoardSeat（versions[].board[] 攤平，每個版本的每個董監事席次一列）
-- 主鍵：(stk_code, version_no, seat_no)
-- 只有董監事名單和前一版不同的版本才有列；某個版本的名單 = version_no 小於等於它、有列的最大版本。
-- 沒有姓名：represented_entity 是席次所代表的法人（自然人席次為 NULL）。
-- PIT：與 openfun_company_version 相同，取 available_date <= T。
SELECT
    stk_code,
    (v->>'version_no')::INT AS version_no,
    (seat->>'seat_no')::INT AS seat_no,
    custom.parse_iso_date(v->>'available_date') AS available_date,
    custom.parse_iso_date(v->>'approval_date') AS approval_date,
    seat->>'title' AS title,
    (seat->>'is_independent')::BOOLEAN AS is_independent,
    (seat->>'is_vacant')::BOOLEAN AS is_vacant,
    seat->>'represented_entity' AS represented_entity,
    (seat->>'shares')::BIGINT AS shares
FROM {{ schema }}.raw_openfun_company
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(openfun_company->'versions', '[]'::jsonb)) AS v
CROSS JOIN LATERAL jsonb_array_elements(
    CASE WHEN jsonb_typeof(v->'board') = 'array' THEN v->'board' ELSE '[]'::jsonb END
) AS seat
