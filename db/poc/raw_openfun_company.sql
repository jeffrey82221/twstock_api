-- raw_openfun_company
-- 上游：openfun_company_list（每家公司一列）
-- 對應 endpoint: GET /api/company/{stk_code}/registration/versions
-- 上游資料源：OpenFun 歐噴資料庫「台灣公司資料」（CC-BY-4.0），原始來源經濟部公司登記；需要 OPENFUN_TOKEN
-- 「沒有登記」與「上游失敗」分得開：外國公司（-KY）與存託憑證回 200、found=false；沒有 Token 或上游失敗回 503 → 本欄 NULL。
-- 負責人、董監事、經理人的姓名在 API 解析時就捨棄，不會進資料庫。
SELECT
    stk_code,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/company/' || stk_code || '/registration/versions')::TEXT
    ) AS openfun_company
FROM {{ schema }}.openfun_company_list
