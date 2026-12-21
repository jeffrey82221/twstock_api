---
id: Q051
title: 2330、2317、2454、2882、1101 最近一次除息日當天收盤是否站上參考價？FinMind 的除息日在 TWSE 日 K 上有除息標記、開盤價落在參考價的漲跌幅內嗎？
strategy: income             # §5.1 股利
status: passing
stocks: ["2330", "2317", "2454", "2882", "1101"]
window: {since: 2026-06-01, until: 2026-09-30}
pop_tables: [dividend, ohlcv_daily]
crawl:                       # 出題時（2026-11-29）5 檔 2026 年的除息事件與 6–9 月日 K 都已爬（Q014、Q020、Q042）；2026-12-21 依 §10.7 第 6 條改成自足（清空前假設資料已在庫）
  - seed: company_finmind_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    budget: 5               # FinMind 股利歷史
  - seed: dividend_event_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["reference_date"]
    since: 2026-01-01
    budget: 15               # FinMind；2026 年的除息事件
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["month_start_date"]
    since: 2026-05-01
    until: 2026-09-01
    budget: 25               # TWSE STOCK_DAY；6～9 月除息日與前一交易日
issues: []
last_run: 2026-11-29
---

## 決策情境
最近一次除息日的收盤價 ≥ 除息參考價（前一日收盤 − 現金股利）→ 「當日填息」，填息力道強，列入股利再投入候選；< 參考價 → 「當日貼息」，不加碼。

邊界案例：2882 金控、1101 低價股（股利 0.8 元）、2454 高價股（股利 24.5 元）；2330 季配息（9 月）。

## 決策 SQL
```sql
WITH d AS (
  SELECT DISTINCT ON (stk_code) stk_code, cash_ex_dividend_date AS ex, cash_dividend
  FROM pop.dividend
  WHERE stk_code IN ('2330','2317','2454','2882','1101') AND cash_dividend > 0 AND cash_ex_dividend_date IS NOT NULL
  ORDER BY stk_code, cash_ex_dividend_date DESC
)
SELECT d.stk_code, d.ex, round(d.cash_dividend, 4) AS cash_dividend, p.close AS prev_close,
       round(p.close - d.cash_dividend, 2) AS reference_price, o.close AS ex_day_close,
       CASE WHEN o.close >= p.close - d.cash_dividend THEN '當日填息' ELSE '當日貼息' END AS signal
FROM d
JOIN pop.ohlcv_daily o ON o.stk_code = d.stk_code AND o.trade_date = d.ex
CROSS JOIN LATERAL (SELECT close FROM pop.ohlcv_daily p WHERE p.stk_code = d.stk_code AND p.trade_date < d.ex AND p.close IS NOT NULL
                    ORDER BY p.trade_date DESC LIMIT 1) p
ORDER BY d.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 cross-source — FinMind 的現金除息日，在 TWSE 日 K 上都是除權息日（漲跌價差標 X，解析成 NULL）（全表，有日 K 的事件）
兩個不同上游：除息日來自 FinMind（`app/sources.py`），除息標記來自 TWSE STOCK_DAY／TPEx（`app/ohlcv_source.py`）。FinMind 的日期錯一天（例：拿基準日或發放日當除息日）時，那天的漲跌會有數字。出題時 59 個事件、0 違規。
```sql
WITH d AS (
  SELECT DISTINCT stk_code, cash_ex_dividend_date AS ex FROM pop.dividend
  WHERE cash_ex_dividend_date IS NOT NULL AND cash_dividend > 0
)
SELECT d.stk_code, d.ex, o.close, o.change
FROM d JOIN pop.ohlcv_daily o ON o.stk_code = d.stk_code AND o.trade_date = d.ex
WHERE o.change IS NOT NULL
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM (SELECT DISTINCT stk_code, cash_ex_dividend_date AS ex FROM pop.dividend
                      WHERE cash_ex_dividend_date IS NOT NULL AND cash_dividend > 0) d
JOIN pop.ohlcv_daily o ON o.stk_code = d.stk_code AND o.trade_date = d.ex
```

### C2 reasonableness — 除息日開盤價落在參考價（前一個有收盤的交易日收盤 − 現金股利）的 ±10% 內（全表，有日 K 的事件）
門檻理由：漲跌幅限制是參考價的 ±10%（2015-06 起），開盤不可能超出；出題時 59 個事件最大偏離 4.54%（5483 2026-07-23）。現金股利的單位錯（例：千元、或配股當成配息）會讓參考價偏一大截。
```sql
WITH d AS (
  SELECT DISTINCT stk_code, cash_ex_dividend_date AS ex, cash_dividend FROM pop.dividend
  WHERE cash_ex_dividend_date IS NOT NULL AND cash_dividend > 0 AND cash_ex_dividend_date >= DATE '2015-06-01'
)
SELECT d.stk_code, d.ex, d.cash_dividend, p.close AS prev_close, round(p.close - d.cash_dividend, 2) AS reference_price, o.open,
       round(100 * (o.open / (p.close - d.cash_dividend) - 1), 2) AS open_vs_ref_pct
FROM d
JOIN pop.ohlcv_daily o ON o.stk_code = d.stk_code AND o.trade_date = d.ex
CROSS JOIN LATERAL (SELECT close FROM pop.ohlcv_daily p WHERE p.stk_code = d.stk_code AND p.trade_date < d.ex AND p.close IS NOT NULL
                    ORDER BY p.trade_date DESC LIMIT 1) p
WHERE o.open IS NOT NULL AND abs(o.open / (p.close - d.cash_dividend) - 1) > 0.10
```

### C3 completeness — 5 檔在 2026 年都有一筆現金除息事件，且日 K 有除息日那天
```sql
SELECT s.stk_code
FROM unnest(ARRAY['2330','2317','2454','2882','1101']) AS s(stk_code)
WHERE NOT EXISTS (
  SELECT 1 FROM pop.dividend d JOIN pop.ohlcv_daily o ON o.stk_code = d.stk_code AND o.trade_date = d.cash_ex_dividend_date
  WHERE d.stk_code = s.stk_code AND d.cash_dividend > 0 AND d.cash_ex_dividend_date >= DATE '2026-01-01')
```

### C4 validity — 股利金額不為負且在合理上限內，公告日 ≤ 除息日 ≤ 發放日（全表）
出題時全表 94 列、0 違規。
```sql
SELECT stk_code, reference_date, cash_dividend, stock_dividend, announcement_date, cash_ex_dividend_date, cash_payment_date
FROM pop.dividend
WHERE cash_dividend < 0 OR stock_dividend < 0 OR cash_dividend > 100 OR stock_dividend > 10
   OR announcement_date > cash_ex_dividend_date OR cash_ex_dividend_date > cash_payment_date
```

## 已知限制
- 反方向（日 K 標 X 的日子都有 FinMind 事件）不成立，不寫成斷言：股利歷史期間內 61 個 X 日有 59 個對得上；另 2 個（2317 2025-07-31、1101 2025-08-14）不在 TWSE 除權除息計算結果表（TWT49U）裡，前一天都是成交量 0、價格空白的列（2317 2025-07-30、1101 2025-08-13），TWSE 在全天無成交後的隔天也不給漲跌價差。原因（停牌或其他）未查。
- 沒有 `accuracy`：股利金額的 accuracy 由 [Q014](Q014-cash-dividend-accuracy.md)（draft，[I024](../issues/I024-dividend-rights-issue-as-event.md)）、[Q031](Q031-otc-dividend-accuracy-tpex.md) 負責。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1–C4 0 違規，C1 可比對 59 個事件；2330、2882 當日填息 |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q051.md) | 4／4 PASS；2330、2882 當日填息（TWT49U 抽查相符） |
| 2026-12-21 | PASS 4／4 | [r147](../runs/2026-12-21_Q051_r147.md) | §10.7 第 6 條：原本 `crawl: []`（清空前資料已在庫），第 146 輪寫成自足的 crawl 區塊後重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
