-- raw_sp500_company
-- 上游：sp500_company_version_list
-- 對應 endpoint: GET /api/sec/index-companies?version={version}
-- 只讀 API 隨附的對照表（app/sp500_ciks.csv），不打上游；NULL 代表 API 失敗，或這個版本已經不是目前的版本。
SELECT
    version,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/sec/index-companies?version=' || version)::TEXT
    ) AS sp500_company
FROM {{ schema }}.sp500_company_version_list
