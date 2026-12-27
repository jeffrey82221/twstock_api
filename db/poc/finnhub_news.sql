-- finnhub_news
-- 上游：raw_finnhub_news
-- 欄位 align FinnhubNewsItem（items[] 攤平，每家公司的每則新聞、每個版本一列）
-- 主鍵：(symbol, article_id, obtained_date)。同一則新聞掛在多家公司時 article_id 相同，所以不是單獨的主鍵；跨公司計數用 DISTINCT article_id。
-- PIT：用 available_at（台北時間、不帶時區）與 available_date，不要用 finnhub_datetime：CNBC、Benzinga、SeekingAlpha 的
--   上游時間比實際發布早 4–5 小時，已在 published_at 修正（app/pit.py finnhub_published_at）。
--   被改寫的新聞是新的一列（change_type = 'revised'），從取得時間起算，原來的列保留。
--   is_backfilled = true 是事後補抓：看不到取得日以前被刪除或改寫的版本。
-- 相關性：mention 是公司名稱出現的位置（headline / summary / none）；none 多半只是同產業或大盤新聞。
-- 不完整的日子看 finnhub_news_day。設計理念（rule 13）：不做 WHERE；（rule 16）：CROSS JOIN LATERAL + COALESCE。
SELECT
    symbol,
    (item->>'article_id')::BIGINT AS article_id,
    item->>'change_type' AS change_type,
    item->>'headline' AS headline,
    item->>'summary' AS summary,
    item->>'medium' AS medium,
    item->>'url' AS url,
    item->>'mention' AS mention,
    custom.parse_iso_date(item->>'finnhub_datetime') + make_time(
        substring(item->>'finnhub_datetime' FROM 12 FOR 2)::INT,
        substring(item->>'finnhub_datetime' FROM 15 FOR 2)::INT,
        substring(item->>'finnhub_datetime' FROM 18 FOR 2)::INT
    ) AS finnhub_datetime,
    custom.parse_iso_date(item->>'published_at') + make_time(
        substring(item->>'published_at' FROM 12 FOR 2)::INT,
        substring(item->>'published_at' FROM 15 FOR 2)::INT,
        substring(item->>'published_at' FROM 18 FOR 2)::INT
    ) AS published_at,
    item->>'clock_basis' AS clock_basis,
    custom.parse_iso_date(item->>'available_at') + make_time(
        substring(item->>'available_at' FROM 12 FOR 2)::INT,
        substring(item->>'available_at' FROM 15 FOR 2)::INT,
        substring(item->>'available_at' FROM 18 FOR 2)::INT
    ) AS available_at,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    item->>'available_basis' AS available_basis,
    (item->>'is_backfilled')::BOOLEAN AS is_backfilled,
    custom.parse_iso_date(item->>'news_day') AS news_day,
    obtained_date
FROM {{ schema }}.raw_finnhub_news
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(finnhub_news->'items', '[]'::jsonb)) AS item
