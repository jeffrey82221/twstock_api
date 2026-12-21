---
id: Q092
title: 長榮、中華電、兆豐金 2026 年除息後 20 個交易日內填息了嗎？除息前收盤價對得上證交所除權除息計算結果表、除息日價量對得上每日收盤行情、窗口內每個交易日都有、漲跌接得上前一日收盤、股利公告早於除息日嗎？
strategy: income             # §5.1 收益
status: passing
stocks: ["2603", "2412", "2886"]
window: {since: 2026-06-16, until: 2026-09-09}
pop_tables: [ohlcv_daily, dividend]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）；股利三檔已在庫（Q077、Q090）
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2603"]}
    order_by: ["month_start_date"]
    since: 2026-06-01
    until: 2026-07-01
    budget: 2                # TWSE STOCK_DAY 單股單月
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2412"]}
    order_by: ["month_start_date"]
    since: 2026-07-01
    until: 2026-08-01
    budget: 2
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2886"]}
    order_by: ["month_start_date"]
    since: 2026-08-01
    until: 2026-09-01
    budget: 2
issues: []
last_run: 2026-12-05
---

## 決策情境
回測：除息日買進，除息日起 20 個交易日內（含除息日）任一天收盤 ≥ 除息前收盤價 → 「填息」，殖利率策略把它當成實拿；沒填息 → 「未填息」，殖利率要打折計算。決策日是除息日，只用除息日以前公告的股利（C5）。

邊界案例（TWSE `exRight/TWT49U`、`afterTrading/FMTQIK`，2026-12-05 取得）：
- 除息日：2603 2026-06-17（息值 16 元）、2412 2026-07-09（5.2 元）、2886 2026-08-13（1.75 元）。
- 除息日的漲跌欄 MI_INDEX 標 `X`、價差 0.00，STOCK_DAY 是 `X0.00`，管線存成 NULL（LEDGER 剖析：結構性空值）；C4 只比非除息日。
- 窗口內的平日休市：2026-06-19（端午）、07-10、09-25、09-28（FMTQIK 沒有這幾天）。每檔窗口 21 個交易日（除息前一日＋除息日起 20 天）。

## 決策 SQL
```sql
WITH ev(stk_code, ex_date, end_date, pre_close) AS (VALUES
  ('2603', DATE '2026-06-17', DATE '2026-07-16', 220.50),
  ('2412', DATE '2026-07-09', DATE '2026-08-06', 139.50),
  ('2886', DATE '2026-08-13', DATE '2026-09-09', 48.70)
)
SELECT e.stk_code, e.pre_close, count(o.trade_date) AS n_days, max(o.close) AS max_close,
       min(o.trade_date) FILTER (WHERE o.close >= e.pre_close) AS fill_date,
       CASE WHEN count(o.trade_date) < 20 THEN '資料不足'
            WHEN max(o.close) >= e.pre_close THEN '填息' ELSE '未填息' END AS signal
FROM ev e LEFT JOIN pop.ohlcv_daily o ON o.stk_code = e.stk_code AND o.trade_date BETWEEN e.ex_date AND e.end_date
GROUP BY e.stk_code, e.pre_close ORDER BY 1
```
`pre_close` 是 TWT49U 的「除權息前收盤價」（golden，C1 驗管線的同一天收盤和它相同）。

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 除息前一個交易日的收盤 = TWT49U 的除權息前收盤價
golden 取自 `twse.com.tw/rwd/zh/exRight/TWT49U?startDate=20251201&endDate=20260831&response=json`（2026-12-05 取得，Q090 同一份）；管線走 STOCK_DAY（README §7.1 accuracy 第 1 類）。前一日收盤錯，填息判斷的門檻就錯。
```sql
WITH g(stk_code, prev_day, pre_close) AS (VALUES
  ('2603', DATE '2026-06-16', 220.50), ('2412', DATE '2026-07-08', 139.50), ('2886', DATE '2026-08-12', 48.70)
)
SELECT g.stk_code, g.prev_day, o.close, g.pre_close
FROM g LEFT JOIN pop.ohlcv_daily o ON o.stk_code = g.stk_code AND o.trade_date = g.prev_day
WHERE o.close IS DISTINCT FROM g.pre_close
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.ohlcv_daily
WHERE (stk_code, trade_date) IN (('2603', DATE '2026-06-16'), ('2412', DATE '2026-07-08'), ('2886', DATE '2026-08-12'))
```

### C2 accuracy — 除息日的開高低收與成交股數 = 證交所每日收盤行情（MI_INDEX），完全相等
golden 取自 `twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date=<YYYYMMDD>&type=ALLBUT0999&response=json`（2026-12-05 取得）。
```sql
WITH g(stk_code, d, open, high, low, close, volume) AS (VALUES
  ('2603', DATE '2026-06-17', 198.00, 198.00, 192.00, 194.00, 60644249),
  ('2412', DATE '2026-07-09', 134.00, 135.00, 133.00, 133.50, 59918934),
  ('2886', DATE '2026-08-13', 46.90, 46.90, 44.95, 45.85, 71796604)
)
SELECT g.stk_code, g.d, o.open, o.high, o.low, o.close, o.volume, g.close AS twse_close, g.volume AS twse_volume
FROM g LEFT JOIN pop.ohlcv_daily o ON o.stk_code = g.stk_code AND o.trade_date = g.d
WHERE o.stk_code IS NULL OR o.open IS DISTINCT FROM g.open OR o.high IS DISTINCT FROM g.high
   OR o.low IS DISTINCT FROM g.low OR o.close IS DISTINCT FROM g.close OR o.volume IS DISTINCT FROM g.volume
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.ohlcv_daily
WHERE (stk_code, trade_date) IN (('2603', DATE '2026-06-17'), ('2412', DATE '2026-07-09'), ('2886', DATE '2026-08-13'))
```

### C3 completeness — 每檔窗口（除息前一日 ～ 除息日起第 20 個交易日）的每個 TWSE 交易日都有日 K
期待集合是平日扣掉 FMTQIK 沒有的 4 天（見邊界案例），每檔 21 天。
```sql
WITH w(stk_code, d0, d1) AS (VALUES
  ('2603', DATE '2026-06-16', DATE '2026-07-16'), ('2412', DATE '2026-07-08', DATE '2026-08-06'), ('2886', DATE '2026-08-12', DATE '2026-09-09')
), e AS (
  SELECT w.stk_code, g::date AS d FROM w CROSS JOIN LATERAL generate_series(w.d0, w.d1, INTERVAL '1 day') g
  WHERE extract(isodow FROM g) < 6
    AND g::date NOT IN (DATE '2026-06-19', DATE '2026-07-10', DATE '2026-09-25', DATE '2026-09-28')
)
SELECT e.stk_code, e.d FROM e
LEFT JOIN pop.ohlcv_daily o ON o.stk_code = e.stk_code AND o.trade_date = e.d
WHERE o.stk_code IS NULL
```

### C4 internal — 窗口內非除息日的漲跌 = 當日收盤 − 前一個交易日收盤（誤差 0.005）
除息日的漲跌是 NULL（`X`），而且基準是除息參考價、不是前日收盤，排除。其他天接不上代表列錯位或漏了中間某一天。
```sql
WITH w(stk_code, d0, d1, ex_date) AS (VALUES
  ('2603', DATE '2026-06-16', DATE '2026-07-16', DATE '2026-06-17'), ('2412', DATE '2026-07-08', DATE '2026-08-06', DATE '2026-07-09'),
  ('2886', DATE '2026-08-12', DATE '2026-09-09', DATE '2026-08-13')
), o AS (
  SELECT w.stk_code, w.ex_date, x.trade_date, x.close, x.change,
         lag(x.close) OVER (PARTITION BY w.stk_code ORDER BY x.trade_date) AS prev_close
  FROM w JOIN pop.ohlcv_daily x ON x.stk_code = w.stk_code AND x.trade_date BETWEEN w.d0 AND w.d1
)
SELECT stk_code, trade_date, prev_close, close, change FROM o
WHERE prev_close IS NOT NULL AND trade_date <> ex_date
  AND (change IS NULL OR abs(close - prev_close - change) > 0.005)
```
可比對列數（預期 3 × 19 = 57）：
```sql
WITH w(stk_code, d0, d1, ex_date) AS (VALUES
  ('2603', DATE '2026-06-16', DATE '2026-07-16', DATE '2026-06-17'), ('2412', DATE '2026-07-08', DATE '2026-08-06', DATE '2026-07-09'),
  ('2886', DATE '2026-08-12', DATE '2026-09-09', DATE '2026-08-13')
)
SELECT greatest(count(*) - 3 - count(*) FILTER (WHERE x.trade_date = w.ex_date), 0)
FROM w JOIN pop.ohlcv_daily x ON x.stk_code = w.stk_code AND x.trade_date BETWEEN w.d0 AND w.d1
```

### C5 point-in-time — 三個除息事件的股利公告日都早於除息日
決策在除息日做，只能用除息日以前公告的股利；公告日晚於除息日代表股利表的日期欄位錯置或事件對錯。
```sql
SELECT s.stk_code, s.ex_date, d.announcement_date
FROM (VALUES ('2603', DATE '2026-06-17'), ('2412', DATE '2026-07-09'), ('2886', DATE '2026-08-13')) AS s(stk_code, ex_date)
LEFT JOIN (SELECT DISTINCT stk_code, cash_ex_dividend_date, announcement_date FROM pop.dividend) d
  ON d.stk_code = s.stk_code AND d.cash_ex_dividend_date = s.ex_date
WHERE d.announcement_date IS NULL OR d.announcement_date >= s.ex_date
```

## 已知限制
- 除息前收盤價、休市日寫死（TWT49U、FMTQIK golden）；換事件要重查。
- 「填息」只看收盤；盤中觸及不算。
- 只有 3 個年配事件；季配（2330）的窗口會和下一次除息重疊，不適用。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；沒有 WARN；C5 3／3 已對上（股利已在庫）；日 K 還沒爬：C1、C2、C4 INCONCLUSIVE，C3 63 列 FAIL（3 × 21 天）；dry-run 2＋2＋2 |
| 2026-12-05 | PASS 5／5 | [run](../runs/2026-12-05_Q092_r92.md) | 第一次執行（第 92 輪）：補爬日 K 6 個月（TWSE 6 次）；C1、C2 各 3／3、C4 可比對 57；2412 07-27 填息、2886 09-02 填息、2603 未填息（20 日最高 200 < 除息前 220.5） |
| 2026-12-21 | PASS 5／5 | [r145](../runs/2026-12-21_Q092_r145.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 4 列 |
