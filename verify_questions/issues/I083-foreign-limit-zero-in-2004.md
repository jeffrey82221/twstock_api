---
id: I083
title: 2004 年 7 月以前的外資投資上限存成 0%
severity: S3
dimension: 合理性、一致性
layer: L0＋L1（`app/foreign_ownership_source.py`）
status: closed
pop_tables: [foreign_ownership]
seeds: [foreign_ownership_monthly_list]
found_by: [Q070（第 162 輪，擴大抽樣後）]
---

## 症狀（附可重現的 SQL）

Q070 C4、Q098 C2 **FAIL**：2004-04 到 2004-07 的列上限都是 0%，外資持股卻有 28%。

```sql
SELECT data_date, count(*) FROM pop.foreign_ownership WHERE foreign_investment_limit_ratio_pct = 0 GROUP BY 1
```

## 根因

2026-12-31 查證交所原表：2004-07 以前，整欄都印 0.00，但尚可投資股數不是 0，所以意思是沒有提供。程式照存。

## 影響

用「持股占上限的比例」判斷外資還能不能買時，2004 年會算出錯誤的結果。

## 修復方案

- **A（建議）**：同一天所有公司的上限都是 0 時，整欄存成空值。

## 重爬與驗證

修復見 [PR #147](https://github.com/jeffrey82221/twstock_api/pull/147)。上線後重載 2004-08 以前的 21 列，重跑 Q070、Q098。

2026-12-31：已部署（5002 更新到 `456ddb9`）並處理資料。Q070、Q098 通過，關閉。
