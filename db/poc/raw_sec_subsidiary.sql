-- raw_sec_subsidiary
-- 上游：sec_annual_update_list（每家公司在每個取得日一列）
-- 對應 endpoint: GET /api/sec/annual-updates/{cik}/subsidiaries?obtained_date={obtained_date}
-- 只讀 API 已讀出的內容，不打上游；NULL 代表 API 失敗或本機沒有這次更新。
SELECT
    cik,
    obtained_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/sec/annual-updates/' || cik::TEXT
            || '/subsidiaries?obtained_date=' || custom.date_to_iso(obtained_date)::TEXT)::TEXT
    ) AS sec_subsidiary
FROM {{ schema }}.sec_annual_update_list
