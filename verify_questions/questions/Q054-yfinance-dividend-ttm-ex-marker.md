---
id: Q054
title: 2330、2317、2454、2882、1101 近 12 個月現金股利比前 12 個月多還是少？yfinance 股利拿得到、有效、除息日在 TWSE 有標記、開盤落在參考價內嗎？
strategy: income             # §5.1 股利
status: passing
stocks: ["2330", "2317", "2454", "2882", "1101"]
window: {since: 2024-11-30, until: 2026-11-29}
pop_tables: [dividend_yfinance, ohlcv_daily]
crawl:                       # 出題時（2026-11-29）5 檔 2024-12 起的 yfinance 股利事件都已爬（Q014、Q020）；2026-12-21 依 §10.7 第 6 條改成自足（清空前假設資料已在庫）
  - seed: dividend_event_yfinance_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["reference_date"]
    since: 2024-11-29
    budget: 40               # yfinance；兩個 12 個月窗口
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["month_start_date"]
    since: 2025-12-01
    budget: 60               # TWSE STOCK_DAY；C 的可比對（除息日有日 K）
issues: []
last_run: 2026-11-30
---

## 決策情境
用 yfinance 的除息日與現金股利，近 12 個月（2025-11-30 ～ 2026-11-29）合計 > 前 12 個月 → 「股利成長」，存股名單加分；< 前 12 個月 → 「股利縮水」；相等 → 不判斷。用 12 個月窗口而不是曆年，因為 2330 季配、2454 半年配，曆年切會少一次。

邊界案例：2330 季配息（尾數 .0000x 是 yfinance 的還原誤差，[I003](../issues/I003-yfinance-dividend-adjusted.md) 已修的殘留量級）；1101 虧損仍配息；上櫃股不在本題（yfinance 上櫃股利有錯值，[I026](../issues/I026-yfinance-otc-dividend-wrong-and-missing.md)）。

## 決策 SQL
```sql
WITH d AS (
  SELECT DISTINCT stk_code, reference_date, cash_dividend FROM pop.dividend_yfinance
  WHERE stk_code IN ('2330','2317','2454','2882','1101') AND cash_dividend > 0
)
SELECT stk_code,
       round(sum(cash_dividend) FILTER (WHERE reference_date > DATE '2025-11-29' AND reference_date <= DATE '2026-11-29'), 2) AS recent_12m,
       round(sum(cash_dividend) FILTER (WHERE reference_date > DATE '2024-11-29' AND reference_date <= DATE '2025-11-29'), 2) AS prior_12m,
       CASE WHEN round(sum(cash_dividend) FILTER (WHERE reference_date > DATE '2025-11-29'), 2)
               > round(sum(cash_dividend) FILTER (WHERE reference_date > DATE '2024-11-29' AND reference_date <= DATE '2025-11-29'), 2) THEN '股利成長'
            WHEN round(sum(cash_dividend) FILTER (WHERE reference_date > DATE '2025-11-29'), 2)
               < round(sum(cash_dividend) FILTER (WHERE reference_date > DATE '2024-11-29' AND reference_date <= DATE '2025-11-29'), 2) THEN '股利縮水'
            ELSE '不判斷' END AS signal
FROM d GROUP BY stk_code ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 availability — yfinance 股利的 raw 都是 found=true，沒有 source_errors（全表）
```sql
SELECT stk_code, as_of, dividend->>'found' AS found, dividend ? 'source_errors' AS has_errors
FROM pop.raw_dividend_yfinance
WHERE dividend IS NULL OR dividend->>'found' <> 'true' OR dividend ? 'source_errors'
```

### C2 validity — 金額不為負且現金股利 < 100 元、除息日有值且等於基準日（全表）
yfinance 只給一個日期（除息日），adapter 同時寫進 `reference_date` 與 `cash_ex_dividend_date`。出題時全表 487 列、297 檔、0 違規。
```sql
SELECT stk_code, reference_date, cash_ex_dividend_date, cash_dividend, stock_dividend
FROM pop.dividend_yfinance
WHERE cash_dividend < 0 OR cash_dividend > 100 OR stock_dividend < 0
   OR cash_ex_dividend_date IS NULL OR cash_ex_dividend_date <> reference_date
```

### C3 cross-source — yfinance 的除息日，在 TWSE 日 K 上都是除權息日（漲跌價差 NULL）（全表，有日 K 的事件）
兩個不同上游：Yahoo Finance vs TWSE STOCK_DAY／TPEx。範圍與 [Q051](Q051-ex-dividend-day-reference.md) C1（FinMind）不同。出題時 60 個事件、0 違規。
```sql
WITH d AS (SELECT DISTINCT stk_code, reference_date AS ex FROM pop.dividend_yfinance WHERE cash_dividend > 0)
SELECT d.stk_code, d.ex, o.close, o.change
FROM d JOIN pop.ohlcv_daily o ON o.stk_code = d.stk_code AND o.trade_date = d.ex
WHERE o.change IS NOT NULL
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM (SELECT DISTINCT stk_code, reference_date AS ex FROM pop.dividend_yfinance WHERE cash_dividend > 0) d
JOIN pop.ohlcv_daily o ON o.stk_code = d.stk_code AND o.trade_date = d.ex
```

### C4 reasonableness — 除息日開盤價落在 yfinance 參考價（前一日收盤 − 現金股利）的 ±10% 內（全表，2015-06 起有日 K 的事件）
門檻理由同 [Q051](Q051-ex-dividend-day-reference.md) C2（漲跌幅限制）。yfinance 金額若是還原值或單位錯（[I003](../issues/I003-yfinance-dividend-adjusted.md) 類），參考價會偏。
```sql
WITH d AS (
  SELECT DISTINCT stk_code, reference_date AS ex, cash_dividend FROM pop.dividend_yfinance
  WHERE cash_dividend > 0 AND reference_date >= DATE '2015-06-01'
)
SELECT d.stk_code, d.ex, d.cash_dividend, p.close AS prev_close, o.open,
       round(100 * (o.open / (p.close - d.cash_dividend) - 1), 2) AS open_vs_ref_pct
FROM d
JOIN pop.ohlcv_daily o ON o.stk_code = d.stk_code AND o.trade_date = d.ex
CROSS JOIN LATERAL (SELECT close FROM pop.ohlcv_daily p WHERE p.stk_code = d.stk_code AND p.trade_date < d.ex AND p.close IS NOT NULL
                    ORDER BY p.trade_date DESC LIMIT 1) p
WHERE o.open IS NOT NULL AND abs(o.open / (p.close - d.cash_dividend) - 1) > 0.10
```

### C5 point-in-time — 除息日不晚於取樣日（全表）
```sql
SELECT stk_code, as_of, reference_date FROM pop.dividend_yfinance WHERE reference_date > as_of
```

### C6 completeness — 5 檔在兩個 12 個月窗口都至少有一筆 yfinance 現金股利（決策的分子分母）
第 44 輪補：`run_checks.py` 的 §5.2 檢查發現本題沒有完整性斷言。窗口內沒有事件時決策會把「沒爬到」當成「股利縮水」。
```sql
SELECT s.stk_code, w.label
FROM unnest(ARRAY['2330','2317','2454','2882','1101']) AS s(stk_code)
CROSS JOIN (VALUES ('recent', DATE '2025-11-29', DATE '2026-11-29'), ('prior', DATE '2024-11-29', DATE '2025-11-29')) AS w(label, after_d, until_d)
WHERE NOT EXISTS (SELECT 1 FROM pop.dividend_yfinance y WHERE y.stk_code = s.stk_code AND y.cash_dividend > 0
                  AND y.reference_date > w.after_d AND y.reference_date <= w.until_d)
```

## 已知限制
- 沒有 `accuracy`：yfinance 股利的 accuracy 見 [Q014](Q014-cash-dividend-accuracy.md) C2（draft）與 [I026](../issues/I026-yfinance-otc-dividend-wrong-and-missing.md)（上櫃錯值）。C4 的 ±10% 抓不到小金額錯值（[I026](../issues/I026-yfinance-otc-dividend-wrong-and-missing.md) 的 5483 錯 2.37 元，只讓參考價偏 2%）。
- yfinance 只收了 297 檔、487 個事件；2025、2026 兩年都有事件的上市股只有 6 檔，不足以做全市場的股利成長比例。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1–C5 0 違規（C6 第 44 輪補，0 違規），C3 可比對 60 個事件 |
| 2026-11-30 | PASS | [run](../runs/2026-11-30_Q054.md) | 6／6 PASS；2330、2317 股利成長（TWT49U 抽查 10 事件相符） |
| 2026-12-21 | PASS 6／6 | [r147](../runs/2026-12-21_Q054_r147.md) | §10.7 第 6 條：原本 `crawl: []`（清空前資料已在庫），第 146 輪寫成自足的 crawl 區塊後重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
