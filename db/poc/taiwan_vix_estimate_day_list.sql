-- taiwan_vix_estimate_day_list
-- 新增 endpoint 覆蓋：GET /api/taiwan-vix-estimate（臺指 VIX 試算值，非期交所官方 TAIWAN VIX）
-- 上游 SQL：taifex_derivatives_day_list（同一份交易日曆：平日加 85 個週六交易日，常數清單不重複寫）
-- 設計理念（rule 13）：起點 2001-12-24（TXO 上市，app/taiwan_vix_estimate.MIN_DATE）；終點沿用上游的昨天
--   （CURRENT_DATE − 1），所以不會在當天盤中取當天的值。
-- 獨立一張 _list 而不直接用上游（rule 20）：每列要讀 FinMind 逐履約價行情，補爬範圍與步調和期貨日表不同。
-- 不排程（pipeline.MANUAL_SEEDS）：需要的範圍用 crawl_insert_filtered 補；上游 seed 要先有那幾天。
SELECT
    trade_date
FROM {{ schema }}.taifex_derivatives_day_list
WHERE trade_date >= DATE '2001-12-24'
