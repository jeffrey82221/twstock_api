-- finnhub_news_update_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 sec_update_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/us-news/finnhub/updates
--   只讀本機已下載的 Finnhub 新聞，不打上游；先執行 `python tools/finnhub_update.py download`，再 insert 這張表。
--
-- 設計理念（rule 11 / 15）：母體是「公司 × 新聞月份 × 取得新內容的日子」。第一次取得日帶整個月，之後每列只有新增或被改寫的新聞，
--   已入庫的列不必重打。一列一個月，是因為大型股一個月可能有數千則。
-- 邊界（rule 13）：公司清單 app/finnhub_companies.csv 裡已下載的公司與月份；沒下載的不產生列。上游只給約 1 年歷史。
-- 使用限制：Finnhub 條款限個人使用，不得散布資料與衍生結果；訂閱結束時用 `python tools/finnhub_update.py purge` 全部刪除。
SELECT
    u->>'symbol' AS symbol,
    custom.parse_iso_date(u->>'news_month') AS news_month,
    custom.parse_iso_date(u->>'obtained_date') AS obtained_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/us-news/finnhub/updates')::jsonb->'updates'
    ) AS u
) AS updates
