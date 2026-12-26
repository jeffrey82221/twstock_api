-- raw_sec_agreement
-- 上游：sec_text_update_list（每家公司在每個取得日一列）
-- 對應 endpoint: GET /api/sec/text-updates/{cik}/agreements?obtained_date={obtained_date}
-- 只讀 API 已讀出的內容，不打上游；NULL 代表 API 失敗或本機沒有這次更新，沒有新內容時 items 是空陣列。
SELECT
    cik,
    obtained_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/sec/text-updates/' || cik::TEXT
            || '/agreements?obtained_date=' || custom.date_to_iso(obtained_date)::TEXT)::TEXT
    ) AS sec_agreement
FROM {{ schema }}.sec_text_update_list
