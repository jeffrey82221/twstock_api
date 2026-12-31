---
id: I086
title: 2021-02 以前的新聞是「沒有收錄」，卻存成「沒有新聞」
severity: S3
dimension: 完整性、有效性
layer: L0＋L3（`app/finmind_news_source.py`、`db/poc/finmind_news_daily_list.sql`、`finmind_news_monthly_list.sql`）
status: closed
pop_tables: [raw_finmind_news_daily, finmind_news_daily, raw_finmind_news, finmind_news]
seeds: [finmind_news_daily_list, finmind_news_monthly_list]
found_by: [Q194（第 163 輪，423 家抽樣後）]
---

## 症狀（附可重現的 SQL）

Q194 C1 **FAIL**：111 列。2019～2020 年 105 家只有 4 家當天有新聞（4%），2021 年起是 29%。

```sql
SELECT EXTRACT(YEAR FROM as_of) AS y, count(*), count(finmind_news) AS with_news FROM pop.raw_finmind_news_daily GROUP BY 1 ORDER BY 1
```

## 根因

FinMind 的 `TaiwanStockNews` 從 2021-02 才有完整新聞。直接查台積電：2019～2020 年 11 天只有 1 天有 1 則，2021-04-15 一天有 60 則。種子與 API 都從 2019-01-01 開始，更早的日子回空表，就存成「當天沒有新聞」。

## 影響

- 用「沒有新聞的公司」當對照組，會混進來源沒有收錄的日子。
- 重頭建立資料庫時，兩年多的請求全是白抓。

## 修復方案

- **A（採用）**：API 與兩個種子都從 2021-02-01 開始。

## 重爬與驗證

修復見 [PR #150](https://github.com/jeffrey82221/twstock_api/pull/150)。上線後刪除早於 2021-02 的 111 列，不重新載入，重跑 Q194。

2026-12-31：已部署（5002 更新到 `d49d4e3`）。Q194 8／8；刪除 111 列，關閉。
