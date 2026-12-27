-- finnhub_news_day
-- 上游：raw_finnhub_news
-- 欄位 align FinnhubNewsDay（days[] 攤平，每家公司的每個上游日期、每次取得一列）
-- 主鍵：(symbol, news_day, obtained_date)；同一天取 obtained_date 最大的一列。
-- 用途：判斷「那天沒有新聞」能不能相信。沒有列 = 還沒下載；is_capped = 那天超過上游單次 250 則的上限，complete_from 以前的新聞拿不到；
--   is_settled = false = 太早下載，晚收錄的新聞可能還沒進來。
-- news_day 是 Finnhub 時鐘的日期（查詢用），不是台灣日期，也不是發布日；台灣的一天跨兩個 news_day。
SELECT
    symbol,
    custom.parse_iso_date(day->>'news_day') AS news_day,
    (day->>'article_count')::INT AS article_count,
    (day->>'is_capped')::BOOLEAN AS is_capped,
    custom.parse_iso_date(day->>'complete_from') + make_time(
        substring(day->>'complete_from' FROM 12 FOR 2)::INT,
        substring(day->>'complete_from' FROM 15 FOR 2)::INT,
        substring(day->>'complete_from' FROM 18 FOR 2)::INT
    ) AS complete_from,
    (day->>'is_settled')::BOOLEAN AS is_settled,
    (day->>'not_returned_count')::INT AS not_returned_count,
    obtained_date
FROM {{ schema }}.raw_finnhub_news
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(finnhub_news->'days', '[]'::jsonb)) AS day
