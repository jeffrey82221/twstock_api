-- sec_tw_alias_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/sec/tw-aliases（只讀本機，不打上游）
-- 主鍵：(stock_id, alias_kind, alias)
-- 用途：查 sec_tw_mention 用了哪些名稱、來源是什麼。沒有列出的公司等於沒有被搜尋，不是「沒有被提到」。
-- valid_from／valid_to：這個名稱指這家公司的申報日範圍（含）。只有先後指過兩家公司的名稱才有限制（例：Powerchip 是 5346 還是 6770），
--   其餘是 0001-01-01 到 9999-12-31。
-- PIT：名稱是現值，只從 obtained_date 起有效；不可用來推論公司當時叫什麼名字。
SELECT
    a->>'stock_id' AS stock_id,
    a->>'kind' AS alias_kind,
    a->>'alias' AS alias,
    a->>'company_name' AS company_name,
    a->>'source' AS source,
    coalesce(a->>'note', '') AS note,       -- seed 欄位不可為 NULL
    custom.parse_iso_date(coalesce(a->>'valid_from', '0001-01-01')) AS valid_from,
    custom.parse_iso_date(coalesce(a->>'valid_to', '9999-12-31')) AS valid_to,
    custom.parse_iso_date(body->>'obtained_date') AS obtained_date
FROM (
    SELECT custom.http_get_content('http://host.docker.internal:5002/api/sec/tw-aliases')::jsonb AS body
) AS answer
CROSS JOIN LATERAL jsonb_array_elements(body->'items') AS a
