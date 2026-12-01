-- listed_company_list：全部上市、上櫃公司代號（DAG 根節點 seed，verify_questions I028）
-- 對應 endpoint: GET /api/companies/listed（TWSE OpenAPI t187ap03_L ＋ TPEx OpenAPI mopsfin_t187ap03_O）
-- 設計理念（rule 2）：只有 DAG 根節點的 _list 可以呼叫 http_get_content；本表與 chain_list 同為根節點。
-- 設計理念（rule 20）：上市櫃母體（OpenAPI）與產業鏈母體（ic.tpex.org.tw）是不同上游，各自一張 _list，
--   由 company_list 取聯集。
-- 邊界（rule 13）：母體就是 OpenAPI 的上市櫃公司，不多產生再 WHERE。endpoint 在任一市場公司數過少時回 503，
--   http_get_content 得到 NULL → 本 view 0 列，不會只有半個母體。
SELECT
    jsonb_array_elements(companies)->>'stk_code' AS stk_code,
    jsonb_array_elements(companies)->>'company_name' AS company_name
FROM (
    SELECT custom.http_get_content('http://host.docker.internal:5002/api/companies/listed')::jsonb->'companies' AS companies
) AS listed
