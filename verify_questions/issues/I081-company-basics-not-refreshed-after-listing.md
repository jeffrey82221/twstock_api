---
id: I081
title: 公司上市或改名後，基本資料還是舊的
severity: S3
dimension: 及時性、可取得性
layer: L6（母體種子只新增，不更新）
status: closed
pop_tables: [raw_company_info, company_basic_info_list, listed_company_list]
seeds: [company_list, listed_company_list]
found_by: [Q191（第 162 輪，更新現行名單後）]
---

## 症狀（附可重現的 SQL）

Q191 C6、Q066 C2、Q162 C8 **FAIL**：6599、7762、7881 已上櫃，基本資料仍是「查無」；3708、6870 仍是舊名稱；7874 還沒有進公司清單。

```sql
SELECT l.stk_code, l.company_name, r.basic->>'found' AS found FROM pop.listed_company_list l LEFT JOIN pop.raw_company_info r USING (stk_code) WHERE r.stk_code IS NULL OR r.basic->>'found' = 'false'
```

## 根因

公司先從產業鏈名單進到 `company_list`，那時還沒上市，API 回「查無」。之後上市了，`company_list` 的那一列沒有改變，就不會重新抓。改名也一樣。5002 現在回的是正確資料。

`listed_company_list` 的鍵是代號加名稱，改名時會留下新舊兩列（3708、6870；2026-12-31 已刪舊列）。

## 影響

長期使用的資料庫：新上市公司沒有上市日，所以不會產生行情、估值與籌碼的取樣日，選股時整家消失。重頭建立的資料庫不受影響。

## 修復方案

- **A（建議）**：維護工具找出「在現行名單、但基本資料查無或名稱不同」的公司，用 `delete_seed_rows` 刪除後重新載入。更新名單後執行。
- **B**：在 `company_list` 加一欄「是否在現行名單」。上市後那一列會改變，但舊列不會消失，下游會重複，不採用。

## 重爬與驗證

重載 `company_list` 的 3708、6599、6870、7762、7881，新增 7874；重跑 Q066、Q162、Q191。等使用者同意。

2026-12-31：重載 6 家；`company_list` 與 `company_basic_info_list` 兩層都要換，只換第一層不會更新。Q066、Q162、Q191 全部通過；維護工具見 PR #149，關閉。
