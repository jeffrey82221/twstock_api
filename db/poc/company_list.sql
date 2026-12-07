-- 公司清單（跨產業鏈去重 ＋ 全部上市櫃公司）。
-- 上游：chain_info_list（rule 8 / rule 21：raw_chain_info 的 3 層 lateral 展開已物化成
--       pop.chain_info_list，本表只讀它，不再自己呼叫 /api/chain/*；rule 2：_list 不呼叫
--       http_get_content）。
--       listed_company_list（I028，2026-11-30）：只用產業鏈平台當母體時，上市 100、上櫃 31 家
--       （KY 股、創新板、汽車、生技等）永遠進不了管線；改成兩個母體的聯集。
-- 去重：以 stk_code 為唯一 key（rule 6 / rule 7）。同一公司在不同產業鏈的顯示名稱若不一致，
--       DISTINCT stk_code, company_name 會產生同 stk_code 兩列、讓下游 raw_* 重複發查，
--       因此用 GROUP BY stk_code。本表是 seed（pop 內為一般 table，hidden 內為一般 view），
--       不經 pg_ivm 展開，GROUP BY 不受 rule 16 限制。
-- 名稱：產業鏈有收錄時沿用產業鏈名稱（MIN），沒有才用 OpenAPI 簡稱。seed insert 是
--       `hidden EXCEPT pop`（整列比對），既有公司的名稱一變就會多插一列同代號的公司，所以不能改名。
-- rule 18：欄位與主鍵不變，只擴大母體 → 就地修改 seed，pop 既有列與 raw_company_info 都不用重建
--       （改走 company_list_v2 會讓 raw_company_info 換上游、DROP 重建，對既有約 1,100 家重打經濟部與 TWSE）。
SELECT
	stk_code,
	COALESCE(MIN(company_name) FILTER (WHERE src = 1), MIN(company_name)) AS company_name
FROM (
	SELECT stk_code, company_name, 1 AS src FROM {{ schema }}.chain_info_list
	UNION ALL
	SELECT stk_code, company_name, 2 AS src FROM {{ schema }}.listed_company_list
) AS population
GROUP BY stk_code
