-- raw_us_history_price
-- 上游：us_history_update_list（每家公司在每個取得日一列）
-- 對應 endpoint: GET /api/us-history/updates/{security_id}/prices?obtained_date={obtained_date}
-- 只讀 API 已建立的內容，不打上游；NULL 代表 API 失敗或本機沒有這次更新。
SELECT
    security_id,
    obtained_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/us-history/updates/' || security_id
            || '/prices?obtained_date=' || custom.date_to_iso(obtained_date)::TEXT)::TEXT
    ) AS us_history_price
FROM {{ schema }}.us_history_update_list
