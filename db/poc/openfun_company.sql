-- openfun_company
-- 上游：raw_openfun_company
-- 欄位 align CompanyRegistrationVersionsResponse 的摘要（每家公司一列）
-- 主鍵：stk_code
-- 用途：openfun_company_version 查不到某公司時，先看這張表：沒有列 = 還沒爬；is_loaded=false = 上游失敗；
--   found=false = 台灣沒有這家公司的登記（多數外國公司 -KY、存託憑證）。
SELECT
    stk_code,
    openfun_company IS NOT NULL AS is_loaded,
    (openfun_company->>'found')::BOOLEAN AS found,
    openfun_company->>'tax_id' AS tax_id,
    custom.parse_iso_date(openfun_company->>'fetched_at') + make_time(
        substring(openfun_company->>'fetched_at' FROM 12 FOR 2)::INT,
        substring(openfun_company->>'fetched_at' FROM 15 FOR 2)::INT,
        substring(openfun_company->>'fetched_at' FROM 18 FOR 2)::INT
    ) AS fetched_at,
    (openfun_company->>'count')::INT AS version_count,
    (openfun_company->>'format_only_count')::INT AS format_only_count,
    (openfun_company->>'chain_breaks')::INT AS chain_breaks
FROM {{ schema }}.raw_openfun_company
