---
id: I051
title: 公司基本資料原樣存了上游的 HTML 數字字元參照：43 家的董事長、總經理、全名、地址含 &#NNNNN;（3714 董事長「彭&#21452;浪」= 彭双浪），人名跨表、對 GCIS 都對不上
severity: S3                 # 文字欄位錯值、可還原；數值與市值不受影響，但用人名比對（董事長兼總經理、跨表找同一人、新聞人名）會漏
dimension: 有效性
layer: L1（app/sources.py load_basic_table 沒有解 HTML 字元參照）
status: closed               # 2026-12-21 第 132 輪修復同步：found_by Q114 全過
pop_tables: [company_basic_info_list]
seeds: [company_basic_info_list]
found_by: [Q114（第 131 輪）]
---

## 症狀（附可重現的 SQL）

[Q114](../questions/Q114-basic-info-names-vs-gcis.md) 第 131 輪（2026-12-21）：C1 FAIL 1（3714 董事長「彭&#21452;浪」vs 經濟部商工登記「彭双浪」）、C2 FAIL 43（全表）。

```sql
SELECT DISTINCT stk_code, market, chairman, general_manager, full_name, address
FROM pop.company_basic_info_list
WHERE concat_ws('|', chairman, general_manager, company_name, full_name, short_name, address) ~ '&#[0-9]{2,7}'
```

| 欄位 | 列數 | 例 |
| --- | ---: | --- |
| chairman | 25 | 6281「林政&#21234;」、6111「&#20931;俊光」、3714「彭&#21452;浪」 |
| general_manager | 19 | 8070「黃俊&#21234;」、5410「&#28201;健良」 |
| full_name | 2 | — |
| address | 1 | — |
| 合計 | 43 家 | 上市、上櫃都有 |

## 證據

- 上游就是字元參照：證交所 OpenAPI `t187ap03_L` 75 個欄位值、櫃買中心 `mopsfin_t187ap03_O` 59 個含 `&#NNNNN;`（Big5 以外的罕用字，2026-12-20 下載）。`html.unescape("彭&#21452;浪") == "彭双浪"`，與 GCIS 代表人相同。
- `app/sources.py` `load_basic_table` 對所有文字欄位只做 `.strip()`。

## 根因

**L1**：adapter 沒有把上游的 HTML 數字字元參照解碼，原樣經 `/api/company/{id}/basic` 進 `raw_company_info` 與 `company_basic_info_list`。

## 同類掃描

- 掃 `pop` 所有表、所有文字／JSON 欄位（180 欄）找 `&#NNN;`、`&#xHH;`、`&amp;` 等：只有 `company_basic_info_list`（address 1、chairman 25、full_name 2、general_manager 19）與它的 raw `raw_company_info.basic`（43）。其他來源（MOPS、FinMind 新聞、TAIFEX、已下市名單）沒有。
- 用 `load_basic_table` 的其他欄位：`company_valuation.stock_name`（簡稱）0 列、`company_list` 0 列。
- 另外看到（L0，不是本 issue）：`mopsfin_t187ap03_O` 的 `Address` 903 家全部是英文地址（上市是中文），寫進 Q114 已知限制與 `db/poc/README.md`。

## 修復方案

- **方案 A（建議）**：`load_basic_table` 所有文字欄位改用 `html.unescape(...).strip()`（新 helper `_text`），上市、上櫃都套；重爬 43 家的 `company_basic_info_list`（刪列、清 http_cache、重新 insert）。
- 方案 B（不建議）：在 `db/poc` SQL 解碼。Postgres 沒有內建 HTML 解碼，要寫函式，且 API 回應仍是錯的。

## db/poc 規則檢查

不動 SQL，不適用。

## 修復紀錄

方案 A（`f1a0175`，[fixes/I051.md](../fixes/I051.md)）：`load_basic_table` 24 個文字欄位改用 `_text`（`html.unescape` + strip）。與 I050 同一次上線。CI run 50664557102 8／8。

## 重爬與驗證

- `company_list` 43 列刪除重爬（刷新 `raw_company_info`；`company_business_items` 回到 40,418 列）、`company_basic_info_list` 43 列刪除重爬（`raw_dividend_history_yfinance` 43 列跟著重抓）；含 `&#NNN;` 的列 43 → 0。
- 第 132 輪 Q114 **5／5**：3714「彭双浪」= GCIS；C2 全表 0 列。

## 修復驗證失敗
