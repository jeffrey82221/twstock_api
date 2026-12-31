-- raw_sp500
-- 上游：sp500_update_list
-- 對應 endpoint: GET /api/us-history/sp500/updates/{obtained_date}
-- 只讀 API 已建立的內容，不打上游；NULL 代表 API 失敗或本機沒有這次更新。
SELECT
    obtained_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/us-history/sp500/updates/' || custom.date_to_iso(obtained_date)::TEXT)::TEXT
    ) AS sp500
FROM {{ schema }}.sp500_update_list
