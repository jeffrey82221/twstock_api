-- raw_market_material_info
-- 上游：market_material_info_day_list（每天一筆 spoke_date，含週末）
-- 對應 endpoint: GET /api/market-material-information?date={spoke_date}
-- 上游資料源：MOPS ajax_t05st02（TYPEK=all）
-- 「沒有公告」與「上游失敗」分得開：沒有公告時 endpoint 回 200、found=false、items=[]；上游失敗回 502 → 本欄 NULL。
SELECT
    spoke_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/market-material-information?date=' || custom.date_to_iso(spoke_date)::TEXT)::TEXT
    ) AS material_info
FROM {{ schema }}.market_material_info_day_list
