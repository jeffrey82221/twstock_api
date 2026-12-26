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
--   週末用 `WHERE ISODOW < 6` 排除（與 ohlcv_current_day_list 相同寫法；generate_series 無法直接只產生平日），
--   但週末交易日要留下（verify_questions I053）：1998 ～ 2000 年隔週六交易（62 天）、2006 ～ 2018 年補行上班日
--   週六交易（23 天，最後一次 2018-12-22；2019 年起補行上班日不交易），共 85 天，清單取自 TAIFEX futDataDown
--   月檔（2026-12-21）。清單是常數，不違反 rule 1／3；寫在產生器裡而不是多產生全部週末再過濾（rule 13）。
--   國定假日仍會產生一列：raw 以 `max_lookback_days=0` 呼叫，非交易日回 404（http_cache 快取 4xx，不重打），
--   raw 為 NULL、正規化列全欄 NULL，不會把前一交易日的資料重複算成另一天（uniqueness）。
-- 三大法人從 2018-06-05 起（FinMind 的第一天，不會移動）；更早的列 institutional 欄位為 NULL。
-- 不排程（pipeline.MANUAL_SEEDS，使用者 2026-12-26 決定）：缺的日子用 crawl_insert_filtered 補，由 FinMind 提供。
SELECT
    d::DATE AS trade_date
FROM generate_series(
    DATE '1998-07-21',
    CURRENT_DATE - 1,
    INTERVAL '1 day'
) AS d
WHERE EXTRACT(ISODOW FROM d) < 6
   OR d::DATE IN (
        DATE '1998-08-01', DATE '1998-08-15', DATE '1998-08-29', DATE '1998-09-05', DATE '1998-09-19', DATE '1998-10-03',
        DATE '1998-10-17', DATE '1998-10-31', DATE '1998-11-07', DATE '1998-11-21', DATE '1998-12-19', DATE '1999-01-16',
        DATE '1999-01-30', DATE '1999-02-06', DATE '1999-02-20', DATE '1999-03-06', DATE '1999-03-20', DATE '1999-04-03',
        DATE '1999-04-17', DATE '1999-05-15', DATE '1999-05-29', DATE '1999-06-05', DATE '1999-07-03', DATE '1999-07-17',
        DATE '1999-07-31', DATE '1999-08-07', DATE '1999-08-21', DATE '1999-09-04', DATE '1999-09-18', DATE '1999-10-02',
        DATE '1999-10-16', DATE '1999-10-30', DATE '1999-11-06', DATE '1999-11-20', DATE '1999-12-04', DATE '1999-12-18',
        DATE '2000-01-15', DATE '2000-01-29', DATE '2000-02-19', DATE '2000-03-04', DATE '2000-04-01', DATE '2000-04-08',
        DATE '2000-04-15', DATE '2000-04-29', DATE '2000-05-06', DATE '2000-05-20', DATE '2000-06-03', DATE '2000-06-17',
        DATE '2000-07-15', DATE '2000-07-29', DATE '2000-08-05', DATE '2000-08-19', DATE '2000-09-02', DATE '2000-09-16',
        DATE '2000-09-30', DATE '2000-10-07', DATE '2000-10-21', DATE '2000-11-04', DATE '2000-11-18', DATE '2000-12-02',
        DATE '2000-12-16', DATE '2000-12-30', DATE '2006-10-14', DATE '2007-03-03', DATE '2007-04-14', DATE '2007-06-23',
        DATE '2007-09-29', DATE '2009-01-10', DATE '2009-01-17', DATE '2009-06-06', DATE '2010-02-06', DATE '2012-02-04',
        DATE '2012-03-03', DATE '2012-12-22', DATE '2013-02-23', DATE '2013-09-14', DATE '2014-12-27', DATE '2016-01-30',
        DATE '2016-06-04', DATE '2016-09-10', DATE '2017-02-18', DATE '2017-06-03', DATE '2017-09-30', DATE '2018-03-31',
        DATE '2018-12-22')
