-- raw_finmind_news_daily
-- 上游：finmind_news_daily_list（每 (stk_code, news_date) 一列；I018）
-- 對應 endpoint: GET /api/company/{stock_id}/news/finmind?as_of={news_date}（只查那一天；adapter 依 link 去重）
-- 設計理念（rule 1 / 3）：URL 只用 custom.date_to_iso；http 走 custom.http_get_content。
-- 設計理念（rule 9）：一個 (stk_code, news_date) 一個 payload。
SELECT
    stk_code,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/company/' || stk_code
            || '/news/finmind?as_of=' || custom.date_to_iso(news_date)::TEXT)::TEXT
    ) AS finmind_news,
    news_date AS as_of
FROM {{ schema }}.finmind_news_daily_list
