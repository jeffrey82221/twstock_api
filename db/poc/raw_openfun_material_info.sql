-- raw_openfun_material_info
-- 上游：openfun_material_info_day_list（每天一筆 spoke_date，含週末）
-- 對應 endpoint: GET /api/market-material-information/openfun?date={spoke_date}
-- 上游資料源：OpenFun 歐噴資料庫「公告快易查」歷史庫（CC-BY-4.0），原始來源 MOPS；需要 OPENFUN_TOKEN
-- 「沒有公告」與「上游失敗」分得開：沒有公告時 endpoint 回 200、items=[]；沒有 Token 或上游失敗回 503 → 本欄 NULL。
SELECT
    spoke_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/market-material-information/openfun?date=' || custom.date_to_iso(spoke_date)::TEXT)::TEXT
    ) AS material_info
FROM {{ schema }}.openfun_material_info_day_list
