---
id: I079
title: 現行上市櫃名單沒有更新，下市的公司還在
severity: S3
dimension: 及時性
layer: L6（本機沒有排程）
status: closed
pop_tables: [listed_company_list, company_basic_info_list]
seeds: [listed_company_list]
found_by: [Q191（第 161 輪，出題時）]
---

## 症狀（附可重現的 SQL）

Q191 C7 **FAIL**：台揚（2314）2026-12-21 終止上市，資料庫的現行名單還有它。

```sql
SELECT l.stk_code, d.delisting_date FROM pop.listed_company_list l JOIN pop.delisted_company_list d USING (stk_code) WHERE d.delisting_date < CURRENT_DATE - 7
```

## 根因

2026-12-31 查 5002 的 `/api/companies/listed`，官方名單有 1,998 家，已經沒有台揚。資料庫是 1,995 家，是台揚下市前載入的。這個資料庫沒有設排程（`cron.job` 是 0 筆），名單不會自己更新。程式沒有錯。

## 影響

用「現在的名單」選股會選到已下市的公司，也缺少新上市的公司。

## 修復方案

- **A（建議）**：重新載入 `listed_company_list` 與依賴它的名單，需要使用者同意。不改程式。

## 重爬與驗證

重跑 Q191、Q184 C1、Q188 以外依賴名單的題目（Q046、Q170）。

2026-12-31：已部署（5002 更新到 `55d1213`）並重新載入，Q191 C7 通過，關閉。
