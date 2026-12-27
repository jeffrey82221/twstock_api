-- sec_filing_scan
-- 上游：raw_sec_filing_scan
-- 欄位 align SecFilingScan（items[] 攤平，每份搜尋過台灣公司名稱的申報一列）
-- 主鍵：(cik, accession_number)
-- 用途：分辨「搜尋過、沒有提到」（companies_named = 0 且 unread_documents = 0）與「沒有搜尋」（這張表沒有列）。
--   只有 2001 年起的 10-K、20-F、40-F、8-K（含修正版）會被搜尋。
-- PIT：available_date 是申報公開的台北日期（同 sec_filing）；obtained_date 是本系統完成搜尋的日子。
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
    (item->>'candidate_documents')::INT AS candidate_documents,
    (item->>'unread_documents')::INT AS unread_documents,
    (item->>'companies_named')::INT AS companies_named,
    obtained_date
FROM {{ schema }}.raw_sec_filing_scan
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sec_filing_scan->'items', '[]'::jsonb)) AS item
