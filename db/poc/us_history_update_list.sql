-- us_history_update_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 us_stock_update_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/us-history/updates
--   只讀本機已建立的資料，不打上游；先執行 `python tools/us_history_update.py build`，再 insert 這張表。
--
-- 設計理念（rule 11 / 15）：母體是「證券 × 取得新內容的日子」。第一次取得日帶全部歷史，之後每列只有新的交易日與更正。
-- 邊界（rule 13）：2018 年以後曾是 S&P 500 成分股的公司，加 us_stock_daily 的代號，含已下市的。
SELECT
    u->>'security_id' AS security_id,
    custom.parse_iso_date(u->>'obtained_date') AS obtained_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/us-history/updates')::jsonb->'updates'
    ) AS u
) AS updates
