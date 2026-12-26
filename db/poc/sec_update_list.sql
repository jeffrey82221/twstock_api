-- sec_update_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 us_macro_change_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/sec/updates
--   只讀本機已下載的 SEC EDGAR 資料，不打上游；先執行 `python tools/sec_update.py download`，再 insert 這張表。
--
-- 設計理念（rule 11）：上游一次回傳一家公司的全部歷史，所以母體是「公司 × 取得新內容的日子」，不是「公司 × 季」。
--   第一次取得日的那一列帶全部歷史，之後每列只有新申報帶來的內容，已入庫的列不必重打。
-- 邊界（rule 13）：公司清單 app/sec_companies.csv 裡已下載的公司；沒下載的公司不產生列。
SELECT
    (u->>'cik')::INT AS cik,
    custom.parse_iso_date(u->>'obtained_date') AS obtained_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/sec/updates')::jsonb->'updates'
    ) AS u
) AS updates
