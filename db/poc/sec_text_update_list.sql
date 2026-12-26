-- sec_text_update_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 sec_update_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/sec/text-updates
--   只讀本機已讀過的申報內容，不打上游；先執行 `python tools/sec_update.py aliases`、`mentions`、`agreements`，再 insert 這張表。
--
-- 設計理念（rule 11）：母體是「公司 × 讀出新內容的日子」。第一次那一列帶全部歷史，之後每列只有新的申報或新找到的句子。
-- 邊界（rule 13）：app/sec_companies.csv 的公司；還沒搜尋的公司不產生列（API 的 not_searched 列出它們）。
SELECT
    (u->>'cik')::INT AS cik,
    custom.parse_iso_date(u->>'obtained_date') AS obtained_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/sec/text-updates')::jsonb->'updates'
    ) AS u
) AS updates
