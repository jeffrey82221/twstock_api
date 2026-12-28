-- ohlcv_monthly_list
-- 上游：company_basic_info_list
-- 用途：每檔個股 × 每月一列的「日 K 事件母體」（上市 + 上櫃合併，backend 依 market 內部分發）。
--       搭配 twstock_api `/api/ohlcv` endpoint (per-stock-per-month payload) 使用；下游
--       raw_ohlcv_monthly 對每 (stk_code, month_start_date) 打一次 HTTP 到 /api/ohlcv?from=月初&to=月底。
--
-- 設計理念（rule 20 · 資料源分流）：seed 層不做分流；分流已下沉到 backend `/api/ohlcv` 內部：
--   * 上市 + 2010-01-04 以後：走 TWSE STOCK_DAY (per-stock-per-month)
--   * 上市 + 2010-01-04 以前：走 TWSE MI_INDEX (per-day-market)（早期 STOCK_DAY 官方拒收）
--   * 上櫃：一律走 TPEx tradingStock (per-stock-per-month)
--
-- 設計理念（rule 15 · 母體大小）：seed 從 max(listing_date 所屬月, 2010-02-01) 起
--   generate_series 到上個月（I021：不含尚未結束的當月），月粒度。
--
-- 資料可得性與起點選擇（rule 13）：
--   * TWSE STOCK_DAY: hard block 「查詢日期小於 99 年 1 月 4 日 (2010-01-04)」
--   * TWSE MI_INDEX:  hard block 「查詢日期小於 93 年 2 月 11 日 (2004-02-11)」
--   * TPEx tradingStock / dailyQuotes: 無官方下限（endpoint 接受任何日期，該檔上櫃前回空表）
--   backend 對上市股 from < 2010-01-04 會強制改走 per_day_market（MI_INDEX 逐日全市場 payload），
--   每個月要打 ~20 次 MI_INDEX；起點刻意設在 2010-02-01（commit 614005c，原為 2004-02-01），
--   讓所有月份都走 STOCK_DAY 的 per_stock_month（一個月一次呼叫）。代價：2004-02 ~ 2010-01 的
--   日 K（含 2010-01 本身，因為 from=2010-01-01 < 2010-01-04 會觸發 MI_INDEX）不在母體內。
--   若要補齊，把下限改回 DATE '2004-02-01' 即可（backend 已支援）。
--
-- 設計理念（rule 3 / rule 16）：僅 IMMUTABLE building blocks；pg_ivm 相容。
-- 設計理念（rule 6）：(stk_code, month_start_date) 唯一。
-- 設計理念（rule 13）：不做業務過濾；2010-02-01 下限為「資料源可得性 / 呼叫成本」guard。
-- rule 13 例外：`listing_date IS NOT NULL` 為技術性 guard（GREATEST 會忽略 NULL，不加 guard 時
--   無掛牌日的公司會從 2010-02 起整段展開）。
SELECT
    stk_code,
    generate_series(
        GREATEST(
            make_date(EXTRACT(YEAR FROM listing_date)::INT, EXTRACT(MONTH FROM listing_date)::INT, 1),
            DATE '2010-02-01'
        ),
        -- 只產生已結束的月份（I021）：當月那一列 insert 當天就凍結、缺之後的交易日。
        -- 上限 CURRENT_DATE − 1 個月 → 最後一個月初就是上個月；當月改由 ohlcv_current_day_list 逐日處理。
        LEAST((CURRENT_DATE - INTERVAL '1 month')::DATE, (
            -- I062：這份母體只增不減，之後才下市的公司停在終止日前一天（LEAST 忽略 NULL：沒下市就是原本的上限）
            SELECT min(x.delisting_date) - 1
            FROM {{ schema }}.delisted_company_list x
            WHERE x.stk_code = b.stk_code AND x.delisting_date > b.listing_date
        )),
        INTERVAL '1 month'
    )::DATE AS month_start_date,
    listing_date
FROM {{ schema }}.company_basic_info_list b
WHERE listing_date IS NOT NULL

-- I034 方案 A：已下市公司（delisted_company_list），2017-05 起到終止日前；上市日不明（上游沒有），見該檔註解。
UNION ALL
SELECT
    d.stk_code,
    generate_series(
        DATE '2017-05-01',
        LEAST((CURRENT_DATE - INTERVAL '1 month')::DATE, d.delisting_date - 1),
        INTERVAL '1 month'
    )::DATE AS month_start_date,
    -- 上游沒有已下市公司的上市日；crawl_insert_filtered 要求 seed 每欄非 NULL，填補爬起點（不是真的上市日，下游沒有用它做邏輯）
    DATE '2017-05-01' AS listing_date
FROM {{ schema }}.delisted_company_list d
-- 技術性 guard（rule 6 / rule 13 例外）：company_basic_info_list 是凍結快照，資料庫建立後才下市的公司仍留在裡面，
-- 上面分支已用真正的上市日展開它。這裡若再產生一次，listing_date 不同 → 整列 EXCEPT 與主鍵都擋不住，
-- 同一 (stk_code, month_start_date) 會插兩次、下游日 K 重複。其他月取樣 seed 的兩個分支整列相同，不受影響。
WHERE NOT EXISTS (
    SELECT 1
    FROM {{ schema }}.company_basic_info_list b
    WHERE b.stk_code = d.stk_code
      AND b.listing_date IS NOT NULL
);
