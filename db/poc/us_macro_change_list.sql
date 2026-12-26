-- us_macro_change_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 factory_registry_snapshot_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/us-macro/changes
--   聯準會理事會 H.15（美國 2／10／30 年期公債殖利率）與 EIA（WTI 現貨價）。查這個 view 會讓 API 檢查上游
--   （每天最多一次），有新值或修訂就多一列。
--
-- 設計理念（rule 11）：上游一個檔案就是全部歷史，所以母體是「序列 × 取得日的異動」，不是「序列 × 交易日」。
--   第一次取得日的那一列帶全部歷史，之後每列只有當天新增或修訂的日子，已入庫的列不必重打。
-- 邊界（rule 13）：母體就是已保存的異動；第一次取得以前的版本上游不提供，不產生列。
SELECT
    c->>'series_id' AS series_id,
    custom.parse_iso_date(c->>'obtained_date') AS obtained_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/us-macro/changes')::jsonb->'changes'
    ) AS c
) AS changes
