---
id: I055
title: 上櫃估值沒有存 TPEx 公布的「財報年/季」：peQryDate 2025-01-02 起多了第 8 欄（例 115Q3），adapter 仍固定成 None，上櫃 2025 年起每列 financial_report_period 都是 NULL
severity: S3                 # 值本身沒錯，但缺了解讀所需的欄位（同 I025）：上櫃 PER／PBR 換季跳動無法判讀
dimension: 完整性
layer: L1（app/valuation_source.py `_parse_tpex_pe_payload`）
status: closed
pop_tables: [company_valuation]
seeds: [company_valuation_monthly_list]
found_by: [Q120（第 136 輪）]
---

## 症狀（附可重現的 SQL）

[Q120](../questions/Q120-otc-valuation-report-period.md) 第 136 輪：C1 FAIL 57（上櫃 2025-01-02 起每列都沒有財報基準季）、C3 FAIL 3（本益比、淨值比、殖利率、股利年度都 = TPEx 網頁，只有財報基準季是 NULL）。

```sql
SELECT b.market, count(*) AS n, count(v.financial_report_period) AS has_period
FROM (SELECT DISTINCT stk_code, data_date, financial_report_period FROM pop.company_valuation WHERE data_date IS NOT NULL) v
JOIN pop.company_basic_info_list b USING (stk_code) GROUP BY 1
-- 出題時：上櫃 42 列 0 列有值；上市 116 列 116 列有值
```

## 證據

- 直接讀 TPEx `peQryDate`（2026-12-21）：2024-12-30 `fields` 7 欄；**2025-01-02** 起 8 欄，多「財報年/季」（6488 2025-01-02 `113Q3`、2026-12-04 `115Q3`）。
- `app/valuation_source.py` `_parse_tpex_pe_payload` 只讀前 7 欄，`financial_report_period` 寫死 None；註解寫「TPEx peQryDate 沒有財報年/季」（I025 當時正確）。
- TPEx 格式 `115Q3`、TWSE BWIBBU 格式 `115/3`：同一欄兩種格式，要正規化。

## 根因

**L1**：上游 2025-01 加欄，adapter 沒有跟上。

## 同類掃描

- 其他用固定欄位位置解析 TPEx 的 adapter：`foreign_ownership`（TPEx qfii）、`ohlcv`（dailyQuotes）都以欄位名稱或已驗證的位置解析，Q113 C6、Q119 C3／C4 與第 136 輪的 STOCK_DAY_ALL、TPEx 月營收比對都相符。
- TPEx peQryDate 其他欄位：本益比、淨值比、殖利率、股利年度三天 golden 全部相符（Q120 C3）。

## 修復方案

- **方案 A（建議）**：讀第 8 欄，`115Q3` → `115/3`；TPEx 日檔快取換 key（`tpex_v2`）讓修好的 parser 重讀上游；上櫃 2025-01-02 起的估值列刪除重爬（含重建後還沒補的列）。
- 方案 B（不建議）：在 db/poc 把 TPEx 格式轉成 TWSE 格式。格式差異是 adapter 的責任（rule：raw 存 API 正規化後的回應）。

## db/poc 規則檢查

不動 SQL，不適用。

## 修復紀錄

方案 A（`1892475`，[fixes/I055.md](../fixes/I055.md)）：讀第 8 欄、`115Q3` → `115/3`；TPEx 日檔快取 key 換成 `tpex_v2`。CI run 50670552066 通過。

## 重爬與驗證

- 5 檔上櫃 2025-01 起刪 58 列、插 120 列（含重建後沒補的 62 列）；120 列財報基準季全部有值。
- 第 137 輪 Q120 **4／4**（C1 修前 FAIL 57、C3 FAIL 3）；決策 6488 從「基準不明」改成「偏貴」。

## 修復驗證失敗
