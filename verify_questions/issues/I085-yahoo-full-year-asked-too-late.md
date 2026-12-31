---
id: I085
title: Yahoo 年度財報的種子，一年有七個多月只能產生永久的空值
severity: S3
dimension: 完整性、及時性
layer: L3（`db/poc/financial_year_yfinance_list.sql`）
status: closed
pop_tables: [raw_yearly_financials_yfinance, financial_yearly_yfinance]
seeds: [financial_year_yfinance_list]
found_by: [第 163 輪載入前的試抓]
---

## 症狀

2026-12-31 隨機抽 12 家公司，as_of 2026-03-31 有 11 家算不出全年數字（`outside_yahoo_window` 或沒有第四季 EPS）。表目前是空的，所以沒有寫入錯值。

```sql
SELECT count(*) FROM pop.raw_yearly_financials_yfinance WHERE financials->>'found' = 'false'
```

## 根因

Yahoo 只留最近約 5 季，第二季財報 8 月中公布後，上一年度的第一季就不見了。種子卻到隔年 3 月都會產生 3/31 這一列，而且只新增、不更新。

## 影響

8 月中到隔年 3 月建立資料庫的人，每家公司都會永久存下一列空值。

## 修復方案

- **A（採用）**：只在 3/31～8/12 產生列。

## 重爬與驗證

修復見 [PR #149](https://github.com/jeffrey82221/twstock_api/pull/149)（已合併，`f8fad0d`，待部署）。上線後確認其他月份是 0 列；2027-03-31 起再載入。

2026-12-31：已部署（5002 更新到 `d49d4e3`）。2026-12-31 種子 0 列，表仍是空的；2027-03-31 起載入，關閉。
