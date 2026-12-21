---
id: I060
title: FinMind 現金股利是「盈餘配息＋公積配息」兩個 float 直接相加，沒有捨入 → 3045 2024-07-08 現金股利 4.300000000000001
severity: S4                 # 顯示與精確比對問題，數值誤差 < 1e-15，不影響殖利率門檻
dimension: 精確性
layer: L1（app/service.py `_is_non_dividend_row`、`_pick_dividend`、`_dividend_row_to_event` 的 `+`）
status: closed
pop_tables: [dividend]
seeds: [dividend_event_list]
found_by: [Q068（第 147 輪，批次收尾的全 passing 唯讀掃描）]
---

## 症狀（附可重現的 SQL）

[Q068](../questions/Q068-dividend-yield-freshness-precision.md) C3（股利金額位數：FinMind ≤ 8 位小數，全表）第 147 輪 **FAIL 1**：

```sql
SELECT stk_code, reference_date, cash_dividend, stock_dividend FROM pop.dividend
WHERE cash_dividend::numeric <> round(cash_dividend::numeric, 8)
   OR stock_dividend::numeric <> round(stock_dividend::numeric, 8)
-- 3045 2024-07-08 cash_dividend 4.300000000000001（全表 89 列中 1 列）
```

## 證據

- FinMind `TaiwanStockDividend` 3045 2024（112 年度）：`CashEarningsDistribution` 3.6251、`CashStatutorySurplus` 0.6749——上游兩個欄位都是 4 位小數。
- `app/service.py` 把兩者相加：`(r.get("CashEarningsDistribution", 0) or 0) + (r.get("CashStatutorySurplus", 0) or 0)`；`3.6251 + 0.6749 = 4.300000000000001`（二進位浮點）。
- `/api/company/3045/dividend/history` 直接回 `"cash_dividend": 4.300000000000001`。

## 根因

**L1**：和 [I040](I040-ttm-float-sum-noise.md)（EPS TTM 四季相加）同一類——adapter 自己加總的推導值，沒有捨入到來源位數。Q068 C3 出題時全表沒有「兩個欄位都非 0」的事件，2026-12-20 重建後補進 3045 才出現。

## 同類掃描

| 推導欄位 | 位置 | 是否捨入 |
| --- | --- | --- |
| 現金股利（盈餘＋公積） | `_pick_dividend`、`_dividend_row_to_event` | **否** |
| 股票股利（盈餘＋公積） | 同上 | **否**（全表目前沒有雜訊，同樣會發生） |
| 非股利事件判斷 | `_is_non_dividend_row` | 只判斷是否為 0，不受影響 |
| yfinance 現金股利 | `Ticker.dividends` 單一值 | 不相加；`pop.dividend_yfinance` 53 列 ≤ 6 位 0 違規 |
| EPS TTM | `_sum_ttm` | 已捨入（I040） |

## 修復方案

- **方案 A（建議）**：新增 `_sum_amounts(a, b)`，回傳 `round(a + b, 8)`（TWSE 公告股利最多 8 位小數，Q068 C3 的位數約定），三處都改用它；單元測試用 3045 的真實值 3.6251＋0.6749 = 4.3。重爬 `dividend_event_list` 3045 2024-07-08 一列。
- **方案 B**：不改 API，在 `db/poc/dividend.sql` 用 `round(...::numeric, 8)`——要動 SQL 和 IMMV，範圍大，不建議。

## db/poc 規則檢查

方案 A 不動 SQL。

## 修復紀錄

方案 A（[fixes/I060.md](../fixes/I060.md)）：`_sum_amounts` 相加後捨入到 8 位，三處都改用；補 3 個單元測試（3045 真實值）。

## 重爬與驗證

- 1 列刪除重爬：`pop.dividend` 3045 2024-07-08 = 4.3。修復 agent 唯讀重跑 Q068 4／4（C3 0 違規）。第 148 輪修復同步 Q068 **4／4** → **closed**。
