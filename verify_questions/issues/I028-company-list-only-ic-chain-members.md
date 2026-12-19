---
id: I028
title: company_list 的母體只有產業鏈平台收錄的公司，上市 100 家、上櫃 31 家（含 3661 世芯-KY、6415 矽力*-KY）永遠進不了管線
severity: S2                 # 缺值：看得出來（查不到），但「全市場」類決策的分母會少一截，結論可能翻轉（Q046：19.8% vs 21.9%）
dimension: 完整性
layer: L3（＋L0：產業價值鏈資訊平台沒收錄）
status: closed
pop_tables: [company_list, company_basic_info_list, raw_company_info]
seeds: [company_list, chain_info_list]
found_by: [Q046]
---

## 症狀（附可重現的 SQL）

[Q046](../questions/Q046-basic-info-listing-isin.md) 的決策要算「上市半導體業中掛牌未滿 5 年的占比」，分母應該是全部上市半導體業。TWSE ISIN 編碼查詢（`isin.twse.com.tw/isin/C_public.jsp?strMode=2`，2026-11-29 取得）列出 96 家上市半導體業（4 碼股票）；第 38 輪把 `hidden.company_list` 有、`pop` 還沒有的 43 家補爬進來後，`company_basic_info_list` 有 86 家，剩下 10 家在 `hidden.company_list` 根本沒有：

```sql
SELECT c FROM unnest(ARRAY['2363','3661','6415','6451','6525','6573','6854','6921','6962','7749']) c
WHERE c NOT IN (SELECT stk_code FROM hidden.company_list)   -- 10 列：seed 不會產生它們
```

決策因此從 21.9%（ISIN 全部 96 家，「擴張」）變成 19.8%（DB 86 家，「以權值股為主」）。

## 證據

| 市場 | ISIN 股票數（ESVUFR） | `hidden.company_list` 有 | 缺 | 缺的比例 |
| --- | ---: | ---: | ---: | ---: |
| 上市（`strMode=2`，含創新板 31 家） | 1,087 | 987 | 100 | 9.2% |
| 上櫃（`strMode=4`） | 899 | 868 | 31 | 3.4% |

上市缺的 100 家：汽車工業 13、半導體業 10、生技醫療業 10、電子零組件業 9、其他業 8、運動休閒 6、貿易百貨業 6……；其中 10 家是創新板。半導體業缺的 10 家多數是 KY 股：2363 矽統、3661 世芯-KY、6415 矽力*-KY、6451 訊芯-KY、6525 捷敏-KY、6573 虹揚-KY、6854 錼創科技-KY創、6921 嘉雨思-創、6962 奕力-KY、7749 意騰-KY。

`hidden.company_list` 共 2,250 家（含興櫃、下市代號，[I015](I015-company-list-scope-unlisted-codes.md) 已讓下游只取上市櫃），比上市櫃總數多，但仍漏掉上面 131 家。

## 根因

- **L3**：[`db/poc/company_list.sql`](../../db/poc/company_list.sql) 的母體是 `SELECT stk_code, MIN(company_name) FROM chain_info_list GROUP BY stk_code`，也就是產業價值鏈資訊平台（`app/icchain.py`，47 條產業鏈）收錄的公司。不在任何一條產業鏈上的公司不會進 `company_list`，所以也不會進 `company_basic_info_list` 與所有主題 seed（README §8.1 依賴鏈）。
- **L0**：產業鏈平台本來就沒收錄這些公司（KY 股、創新板、汽車、生技等）。

README §12 的「`company_list` 目前 1,055／約 2,250 家，還沒爬到」講的是 seed 已產生、但還沒 insert 的部分；本 issue 是 seed 根本不會產生的部分，補爬解決不了。

## 同類掃描

- 其他主題 seed 都從 `company_basic_info_list` 出發（§8.1），所以這 131 家在所有個股表都缺；不是另一個根因。
- 市場層級的 `market_valuation_summary` 不受影響：它直接讀 BWIBBU_d 全部股票（`total_rows` 1,087），不經過 `company_list`。
- 掃描 SQL（ISIN 代號清單代入 VALUES）：`SELECT c FROM (VALUES ...) v(c) WHERE c NOT IN (SELECT stk_code FROM hidden.company_list)`。

## 修復方案

- **改哪些檔**：新增 DAG 根節點 seed `listed_company_list.sql`（呼叫 TWSE OpenAPI `t187ap03_L` 與 TPEx `mopsfin_t187ap03_O`，取上市櫃代號；rule 2 只允許根節點呼叫 `http_get_content`），再新增 `company_list_v2.sql` = `chain_info_list` ∪ `listed_company_list`（依 stk_code 去重，名稱取 MIN）。母體規格改變，依 rule 18 用 `_v2`，不就地改寫。
- **測試**：`tests/sql/` 加 view 建立與欄位血緣；`tests/pipeline/` 加「上市櫃代號全部出現在 company_list_v2」的檢查。
- **影響的既有列**：既有 2,250 列不變（chain 的部分照舊）；新增 131 列。
- **重打 API 次數**：`company_list` 131 次（經濟部），`company_basic_info_list` 131 次（yfinance 股利歷史）；主題 seed 依各題需要補爬。
- **復發報警**：[Q046](../questions/Q046-basic-info-listing-isin.md) C5（ISIN 上市半導體業 96 家都在 `company_basic_info_list`）。

## db/poc 規則檢查（預定，指令 5 時逐條確認）

| 規則 | 檢查什麼 | 預定做法 |
| --- | --- | --- |
| 1、3 | 非 `_list` 不可有 mutable 操作 | 新增的兩個都是 `_list` |
| 2、9、11 | `_list` 不可呼叫 `http_get_content`（DAG 根節點例外） | `listed_company_list` 是新的根節點；`company_list_v2` 只讀兩個 `_list` |
| 6、7 | 列唯一；主鍵取自 `_list` | `GROUP BY stk_code` |
| 13 | 邊界寫進產生器 | 母體就是兩個來源的聯集，不多產生再 WHERE |
| 18 | 規格改變用 `_v2` | 母體改變 → `company_list_v2.sql` |
| 20、21 | 不同上游各自分 `_list` | OpenAPI 與產業鏈各一個 `_list` |

## 修復紀錄（2026-11-30／12-01，指令 5）

### 和方案的差異：就地改 `company_list`，不新增 `company_list_v2`

讀 SQL 後發現 `company_list` 的下游只有 `raw_company_info`（`company_basic_info_list` 讀的是 `raw_company_info`）。走 `company_list_v2` 時 `raw_company_info` 要換上游，`pop_update_mat_views` 會 DROP 重建這張 IMMV，對既有約 1,100 家重打經濟部與 TWSE——正是 rule 18 想避免的。改成就地修改 seed：欄位與主鍵不變，`pop_update_mat_views` 只 `replace_hidden_view`，pop 既有列與 `raw_company_info` 都不動，新母體的公司以 pending 列出現。

seed insert 是 `hidden EXCEPT pop`（整列比對），既有公司若改名就會多插一列同代號的公司，所以名稱「產業鏈有收錄就沿用產業鏈名稱（MIN），沒有才用 OpenAPI 簡稱」。上線後驗證：既有 1,102 列 0 列改名、0 列變孤兒。

### 程式

- `app/main.py`：新增 `GET /api/companies/listed`（`load_basic_table()` 的上市＋上櫃代號與簡稱）。任一市場公司數低於下限（上市 500、上櫃 300）回 503，不回半個母體；排除臺灣存託憑證（簡稱 `-DR`，多數統編 00000000，10 檔）。
- `app/sources.py` `load_basic_table`：只有上市、上櫃兩邊都成功才快取（原本一邊失敗也快取，整段 TTL 都缺一個市場；與 I010 同型）。
- `db/poc/listed_company_list.sql`（新，DAG 根節點 seed）讀上面的 endpoint；`db/poc/company_list.sql` 改成 `chain_info_list ∪ listed_company_list`，依 stk_code 去重。
- 測試：`tests/endpoint/test_main_endpoints.py` 加 3 個（兩個市場、缺一個市場回 503、排除 TDR）＋ `load_basic_table` 一邊失敗不快取。`pytest tests/sql/ -q` 202 passed（含新 view 的建立與血緣）。

## db/poc 規則檢查（逐條確認）

| 規則 | 檢查結果 |
| --- | --- |
| 1、3 | 兩個都是 `_list`，`http_get_content` 只在根節點 |
| 2、9、11 | `listed_company_list` 是根節點（與 `chain_list` 相同寫法）；`company_list` 只讀兩個 pop seed，不呼叫 `http_get_content` |
| 6、7 | `company_list` `GROUP BY stk_code`，一個代號一列；`listed_company_list` 的代號來自 endpoint（OpenAPI 代號唯一，實測 1,987／1,987） |
| 13 | 母體就是兩個來源的聯集，不多產生再 WHERE；endpoint 失敗時根節點 0 列（不會產生半個母體） |
| 16 | seed 不經 pg_ivm 展開，`GROUP BY`、`FILTER`、`UNION ALL` 不受限制（原檔註解已說明） |
| 18 | 欄位、主鍵不變，只擴大母體 → 就地修改（理由見上），不需要 `_v2` |
| 20、21 | 產業鏈（ic.tpex.org.tw）與 OpenAPI 是不同上游，各一張 `_list` |
| 22 | 沒有包在函式裡的巢狀 JSON 路徑 |

## 重爬與驗證

1. 重啟 API：`/api/companies/listed` 1,997 家（上市 1,098、上櫃 899），10 家缺的半導體業全部在內；排除 TDR 後 1,987（1,088／899）。
2. `poc_rebuild_views`（63 個 view）→ drift：`listed_company_list` missing、`company_list` invalid_sql（上游還不存在）→ 先 `pop_update_mat_views(['listed_company_list'])` 建表 → `crawl_insert_filtered` 1 次 API、1,997 列 → 再 `replace_hidden_view` `company_list`，drift 0。
3. `hidden.company_list` 2,250 → 2,392；不在任何產業鏈上的上市櫃公司 142 家（issue 開立時 131 家，名單有更新）。
4. `company_list` 補爬 142 家（每批 20、TWSE 基本資料＋經濟部）：一批 20 家 `Connection timed out`（15 秒）整批 rollback，重試成功；142／142 `found=true`。其中 109 家的經濟部營業項目 `source_errors`（HTTP 200 空 body，`JSONDecodeError`）；刪掉重爬一次（delete 109、pin 218、0 HTTP → insert 109）結果相同，確定是外國註冊公司（KY、開曼控股）在經濟部查不到，另開 [I031](I031-gcis-empty-body-as-error.md)。
5. `company_basic_info_list` 補爬 142 家（yfinance 股利歷史 142 次）：142／142，`raw_dividend_history_yfinance` 0 列 NULL。
6. Q046 C3 抓到 TDR（統編 00000000 對到 8 個代號）→ endpoint 排除 TDR → 依序刪 `company_basic_info_list`、`company_list`、`listed_company_list` 的 10 檔（各 10 列，0 次 HTTP）。最後母體多 132 家。
7. 斷言：[Q046](../questions/Q046-basic-info-listing-isin.md) 5／5 PASS（C5 缺 10 家 → 0；決策 96 家半導體業、21.9%、「擴張」，與 ISIN 全體一致）；[Q022](../questions/Q022-chain-coverage-consistency.md) C1 原寫法「母體每家都在產業鏈上」是舊母體的定義，改成「在產業鏈或官方上市櫃清單裡」，4／4 PASS。其餘用到公司表的題目：Q005 C1 是使用者保留的 FAIL；Q056 C1、C4 因 I031 FAIL。
8. 復發報警：Q046 C5（ISIN 半導體業 96 家都在母體）、Q022 C1。

## 未處理

- `listed_company_list` 沒有 cron 排程：上市櫃名單變動（新上市）要手動 `crawl_insert_filtered listed_company_list`，或加排程（`crawl_set_schedule`，§8.3 規則 7 說除非 issue 需要不動排程，留給使用者決定）。
- `hidden.company_list` 還有 1,290 列 pending（大多是產業鏈上早就有、只是還沒爬到的公司，README §12），照原本的 cron 進度補。

