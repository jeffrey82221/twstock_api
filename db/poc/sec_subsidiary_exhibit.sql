-- sec_subsidiary_exhibit
-- 上游：raw_sec_subsidiary
-- 欄位 align SecSubsidiaryList（items[] 攤平，每份 10-K 一列，沒有附 Exhibit 21 的也有列）
-- 主鍵：(cik, accession_number)
-- 用途：sec_subsidiary 查不到台灣公司時，先看這張表。status = extracted 才是「有名單、名單裡沒有」；
--   no_exhibit 是這份申報沒有附名單，不代表沒有子公司。partial_list = true 是附件寫明只列重要子公司；false 只代表沒有寫明。
-- PIT：available_date 是申報公開的台北日期（同 sec_filing）。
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
    (item->>'count')::INT AS subsidiary_count,
    (item->>'without_place')::INT AS without_place,
    (item->>'partial_list')::BOOLEAN AS partial_list,
    item->>'url' AS url,
    obtained_date
FROM {{ schema }}.raw_sec_subsidiary
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sec_subsidiary->'items', '[]'::jsonb)) AS item
