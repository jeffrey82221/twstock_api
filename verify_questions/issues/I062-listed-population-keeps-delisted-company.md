---
id: I062
title: 公司下市後仍留在 `listed_company_list`，下游 seed 繼續把它當成現行公司 → 2314 台揚的公司登記是 NULL，之後每月多打必定落空的請求
severity: S4                 # 沒有錯值；必定失敗的 API 呼叫與一列 NULL
dimension: 完整性
layer: L3（seed 母體沒有扣掉已下市公司）
status: closed
pop_tables: [raw_openfun_company, openfun_company, openfun_company_list]
seeds: [listed_company_list, openfun_company_list, company_valuation_monthly_list, ohlcv_monthly_list]
found_by: [Q143（第 149 輪，draft 唯讀掃描）]
---

## 症狀（附可重現的 SQL）

[Q143](../questions/Q143-company-registration-point-in-time.md) C1（每家上市櫃公司都有載入）**FAIL 1**：

```sql
SELECT o.stk_code, o.is_loaded, d.delisting_date
FROM pop.openfun_company o LEFT JOIN pop.delisted_company_list d USING (stk_code)
WHERE o.is_loaded IS NOT TRUE
-- 2314, false, 2026-12-21
```

## 證據

- `http_log`：2026-12-27 `/api/company/2314/registration/versions` 回 404。2026-12-29 直接呼叫仍是 404，訊息是「不在今天的官方上市櫃名單」。
- TWSE「終止上市公司」名單：台揚（2314）終止上市日 115/12/21。
- 2026-12-29 的 TWSE OpenAPI `t187ap03_L`（1,102 家）沒有 2314。
- `pop.listed_company_list` 與 `pop.delisted_company_list` 同時有 2314；全表只有這一家重疊。

## 根因

- `pop` 的 seed 只增不減：2314 在下市前就進了 `listed_company_list`，下市後不會移除。
- `openfun_company_list.sql` 直接讀 `listed_company_list`，沒有扣掉 `delisted_company_list`。API 只接受今天的上市櫃公司，所以 12-27 補爬時必定 404。
- API 的行為符合文件（已下市回 404），不是 API 的缺陷。

## 同類掃描

重疊的公司目前只有 2314 一家。以下只讀 SQL 定義判斷，沒有實際補爬驗證：

| seed | 對重疊公司的行為 |
| --- | --- |
| `openfun_company_list` | 仍產生一列，必定 404（本案） |
| `company_valuation_monthly_list` | 現行分支產生到今天，沒有在終止日停止：2027-01 起每月多一列落空的請求。終止日前的取樣日兩個分支都有，補爬的 `EXCEPT` 會去重，不會重複入庫 |
| `ohlcv_monthly_list` | 已下市分支遇到仍在 `company_basic_info_list` 的公司就跳過，由現行分支產生，同樣沒有在終止日停止 |

`foreign_ownership_monthly_list`、`institutional_monthly_list`、`sbl_history_monthly_list` 也讀兩份母體，修復時要一併檢查。

## 修復方案（建議 A，修復 agent 執行）

- **A（建議）**：讀現行母體的 seed 扣掉已下市公司。`openfun_company_list` 加上 `NOT EXISTS (delisted_company_list)`；月度 seed 的現行分支排除已下市公司，改由已下市分支處理（在終止日前停止）。再用 `crawl_delete_rows` 刪掉 `openfun_company_list` 的 2314。影響既有列：1 列；重打 API：0 次。
  - 要先確認：`ohlcv_monthly_list` 的已下市分支從 2017-05 起，且 `listing_date` 用固定值；直接切換會讓這些公司的歷史起點與鍵值改變，已爬的列可能重抓。月度 seed 可以改成只在現行分支加上終止日上限。
- **B**：API 改用已存的統一編號查已下市公司。能保留登記歷史，但已下市公司沒有官方的「代號 → 統一編號」對照，只對曾經載入過的公司有效。

## db/poc 規則檢查

- rule 13（seed 邊界）：方案 A 讓母體等於 API 接受的範圍，符合。
- rule 11（一次回傳全部版本的上游以公司為母體）：不變。
- 改完要更新 `db/poc/README.md` 對應小節，並跑 `pop_check_definitions`。

## 修復紀錄

- `robot: [fix]` 併入 `main`（PR #120，`50cf782`），2026-12-29 部署：7 個 seed view 替換，刪 `openfun_company_list` 的 2314 一列。第 152 輪修復同步：Q143 **5／5** → **closed**。

## 重爬與驗證

不重爬（公司已下市）；Q143 C1 是復發防線。
