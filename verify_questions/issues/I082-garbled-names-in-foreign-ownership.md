---
id: I082
title: 外資持股表的公司名稱有亂碼
severity: S4
dimension: 有效性
layer: L1（`app/foreign_ownership_source.py`、`app/sources.py`）
status: closed
pop_tables: [foreign_ownership]
seeds: [foreign_ownership_monthly_list]
found_by: [Q157（第 162 輪，擴大抽樣後）]
---

## 症狀（附可重現的 SQL）

Q193 C6、Q157 C6 **FAIL**：5 列，倚天酷碁（2432）與宏碁遊戲（6908）。

```sql
SELECT stk_code, stock_name, data_date FROM pop.foreign_ownership WHERE strpos(stock_name, chr(65533)) > 0
```

## 根因

證交所的 CSV 是 CP950 編碼，程式用 Big5 解。「碁」字只有 CP950 有，解不出來時還會吃掉後面一個字。公開資訊觀測站的月營收頁也用同樣的寫法。

以前只載入 19 家公司，沒有一家名稱有這個字。

## 影響

只有名稱，數字沒有影響。用名稱比對時會對不到。

## 修復方案

- **A（建議）**：改用 `cp950` 解碼，舊的每日檔不再使用。

## 重爬與驗證

修復見 [PR #147](https://github.com/jeffrey82221/twstock_api/pull/147)。上線後重載名稱有亂碼的 5 列，重跑 Q157、Q193。

2026-12-31：已部署（5002 更新到 `456ddb9`）並處理資料。Q157、Q193 C6 通過，關閉。
