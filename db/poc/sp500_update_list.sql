-- sp500_update_list
-- 上游：無（DAG 根節點 seed，rule 2 例外，同 us_history_update_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/us-history/updates
-- 設計理念（rule 11 / 15）：母體是「成分股清單有新內容的取得日」。每一列都是 1996 年起的完整清單，查詢只用 obtained_date 最大的一列。
SELECT
    custom.parse_iso_date(u->>'obtained_date') AS obtained_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/us-history/updates')::jsonb->'sp500_updates'
    ) AS u
) AS updates
