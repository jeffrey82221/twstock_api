-- sec_tw_mention
-- 上游：raw_sec_tw_mention
-- 欄位 align SecTwMention（items[] 攤平，每家台灣公司在每份文件的每個句子一列）
-- 主鍵：(cik, accession_number, document, stock_id, evidence_number)
-- **提到不等於供應關係**：relation 只在 app/sec_relations.py 的規則成立時有值（relation_rule 是哪一條），NULL 是未分類。
--   relation 是台灣公司對「申報公司」的角色：supplier 供應商、customer 客戶、competitor 競爭者、joint_venture 合資。
-- 每份文件每家公司保留的句子有上限，完整數量看 sentence_count、mention_count。
-- PIT：available_date 是申報公開的台北日期（同 sec_filing）；句子描述的事實多半發生在更早。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    cik,
    item->>'stock_id' AS stock_id,
    item->>'company_name' AS company_name,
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
    item->>'document' AS document,
    item->>'document_type' AS document_type,
    (item->>'evidence_number')::INT AS evidence_number,
    item->>'relation' AS relation,
    item->>'relation_rule' AS relation_rule,
    item->>'evidence' AS evidence,
    item->>'alias' AS alias,
    item->>'alias_kind' AS alias_kind,
    item->>'matched_text' AS matched_text,
    item->>'section' AS section,
    (item->>'paragraph_number')::INT AS paragraph_number,
    (item->>'paragraph_count')::INT AS paragraph_count,
    (item->>'mention_count')::INT AS mention_count,
    (item->>'sentence_count')::INT AS sentence_count,
    item->>'url' AS url,
    obtained_date
FROM {{ schema }}.raw_sec_tw_mention
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sec_tw_mention->'items', '[]'::jsonb)) AS item
