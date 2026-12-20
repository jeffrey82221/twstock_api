---
id: I049
title: taifex_derivatives_daily 在 pop 建不起來：SQL 註解寫了 pop.raw_taifex_derivatives，pop 建表時上游子查詢被貼進註解，語法錯誤
severity: S1                 # 可取得性：整張 IMMV 不存在，Q116、Q117 與 /market-derivatives-summary 的 pop 資料都沒有
dimension: 可取得性
layer: L4（db/poc SQL；pipeline 以文字取代內嵌上游）
status: closed
pop_tables: [taifex_derivatives_daily]
seeds: [taifex_derivatives_day_list]
found_by: [PR #88 部署（第 127 輪前，2026-12-20）]
---

## 症狀（附可重現的 SQL）

部署 PR #88 時 `Pipeline().update_mat_views(names=[...3 個 TAIFEX 物件])`：`taifex_derivatives_day_list`、`raw_taifex_derivatives` 建好，`taifex_derivatives_daily` 回 `skipped: expected SQL does not compile (syntax error at or near ")")`；`pop_definition_drift()` 72 ok、1 invalid_sql。

```text
LINE 18: FROM pop.taifex_derivatives_day_list) 的 JSON；
```

## 證據

`Pipeline._get_matview_select_sqls('pop', 'taifex_derivatives_daily.sql')` 的第 7 行註解「…保留在 pop.raw_taifex_derivatives 的 JSON；」被換成「…保留在 (-- raw_taifex_derivatives\n…\nFROM pop.taifex_derivatives_day_list) 的 JSON；」：第一個換行結束註解，其後的子查詢與「) 的 JSON；」被當成 SQL。`poc` view 不受影響（poc 不內嵌上游）。

## 根因

L4。`_get_matview_select_sqls` 對非 seed 的上游做 `sql.replace('pop.<upstream>', '(<上游 SQL>)')`，連註解一起換。PR #88 的 SQL 註解剛好用了 `pop.<upstream>` 的寫法。既有 73 個 SQL 沒有別的檔案在註解裡寫內嵌上游的 `pop.` 名稱（seed `*_list` 不內嵌，不受影響）。

## 同類掃描

新測試 `tests/sql/test_poc_comment_upstream_refs.py` 掃全部 `db/poc/*.sql`：只有 `taifex_derivatives_daily.sql` 違規（`company_list.sql`、`company_finmind_list.sql` 註解提到的是 seed，不內嵌）。

## 修復方案

只有一個合理做法，不需要使用者決定：
- 註解拿掉 schema 前綴（`raw_taifex_derivatives 的 JSON`）。
- 加測試防止再發生。不改 pipeline 的取代邏輯（改成跳過註解會影響全部 IMMV 的建表 SQL，取捨較大，留待需要時再做）。

## db/poc 規則檢查

只改註解，欄位、查詢不變；rule 1–22 無影響。

## 修復紀錄

見修復 commit（LEDGER Issues 表）。部署時持有 `fix` 鎖。

## 重爬與驗證

- `update_mat_views(names=['taifex_derivatives_daily'])` → `create_immv` ok；`pop_definition_drift()` 73 ok；`hidden` 28、`poc` 73、`pop` 73（= SETUP v0.0.12）。
- `pit_audit.py` exit 0，K5 無（`taifex_derivatives_daily` 已在 `PIT_REGISTRY`）。
- 新表還沒有列，所以不用重爬。

## 修復驗證失敗

無。
