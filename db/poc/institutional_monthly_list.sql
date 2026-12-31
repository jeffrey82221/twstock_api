-- institutional_monthly_list
-- 新增 endpoint 覆蓋：GET /api/institutional-net-buy-sell（三大法人買賣超日報；單股 x 單日）
-- 上游 SQL：company_basic_info_list
--
-- 設計理念（rule 11）：三大法人買賣超為交易日頻連續資料。此 endpoint 沒有回溯 fallback
--   （非交易日回 `row=null`），以「每月一次」as_of 取樣即足以做為 PoC 代表性採樣，
--   避免以日為單位密集抓取造成過大母體。
-- 邊界：資料起始日為民國 101/5/2 = 2012-05-02
--   （app/institutional_source.py INSTITUTIONAL_MIN_DATE）；上櫃 TPEx dailyTrade 從 2014-12-01 才有資料（TPEX_MIN_DATE，I084）。
-- 爬取效率：本 endpoint 無回溯 fallback（非交易日直接回 row=null），取樣日固定在每月 5 日
--   （而非 1 日）可避開元旦等長假，降低無效呼叫佔比。
-- rule 13 例外：`listing_date IS NOT NULL` 為技術性 guard（generate_series 起點不能是 NULL）。
SELECT
    stk_code,
    generate_series(
        make_date(
            EXTRACT(YEAR FROM GREATEST(listing_date, CASE WHEN market = '上櫃' THEN DATE '2014-12-01' ELSE DATE '2012-05-02' END))::INT,
            EXTRACT(MONTH FROM GREATEST(listing_date, CASE WHEN market = '上櫃' THEN DATE '2014-12-01' ELSE DATE '2012-05-02' END))::INT,
            5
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
