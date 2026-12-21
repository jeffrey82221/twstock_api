---
id: I057
title: 取樣日落在當月時，題目只 JOIN `ohlcv_daily`（只有已結束的月份），當月取樣日的日 K 一律是 NULL → 決策掉掉最新一個取樣點、完整性斷言 FAIL
severity: S3                 # 決策少了最新一個取樣點（最有用的那一點）；不是錯值
dimension: 完整性
layer: L7（questions/Q024、Q049、Q018、Q028 的 SQL 與 crawl 區塊）
status: closed
pop_tables: [ohlcv_daily, ohlcv_daily_current, institutional_net_buy_sell, company_valuation]
seeds: [ohlcv_monthly_list, ohlcv_current_day_list]
found_by: [Q024（第 139 輪）, Q049（第 139 輪）]
---

## 症狀（附可重現的 SQL）

第 139 輪重建缺口集中重跑：[Q024](../questions/Q024-otc-semis-per-tpex.md) C1 FAIL 3、[Q049](../questions/Q049-foreign-flow-vs-price-calendar.md) C4 FAIL 5。違規列全部是 `as_of = 2026-12-05`。

```sql
SELECT i.stk_code, i.as_of, i.trade_date, o.close
FROM pop.institutional_net_buy_sell i
LEFT JOIN pop.ohlcv_daily o ON o.stk_code = i.stk_code AND o.trade_date = i.trade_date
WHERE i.stk_code IN ('2330','2317','2454','2882','1101') AND i.as_of >= DATE '2025-12-01' AND o.close IS NULL
-- 5 列，全部 as_of 2026-12-05、trade_date 2026-12-04
```

## 證據

- `hidden.ohlcv_monthly_list` 最後一個月是 2026-11（[I021](I021-ohlcv-current-month-frozen.md) 方案 B，使用者 2026-12-01 選定：月表只產生已結束的月份，當月日 K 由 `ohlcv_current_day_list` → `ohlcv_daily_current` 逐日處理；查「歷史＋當月」要讀兩張表的 `UNION`）。
- 法人、估值的月取樣 seed 本來就包含當月 5 日；卡片的 crawl `since` 沒有上界，第 139 輪補爬把 2026-12-05 那一列也補進來（真實的最新資料）。
- 這幾題的 SQL 只讀 `pop.ohlcv_daily`，沒讀 `ohlcv_daily_current`，crawl 也沒有 `ohlcv_current_day_list`：[Q011](../questions/Q011-technical-ma60-volatility.md) 在 I021 修復時改成 UNION，其他題沒有跟著改。上次 passing（2026-11-27 ～ 29）時當月取樣日還沒到，所以沒有露出。

## 根因

**L7**：I021 改了「當月日 K 在哪張表」的約定，只同步了 Q011；其他「月取樣表 JOIN 日 K」的題目仍只讀歷史表。資料本身正確（`ohlcv_daily_current` 有 12 月的日 K，最新 2026-12-18）。

## 同類掃描

- 讀 `pop.ohlcv_daily`、沒讀 `ohlcv_daily_current` 的卡片共 24 題；逐題唯讀跑斷言：除 Q024、Q049 外，**Q018 C1 FAIL 4**、**Q028 C1 FAIL 3**（同樣是 as_of 2026-12-05、trade_date 2026-12-04 沒有成交量）。其餘題目的窗口在 11 月以前結束或 SQL 有上界，不受影響。
- 估值、外資持股表本身的當月列不受影響（它們的 seed 每月 5 日一列、當天回溯，[I037](I037-mi-qfiis-today-empty-body-frozen.md)、I056 已處理）。

## 修復方案

- **方案 A（建議，沿用 I021 使用者決定）**：4 題的 SQL 把 `pop.ohlcv_daily` 改成 `(SELECT * FROM pop.ohlcv_daily UNION SELECT * FROM pop.ohlcv_daily_current)`；crawl 加 `ohlcv_current_day_list`（同一批股票，當月 1 號起；每天一次全市場 payload，所有股票共用）。決策用到真實的最新取樣日。
- 方案 B（不建議）：卡片 crawl 與斷言加上界（`until` = 卡片窗口結束日），不看當月。與「資料要盡量真實」（README §7.4）相反：最新一個取樣點正是決策最需要的。

## db/poc 規則檢查

不動 SQL view，不適用。

## 修復紀錄

方案 A（[fixes/I057.md](../fixes/I057.md)）：Q024、Q049、Q018、Q028 的 25 處 `pop.ohlcv_daily` 改讀 `ohlcv_daily UNION ohlcv_daily_current`；crawl 加 `ohlcv_current_day_list`（Q018 補月日 K、Q028 由 `crawl: []` 改成自足）。

## 重爬與驗證

- 補當月日 K 84 列（不刪列）。修復 agent 唯讀重跑：Q024 5／5、Q049 4／4、Q018 4／4、Q028 4／4。第 140 輪修復同步（帶補爬，0 列待補）：Q024 5／5、Q049 4／4、Q018 4／4、Q028 4／4 → **closed**。

## 修復驗證失敗
