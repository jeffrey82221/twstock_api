-- sec_business
-- 上游：raw_sec_business
-- 欄位 align SecBusiness（items[] 攤平，每份 10-K 一列，沒切出 Item 1 的也有列）
-- 主鍵：(cik, accession_number)
-- 先看 status：extracted、combined（Item 1 和 2 合寫）才有 business_text；其餘是沒切出來的原因，不可當成公司沒有說明。
-- 修正申報（form 結尾 /A）自成一列，不取代原本的版本；多半只改部分內容，所以常是 not_found。
-- PIT：available_date 是申報公開的台北日期（同 sec_filing）；report_date 是會計年度結束日，不是可得日。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    cik,
    item->>'accession_number' AS accession_number,
    item->>'form' AS form,
    custom.parse_iso_date(item->>'filing_date') AS filing_date,
    custom.parse_iso_date(item->>'report_date') AS report_date,
    custom.parse_iso_date(item->>'available_at') + make_time(
        substring(item->>'available_at' FROM 12 FOR 2)::INT,
        substring(item->>'available_at' FROM 15 FOR 2)::INT,
        substring(item->>'available_at' FROM 18 FOR 2)::INT
    ) AS available_at,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    item->>'available_basis' AS available_basis,
    item->>'status' AS status,
    item->>'text' AS business_text,
    (item->>'text_length')::INT AS text_length,
    item->>'heading' AS heading,
    item->>'next_heading' AS next_heading,
    item->>'url' AS url,
    obtained_date
FROM {{ schema }}.raw_sec_business
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sec_business->'items', '[]'::jsonb)) AS item
