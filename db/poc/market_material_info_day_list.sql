-- market_material_info_day_list
-- 對應 endpoint: GET /api/market-material-information/coverage 的 snapshots[]（已收錄的快照清單）
-- 主鍵：(market, spoke_date, snapshot_no)
-- 設計理念（rule 2 / 15）：DAG 根節點。TWSE／TPEx OpenAPI 只給前一日，歷史只存在每日收錄的目錄裡，
--   所以母體是「實際收錄到的快照」，不是日期產生器。起點就是開始累積的那天。
-- 設計理念（rule 13）：漏抓的日子不會出現在這裡，也就不會變成「沒有公告」的空列；
--   缺口用 coverage 的 missed_dates，或用連續日期減去本表（db/poc/README.md 有 SQL）查。
-- snapshot_no：同一天再次收錄、而且出現新公告時才會有第 2 份；舊的列不動，新公告以新的一列入庫。
SELECT
    jsonb_array_elements(snapshots)->>'market' AS market,
    custom.parse_iso_date(jsonb_array_elements(snapshots)->>'spoke_date') AS spoke_date,
    (jsonb_array_elements(snapshots)->>'snapshot_no')::INT AS snapshot_no
FROM (
    SELECT custom.http_get_content('http://host.docker.internal:5002/api/market-material-information/coverage')::jsonb->'snapshots' AS snapshots
) AS coverage
