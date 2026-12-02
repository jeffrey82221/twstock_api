---
id: I036
title: 股本變動（現金增資）時，TWSE／TPEx PER 反推的 EPS（期末股數）低於公告 EPS（加權平均股數）：6488 2024-12～2025-02 差 4.9%，Q001 C6 違規
severity: S3                 # 值是上游定義，不是錯值；但 C6 的 2% 容忍度會把它判成不一致，決策（PER 百分位）不受影響
dimension: 一致性
layer: L0（TWSE／TPEx PER 口徑）＋L7（Q001 C6 的期望值）
status: diagnosed
pop_tables: [company_valuation, mops_quarterly_financials]
seeds: [company_valuation_monthly_list, mops_quarterly_financials_quarter_list]
found_by: [第 52 輪指令 7 回歸（Q007 補爬 6488 的舊季度後 C6 多了可比對列）]
---

## 症狀（附可重現的 SQL）

[Q001](../questions/Q001-valuation-per-percentile.md) C6（估值隱含 EPS = MOPS 近四季單季 EPS，誤差 2%）：

| as_of | TPEx 隱含 EPS | MOPS 近四季（2023Q4–2024Q3） | 比值 |
| --- | ---: | ---: | ---: |
| 2024-12-05 | 28.896 | 30.38 | 0.951 |
| 2025-01-05 | 28.900 | 30.38 | 0.951 |
| 2025-02-05 | 28.901 | 30.38 | 0.951 |

這 3 列以前不可比對：Q007 這輪補爬了 6488 的 2023–2024 季報。

## 證據

- MOPS 單季 EPS 與 t163sb04 累計值相符（2026-12-02 直接 POST）：2023 全年 45.41、前三季 35.22 → 2023Q4 10.19 ✓；2024 前三季 20.19 = 8.10＋5.94＋6.15 ✓。MOPS 這邊沒錯。
- 6488 發行股數（`/api/company/6488/foreign-ownership`，TPEx qfii）：2023-12-05 436,113,725 → 2024-06-05 478,113,725（＋9.6%，2024 上半年現金增資）。
- 公告 EPS 用加權平均股數（這四季約 455 百萬股），TPEx 的 PER 用期末股數（478.1 百萬股）：455 ÷ 478 ≈ 0.952，和觀察到的 0.951 一致。
- 與 [I020](I020-2882-twse-per-eps-vs-mops.md) 同一個上游定義（TWSE／TPEx 的每股盈餘 ≈ 近四季淨利 ÷ 期末實收資本額／10）：I020 是特別股，本 issue 是股數變動。

## 根因

- **L0**：交易所 PER 的分母用期末股數，公告 EPS 用加權平均股數；股本在四季內變動時兩者必然不同。
- **L7**：Q001 C6 以「隱含 EPS = 公告 EPS（±2%）」為期望值，只對股本不變、沒有特別股的公司成立。

## 同類掃描

- [Q010](../questions/Q010-financial-holding-valuation.md) C2 已依 I020 改成比值區間（特別股），但沒有處理股數變動。
- 其他用 `eps_ttm` 對 MOPS 的斷言：§6.1 範例 C4（README）、Q001 C6、Q010 C2。

## 修復方案

- Q001 C6（與 §6.1 範例 C4）改成區間：比值下限 = 四季期初發行股數 ÷ 期末發行股數 − 1%（`foreign_ownership.issued_shares` 取 as_of 與 12 個月前），上限 1.02；沒有股數變動、沒有特別股時仍是 ±2%。需要 `foreign_ownership` 有 12 個月前的列（補爬 3 檔 × 數個月，TWSE／TPEx 預算內）。
- 與 Q010 C2 的特別股區間合併成同一個寫法。
- 不改程式。

## db/poc 規則檢查

不動 SQL，不適用。

## 修復紀錄

## 重爬與驗證
