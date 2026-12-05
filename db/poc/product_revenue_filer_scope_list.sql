-- product_revenue_filer_scope_list
-- 用途：MOPS 各項產品業務營收「歷史掃描範圍」的定義層（時間邊界 + 市場列表）。
--
-- 設計理念（rule 13 + rule 15 子則）：
--   product_revenue 資料很大（每月 × 每市場 × 每公司），PoC 階段預設只掃「近 5 年」，
--   避免第一次載入就吃掉幾百次 MOPS 呼叫。若未來要做完整歷史 (~2006 起)，只需
--   把這裡的 `INTERVAL '5 years'` 改為 `INTERVAL '20 years'`（或直接改為某個常數起始日）。
--
-- 產出：(ym TEXT 民國年月 5 碼, market TEXT sii|otc)
--   ym 已避免民國年 0 前的邊界；MOPS ajax_t05st08_all 最早 2006-01 前後可用。
--
-- 終點（rule 13，I038）：只到「申報期限已過」的最近一個月。產品營收與月營收同為次月 10 日申報
--   （custom.revenue_available_date = 月底 + 10 天）；MOPS ajax_t05st08_all 在期限前依申報進度即時回傳，
--   清單會隨時間變長（2026-12-05 打 11511 上市只有 13 家，11510 有 143 家），未來月份回空清單。
--   raw_product_revenue_filers 每列只打一次 API 並凍結，期限前抓到的部分清單會讓晚申報的公司永遠缺。
--   date_trunc('month', CURRENT_DATE - 10) - 1 個月 ⇔ revenue_available_date(月) < CURRENT_DATE
--   （12-05 → 10 月；12-10 → 10 月；12-11 → 11 月）。邊界寫在產生器裡，不用 WHERE；
--   CURRENT_DATE 是 DB 的 UTC 日期，比台北日期晚 0–8 小時，方向保守。
--
-- 註：本檔為純上游 seed（rule 8：不引用其他 poc 表，只靠日期產生器；原名 product_revenue_filer_scope，
--   已依 rule 8 改名為 _list），不呼叫 HTTP；下游的 raw_product_revenue_filers 才對每一列打 API。
SELECT
    LPAD((EXTRACT(YEAR FROM month_date)::INT - 1911)::TEXT, 3, '0')
        || LPAD(EXTRACT(MONTH FROM month_date)::INT::TEXT, 2, '0') AS ym,
    market
FROM (
    SELECT generate_series(
        make_date(EXTRACT(YEAR FROM (CURRENT_DATE - INTERVAL '5 years'))::INT,
                  EXTRACT(MONTH FROM (CURRENT_DATE - INTERVAL '5 years'))::INT,
                  1),
        (date_trunc('month', CURRENT_DATE - 10) - INTERVAL '1 month')::DATE,
        INTERVAL '1 month'
    )::DATE AS month_date
) months
CROSS JOIN (VALUES ('sii'), ('otc')) AS m(market)
