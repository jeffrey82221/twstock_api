---
id: Q068
title: 2330、2412、2886 近 12 個月現金股利殖利率是否超過 4%？兩條股利路徑的最新除息事件夠新、金額位數沒有被換算、公告早於除息嗎？
strategy: dividend           # §5.1 股利
status: passing
stocks: ["2330", "2412", "2886"]
window: {since: 2025-06-01, until: 2026-12-04}
pop_tables: [dividend, dividend_yfinance, ohlcv_daily_current]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: company_finmind_list
    filters: {stk_code: ["2330", "2412", "2886"]}
    budget: 3                # FinMind 除息歷史（事件母體），每檔一次
  - seed: dividend_event_list
    filters: {stk_code: ["2330", "2412", "2886"]}
    order_by: ["reference_date"]
    since: 2025-06-01
    budget: 10               # 2330 季配 6 次 + 2412、2886 年配各 2 次（FinMind 合計 13 ≤ 20）
  - seed: dividend_event_yfinance_list
    filters: {stk_code: ["2330", "2412", "2886"]}
    order_by: ["reference_date"]
    since: 2025-06-01
    budget: 11  # 2026-12-21 第 141 輪：重建缺口 11 列，原 10
  - seed: ohlcv_current_day_list
    filters: {stk_code: ["2330", "2412", "2886"]}
    order_by: ["trade_date"]
    since: 2026-12-04
    budget: 11                # 決策用 12-04 收盤價（2330 已在 Q065 補過）  # 2026-12-21 第 141 輪：重建缺口 11 列，原 3
issues: [I060]
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-05（週六），收盤價用 12-04。近 12 個月（除息日在 (T − 365, T]）現金股利合計 ÷ 12-04 收盤價 > 4% → 列入存股觀察；否則不動作。只用 T 當天已除息的事件（還沒除息的已公告股利不算，§13.3 第 1 條）。

邊界案例：
- 2330 季配：近 12 個月有 4 次（2025-12、2026-03、06、09），金額到小數第 8 位（7.00000137，TWSE 依流通股數換算）。
- 2412 年配，2886 年配（金控）。
- 兩條路徑：FinMind（`dividend`，有公告日）、yfinance（`dividend_yfinance`，沒有公告日、金額捨入到 6 位、上櫃有 I026）。決策用 FinMind，yfinance 只驗 freshness 與位數。

PIT：除息日與現金股利在公告後不會改，`announcement_date ≤ T` 就能用；但事件母體（`raw_dividend_history`／`_yfinance`）每檔只抓一次「整段歷史」，**之後的新事件要重新抓歷史才會出現**，C1、C2 守這件事。

## 決策 SQL
```sql
WITH t AS (SELECT DATE '2026-12-05' AS d),
dv AS (
  SELECT DISTINCT d.stk_code, d.cash_ex_dividend_date, d.cash_dividend
  FROM pop.dividend d, t
  WHERE d.stk_code IN ('2330','2412','2886') AND d.cash_dividend > 0
    AND d.cash_ex_dividend_date > t.d - 365 AND d.cash_ex_dividend_date <= t.d AND d.announcement_date <= t.d
), px AS (
  SELECT stk_code, close FROM pop.ohlcv_daily_current WHERE stk_code IN ('2330','2412','2886') AND trade_date = DATE '2026-12-04'
)
SELECT px.stk_code, count(dv.cash_dividend) AS n_events, round(sum(dv.cash_dividend), 4) AS ttm_cash, px.close,
       round(100 * sum(dv.cash_dividend) / px.close, 2) AS yield_pct,
       CASE WHEN sum(dv.cash_dividend) / px.close > 0.04 THEN '列入存股觀察' ELSE '不動作' END AS signal
FROM px LEFT JOIN dv ON dv.stk_code = px.stk_code
GROUP BY px.stk_code, px.close ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 freshness — FinMind 路徑：每檔最新的除息事件距今天不超過一個配息週期（季配 120 天、年配 400 天）
事件母體 `dividend_event_list` 來自 `raw_dividend_history`（每檔一列、抓一次整段歷史就被 IMMV 凍結）。最新事件太舊 = 歷史在那之後沒有重抓，新的除息事件不會進來（不是上游沒配息）。2330 季配（最近 2026-09-16），2412、2886 年配。
```sql
WITH t AS (SELECT (now() AT TIME ZONE 'Asia/Taipei')::date AS d),
s(stk_code, max_gap) AS (VALUES ('2330', 120), ('2412', 400), ('2886', 400))
SELECT s.stk_code, max(d.reference_date) AS latest_event, t.d - max(d.reference_date) AS days_ago, s.max_gap
FROM s CROSS JOIN t
LEFT JOIN pop.dividend d ON d.stk_code = s.stk_code AND d.reference_date <= t.d
GROUP BY s.stk_code, s.max_gap, t.d
HAVING max(d.reference_date) IS NULL OR t.d - max(d.reference_date) > s.max_gap
```

### C2 freshness — yfinance 路徑：同 C1 的規則
```sql
WITH t AS (SELECT (now() AT TIME ZONE 'Asia/Taipei')::date AS d),
s(stk_code, max_gap) AS (VALUES ('2330', 120), ('2412', 400), ('2886', 400))
SELECT s.stk_code, max(d.reference_date) AS latest_event, t.d - max(d.reference_date) AS days_ago, s.max_gap
FROM s CROSS JOIN t
LEFT JOIN pop.dividend_yfinance d ON d.stk_code = s.stk_code AND d.reference_date <= t.d
GROUP BY s.stk_code, s.max_gap, t.d
HAVING max(d.reference_date) IS NULL OR t.d - max(d.reference_date) > s.max_gap
```

### C3 precision — 股利金額的位數：FinMind 不超過 8 位小數（TWSE 公告位數）、yfinance 不超過 6 位（全表）
更細的位數代表被浮點運算或還原換算過（I003：yfinance 曾以分割、配股還原）；FinMind 少於 8 位是正常的（2412 公告 5.2）。
```sql
SELECT 'finmind' AS src, stk_code, reference_date, cash_dividend, stock_dividend FROM pop.dividend
WHERE cash_dividend <> round(cash_dividend, 8) OR stock_dividend <> round(stock_dividend, 8)
UNION ALL
SELECT 'yfinance', stk_code, reference_date, cash_dividend, stock_dividend FROM pop.dividend_yfinance
WHERE cash_dividend <> round(cash_dividend, 6) OR stock_dividend <> round(stock_dividend, 6)
```

### C4 point-in-time — FinMind 事件的公告日早於除息日，除息日不晚於取樣日（三檔窗口內）
決策靠 `announcement_date ≤ T` 判斷「當時知道」；公告日晚於除息日，代表公告日欄位放錯（例如放成發放日）。
```sql
SELECT stk_code, as_of, announcement_date, cash_ex_dividend_date, cash_payment_date FROM pop.dividend
WHERE stk_code IN ('2330','2412','2886') AND reference_date >= DATE '2025-06-01' AND cash_dividend > 0
  AND (announcement_date IS NULL OR announcement_date > cash_ex_dividend_date OR cash_ex_dividend_date > as_of)
```
可比對列數（預期 10）：
```sql
SELECT count(*) FROM pop.dividend
WHERE stk_code IN ('2330','2412','2886') AND reference_date >= DATE '2025-06-01' AND cash_dividend > 0
```

## 已知限制
- C1、C2 的週期門檻是人為設定：公司改配息頻率（年配改半年配）要改 VALUES。
- 2330 的 2026 年 12 月除息（115Q2）如果已公告但 FinMind 歷史抓取時還沒列入，只會在 2027-01 中後 C1 FAIL（120 天）；更早的新事件缺漏抓不到。
- 沒有準確性斷言（已在 Q014、Q031、Q058 對 TWSE 除權息公告）；沒有一致性斷言（Q005 C1 兩條路徑的差異是使用者保留的 I003）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；資料還沒爬，C1、C2 FAIL（還沒爬）、C4 可比對 0（INCONCLUSIVE），C3 0 違規 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q068.md) | 第一次執行；三檔殖利率 1.06％／3.23％／3.69％ → 不動作；C4 可比對 10；抽查 2886 1.75 元相符 |
| 2026-12-21 | PASS 4／4 | [r141](../runs/2026-12-21_Q068_r141.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 34 列；budget `dividend_event_yfinance_list` 10→11、`ohlcv_current_day_list` 3→11 |
| 2026-12-21 | FAIL 3／4 | [r147](../runs/2026-12-21_Q068_r147.md) | 第 147 輪批次收尾的全 passing 唯讀掃描發現全表斷言 FAIL，重跑確認；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
| 2026-12-21 | PASS 4／4 | [r148](../runs/2026-12-21_Q068_r148.md) | 修復同步（§11.0 第 6 條）：I060、I061 修後（`4e64afd`）重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
