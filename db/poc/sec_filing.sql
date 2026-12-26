-- sec_filing
-- 上游：raw_sec_filing
-- 欄位 align SecUpdateFiling（items[] 攤平，每份申報一列）
-- 主鍵：(cik, accession_number)。同一份申報可以屬於多家公司，所以 accession_number 不是單獨的主鍵。
-- PIT：available_at 是公眾可以讀到的台北時間（由 SEC 收件時間推得），available_date 是它的日期。
--   filing_date 是美東日期，不可當成台灣可得日。8-K 的 Item 代碼在 item_codes。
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
    item->'items' AS item_codes,
    item->>'url' AS url,
    obtained_date
FROM {{ schema }}.raw_sec_filing
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sec_filing->'items', '[]'::jsonb)) AS item
