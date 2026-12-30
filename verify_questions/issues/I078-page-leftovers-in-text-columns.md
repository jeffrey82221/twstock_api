---
id: I078
title: 文字欄位殘留網頁標籤和下拉選單的預設字
severity: S4
dimension: 有效性
layer: L1（`app/sec_edgar_source.py`、`app/openfun_company_source.py`）
status: closed
pop_tables: [sec_company, openfun_company_board_seat]
seeds: [sec_update_list, openfun_company_list]
found_by: [Q185、Q189（第 161 輪，出題時）]
---

## 症狀（附可重現的 SQL）

Q185 C8、Q189 C5 **FAIL**：3 家美國公司的申報人類別含 `<br>`；一席董監的職稱是「--請選擇--」，另一席是空字串。

```sql
SELECT ticker, filer_category FROM pop.sec_company WHERE filer_category LIKE '%<%'
```

## 根因

SEC 的回應用 `<br>` 分隔兩個類別，程式照抄。登記原文把下拉選單的預設字存了進去。

## 影響

用 `filer_category = 'Accelerated filer'` 篩選時，會漏掉這 3 家。

## 修復方案

- **A（建議）**：`<br>` 改成「; 」。職稱是空白或「請選擇」時存成空值，並讓 Q189 C5 接受空值。

## 重爬與驗證

修復見 [PR #146](https://github.com/jeffrey82221/twstock_api/pull/146)。上線後重載 CMTL、GPRO、TE（只讀本機檔案）與 6498、9949，重跑 Q185、Q189。

2026-12-31：已部署（5002 更新到 `55d1213`）並重新載入，Q185、Q189 8／8 通過，關閉。
