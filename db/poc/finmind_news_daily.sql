-- finmind_news_daily
-- 上游：raw_finmind_news_daily（逐日新聞；I018）
-- 欄位同 finmind_news：每列 = 該日的一則新聞（adapter 已依 link 去重）。
-- 與 finmind_news（月取樣）的關係：月表的取樣日（每月 5 日）也會出現在本表，值相同；需要合併時以
--   (stk_code, as_of, link) 去重。
-- 設計理念（rule 16）：只用 CROSS JOIN LATERAL + COALESCE。
-- 設計理念（rule 13）：不做 WHERE；沒有新聞的日子（404 → NULL）攤平 0 列。
SELECT
    stk_code,
    as_of,  -- seed 日期（rule 7，I004）
    finmind_news->>'stock_id' AS stock_id,
    custom.parse_iso_date(finmind_news->>'data_date') AS data_date,
    custom.parse_iso_date(item->>'date') AS news_date,
    item->>'title' AS title,
    item->>'source' AS source,
    item->>'link' AS link
FROM {{ schema }}.raw_finmind_news_daily
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(finmind_news->'items', '[]'::jsonb)) AS item
