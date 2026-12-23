-- market_material_info_day_list
-- 新增 endpoint 覆蓋：GET /api/market-material-information（MOPS 當日重大訊息 t05st02，全市場單日全文）
-- 上游 SQL：無（最上層 `_list`，純日期產生器；市場層級，不依賴 company_basic_info_list，已下市公司的公告也在內）
--
-- 設計理念（rule 11 / 15）：上游一次請求回傳全市場一天的全文，所以母體是「日」而不是「公司 × 日」：
--   約 1.2 萬天 = 1.2 萬次請求；公司 × 月要 50 萬次以上，而且會漏掉不在現行清單的下市公司。
-- 設計理念（rule 14）：日粒度，獨立一張 `_list`。
-- 邊界（rule 13）：起點 = app/mops_material_info_source.MIN_DATE（實測最早有公告的日子），到「昨天」（CURRENT_DATE − 1）。
--   不含今天：當天還會有新公告（常到 23 時以後），insert 當下凍結會少一段（I021 同型）。
--   週末與國定假日也產生：公司假日照常可以發布重大訊息（例：2024-11-16 週六 5 則、2024-11-17 週日 2 則）。
SELECT
    d::DATE AS spoke_date
FROM generate_series(
    DATE '1992-12-29',
    CURRENT_DATE - 1,
    INTERVAL '1 day'
) AS d
