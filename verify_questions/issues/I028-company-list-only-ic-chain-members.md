---
id: I028
title: company_list 的母體只有產業鏈平台收錄的公司，上市 100 家、上櫃 31 家（含 3661 世芯-KY、6415 矽力*-KY）永遠進不了管線
severity: S2                 # 缺值：看得出來（查不到），但「全市場」類決策的分母會少一截，結論可能翻轉（Q046：19.8% vs 21.9%）
dimension: 完整性
layer: L3（＋L0：產業價值鏈資訊平台沒收錄）
status: diagnosed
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

## 修復紀錄

## 重爬與驗證
