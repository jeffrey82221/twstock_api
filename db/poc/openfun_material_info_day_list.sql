-- openfun_material_info_day_list
-- 新增 endpoint 覆蓋：GET /api/market-material-information/openfun（歐噴公告歷史庫，上市櫃單日重大訊息全文）
-- 上游 SQL：無（最上層 `_list`，純日期產生器）
--
-- 設計理念（rule 11 / 15）：上游一次請求回傳上市櫃一天的全文，母體是「日」：約 5,100 天 = 約 5,100 次請求（極忙的日子 2 次）。
-- 設計理念（rule 20）：與官方版（market_material_info_day_list，MOPS，間隔 ≥ 3 秒）分開，兩邊的進度與限流互不影響。
-- 邊界（rule 13）：起點 = app/openfun_announcements_source.MIN_DATE；到 3 天前（SETTLE_DAYS）為止，
--   因為歐噴的全文會比公告晚補，太早寫入會把「還沒有全文」凍結成永久缺漏（I021 同型）。
--   週末與國定假日也產生：假日照常可以發布重大訊息。
SELECT
    d::DATE AS spoke_date
FROM generate_series(
    DATE '2013-01-01',
    CURRENT_DATE - 3,
    INTERVAL '1 day'
) AS d
