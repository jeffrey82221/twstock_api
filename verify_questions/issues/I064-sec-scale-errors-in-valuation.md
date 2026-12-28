---
id: I064
title: SEC 申報把營收標成 0、股數或 EPS 差一千倍 → ETN 的市銷率、GPC 與 BE 的本益比算錯
severity: S2                 # 錯值會排到「最便宜」的最前面；BE 是目前的錯值
dimension: 合理性
layer: L1（`app/sec_edgar_source.py` 選科目與單位核對有漏洞）
status: closed
pop_tables: [us_stock_valuation_basis, us_stock_valuation_daily, sec_financial]
seeds: [us_stock_update_list, sec_update_list]
found_by: [Q150（第 151 輪，第一次執行）]
---

## 症狀（附可重現的 SQL）

[Q150](../questions/Q150-us-valuation-extreme-multiples.md) C1 **FAIL 8**、C2 **FAIL 4**、C3 **FAIL 1**、C4 **FAIL 2**。

```sql
SELECT symbol, basis_date, revenue_ttm, net_income_ttm FROM pop.us_stock_valuation_basis
WHERE (symbol, basis_date) IN (('ETN', '2015-04-30'), ('GPC', '2013-02-27'), ('BE', '2026-10-23'))
```

| 公司 | 期間 | 結果 |
| --- | --- | --- |
| ETN | 2013-09-09 ～ 2018-02-28 | 近四季營收是 0、負數或只剩零頭；市銷率空白或過大 |
| GPC | 2012-11-09 ～ 2014-08-05 | 近四季淨利差到一千倍；本益比多半約為正常的 14 倍，或空白 |
| BE | 2025-10-29 ～ 目前 | 近四季淨利 ±880 億美元；2026-10-23 起本益比低於 1 |
| MPWR | 2011-10-28 ～ 2012-05-08 | 市值、本益比空白（同一個根因） |

## 證據

- ETN 2013–2016 年的 10-K 同時有 `Revenues` = 0（母公司單獨報表）與 `SalesRevenueNet`（全公司銷貨收入）。
- GPC 2012-11 ～ 2013-05、MPWR 2011-10、SSYS 2023 年的申報把稀釋股數以千股填寫；同一份申報的淨利 ÷ EPS 差一千倍。
- BE 2025-10-28 的 10-Q 把 EPS −0.10 填成 −100；2026-10-22 的 10-Q 更正為 −0.10。

## 根因

1. `_choose` 只看科目順序，0 也算有值。
2. 股數的單位核對要有母公司淨利；只申報合併淨利的公司沒有核對。
3. EPS 沒有單位核對。更正後的正確值反而被標成可疑。

## 同類掃描

用修正後的程式重算全部 220 個 CIK 與 217 家估值：財報版本只有 BE、ETN、GPC、MPWR、SSYS 改變，估值只有前 4 家改變（1,761 個公司日）。

## 修復方案（A）

- **A（採用）**：候選有非 0 的數字時不取 0；股數改用合併淨利核對；新增 EPS 核對。錯的數字標 `scale_suspect`，估值不採用。
- **B（不採用）**：自動乘或除一千。無法每次都確定哪一個數字錯。

## 修復紀錄

- PR #121（`a252476`）2026-12-29 部署：重啟 5002，重算 BE、ETN、GPC、MPWR，刪除並重載 5 家的 `sec_update_list`（7 列）。第 152 輪修復同步：Q150 C1、C3、C4 PASS，Q136 4／4、Q138 12／12、Q148 9／9；C2 剩下的 2 列是另一個根因，改由 I065 追蹤 → **closed**。

## 重爬與驗證

修復分支與上線步驟見 `fixes/I064.md`。上線後重跑 Q150、Q136、Q138、Q148。
