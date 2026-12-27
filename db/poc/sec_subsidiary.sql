-- sec_subsidiary
-- 上游：raw_sec_subsidiary
-- 欄位 align SecSubsidiary（items[].items[] 攤平，Exhibit 21 的每家公司一列）
-- 主鍵：(cik, accession_number, subsidiary_number)
-- 名稱與註冊地照原文；country 由註冊地對照，認不出是 NULL。台灣據點：country = 'Taiwan'。
--   申報人把中國寫成 Republic of China 時會被歸為台灣，看 place_text。
-- 沒有列不代表沒有子公司：先看 sec_subsidiary_exhibit 的 status 與 partial_list。
-- PIT：available_date 是申報公開的台北日期（同 sec_filing）。名單是會計年度結束時的狀態，兩次年報之間的變動看不到。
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
    (subsidiary->>'number')::INT AS subsidiary_number,
    subsidiary->>'name' AS subsidiary_name,
    subsidiary->>'country' AS country,
    subsidiary->>'place' AS place,
    subsidiary->>'place_text' AS place_text,
    subsidiary->>'document' AS document,
    obtained_date
FROM {{ schema }}.raw_sec_subsidiary
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sec_subsidiary->'items', '[]'::jsonb)) AS item
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(item->'items', '[]'::jsonb)) AS subsidiary
