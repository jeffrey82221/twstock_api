---
id: I068
title: 會計年度起點差幾天時，年底的財報被當成下一個會計年度的第一季 → sec_financial 的 fiscal_quarter、fiscal_year_start 標錯
severity: S3                 # 標籤錯，數值、期間、可得日都對；沒有其他表使用這兩欄
dimension: 一致性
layer: L1（`app/sec_edgar_source.py` 的 `_fiscal`）
status: closed
pop_tables: [sec_financial]
seeds: [sec_update_list]
found_by: [Q158（第 155 輪，第一次執行）]
---

## 症狀（附可重現的 SQL）

[Q158](../questions/Q158-sec-metadata-and-fiscal-periods.md) C1 **FAIL 20**、C2 **FAIL 130**。

```sql
SELECT metric, period_start, period_end, fiscal_year_start, fiscal_quarter FROM pop.sec_financial
WHERE cik = 704532 AND period_type = 'quarter' AND period_end = '2018-12-31'
```

ONTO 2018 年第四季（10-01～12-31）標成「2018-12-30 開始的會計年度第一季」，應該是第四季。

## 根因

`_fiscal` 取期末之前最近的會計年度起點。52／53 週制的公司，或申報裡同一個期末寫成差一兩天的兩個日期時，已知的起點會有一個落在期末前幾天，於是年底被算成第 1 季。

## 同類掃描

217 家、338,816 列的全部版本用新舊規則各算一次：22 家、295 列改變（SYNA、JCI、CIEN、ONTO 較多），金額、期間、可得日都沒有變。每日估值不使用這兩欄，不受影響。

## 修復方案（A）

- **A（採用，建議）**：會計年度起點至少要在期末 80 天以前（一季的最短長度）；找不到就留空。
- **B（不採用）**：改用上游的 `fy`、`fp`。那是申報文件的年度，不是數字所屬的期間，去年同期的數字會標錯。

## 已知限制

BBY 2012 年把會計年度結束從 2 月改到 1 月，申報裡有兩套年度起點，修正後 2011～2012 年仍有一部分標錯；Q158 C1、C2 排除這一家。

## 重爬與驗證

修復分支見 [PR #128](https://github.com/jeffrey82221/twstock_api/pull/128)。上線後重載 22 家的 `sec_update_list`，重跑 Q158。

**2026-12-30 部署**（`421762b`，5002 跑 `871da80`）：刪除並重載 22 家的 `sec_update_list`；重載後 338,816 列，和試算相同。Q158 8／8、Q169 8／8 → **closed**。
