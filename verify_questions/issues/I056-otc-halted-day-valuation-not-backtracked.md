---
id: I056
title: 上櫃停止買賣日的估值是空的：TPEx peQryDate 不列當天停止買賣的股票，`get_company_valuation` 視為「不在涵蓋範圍」回 404，不像上市停牌日回溯到最近交易日 → 8932 2026-03-05、5904 2026-08-05 凍結成 NULL
severity: S3                 # 少數月份的估值缺值；上市、上櫃同一情境結果不同
dimension: 完整性
layer: L1（app/valuation_source.py `get_company_valuation`）
status: closed
pop_tables: [raw_company_valuation, company_valuation]
seeds: [company_valuation_monthly_list]
found_by: [Q121（第 138 輪）]
---

## 症狀（附可重現的 SQL）

[Q121](../questions/Q121-valuation-halted-day-cross-market.md) 第 138 輪 C1 FAIL 2。

```sql
SELECT r.stk_code, r.as_of FROM pop.raw_company_valuation r JOIN pop.company_basic_info_list b USING (stk_code)
WHERE r.company_valuation IS NULL
-- 8932 2026-03-05、5904 2026-08-05（上櫃）；上市 0 列
```

`/api/company-valuation?stock_id=8932&date=2026-03-05` → 404 `stock_id_not_listed`。

## 證據

- TPEx peQryDate 2026-03-05（878 列）沒有 8932、2026-08-05（888 列）沒有 5904；兩檔其他月份都在。`/api/ohlcv` 8932 2026-03-02 ～ 03-06、5904 2026-08-03 ～ 06 沒有任何列（整週沒有成交，停止買賣）。
- `get_company_valuation`：`row is None` → 直接 `stock_id_not_listed`（docstring：「BWIBBU_d 每個交易日都列出全部上市股，當天沒有就代表不在涵蓋範圍」）。上市停牌日 BWIBBU 照列、收盤價「---」，由 no_price 回溯（[Q082](../questions/Q082-trading-halt-cross-table.md) 2884 2025-11-05）；上櫃停牌日不在表裡，走不到回溯。
- `retry_failed.py` 每次都會重打這 2 列、再拿到 404。

## 根因

**L1**：「不在當天表裡 = 不在涵蓋範圍」只對 TWSE 成立；TPEx 不列停止買賣的股票。

## 同類掃描

- 全表（Q121 C1）：只有這 2 列；上市 0 列。
- 其他以「當天全市場表」查單股的上櫃 adapter：`foreign_ownership`（TPEx qfii，停牌股照列）、`ohlcv`（停牌日本來就沒有成交列，正確）；`institutional`（上櫃三大法人沒有成交 = 0 列，Q082 已規定 NULL）。

## 修復方案

- **方案 A（建議）**：上櫃當天不在表裡時，在既有的回溯窗口（14 天）內往前找這檔最近一個有列的交易日（與 no_price 回溯同語意）；窗口內都沒有才回 `stock_id_not_listed`。上市行為不變。重爬 2 列。
- 方案 B（不建議）：上櫃停牌日用 dailyQuotes 判斷停牌、另外回「halted」原因。多一個 reason，而上市停牌日已經是回溯，兩市場語意會不同。

## db/poc 規則檢查

不動 SQL，不適用。

## 修復紀錄

方案 A（`7663cf4`，[fixes/I056.md](../fixes/I056.md)）：上櫃當天不在 peQryDate 時在 14 天回溯窗口內往前找；上市不變。

## 重爬與驗證

- 2 列刪除重爬：8932 2026-03-05 → 資料日 02-24（PER 54.36）、5904 2026-08-05 → 07-29（PER 211.76 = TPEx 公布值）。
- 第 138 輪同輪修復同步 Q121 **2／2**（C1 修前 FAIL 2）。

## 修復驗證失敗
