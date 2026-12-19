-- financial_year_yfinance_list
-- 上游：company_basic_info_list
-- 用途：yfinance 版年度取樣（與 FinMind 版 financial_year_list 分流，rule 20）。`year_start_date` 是 **as_of 取樣日**
--   （raw 以它當 as_of；欄位名沿用既有 seed，rule 18）。
--
-- 設計（verify_questions I016 方案 A）：舊版取「今年 1/1」：那天往前在 Yahoo 窗口內只有 1 季，TTM 必為 NULL
--   （769 列全部 NULL 並凍結）。改成「最近已過的年報期限」（隔年 3/31）：當天要的 4 季就是上一個會計年度，
--   都還在 Yahoo 窗口內，TTM＝全年。
-- 邊界（rule 13）：期限 ≤ CURRENT_DATE 且 > CURRENT_DATE − 366 天 → 每家公司 1 列；每年 3/31 過後多一列新的，
--   已爬過的舊年度留在 pop。上市日（incorporation_date）之後才產生。
SELECT
    stk_code,
    -- 單一元素的 generate_series：上市（成立）年度晚於期限時為空；寫成 series 讓 LineageX 追得到 incorporation_date
    generate_series(
        GREATEST(deadline, custom.trunc_year(incorporation_date)),
        deadline,
        INTERVAL '1 year'
    )::DATE AS year_start_date
FROM (
    SELECT
        stk_code,
        incorporation_date,
        make_date(
            EXTRACT(YEAR FROM CURRENT_DATE)::INT
                - CASE WHEN CURRENT_DATE < make_date(EXTRACT(YEAR FROM CURRENT_DATE)::INT, 3, 31) THEN 1 ELSE 0 END,
            3, 31
        ) AS deadline
    FROM {{ schema }}.company_basic_info_list
    WHERE incorporation_date IS NOT NULL
) AS b
