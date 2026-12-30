---
id: I072
title: 重建衍生表時先刪舊表，上游失敗的列存成空值，中途出錯連舊資料也沒了
severity: S2                 # 空值看起來和「沒有資料」一樣
dimension: 完整性
layer: L6（`pipeline.py` 的 `update_mat_views`、`db/setting.sql`）
status: closed
pop_tables: [raw_company_info, raw_sbl_history, sbl_history]
seeds: []
found_by: [Q164（第 157 輪，已知限制）]
---

## 症狀

改了 SQL 後要用 `pop_update_mat_views` 重建 IMMV。I070 只保護 seed 寫入，重建走另一條路：上游回 5xx 的列會存成空值。共用資料庫目前沒有殘留（`mcp__twstock-db__pop_raw_quality`）。

## 根因

- 流程是先 `DROP` 再 `create_immv`，不在同一個交易；`create_immv` 失敗時舊表已經沒了。
- 重建時不是嚴格模式，失敗的請求回 NULL。

## 修復方案（A）

- **A（採用，建議）**：先把全部回應讀進快取並重試；到齊才在同一個交易內換表，否則保留舊表並列出失敗的網址。

## 重爬與驗證

修復分支見 [PR #134](https://github.com/jeffrey82221/twstock_api/pull/134)。在拋棄式容器用真正的 pg_ivm 與合成資料驗證過。上線只要更新程式和 `db/setting.sql`，不必重爬。

**2026-12-30 部署**（`0e13374`，5002 跑 `871da80`）：更新 5002 的程式，`Pipeline()` 套用 `db/setting.sql`（`custom.prefetch` 已存在）。沒有在共用資料庫重建任何表；失敗時保留舊表的行為是在拋棄式容器驗證的 → **closed**。
