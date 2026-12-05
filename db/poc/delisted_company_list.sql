-- delisted_company_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 listed_company_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/companies/delisted
--   TWSE 終止上市（OpenAPI suspendListingCsvAndHtml，2001 起）＋ TPEx 終止上櫃（company/deListed，1992 起），
--   只列不在現行上市櫃清單的代號；先上櫃、轉上市、再終止上市的公司取最後一段市場別與終止日。
--
-- 用途（verify_questions I034 方案 A，存活者偏差）：各月取樣 seed（company_valuation、ohlcv、institutional、
--   sbl_history、foreign_ownership）以「2017-05 ≤ 取樣日 < 終止日」為已下市公司產生列，讓歷史橫斷面看得到
--   之後下市的公司。起點 2017-05 是使用者決定的補爬範圍（與 pit_audit.py K4 的期間一致）。
--
-- 限制：上游沒有上市日與產業別，所以月取樣從 2017-05 起；上市日晚於 2017-05 的公司，上市前的列會回
--   found=false（I034 有量測）。MOPS 系列（月營收彙總、季報、財務分析、基本資料）上游已移除下市公司，
--   不為它們產生列。
-- 設計理念（rule 6 / 7）：stk_code 唯一（endpoint 已依代號合併）；與 company_basic_info_list 不重疊
--   （endpoint 排除現行上市櫃代號）。
SELECT
    c->>'stk_code' AS stk_code,
    c->>'company_name' AS company_name,
    c->>'market' AS market,
    custom.parse_iso_date(c->>'delisting_date') AS delisting_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/companies/delisted')::jsonb->'companies'
    ) AS c
) AS delisted
