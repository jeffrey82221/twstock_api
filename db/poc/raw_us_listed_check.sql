-- raw_us_listed_check
-- 上游：us_listed_check_list（每個讀到清單的日子一列）
-- 對應 endpoint: GET /api/us-listed/checks/{obtained_date}
-- JSON：當天的統計，加 changes[]（和前一次相比的異動；第一天是整份清單，change_type = 'first'）。
-- 只讀 API 已保存的內容，不打上游；NULL 代表 API 失敗或本機沒有這一天。
SELECT
    obtained_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/us-listed/checks/' || custom.date_to_iso(obtained_date)::TEXT)::TEXT
    ) AS us_listed_check
FROM {{ schema }}.us_listed_check_list
