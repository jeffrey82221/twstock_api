-- us_stock_update_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 sec_update_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/us-stock/updates
--   只讀本機已下載的股價，不打上游；先執行 `python tools/us_price_update.py download`，再 insert 這張表。
--
-- 設計理念（rule 11 / 15）：母體是「代號 × 取得新內容的日子」。第一次取得日帶全部歷史，之後每列只有新的交易日與更正，已入庫的列不必重打。
-- 邊界（rule 13）：app/sec_companies.csv 的公司加 14 檔 ETF 裡已下載的代號；沒下載的不產生列。
-- 使用限制：Yahoo 的 robots.txt 禁止自動擷取，資料只供本機自己的研究，不得散布。
SELECT
    u->>'symbol' AS symbol,
    custom.parse_iso_date(u->>'obtained_date') AS obtained_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/us-stock/updates')::jsonb->'updates'
    ) AS u
) AS updates
