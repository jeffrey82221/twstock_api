-- us_listed_security
-- 上游：raw_us_listed_check
-- 每天的整份清單，一個代號一列（align UsListedItem）。主鍵：(obtained_date, ticker, cik)
-- 可用日 = obtained_date（讀到清單的台北日期）。代號會換公司用，所以鍵含 cik。
-- 不在某一天的清單，不等於已確認下市。security_kind 由代號推論，NULL 是看不出來。
-- 2027-01-02 那一列是舊格式，整份清單在 changes[]，所以用 COALESCE。
-- 效能：整包 JSON 每天只解開一次，每列只讀 item（rule 同 listed_company_factory）。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    obtained_date,
    item->>'ticker' AS ticker,
    (item->>'cik')::BIGINT AS cik,
    item->>'company_name' AS company_name,
    item->>'exchange' AS exchange,
    item->>'security_kind' AS security_kind,
    item->>'kind_basis' AS kind_basis
FROM {{ schema }}.raw_us_listed_check
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(us_listed_check->'securities', us_listed_check->'changes', '[]'::jsonb)) AS item
