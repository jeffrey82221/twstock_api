-- ohlcv_current_day_list
-- 上游：company_basic_info_list
-- 用途：當月「已結束的交易日」母體，每 (stk_code, trade_date) 一列（verify_questions I021）。
--   ohlcv_monthly_list 只產生已結束的月份；當月的日 K 由本表逐日補，每一列都是已收盤的日子，
--   insert 後凍結也不會缺資料（期間型 seed 的「抓的時候還沒結束」問題不存在）。
--
-- 設計理念（rule 14 · 時間維度）：日粒度與月粒度分開各一張 _list。
-- 設計理念（rule 20 · 不同更新節奏）：月表一個月補一次、本表每天補一次，分開 seed 才不會互相拖累。
-- 邊界（rule 13）：當月 1 號到昨天（CURRENT_DATE − 1）、週一到週五、掛牌日之後；每月 1 號本表為空
--   （上個月已由 ohlcv_monthly_list 涵蓋）。國定假日會產生一列，下游回空 rows（found=true、0 筆），不算失敗。
-- 成本：raw 打 /api/ohlcv?from=d&to=d（range ≤ 7 天 → per_day_market），backend 對同一天的全市場
--   payload（TWSE MI_INDEX／TPEx dailyQuotes）做磁碟快取，所有股票共用：每個交易日每個市場約 1 次上游呼叫。
-- 月份結束後，這些日子也會出現在 ohlcv_monthly_list → ohlcv_daily；兩張正規化表值相同，
--   需要「歷史＋當月」的查詢以 (stk_code, trade_date) 合併（見 ohlcv_daily_current 註解）。
SELECT
    b.stk_code,
    d::DATE AS trade_date
FROM {{ schema }}.company_basic_info_list AS b
CROSS JOIN generate_series(
    date_trunc('month', CURRENT_DATE)::DATE,
    CURRENT_DATE - 1,
    INTERVAL '1 day'
) AS d
WHERE EXTRACT(ISODOW FROM d) < 6
  AND b.listing_date IS NOT NULL
  AND b.listing_date <= d::DATE
