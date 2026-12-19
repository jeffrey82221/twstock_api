-- financial_quarter_yfinance_list
-- 上游：company_basic_info_list
-- 用途：yfinance 季財報（含 TTM）的 as_of 母體，每 (stk_code, quater) 一列；`quater` 是 **as_of 取樣日**
--   （raw 以它當 as_of；欄位名沿用既有 seed，rule 18：改名會讓 pop 表重建）。
--
-- 設計（verify_questions I016 方案 A，使用者 2026-12-01 選 A＋B）：
--   Yahoo 的 Ticker.quarterly_financials 只保留最近約 5 季（滾動視窗）。舊版以「年表回應的 ttm_quarters 季末日」
--   當 as_of：季末日當天該季尚未公告、往前的季又已滾出 Yahoo 窗口，1,331 列 TTM 全部 NULL 並凍結。
--   改成「最近已過的公告期限」：期限當天要的 4 季（該季與前 3 季）都還在 Yahoo 窗口內，爬到的就是當時 PIT 正確的快照，
--   之後凍結也沒關係。隨時間往前滾動：每過一個期限就多一列，已爬過的舊列留在 pop。
-- 期限（與 app/service.py `_yf_expected_quarter`、`app/pit.py` financial=True 的安全界一致）：
--   Q1 5/15、Q2 8/31、Q3 11/14、Q4 隔年 3/31。上市金控 Q1／Q3 是 60 天（5/30、11/29；I019，I045 起 yfinance
--   路徑也套用）：代號清單與 app/pit.py FINANCIAL_HOLDING_CODES 相同（tests/sql/test_pit_holding_codes_in_sync.py 檢查）。
--   I045 以前金控也用 45 天，2882 as_of 11-14 看到 11-29 才到期的 Q3（PIT 稽核 K1）。
-- 邊界（rule 13）：期限 ≤ CURRENT_DATE 且 > CURRENT_DATE − 150 天 → 最多最近 2 個期限（相鄰兩個期限間隔加總至少 153 天）。
--   更早的期限要的季度已滾出 Yahoo 窗口，產生了也只會得到 found=false（I016 方案 B）。
-- 上線後要在期限過後 2 個期限內爬到（cron 或手動），否則該期限滾出母體、永遠不會被爬。
SELECT
    b.stk_code,
    d.deadline AS quater
FROM {{ schema }}.company_basic_info_list AS b
CROSS JOIN LATERAL (
    SELECT CASE EXTRACT(MONTH FROM q)::INT
               WHEN 3 THEN q + h.q1_q3_days                                              -- 05-15（金控 05-30）
               WHEN 6 THEN (q + INTERVAL '62 days')::DATE                                -- 08-31
               WHEN 9 THEN q + h.q1_q3_days                                              -- 11-14（金控 11-29）
               ELSE make_date(EXTRACT(YEAR FROM q)::INT + 1, 3, 31)                      -- 隔年 03-31
           END AS deadline
    FROM (
        SELECT (generate_series(
                    date_trunc('quarter', CURRENT_DATE - INTERVAL '15 months'),
                    date_trunc('quarter', CURRENT_DATE),
                    INTERVAL '3 months'
                ) + INTERVAL '3 months' - INTERVAL '1 day')::DATE AS q
    ) AS quarters
    CROSS JOIN (
        SELECT CASE WHEN b.stk_code IN ('2880', '2881', '2882', '2883', '2884', '2885', '2886', '2887', '2888',
                                        '2889', '2890', '2891', '2892', '5880')
                    THEN 60 ELSE 45 END AS q1_q3_days
    ) AS h
) AS d
WHERE d.deadline <= CURRENT_DATE
  AND d.deadline > CURRENT_DATE - 150
