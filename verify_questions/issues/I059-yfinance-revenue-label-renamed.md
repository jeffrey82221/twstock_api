---
id: I059
title: Yahoo 把台股季報的營收列從「Total Revenue」改名成「Operating Revenue」，adapter 只找「Total Revenue」→ yfinance 季財報的營收 TTM 與營業利益率全表 NULL
severity: S3                 # 一個來源的兩個欄位整欄缺值（MOPS 有營收）；不是錯值
dimension: 完整性
layer: L1（app/yfinance_source.py `_TYPE_MAP`；上游 L0 改名）
status: closed
pop_tables: [raw_quarterly_financials_yfinance, financial_quarterly_yfinance, raw_yearly_financials_yfinance, financial_yearly_yfinance]
seeds: [financial_quarter_yfinance_list, financial_year_yfinance_list]
found_by: [Q071（第 144 輪）]
---

## 症狀（附可重現的 SQL）

[Q071](../questions/Q071-yfinance-net-income-vs-company-reports.md) 第 144 輪 C3（yfinance 營收 TTM = MOPS 四季營收合計）**INCONCLUSIVE**，可比對 0（2026-12-05 第一次執行時可比對 3、PASS）。

```sql
SELECT count(*) AS n, count(revenue_ttm) AS revenue, count(operating_margin_pct) AS op_margin
FROM pop.financial_quarterly_yfinance
-- 14 列，營收 TTM 0、營業利益率 0（EPS、淨利 TTM 都有值）
```

`/api/company/2317/financials/yfinance?as_of=2026-11-14` → `"revenue_ttm_from_financial_statements": null, "operating_margin_pct": null`。

## 證據

- `yfinance 1.6.0` `Ticker('2317.TW').quarterly_financials`（2026-12-21）：35 個列標籤裡**沒有 `Total Revenue`**，營收在 `Operating Revenue`；2330.TW、2454.TW、2882.TW、1101.TW、6488.TWO 全部一樣（上市、上櫃、金控都改了）。
- `Operating Revenue` 的值 = MOPS 單季營收：2317 2026Q3 3,015,633,915 千元 vs MOPS 3,015,633.92 百萬元；2454 168,057.79、6488 14,870.75、1101 41,232.92 百萬元都一致。
- `app/yfinance_source.py` `_TYPE_MAP = {..., "Revenue": "Total Revenue"}`，`if yf_label not in qf.index: continue` → Revenue 0 列 → `_yf_anchored_ttm` 回 None，營業利益率（營業利益 ÷ 營收）也跟著 None。`tests/upstream/test_upstream_contracts.py` 的契約只要求四個標籤「任一」存在，所以沒擋到。

## 根因

**L0 → L1**：上游改了列標籤，adapter 寫死單一標籤、找不到時默默跳過。

## 同類掃描

- 同一個 endpoint 還有年度版 `raw_yearly_financials_yfinance`（年初 as_of），同樣受影響；目前 0 列（還沒有題目補爬），修好後補爬即正確。
- 其他 yfinance 標籤：`Basic EPS`（有，且缺季時有 earnings_history 備援，I039）、`Net Income`、`Operating Income` 都還在；股利走 `Ticker.dividends`，不用列標籤。
- 其他 adapter 沒有用 Yahoo 列標籤。

## 修復方案

- **方案 A（建議）**：Revenue 改成依序找 `Total Revenue`、`Operating Revenue`（第一個存在的），其他三個標籤不變；`_fetch_yfinance_sync` 對每個 FinMind type 取第一個存在的標籤。補單元測試（只有 `Operating Revenue` 的 frame）、上游契約測試把 `Operating Revenue` 列入。刪除重爬 `raw_quarterly_financials_yfinance` 14 列（每檔一次 Yahoo 呼叫）。
- 方案 B（不建議）：營收改用 MOPS。yfinance 是第二來源，用途正是和 MOPS 交叉比對（Q071 C3），換掉就失去獨立性。

## db/poc 規則檢查

不動 SQL，不適用。

## 修復紀錄

方案 A（[fixes/I059.md](../fixes/I059.md)）：Revenue 依序找 `Total Revenue`、`Operating Revenue`；補單元測試與上游契約。

## 重爬與驗證

- 14 列刪除重爬：營收 TTM 9 列有值（例：2317 2026-11-14 = MOPS 四季合計），5 列 NULL 是 I016 既有的 Yahoo 缺季。修復 agent 唯讀重跑 Q071 3／3（C3 可比對 3）。第 145 輪修復同步 Q071 **3／3**（C3 可比對 3）→ **closed**。

## 修復驗證失敗
