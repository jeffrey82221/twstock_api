-- comtrade_change_list
-- 上游：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL，同 us_macro_change_list）
-- 對應 endpoint：GET http://host.docker.internal:5002/api/comtrade/changes（UN Comtrade，只讀 API 主機上已保存的資料）
--
-- 設計理念（rule 11）：上游一次可以給 12 期、所有國家，所以母體是「頻率 × 期間 × 取得日」，不是「國家 × 品項 × 期間」。
--   第一次取得日的那一列帶該期全部數值，之後只有新申報與修訂；已入庫的列不必重打。
-- 邊界（rule 13）：母體就是已保存的異動。年資料從 1997（台灣第一年）、月資料從 2010-01（多數國家開始有月資料）起。
-- 不排程（pipeline.MANUAL_SEEDS）：先執行 tools/comtrade_fetch.py --download，再補這張 seed。
SELECT
    c->>'frequency' AS frequency,
    c->>'period' AS period,
    custom.parse_iso_date(c->>'obtained_date') AS obtained_date
FROM (
    SELECT jsonb_array_elements(
        custom.http_get_content('http://host.docker.internal:5002/api/comtrade/changes')::jsonb->'changes'
    ) AS c
) AS changes
