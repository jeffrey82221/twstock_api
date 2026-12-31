---
id: I077
title: 董監持股被登成兩個數字黏在一起，變成幾十兆股
severity: S1
dimension: 合理性、準確性
layer: L0（經濟部登記原文）；L1 沒有辨識
status: closed
pop_tables: [openfun_company_board_seat]
seeds: [openfun_company_list]
found_by: [Q189（第 161 輪，出題時）]
---

## 症狀（附可重現的 SQL）

Q189 C4 **FAIL**。例如 5403 第 3 版董事長的持股是 64,486,956,286,695 股，公司全部只有約 7,368 萬股。

```sql
SELECT stk_code, version_no, seat_no, shares, available_date FROM pop.openfun_company_board_seat WHERE (stk_code, version_no) IN (('2108', 6), ('5403', 3), ('6291', 6), ('6906', 6), ('9918', 14)) ORDER BY shares DESC LIMIT 6
```

## 根因

2026-12-31 讀 OpenFun 的原始回應：原文就是 `64,486,956,286,695`、`28,443,681,685,833`、`3,150,661,506`，不是解析程式黏的。內容是新舊兩個股數接在一起（6448695＋6286695、2844368＋1685833、31506＋61506）。2108 多了 3 碼，6906 多了 3 個 0。下一版登記就恢復正常。

## 影響

5 家公司、6 席。算董監持股比率或挑「大股東坐鎮」時，這幾家會排到最前面。

## 修復方案

- **A（建議）**：解析時，一席的股數超過公司歷來最大的實收資本額（元），而且是同一席前後各版的 8 倍以上，就改成空值。不猜正確數字。
- B：拆回兩個數字。不採用：無法確定哪一個是現在的持股。

## 重爬與驗證

修復見 [PR #146](https://github.com/jeffrey82221/twstock_api/pull/146)。上線後重載這 5 家的 `openfun_company_list`，重跑 Q189、Q159、Q178。

2026-12-31：已部署（5002 更新到 `55d1213`）並重新載入，Q189 8／8 通過，關閉。
