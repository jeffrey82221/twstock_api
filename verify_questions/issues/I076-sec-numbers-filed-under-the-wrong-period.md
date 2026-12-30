---
id: I076
title: 美股申報檔把金額標到錯的期間或科目，程式照收，蓋掉正確的單季與全年數字
severity: S1                 # 成長率、市銷率會差好幾倍
dimension: 準確性、一致性
layer: L0＋L1（申報檔標記錯；`app/sec_edgar_source.py` 沒有檢查）
status: closed
pop_tables: [sec_financial, us_stock_valuation_basis, us_stock_valuation_daily]
seeds: [sec_update_list, us_stock_update_list]
found_by: [Q182（第 160 輪，出題時）]
---

## 症狀（附可重現的 SQL）

Q182 C1、C2 **FAIL**。

```sql
SELECT period_type, period_start, period_end, value / 1e6 AS million, concept, filing_date FROM pop.sec_financial WHERE cik = 1341439 AND metric = 'revenue' AND period_end = '2021-05-31'
```

## 證據

| 類型 | 例子 |
| --- | --- |
| 全年標成第四季 | Oracle 會計年度 2020～2022：2021 年第四季記成 40,479 百萬美元（全年），推算應為 11,227 |
| 今年各季又標成去年的 | Amazon 2012、AT&T 2019、Stanley Black & Decker 2016 與 2019 年的 10-K 等，Q182 C2 共 110 列 |
| 全年只取到一部分 | Teledyne 2013 年營收記成 1,031.8，`SalesRevenueNet` 是 2,338.6；市銷率因此高估一倍多 |

## 根因

每份申報的數字都當成更正，後來的蓋掉先前的，沒有檢查同一金額是不是別的期間的。

## 修復方案（A）

- **A（採用，建議）**：三條規則，見 `fixes/I076.md`。差 2% 以內視為正常重編。
- B：在 SQL 排除這些公司。會漏掉以後加入的公司，不採用。

## 重爬與驗證

修復見 [PR #141](https://github.com/jeffrey82221/twstock_api/pull/141)。上線後重載受影響公司的 `sec_update_list`、重算估值（只讀本機檔案），重跑 Q182、Q154、Q161。

2026-12-30：PR #141 已部署並重載 37 家公司。Q182 C1、C3 通過，C2 由 110 列降到 12 列。剩下的是兩年單季對調（Amazon 2012）與單季加總不再等於全年（Stanley Black & Decker、Mercury），另外 QuantResearchAgent 獨立核對，發現差距小於 2% 的錯標（Itron、Stanley Black & Decker 2014）；C2 加強後共 29 列。第二次修復見 [PR #143](https://github.com/jeffrey82221/twstock_api/pull/143)，合併、部署並重載 7 家後再關。

2026-12-31：用名單外的公司驗證修復規則，發現錯標也發生在全年、累計、每股盈餘與股數，Q182 新增 C6（22 列）。PR #143 一併修復，重載的公司由 7 家增加到 15 家。

2026-12-31（二）：QuantResearchAgent 核對發現相差 2～4 年、只有每股盈餘的錯標沒有涵蓋。Q182 新增 C7（2 列）、C8（15 列）。PR #143 一併修復，並用另外 800 家沒看過的公司驗證，重載的公司增加到 17 家。

2026-12-31：已部署（5002 更新到 `55d1213`）並重新載入，Q182 8／8 通過，關閉。
