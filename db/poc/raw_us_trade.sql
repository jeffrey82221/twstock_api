-- raw_us_trade
-- 上游：us_trade_change_list（每個方向、資料月份、取得日一列）
-- 對應 endpoint: GET /api/us-trade/changes/{flow}?data_month={data_month}&obtained_date={obtained_date}
-- 只讀 API 已保存的異動，不打上游，也不需要金鑰；NULL 代表 API 失敗或本機沒有這份異動。
SELECT
    flow,
    data_month,
    obtained_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/us-trade/changes/' || flow
            || '?data_month=' || custom.date_to_iso(data_month)::TEXT
            || '&obtained_date=' || custom.date_to_iso(obtained_date)::TEXT)::TEXT
    ) AS us_trade
FROM {{ schema }}.us_trade_change_list
