-- sec_agreement
-- 上游：raw_sec_agreement
-- 欄位 align SecAgreement（items[] 攤平，每份帶 Item 1.01「簽訂重大契約」代碼的 8-K 一列）
-- 主鍵：(cik, accession_number)
-- 是否為合約事件由 SEC 的 Item 代碼決定，不靠關鍵字。agreement_type 是段落裡最先出現的合約名稱（agreement_term）所屬類別，
--   NULL 是未分類；只用來篩選，內容以原文（url）為準。status = shared_section 是 1.01 和其他 Item 共用一段內文。
--   status 不是這兩種時沒有內容可看，不可當成沒有合約。
-- PIT：available_date 是申報公開的台北日期（同 sec_filing）。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    cik,
    item->>'accession_number' AS accession_number,
    item->>'form' AS form,
    custom.parse_iso_date(item->>'filing_date') AS filing_date,
    custom.parse_iso_date(item->>'available_at') + make_time(
        substring(item->>'available_at' FROM 12 FOR 2)::INT,
        substring(item->>'available_at' FROM 15 FOR 2)::INT,
        substring(item->>'available_at' FROM 18 FOR 2)::INT
    ) AS available_at,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    item->>'available_basis' AS available_basis,
    item->'items' AS item_codes,
    item->>'status' AS status,
    item->>'agreement_type' AS agreement_type,
    item->>'agreement_term' AS agreement_term,
    item->>'excerpt' AS excerpt,
    (item->>'section_length')::INT AS section_length,
    item->>'url' AS url,
    obtained_date
FROM {{ schema }}.raw_sec_agreement
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sec_agreement->'items', '[]'::jsonb)) AS item
