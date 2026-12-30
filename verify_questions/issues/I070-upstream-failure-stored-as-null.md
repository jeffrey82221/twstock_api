---
id: I070
title: 爬取當下上游回 5xx，那一列就永久存成空值，不會重試 → 從零建庫的人會得到缺值卻不知道
severity: S2                 # 空值看起來和「沒有資料」一樣；本機的已用手動工具補完
dimension: 完整性
layer: L6（`db/setting.sql`、`pipeline.py` 的 seed 寫入）
status: closed
pop_tables: [raw_company_info, raw_company_valuation, raw_market_valuation_summary, raw_ohlcv_monthly, raw_dividend]
seeds: [company_list, market_valuation_date_list, ohlcv_monthly_list]
found_by: [Q164（第 157 輪，出題時）]
---

## 症狀（附可重現的 SQL）

本機紀錄曾有 138 次 HTTP 502（136 次是 `market-valuation-summary`），每一次都要人發現後執行 `retry_failed.py` 才補回。目前已沒有殘留。

```sql
SELECT url, count(*) FROM job_control.http_log WHERE status_code >= 500 GROUP BY 1
```

## 證據（2026-12-29 從零建庫實測）

在拋棄式容器建全新資料庫，讓約四分之一的請求回 502：

| 寫法 | 失敗後存成 NULL 的列 |
| --- | ---: |
| 原本的 `INSERT … SELECT` | 24 列中 9 列 |
| 修正後 | 0（98 次失敗） |

## 根因

IMMV 只在 seed 列 insert 的當下計算一次。5xx 回 NULL，seed 列卻已存在，所以沒有任何程式會再問一次。`SETUP.md` 也沒有告訴新使用者要自己檢查。

## 修復方案（A）

- **A（採用，建議）**：逐列寫入。失敗的列整列退回並記在 `job_control.seed_failure`，自動重試；`SETUP.md` 加上建庫後的品質檢查。
- B：定期跑 `retry_failed.py`。要先存錯再補，研究期間仍會讀到空值。

## 重爬與驗證

修復分支見 [PR #132](https://github.com/jeffrey82221/twstock_api/pull/132)。上線後在共用資料庫跑 Q164。既有資料不必重爬。

**2026-12-30 部署**（`eab6a4c`，5002 跑 `871da80`）：更新 5002 的程式，`Pipeline()` 套用 `db/setting.sql`。`cron.job` 原本就是空的，沒有執行 `setup_schedules()`（執行會啟動自動爬取，使用者沒有同意）。Q164 第一次在共用資料庫執行 5／5 → **closed**。
