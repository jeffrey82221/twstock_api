---
id: Q099
title: 勤益控、大眾控、智邦 12 月第一週（11-30 收盤 → 12-04 收盤）跌超過 3% 嗎？週內有除權息日時漲跌欄能標出來嗎（當月日 K 在除權息日的漲跌是 NULL，不是 0）？當月日 K 對得上 STOCK_DAY、除權息前收盤對得上 TWT49U 嗎？
strategy: technical          # §5.1 技術／短線動能（含除權息事件）
status: passing
stocks: ["1437", "3701", "2345"]
window: {since: 2026-11-30, until: 2026-12-04}
pop_tables: [ohlcv_daily_current]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: ohlcv_current_day_list
    filters: {stk_code: ["1437", "3701", "2345"]}
    order_by: ["trade_date"]
    since: 2026-11-30
    until: 2026-12-04
    budget: 15               # 5 個交易日 × 3 檔；MI_INDEX 全市場日檔磁碟快取跨股共用（Q096 已抓過），上游約 0 次
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["1437", "3701", "2345"]}
    order_by: ["month_start_date"]
    since: 2026-11-01
    until: 2026-11-01
    budget: 3                # I058、§10.7 第 6 條：11-30 的基準收盤在歷史表（當月 seed 已不含 11-30）
issues: [I043, I058]
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-04 收盤後。週報酬 = 12-04 收盤 ÷ 11-30 收盤 − 1。週內有除權息日（當月日 K 的漲跌是 NULL）→ 價格報酬含除權息缺口，「改用還原價判斷」（本題不判斷）；否則 < −3% → 「短線轉弱」、> 3% → 「短線轉強」、其餘不動作。

**品質目的**：當月日 K 走 MI_INDEX 日檔（[Q096](Q096-current-month-ohlcv-vs-stock-day.md)），MI_INDEX 的漲跌拆成「方向」「價差」兩欄，除權息日方向是 `X`、價差 `0.00`；歷史表走 STOCK_DAY（`X0.00` → NULL，[Q051](Q051-ex-dividend-day-reference.md) C1 驗過）。出題時直接呼叫 `/api/ohlcv` 發現當月路徑把除權息日記成 0.0（[I043](../issues/I043-current-month-ex-day-change-zero.md)）。這題挑 12 月第一週的 3 個除權息事件，golden 是管線外下載的 STOCK_DAY 與 TWT49U。

邊界案例：
- 1437 勤益控 12-03 除息 0.624652：前收 30.05、參考價 29.42（捨去）、收 29.55。
- 3701 大眾控 12-04 除息 0.199892：前收 66.80、參考價 66.60、收 61.00（相對參考價 −8.4%，跌停附近）。
- 2345 智邦 12-04 **除權**（`權`，權值 8.807286）：前收 1720、參考價 1711.19、收 1565（−8.5%）。
- 不修 I043 的話，決策會把 3701、2345 的週報酬（−4.5%、−3.4%）當成一般下跌，判成「短線轉弱」，看不出週內有除權息。

## 決策 SQL
```sql
WITH k AS (
  SELECT stk_code, trade_date, close, change FROM pop.ohlcv_daily
  WHERE stk_code IN ('1437','3701','2345') AND trade_date = DATE '2026-11-30'
  UNION
  SELECT stk_code, trade_date, close, change FROM pop.ohlcv_daily_current
  WHERE stk_code IN ('1437','3701','2345') AND trade_date BETWEEN DATE '2026-11-30' AND DATE '2026-12-04'
)
SELECT s.stk_code, b.close AS close_1130, e.close AS close_1204,
       round(100 * (e.close / NULLIF(b.close, 0) - 1), 2) AS ret_pct, x.ex_days,
       CASE WHEN b.close IS NULL OR e.close IS NULL THEN '資料不足'
            WHEN x.ex_days > 0 THEN '週內有除權息日：改用還原價判斷'
            WHEN e.close / b.close - 1 < -0.03 THEN '短線轉弱'
            WHEN e.close / b.close - 1 > 0.03 THEN '短線轉強'
            ELSE '不動作' END AS signal
FROM unnest(ARRAY['1437','3701','2345']) AS s(stk_code)
LEFT JOIN (SELECT DISTINCT stk_code, close FROM k WHERE trade_date = DATE '2026-11-30') b ON b.stk_code = s.stk_code
LEFT JOIN (SELECT stk_code, close FROM k WHERE trade_date = DATE '2026-12-04') e ON e.stk_code = s.stk_code
LEFT JOIN (SELECT stk_code, count(*) FILTER (WHERE change IS NULL AND close IS NOT NULL AND trade_date > DATE '2026-11-30') AS ex_days
           FROM k GROUP BY 1) x ON x.stk_code = s.stk_code
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 validity — TWT49U 2026-11-30～12-04 的 12 個除權息事件，若當月表有那一天，漲跌必須是 NULL（同歷史表 STOCK_DAY 的 `X0.00`；全表，[I043](../issues/I043-current-month-ex-day-change-zero.md)）
```sql
-- golden：https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate=20261101&endDate=20261204&response=json（2026-12-05 下載）
WITH ex(stk_code, ex_date) AS (VALUES
  ('2543', DATE '2026-11-30'), ('00939', DATE '2026-12-01'), ('00984D', DATE '2026-12-01'), ('00406A', DATE '2026-12-02'),
  ('00946', DATE '2026-12-03'), ('00953B', DATE '2026-12-03'), ('00985B', DATE '2026-12-03'), ('020038', DATE '2026-12-03'),
  ('1437', DATE '2026-12-03'), ('2345', DATE '2026-12-04'), ('3701', DATE '2026-12-04'), ('7780', DATE '2026-12-04'))
SELECT c.stk_code, c.trade_date, c.close, c.change
FROM ex JOIN pop.ohlcv_daily_current c ON c.stk_code = ex.stk_code AND c.trade_date = ex.ex_date
WHERE c.change IS NOT NULL
```

可比對列數（當月表有的除權息事件，必須 > 0）：
```sql
WITH ex(stk_code, ex_date) AS (VALUES
  ('2543', DATE '2026-11-30'), ('00939', DATE '2026-12-01'), ('00984D', DATE '2026-12-01'), ('00406A', DATE '2026-12-02'),
  ('00946', DATE '2026-12-03'), ('00953B', DATE '2026-12-03'), ('00985B', DATE '2026-12-03'), ('020038', DATE '2026-12-03'),
  ('1437', DATE '2026-12-03'), ('2345', DATE '2026-12-04'), ('3701', DATE '2026-12-04'), ('7780', DATE '2026-12-04'))
SELECT count(*) FROM ex JOIN pop.ohlcv_daily_current c ON c.stk_code = ex.stk_code AND c.trade_date = ex.ex_date
```

### C2 accuracy — 當月表 12-01～12-04 的開高低收、成交股數 = TWSE STOCK_DAY（3 檔 × 4 天，完全相等）
```sql
-- golden：https://www.twse.com.tw/exchangeReport/STOCK_DAY?response=json&date=20261201&stockNo=XXXX（2026-12-05 下載）
WITH g(stk_code, trade_date, open, high, low, close, volume) AS (VALUES
  ('1437', DATE '2026-12-01',   29.40,   30.00,   29.35,   30.00,   165368),
  ('1437', DATE '2026-12-02',   30.90,   30.90,   30.00,   30.05,   150168),
  ('1437', DATE '2026-12-03',   29.50,   29.65,   29.45,   29.55,    79836),
  ('1437', DATE '2026-12-04',   29.45,   29.60,   29.25,   29.25,    70788),
  ('3701', DATE '2026-12-01',   67.90,   67.90,   61.60,   62.20, 25869525),
  ('3701', DATE '2026-12-02',   64.00,   66.40,   60.00,   60.80, 10435112),
  ('3701', DATE '2026-12-03',   61.70,   66.80,   60.90,   66.80, 15380896),
  ('3701', DATE '2026-12-04',   66.10,   68.00,   61.00,   61.00,  9814626),
  ('2345', DATE '2026-12-01', 1635.00, 1715.00, 1595.00, 1650.00,  8192525),
  ('2345', DATE '2026-12-02', 1685.00, 1730.00, 1570.00, 1595.00,  5417810),
  ('2345', DATE '2026-12-03', 1635.00, 1720.00, 1605.00, 1720.00,  3943979),
  ('2345', DATE '2026-12-04', 1740.00, 1770.00, 1565.00, 1565.00,  5176911)
)
SELECT g.stk_code, g.trade_date, c.open, g.open, c.high, g.high, c.low, g.low, c.close, g.close, c.volume, g.volume
FROM g JOIN pop.ohlcv_daily_current c ON c.stk_code = g.stk_code AND c.trade_date = g.trade_date
WHERE c.open IS DISTINCT FROM g.open OR c.high IS DISTINCT FROM g.high OR c.low IS DISTINCT FROM g.low
   OR c.close IS DISTINCT FROM g.close OR c.volume IS DISTINCT FROM g.volume
```

可比對列數：
```sql
SELECT count(*) FROM pop.ohlcv_daily_current
WHERE stk_code IN ('1437','3701','2345') AND trade_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-04'
```

### C3 cross-source — 除權息前一個交易日的當月表收盤 = TWT49U「除權息前收盤價」（3 個事件）
```sql
WITH g(stk_code, ex_date, pre_close) AS (VALUES
  ('1437', DATE '2026-12-03', 30.05), ('3701', DATE '2026-12-04', 66.80), ('2345', DATE '2026-12-04', 1720.00))
SELECT g.stk_code, g.ex_date, g.pre_close,
       (SELECT c.close FROM pop.ohlcv_daily_current c WHERE c.stk_code = g.stk_code AND c.trade_date < g.ex_date
          AND c.close IS NOT NULL ORDER BY c.trade_date DESC LIMIT 1) AS current_pre_close
FROM g
WHERE (SELECT c.close FROM pop.ohlcv_daily_current c WHERE c.stk_code = g.stk_code AND c.trade_date < g.ex_date
         AND c.close IS NOT NULL ORDER BY c.trade_date DESC LIMIT 1) IS DISTINCT FROM g.pre_close
```

### C4 completeness — 3 檔在 11-30～12-04 的 5 個交易日都拿得到：12-01～12-04 在當月表、11-30 在歷史表
2026-12-21 改寫（[I058](../issues/I058-first-week-cards-bound-to-moving-seed-window.md)；原版要求 11-30 也在當月表）：`ohlcv_current_day_list` 的起點是「當月 1 號與 7 天前較早者」，12 月第二週起已不含 11-30，重建前 insert 的 11-30 當月列在 2026-12-20 清空、補不回來。原意（5 個交易日都拿得到、當月第一天接得上歷史表）改成「12-01 ～ 12-04 在當月表、11-30 在歷史表」。
```sql
WITH e AS (
  SELECT s.stk_code, d::date AS trade_date
  FROM unnest(ARRAY['1437','3701','2345']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2026-11-30', DATE '2026-12-04', INTERVAL '1 day') AS d
)
SELECT e.stk_code, e.trade_date, c.close AS current_close, d.close AS monthly_close
FROM e
LEFT JOIN pop.ohlcv_daily_current c ON c.stk_code = e.stk_code AND c.trade_date = e.trade_date
LEFT JOIN pop.ohlcv_daily d ON d.stk_code = e.stk_code AND d.trade_date = e.trade_date
WHERE (e.trade_date >= DATE '2026-12-01' AND c.close IS NULL) OR (e.trade_date = DATE '2026-11-30' AND d.close IS NULL)
```

## 已知限制
- C1 的除權息日清單是 TWT49U 一週的 12 個事件（寫死）；全表其他日子的除權息日不在檢查範圍（當月表沒有存 `X` 標記，也沒有接股利表）。
- 只驗上市；上櫃當月（TPEx dailyQuotes）除權息日的漲跌欄是文字 `除息`，解析成 NULL（第 101 輪確認），由 [Q100](Q100-otc-current-month-ex-day-change.md) 守住。
- 2345 是除權（股票股利）：參考價公式和除息不同，這題只比除權息前收盤（C3），不驗參考價。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題（第 99 輪）：SQL 都可執行、沒有 WARN；三檔當月表還沒爬：C1、C2 可比對 0（INCONCLUSIVE）、C3 FAIL 3、C4 FAIL 15；dry-run 15（MI_INDEX 日檔已快取）；直接呼叫 `/api/ohlcv` 三個除權息日的 change 都是 0.0 → 開 [I043](../issues/I043-current-month-ex-day-change-zero.md)；golden STOCK_DAY 202612、TWT49U 2026-11～12-04 2026-12-05 下載 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q099_r104.md) | 修復同步 I043（第 104 輪）：修復 agent 已補 15 列（MI_INDEX 快取重抓）；C1 三個除權息日漲跌 NULL（修復前 0.0）、C2 12／12、C3、C4 PASS；I043 關閉 |
| 2026-12-21 | FAIL 3／4 | [r142](../runs/2026-12-21_Q099_r142.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 12 列 |
| 2026-12-21 | PASS 4／4 | [r143](../runs/2026-12-21_Q099_r143.md) | 修復同步（§11.0 第 6 條）：I058 修後（`370c698`）重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
