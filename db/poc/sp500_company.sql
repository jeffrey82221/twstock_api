-- sp500_company
-- 上游：raw_sp500_company
-- 欄位 align SecIndexCompany（S&P 500 成分股的代號在哪段期間對應哪家 SEC 申報公司）
-- 主鍵：(symbol, cik, valid_from, version)。平常只有一個版本；換版時先刪掉舊版本的 seed 再補新的。
-- cik 為 NULL 是財報不在 SEC（basis = 'not_at_sec'）；valid_from 為 NULL 是 2019 年以前；valid_to 為 NULL 是至今。
-- 某日 D 的成分股對應哪家公司：同一個 symbol，valid_from <= D（或 NULL）；數字要連改組前的公司（basis = 'predecessor'）一起取，
--   但只取期末在 valid_to 以前的：改組後它可能以子公司的身分繼續申報（Apache 到 2024 年，股數是 1,000 股）。
-- 設計理念（rule 13）：不做 WHERE。2019-01-01 以前退出指數的公司不在表內。設計理念（rule 16）：raw 為 NULL 時攤平 0 列。
SELECT
    item->>'symbol' AS symbol,
    (item->>'cik')::INT AS cik,
    item->>'company' AS company,
    custom.parse_iso_date(item->>'valid_from') AS valid_from,
    custom.parse_iso_date(item->>'valid_to') AS valid_to,
    item->>'basis' AS basis,
    item->>'evidence' AS evidence,
    version
FROM {{ schema }}.raw_sp500_company
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sp500_company->'items', '[]'::jsonb)) AS item
