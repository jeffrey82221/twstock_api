-- openfun_company_list
-- 上游：listed_company_list、delisted_company_list
-- 新增 endpoint 覆蓋：GET /api/company/{stock_id}/registration/versions（歐噴台灣公司資料，每家公司一列）
--
-- 設計理念（rule 11）：上游一次回傳一家公司 2013 年以來的全部版本，所以母體是「公司」，不是「公司 × 日期」。
--   版本帶有歐噴偵測到的時間，晚抓不會改變舊版本；要取得新的變更時，刪掉該公司的列再補（db/poc/README.md）。
-- 邊界（rule 13）：現在的上市櫃公司。已下市公司沒有官方的「代號 → 統一編號」對照，不在母體內（存活者偏誤）。
--   listed_company_list 只增不減，之後才下市的公司仍在裡面；endpoint 只接受今天的上市櫃公司（已下市回 404 → 永遠 NULL），
--   所以扣掉 delisted_company_list（I062）。下市前已載入的列留在 pop，歷史版本不受影響。
-- 不排程（pipeline.MANUAL_SEEDS）。
SELECT
    stk_code
FROM {{ schema }}.listed_company_list l
WHERE NOT EXISTS (SELECT 1 FROM {{ schema }}.delisted_company_list d WHERE d.stk_code = l.stk_code)
