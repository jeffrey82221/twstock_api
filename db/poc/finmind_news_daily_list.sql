-- finmind_news_daily_list
-- 上游：company_basic_info_list
-- 用途：FinMind 新聞的「逐日」母體，每 (stk_code, news_date) 一列（verify_questions I018，使用者 2026-12-01 選
--   「去重＋逐日取樣」）。finmind_news_monthly_list 每月只取 5 日一天，做不了「重大新聞後的股價反應」這類事件研究。
-- 設計理念（rule 14 · 時間維度）：日粒度另開一張 _list，不改月表（月表的 key 名稱 month_start_date、
--   既有 95 列與 Q036／Q061 的斷言都建立在月取樣上）。
-- 邊界（rule 13）：GREATEST(上市日, 2021-02-01)（I086：FinMind 更早沒有收錄，空的一天會被當成「沒有新聞」；app/finmind_news_source.MIN_DATE）
--   到「昨天」（CURRENT_DATE − 1）。不含今天：當天的新聞還沒收完，insert 當下就會凍結成半天（I021 同型）。
--   週末也產生（新聞週末照常發布）。
-- 成本：每列一次 FinMind（免費層 300 req/hr，與 FinMind 系 seed 共用額度；README §8.3 規則 6）。
--   母體約 2,000 檔 × 2,100 天，只適合依題目指定股票與窗口補爬，不要整表排程。
SELECT
    stk_code,
    d::DATE AS news_date
FROM {{ schema }}.company_basic_info_list
CROSS JOIN generate_series(
    GREATEST(listing_date, DATE '2021-02-01'),
    CURRENT_DATE - 1,
    INTERVAL '1 day'
) AS d
WHERE listing_date IS NOT NULL
