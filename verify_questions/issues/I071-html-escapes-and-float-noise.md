---
id: I071
title: 新聞與工廠名稱殘留網頁字元碼，估值基礎的淨利帶浮點雜訊
severity: S3                 # 文字比對會漏；金額差在小數點後，倍數不受影響
dimension: 精確性
layer: L1（`app/finnhub_news_source.py`、`app/factory_registry_source.py`、`app/us_valuation.py`）
status: closed
pop_tables: [finnhub_news, listed_company_factory, us_stock_valuation_basis]
seeds: [finnhub_news_update_list, factory_registry_snapshot_list, us_stock_update_list]
found_by: [Q166、Q167（第 157 輪，第一次執行）]
---

## 症狀（附可重現的 SQL）

Q166 C6 **FAIL 348**、Q167 C6 **FAIL 131**。

```sql
SELECT factory_id, factory_name FROM pop.listed_company_factory WHERE factory_name LIKE '%&#%'
```

## 證據

| 表 | 範圍 |
| --- | --- |
| `finnhub_news` | 337,826 則中，標題 347 則、摘要 11,824 則含 `&#39;`、`&#34;`、`&amp;` 等 |
| `listed_company_factory` | 1 家工廠的名稱含 `&#21452;`（双） |
| `us_stock_valuation_basis` | 131 列的 `net_income_ttm` 有小數，全部是 `eps_x_shares` 推得的 |

## 根因

- 上游直接給網頁字元碼，adapter 沒有還原（MOPS 的 adapter 有做）。
- EPS × 股數的浮點結果沒有取整。

## 修復方案（A）

- **A（採用，建議）**：在 adapter 還原文字、把合計取整到美元；以前存在本機的檔案在讀出時還原，不必重新下載，也不記成更正。

## 重爬與驗證

修復分支見 [PR #132](https://github.com/jeffrey82221/twstock_api/pull/132)。上線後重載三個 seed 的相關列（只讀本機檔案），重跑 Q166、Q167。

**2026-12-30 部署**（`eab6a4c`，5002 跑 `871da80`）：刪除並重載 `finnhub_news_update_list` 576 列、`factory_registry_snapshot_list` 1 列、`us_stock_update_list` 24 檔 27 列（都只讀本機檔案），列數不變。Q166 8／8、Q167 8／8 → **closed**。
