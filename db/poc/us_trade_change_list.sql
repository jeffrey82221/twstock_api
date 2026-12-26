-- us_trade_change_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 us_macro_change_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/us-trade/changes
--   美國普查局國際貿易 API（HS4 × 台灣與全部國家合計）。查這個 view 會讓 API 檢查上游（每天一次小請求），
--   有新月份時在背景重讀最近六年；還沒讀完的部分下次查詢才會出現。
--
-- 設計理念（rule 11）：母體是「方向 × 資料月份 × 取得日的異動」。第一次取得日的列帶該月全部 HS4，
--   之後同一個月份只有被上游修正時才多一列，已入庫的列不必重打。
-- 邊界（rule 13）：母體就是已保存的異動（上游從 2010-01 開始）；第一次取得以前的版本上游不提供，不產生列。
SELECT
    c->>'flow' AS flow,
    custom.parse_iso_date(c->>'data_month') AS data_month,
    custom.parse_iso_date(c->>'obtained_date') AS obtained_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/us-trade/changes')::jsonb->'changes'
    ) AS c
) AS changes
