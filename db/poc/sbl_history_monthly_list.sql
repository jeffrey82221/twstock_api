-- sbl_history_monthly_list
-- 新增 endpoint 覆蓋：GET /api/company/{stock_id}/sbl-history（TWSE SBL t13sa870 借券歷史還券明細）
-- 上游 SQL：company_basic_info_list
--
-- 設計理念（rule 11, 15 退化特例）：借券還券為事件性資料，但本服務並未提供「歷史全量」
--   endpoint（不同於 dividend/history）。backend 以 as_of 往前「一個 31 日視窗」尋找還券事件
--   （app/twse_sbl_source.py MAX_LOOKBACK_DAYS = WINDOW_DAYS = 31），故以「每月一次」as_of 取樣
--   可讓每次呼叫的 31 日視窗彼此首尾相接，覆蓋全部月份且每列只打一次上游。
--   （backend 舊版會以 31 日視窗一路回溯到 SBL_MIN_DATE，沒有還券事件的股票一列可打上百次。）
-- 邊界（rule 13）：起點 = GREATEST(「掛牌日之後的第一個 5 日」, 2005-02-05)。
--   * TWSE SBL t13sa870 實測 2330 最早可得完成還券資料為 2005-01-28（SBL_MIN_DATE）；其後第一個
--     5 日為 2005-02-05。舊版會產生 2005-01-05（早於 SBL_MIN_DATE，endpoint 直接回 400）。
--   * 起點取掛牌日「之後」的 5 日，不產生掛牌前的列。
-- 爬取效率：取樣日固定在每月 5 日，與其他新增的月度取樣 seed 同慣例（一致的排程可讀性）。
-- rule 13 例外：`listing_date IS NOT NULL` 為技術性 guard（GREATEST 會忽略 NULL）。
SELECT
    stk_code,
    generate_series(
        GREATEST(
            DATE '2005-02-05',
            make_date(EXTRACT(YEAR FROM listing_date)::INT, EXTRACT(MONTH FROM listing_date)::INT, 5)
                + CASE WHEN EXTRACT(DAY FROM listing_date) > 5 THEN INTERVAL '1 month' ELSE INTERVAL '0 month' END
        ),
        LEAST(CURRENT_DATE, (
            -- I062：這份母體只增不減，之後才下市的公司停在終止日前一天（LEAST 忽略 NULL：沒下市就是原本的上限）
            SELECT min(x.delisting_date) - 1
            FROM {{ schema }}.delisted_company_list x
            WHERE x.stk_code = b.stk_code AND x.delisting_date > b.listing_date
        )),
        INTERVAL '1 month'
    )::DATE AS month_start_date
FROM {{ schema }}.company_basic_info_list b
WHERE listing_date IS NOT NULL

-- I034 方案 A：已下市公司（delisted_company_list），2017-05 起到終止日前；上市日不明（上游沒有），見該檔註解。
UNION ALL
SELECT
    stk_code,
    generate_series(DATE '2017-05-05', LEAST(CURRENT_DATE, delisting_date - 1), INTERVAL '1 month')::DATE AS month_start_date
FROM {{ schema }}.delisted_company_list

-- 最後一個月的 5 日格點最多只涵蓋到該日；補一個終止日前的最後取樣日，
-- 覆蓋最後格點之後、終止日前的還券事件（例：2325 終止日 2018-04-30，最後格點 04-05，補 04-29）。
-- sbl_history.sql 以「該取樣日之前最近的 5 日」為去重邊界，與最後格點不重疊；終止日前一天剛好是 5 日時格點已涵蓋，不補。
UNION ALL
SELECT
    stk_code,
    (delisting_date - 1)::DATE AS month_start_date
FROM {{ schema }}.delisted_company_list
WHERE delisting_date - 1 >= DATE '2017-05-05'
  AND delisting_date - 1 <= CURRENT_DATE
  AND EXTRACT(DAY FROM delisting_date - 1) <> 5
