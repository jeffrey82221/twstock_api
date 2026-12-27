-- openfun_company_version
-- 上游：raw_openfun_company
-- 欄位 align CompanyRegistrationVersion（versions[] 攤平，公司登記的每個版本一列）
-- 主鍵：(stk_code, version_no)
-- 來源：OpenFun 歐噴資料庫（CC-BY-4.0），原始來源經濟部公司登記。
-- PIT：取 available_date <= T 的最大 version_no。available_date = 歐噴偵測到變更的台北日期（只會晚、不會早）；
--   approval_date 是主管機關核准日，外界當天還不知道，不可當成可得日。
-- 2013 年以前的狀態是一列（detected_at 為 NULL），從 2013-02-01 起可用。
-- approval_advanced=false 的版本，多半是來源更正或換寫法，不是公司辦了變更登記。
SELECT
    stk_code,
    openfun_company->>'tax_id' AS tax_id,
    (v->>'version_no')::INT AS version_no,
    custom.parse_iso_date(v->>'detected_at') + make_time(
        substring(v->>'detected_at' FROM 12 FOR 2)::INT,
        substring(v->>'detected_at' FROM 15 FOR 2)::INT,
        substring(v->>'detected_at' FROM 18 FOR 2)::INT
    ) AS detected_at,
    custom.parse_iso_date(v->>'available_date') AS available_date,
    custom.parse_iso_date(v->>'approval_date') AS approval_date,
    (v->>'approval_advanced')::BOOLEAN AS approval_advanced,
    (v->>'is_first')::BOOLEAN AS is_first,
    v->'changed_fields' AS changed_fields,
    v->>'company_name' AS company_name,
    v->>'status' AS status,
    (v->>'authorized_capital')::BIGINT AS authorized_capital,
    (v->>'paid_in_capital')::BIGINT AS paid_in_capital,
    v->>'address' AS address,
    v->>'registry_office' AS registry_office,
    custom.parse_iso_date(v->>'setup_date') AS setup_date,
    v->'business_item_codes' AS business_item_codes,
    (v->>'representative_changed')::BOOLEAN AS representative_changed,
    (v->>'board_members_changed')::BOOLEAN AS board_members_changed
FROM {{ schema }}.raw_openfun_company
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(openfun_company->'versions', '[]'::jsonb)) AS v
