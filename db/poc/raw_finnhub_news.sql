-- raw_finnhub_news
-- 上游：finnhub_news_update_list（每家公司、每個新聞月份、每個取得日一列）
-- 對應 endpoint: GET /api/us-news/finnhub/updates/{symbol}?news_month={news_month}&obtained_date={obtained_date}
-- 只讀 API 已下載的內容，不打上游；NULL 代表 API 失敗或本機沒有這次更新，沒有新聞時 items 是空陣列。
SELECT
    symbol,
    news_month,
    obtained_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/us-news/finnhub/updates/' || symbol
            || '?news_month=' || custom.date_to_iso(news_month)::TEXT
            || '&obtained_date=' || custom.date_to_iso(obtained_date)::TEXT)::TEXT
    ) AS finnhub_news
FROM {{ schema }}.finnhub_news_update_list
