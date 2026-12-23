-- raw_market_material_info
-- 上游：market_material_info_day_list（每份已收錄的快照一列）
-- 對應 endpoint: GET /api/market-material-information?market={market}&date={spoke_date}&snapshot_no={snapshot_no}
-- 上游資料源：TWSE OpenAPI t187ap04_L（sii）、TPEx OpenAPI mopsfin_t187ap04_O（otc），由 API 的收錄目錄提供，
--   入庫與重建都不會連到官方網站。
-- 本欄為 NULL 只代表讀取失敗（API 或收錄目錄有問題），不代表沒有公告；沒有收錄的日子不會有列。
SELECT
    market,
    spoke_date,
    snapshot_no,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/market-material-information?market=' || market ||
         '&date=' || custom.date_to_iso(spoke_date)::TEXT || '&snapshot_no=' || snapshot_no::TEXT)::TEXT
    ) AS material_info
FROM {{ schema }}.market_material_info_day_list
