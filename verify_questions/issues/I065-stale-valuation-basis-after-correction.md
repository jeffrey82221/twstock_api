---
id: I065
title: 財報更正後，估值基礎表留下一列已不存在的舊基礎 → ETN 2013-09-07 的近四季營收仍是錯的
severity: S4                 # 每日估值是對的；只有直接讀基礎表才會看到
dimension: 合理性
layer: L1（`app/us_valuation.py` `compute` 只寫新增與改變的列）
status: closed
pop_tables: [us_stock_valuation_basis]
seeds: [us_stock_update_list]
found_by: [Q150（第 152 輪，I064 部署後回歸）]
---

## 症狀（附可重現的 SQL）

[Q150](../questions/Q150-us-valuation-extreme-multiples.md) C2 **FAIL 2**（同一列造成前後兩次跳動）。

```sql
SELECT basis_date, newest_form, revenue_ttm, change_type FROM pop.us_stock_valuation_basis
WHERE symbol = 'ETN' AND basis_date BETWEEN '2013-08-01' AND '2013-11-30' ORDER BY basis_date, obtained_date
```

## 證據

- 2013-09-07 的基礎來自一份 8-K，當時採用了母公司單獨報表的營收 0（I064）。
- I064 修正後，那天沒有任何數字改變，新程式不再產生這一列；資料庫的最新版本仍是舊值。
- 每日估值已正確改用 2013-08-03 的基礎。

## 根因

`compute` 比對新舊基礎時只處理「新增」與「內容不同」，沒有處理「不再存在」。

## 同類掃描

217 家的本機基礎和重算結果比對：只有 ETN 這 1 列是多出來的，沒有缺少的列。

## 修復方案（A）

- **A（採用）**：替那天寫一個 `revised` 版本，內容等於前一個基礎。舊版本保留，過去的 `as_of` 查詢不變。
- **B（不採用）**：刪掉舊列。會改寫當時已經看得到的紀錄。

## 重爬與驗證

修復分支見 [PR #123](https://github.com/jeffrey82221/twstock_api/pull/123)。上線後重跑 Q150 C2。

**2026-12-30 部署**（`799c47d`，5002 跑 `871da80`）：重啟 5002，重算 ETN，載入新列。Q150 6／6 → **closed**。
