-- sp500_company_version_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 sec_update_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/sec/index-companies
-- 設計理念（rule 11 / 15）：母體是「對照表的版本」，只有目前這一版，內容改了版本就不同。對照表的起迄日與 cik 有合理的空值，
--   seed 的每一欄都是主鍵、不可為空，所以內容放在下游的 sp500_company。
SELECT
    custom.http_get_content('http://host.docker.internal:5002/api/sec/index-companies')::jsonb->>'version' AS version
