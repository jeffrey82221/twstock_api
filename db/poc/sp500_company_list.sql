-- sp500_company_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 sec_update_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/sec/index-companies
--   內容是 app/sp500_ciks.csv，只讀本機，不打上游。CSV 改過要先刪掉舊列再補。
-- 主鍵：(symbol, cik, valid_from)。cik 為 NULL 是財報不在 SEC（basis = 'not_at_sec'）；valid_from 為 NULL 是 2019 年以前。
-- 某日 D 的成分股對應哪家公司：同一個 symbol，valid_from <= D（或 NULL）；數字要連改組前的公司（basis = 'predecessor'）一起取，
--   但只取期末在 valid_to 以前的：改組後它可能以子公司的身分繼續申報（Apache 到 2024 年，股數是 1,000 股）。
-- 設計理念（rule 13）：不做 WHERE。2019-01-01 以前退出指數的公司不在表內。
SELECT
    c->>'symbol' AS symbol,
    (c->>'cik')::INT AS cik,
    c->>'company' AS company,
    custom.parse_iso_date(c->>'valid_from') AS valid_from,
    custom.parse_iso_date(c->>'valid_to') AS valid_to,
    c->>'basis' AS basis,
    c->>'evidence' AS evidence,
    custom.parse_iso_date(c->>'first_filing_date') AS first_filing_date,
    custom.parse_iso_date(c->>'last_filing_date') AS last_filing_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/sec/index-companies')::jsonb->'items'
    ) AS c
) AS companies
