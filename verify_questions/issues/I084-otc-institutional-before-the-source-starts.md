---
id: I084
title: 上櫃三大法人在櫃買開始提供之前，存進一堆空列
severity: S3
dimension: 完整性、可取得性
layer: L2（`db/poc/institutional_monthly_list.sql`）、L1（`app/institutional_source.py`）
status: closed
pop_tables: [institutional_net_buy_sell, institutional_monthly_list]
seeds: [institutional_monthly_list]
found_by: [Q193（第 162 輪，擴大抽樣後）]
---

## 症狀（附可重現的 SQL）

Q193 C1 **FAIL**：115 列。上櫃公司 2012-05 到 2014-11 的三大法人全部沒有數值。

```sql
SELECT count(*) FROM pop.institutional_net_buy_sell WHERE market = '上櫃' AND as_of < '2014-12-01' AND trade_date IS NULL
```

## 根因

櫃買的 `dailyTrade` 從 2014-12-01 才有資料（2014-11-28 是空表，12-01 有 430 檔）。更早的日子回空表，和休市日的回應一樣，程式就往回找 10 天，最後存成空值。種子則不分市場都從 2012-05 開始產生。

## 影響

- 分不出「法人沒有買賣」和「官方沒有資料」。
- 重頭建立資料庫時，上櫃公司這段期間全是白抓。

## 修復方案

- **A（建議）**：上櫃從 2014-12 開始取樣；API 沒有數值時說明原因。

## 重爬與驗證

修復見 [PR #147](https://github.com/jeffrey82221/twstock_api/pull/147)。上線後刪除這 115 列，不重新載入，重跑 Q193。

2026-12-31：已部署（5002 更新到 `456ddb9`）並處理資料。Q193 C1 通過，關閉。
