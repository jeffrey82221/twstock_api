---
id: I080
title: 無面額股票的公司沿用多年前的資本總額，比實收資本額還小
severity: S3
dimension: 有效性、合理性
layer: L1（`app/openfun_company_source.py`）
status: closed
pop_tables: [openfun_company_version]
seeds: [openfun_company_list]
found_by: [Q189（第 161 輪，查 I077 時）]
---

## 症狀（附可重現的 SQL）

Q144 C4、Q152 C7 **FAIL**：6969 有 17 個版本、7812 有 16 個版本，實收資本額大於資本總額。

```sql
SELECT stk_code, count(*) FROM pop.openfun_company_version WHERE paid_in_capital > authorized_capital GROUP BY 1
```

## 根因

2026-12-31 查登記原文：兩家改成無面額股票後，資本總額變成空白（2019-12、2018-06 起），2026 年改寫成 0。程式把空白當成漏抓，沿用改制前的 5 萬元與 3,000 萬元。

第 150、153 輪看到這兩家不合規則，當時推測「填的是股數」，沒有查證就在斷言裡排除。這次證實推測是錯的，兩個例外都已拿掉。

## 影響

用資本總額判斷「還能發行多少新股」時，這兩家會算出負數。

## 修復方案

- **A（建議）**：資本總額是 0，或小於實收資本額時，存成空值。

## 重爬與驗證

修復見 [PR #146](https://github.com/jeffrey82221/twstock_api/pull/146)。上線後重載 3664、4139、5907、6969、7812 的 `openfun_company_list`，重跑 Q144、Q152、Q159、Q190。

2026-12-31：已部署（5002 更新到 `55d1213`）並重新載入，Q144 4／4、Q152 8／8 通過，關閉。
