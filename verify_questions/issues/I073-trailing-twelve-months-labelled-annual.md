---
id: I073
title: Amazon 的滾動 12 個月標成會計年度，連帶會計季幾乎全錯
severity: S1                 # 依會計季或年度取數會取到別的期間；金額本身正確
dimension: 一致性、準確性
layer: L1（`app/sec_edgar_source.py`）
status: closed
pop_tables: [sec_financial]
seeds: [sec_update_list]
found_by: [Q169（第 158 輪，出題時）]
---

## 症狀（附可重現的 SQL）

Q169 C1、C2 **FAIL**，全部是 AMZN。

```sql
SELECT fiscal_quarter, extract(quarter FROM period_end) AS calendar_quarter, count(*) FROM pop.sec_financial
WHERE cik = 1018724 AND period_type IN ('quarter', 'instant') GROUP BY 1, 2 ORDER BY 2, 1
```

## 證據

| 項目 | 列數 |
| --- | ---: |
| AMZN `period_type = 'annual'`，期末不在 12 月 | 173／358 |
| AMZN 單季與時點列，會計年度起點不是 1 月 1 日 | 898／1,232 |
| 用現在的程式重算，會計季標籤會改變的其他公司 | EMR 36、WOLF 19、BBY 18、SEDG 17、LCID 10 |

金額都正確；這些公司的估值不受影響（353 個估值基準前後相同）。

## 根因

- `period_type` 只看天數。Amazon 的 10-Q 每季都揭露過去 12 個月的淨利、營業現金流與資本支出，長度和一年相同。
- 會計年度起點由「年度」的起訖推得，所以每一季都多一個假的起點，季別幾乎都變成第 1 季。
- EMR 是另一種來源：2023-08 的 10-Q 附了併購對象的曆年營收。

## 修復方案（A）

- **A（採用，建議）**：10-Q 報告期末的 12 個月改標 `trailing_12m`；10-Q 的年度長度數字不再決定會計年度；10-K 的期末決定下一年度的起點。
- B：在 SQL 裡排除 AMZN。會漏掉以後加入的公司，不採用。

## 重爬與驗證

修復分支見 [PR #135](https://github.com/jeffrey82221/twstock_api/pull/135)。上線後重載 6 家公司的 `sec_update_list` 列（只讀本機檔案），重跑 Q169。

**2026-12-30 部署**（`d32c7f4`，5002 跑 `871da80`）：刪除並重載 6 家的 `sec_update_list`（只讀本機檔案）。AMZN 173 列由 `annual` 改為 `trailing_12m`；6 家合計 10,177 → 10,176 列，少的 1 列是 EMR 的單季推算值，來自 I066。Q169 8／8 → **closed**。
