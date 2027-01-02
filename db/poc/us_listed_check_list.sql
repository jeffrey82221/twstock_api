-- us_listed_check_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 us_history_update_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/us-listed/checks
--   只讀本機已保存的快照，不打 SEC；先執行 `python tools/us_listed_update.py download`，再 insert 這張表。
--
-- 設計理念（rule 11）：一次請求涵蓋全市場，所以母體是「讀到清單的日子」，每天一列；內容沒變的日子也有一列，和漏掉的日子分得開。
-- 邊界（rule 13）：只有已取得的日子。SEC 不保留舊版本，漏掉的日子不產生列，也不用後來的清單回填。
SELECT
    custom.parse_iso_date(c->>'obtained_date') AS obtained_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/us-listed/checks')::jsonb->'checks'
    ) AS c
) AS checks
