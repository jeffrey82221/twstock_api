-- raw_us_macro
-- 上游：us_macro_change_list（每個序列在每個取得日一列）
-- 對應 endpoint: GET /api/us-macro/changes/{series_id}?obtained_date={obtained_date}
-- 只讀 API 已保存的異動，不打上游；NULL 代表 API 失敗或本機沒有這份異動。
SELECT
    series_id,
    obtained_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/us-macro/changes/' || series_id
            || '?obtained_date=' || custom.date_to_iso(obtained_date)::TEXT)::TEXT
    ) AS us_macro
FROM {{ schema }}.us_macro_change_list
