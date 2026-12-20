-- taifex_derivatives_day_list
-- 新增 endpoint 覆蓋：GET /api/market-derivatives-summary（TAIFEX 臺股期貨 TX / 臺指選擇權 TXO / 三大法人）
-- 上游 SQL：無（最上層 `_list`，純日期產生器；市場層級資料，沒有 stock_id 維度，不依賴 company_basic_info_list）
--
-- 設計理念（rule 11 / 15）：PCR、期貨未平倉是「逐交易日」的擇時訊號，月取樣（market_valuation_date_list 的
--   每月 5 日）做不了；每個交易日都是一個事件，格點 = 週一到週五。backend 按「資料集 × 月」抓 TAIFEX 並快取，
--   同一個月的 ~21 列只打上游 5 次（期貨、選擇權、Put/Call、三大法人期貨、三大法人選擇權），所以逐日不浪費 API。
-- 設計理念（rule 14）：日粒度，獨立一張 `_list`。
-- 邊界（rule 13）：起點 1998-07-21（TX 第一個交易日，app/taifex_source.FUTURES_MIN_DATE），到昨天
--   （CURRENT_DATE − 1）：當天的 Put/Call 比、三大法人下午才公布，insert 當下凍結會是半天（I021 同型）。
--   週末用 `WHERE ISODOW < 6` 排除（與 ohlcv_current_day_list 相同寫法；generate_series 無法直接只產生平日）。
--   國定假日仍會產生一列：raw 以 `max_lookback_days=0` 呼叫，非交易日回 404（http_cache 快取 4xx，不重打），
--   raw 為 NULL、正規化列全欄 NULL，不會把前一交易日的資料重複算成另一天（uniqueness）。
-- 時效（重要）：TAIFEX 三大法人只提供「交易日前三年」，窗口每天往後移；早於窗口的列 institutional 欄位為 NULL。
--   窗口內的列要在掉出窗口前爬進 pop，之後 pop 是唯一免費副本（README §8 補爬時由近往遠排序）。
SELECT
    d::DATE AS trade_date
FROM generate_series(
    DATE '1998-07-21',
    CURRENT_DATE - 1,
    INTERVAL '1 day'
) AS d
WHERE EXTRACT(ISODOW FROM d) < 6
