-- sec_financial_missing
-- 上游：raw_sec_financial
-- 欄位 align SecMissingItem（missing[] 攤平：一家公司連續幾份定期報告缺同一個科目，一列）
-- 主鍵：(cik, metric, first_filing_date, obtained_date)；每次更新重列全部，只用該公司 obtained_date 最大的那一批。
-- 只查選股常用的 7 個科目（app/sec_edgar_source.py 的 ITEMS）。alternative 的口徑不同，不可直接當成缺的科目。
-- PIT：事後整理，last_filing_date 與 report_count 在當時還不知道，不可當訊號。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    cik,
    item->>'metric' AS metric,
    item->>'reason' AS reason,
    item->>'alternative' AS alternative,
    custom.parse_iso_date(item->>'first_filing_date') AS first_filing_date,
    custom.parse_iso_date(item->>'last_filing_date') AS last_filing_date,
    item->>'first_accession_number' AS first_accession_number,
    item->>'last_accession_number' AS last_accession_number,
    (item->>'report_count')::INT AS report_count,
    obtained_date
FROM {{ schema }}.raw_sec_financial
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sec_financial->'missing', '[]'::jsonb)) AS item
