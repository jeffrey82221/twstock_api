-- raw_us_stock_valuation
-- 上游：us_stock_update_list（每個代號在每個取得日一列）
-- 對應 endpoint: GET /api/us-stock/updates/{symbol}/valuation?obtained_date={obtained_date}
-- 只讀 API 已下載的內容，不打上游；NULL 代表 API 失敗或本機沒有這次更新，沒有新內容時 items 是空陣列。
SELECT
    symbol,
    obtained_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/us-stock/updates/' || symbol
            || '/valuation?obtained_date=' || custom.date_to_iso(obtained_date)::TEXT)::TEXT
    ) AS us_stock_valuation
FROM {{ schema }}.us_stock_update_list
