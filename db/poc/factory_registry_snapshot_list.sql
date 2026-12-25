-- factory_registry_snapshot_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 listed_company_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/factory-registry/snapshots
--   經濟部登記工廠名錄（data.gov.tw/dataset/6569）只有現況、原地覆蓋；API 每次取得新版本就存一份快照。
--   查這個 view 會讓 API 檢查上游（每天最多一次），有新版本就多一列。
--
-- 設計理念（rule 11）：一份快照 = 全市場一次請求，所以母體是「快照」，不是「公司 × 月」。
-- 邊界（rule 13）：母體就是已取得的快照；更早的版本上游不提供，不產生列，也不用後來的名錄回填。
-- PIT：available_date = 取得日（台北），決策查詢取 available_date <= T 的最新一份。
SELECT
    custom.parse_iso_date(s->>'available_date') AS available_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/factory-registry/snapshots')::jsonb->'snapshots'
    ) AS s
) AS snapshots
