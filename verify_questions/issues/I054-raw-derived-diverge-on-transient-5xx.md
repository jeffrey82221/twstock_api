---
id: I054
title: raw 與正規化表對同一個鍵分歧：IMMV 把 raw 的 poc view 展開成子查詢，插入 seed 時每張 IMMV 各自打一次 API；一次 502、一次 200 → `raw_mops_quarterly_financials` 2 列 NULL、`mops_quarterly_financials` 卻有資料；反過來的情況 `retry_failed.py` 永遠找不到
severity: S3                 # 目前分歧的 2 列正規化表是對的、raw 是空的；反方向（正規化表空、raw 有）會永久缺資料而沒有工具找得到
dimension: 一致性
layer: L3（pop IMMV 結構：一對一正規化表各自評估 http_get）＋工具（retry_failed 只看 raw）
status: closed
pop_tables: [raw_mops_quarterly_financials, mops_quarterly_financials]
seeds: [mops_quarterly_financials_quarter_list]
found_by: [Q119（第 135 輪）]
---

## 症狀（附可重現的 SQL）

[Q119](../questions/Q119-raw-derived-consistency-availability.md) 第 135 輪 C2 FAIL 2。

```sql
SELECT r.stk_code, r.as_of, r.quarterly_financials IS NULL AS raw_null, d.stock_id, d.eps
FROM pop.raw_mops_quarterly_financials r JOIN pop.mops_quarterly_financials d USING (stk_code, as_of)
WHERE (r.quarterly_financials IS NULL) <> (d.stock_id IS NULL)
```

2317、6488 的 2023-03-31（2022 第四季）：raw NULL；正規化表有資料（2317 EPS 2.89、6488 13.31）。決策「2022Q4 是否獲利」讀 raw 得「資料不足」、讀正規化表得「獲利」。

## 證據

- `job_control.http_log`：`/api/company/2317/quarterly-financials?as_of=2023-03-31` 在 2026-12-19 17:49:06 回 **502**、17:49:14 回 **200**（6488 同樣 17:49:09 502、17:49:14 200）；`http_cache` 存的是 200。同一次 `crawl_insert_filtered` 呼叫同一個網址兩次。
- `pgivm.pg_ivm_immv`：`pop.raw_mops_quarterly_financials` 的查詢樹 rtable 是 seed；`pop.mops_quarterly_financials` 的 rtable 是 `unnamed_subquery`（raw 的 poc view 被展開，含 `http_get`）。所以每張正規化 IMMV 在 seed 插入時都各自評估一次 API 呼叫；200 會進快取，第二次命中快取而一致，但第一次 5xx 不進快取，第二次重打可能成功。
- `retry_failed.py` 只找 raw NULL／`source_errors`：這 2 列被找到（raw NULL）；若順序相反（正規化表先拿到 502、raw 後拿到 200），raw 正常、正規化表是 NULL，沒有任何工具會發現。

## 根因

**L3**：IMMV 不能以另一張 IMMV 為來源時，正規化表只能從 poc view 展開，一次插入就是多次 API 呼叫，暫時性錯誤會讓兩張表分歧。**工具**：`retry_failed.py` 只看 raw。

## 同類掃描

- 全庫 12 組一對一 raw ↔ 正規化表（Q119 C2）：只有這 2 列。`taifex_derivatives_daily` 447 列 raw NULL 是國定假日 404、正規化表也是 NULL，一致。
- `http_log` 全庫 5xx：`market-valuation-summary` 136 次（第 120 輪 TWSE 428）都已重打成功、raw 與正規化表一致；季報 2 次即本 issue。

## 修復方案

- **方案 A（建議）**：(1) `retry_failed.py` 新增 `DERIVED`（10 張一對一正規化表與其從 raw JSON 頂層取出的欄位）：raw 的 JSON 有值、正規化表同一個鍵卻是 NULL 也算失敗，反方向也能被重打；(2) 對這 2 列執行 `retry_failed.py raw_mops_quarterly_financials --apply`（刪除重插，命中快取的 200，兩張表一致）。復發防線：Q119 C2 全庫斷言。
- 方案 B（架構，不在本 issue）：讓正規化表以 raw 的 pop 表為來源（只打一次 API）。牽涉 pg_ivm 是否支援 IMMV 疊 IMMV 與 db/poc 規則，列為提案。

## db/poc 規則檢查

不動 db/poc SQL，不適用。

## 修復紀錄

方案 A（`3c3e677`，[fixes/I054.md](../fixes/I054.md)）：`retry_failed.py` 加 `DERIVED` 反方向檢查。重打時發現分歧的鍵 `delete_seed_rows` 會回滾（每個網址只能釘一個回應，raw 與正規化表需要不同的回應），改用「153 個網址釘進快取 → 只重建 raw IMMV → 151 列逐字相同、2 列補上、0 次打上游」修好。

## 重爬與驗證

- 2 列以快取重建 raw IMMV（0 次打上游）；`retry_failed.py` 乾跑全庫只剩 TAIFEX 447 個國定假日。
- 第 136 輪 Q119 **4／4**（C2 修前 FAIL 2）；決策 2317、6488 從「資料不足」改成「獲利」。

## 修復驗證失敗
