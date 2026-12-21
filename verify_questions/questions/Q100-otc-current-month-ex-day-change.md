---
id: Q100
title: 豪展、欣技、新應材（上櫃）12 月第一週（11-30 收盤 → 12-04 收盤）跌超過 3% 嗎？週內的除權息日在上櫃當月日 K 的漲跌是 NULL 嗎？除權息前一日收盤對得上櫃買中心除權除息計算結果表（exDailyQ）嗎？
strategy: technical          # §5.1 技術／短線動能（含除權息事件）
status: passing
stocks: ["4735", "6160", "4749"]
window: {since: 2026-11-30, until: 2026-12-04}
pop_tables: [ohlcv_daily_current]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: ohlcv_current_day_list
    filters: {stk_code: ["4735", "6160", "4749"]}
    order_by: ["trade_date"]
    since: 2026-11-30
    until: 2026-12-04
    budget: 15               # 5 個交易日 × 3 檔；TPEx dailyQuotes 全市場日檔磁碟快取跨股共用（Q097 已抓過），上游約 0 次
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["4735", "6160", "4749"]}
    order_by: ["month_start_date"]
    since: 2026-11-01
    until: 2026-11-01
    budget: 3                # I058、§10.7 第 6 條：11-30 的基準收盤在歷史表（當月 seed 已不含 11-30）
issues: [I058]
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-04 收盤後。週報酬 = 12-04 收盤 ÷ 11-30 收盤 − 1。週內有除權息日（當月日 K 的漲跌是 NULL）→ 「改用還原價判斷」（本題不判斷）；否則 < −3% → 「短線轉弱」、> 3% → 「短線轉強」、其餘不動作。

**品質目的**：[Q099](Q099-current-month-ex-day-change.md) 驗上市當月路徑（MI_INDEX）的除權息日漲跌，發現記成 0.0（[I043](../issues/I043-current-month-ex-day-change-zero.md)）。上櫃當月走 TPEx dailyQuotes，除權息日的漲跌欄是文字（`除息 `／`除權 `），第 101 輪直接呼叫 `/api/ohlcv` 確認解析成 NULL。這題是上櫃的守門題：之後改共用的解析函式（I043 的修法）或 TPEx 改格式時，C1 會報。golden 是櫃買中心除權除息計算結果表 exDailyQ（2026-12-05 下載）。

邊界案例：
- 4735 豪展 12-01 除息 0.5：前收 34.35、參考價 33.85。
- 6160 欣技 12-03 **除權**（權值 0.020758）：前收 10.15、參考價 10.13；面額小、權值不到 1 個跳動單位。
- 4749 新應材 12-04 除息 4.5：前收 702.00、參考價 697.50、收 678（相對參考價 −2.8%）；dailyQuotes 原始漲跌欄 `除息 `（有尾隨空白）。
- 11-30 ～ 12-04 上櫃還有 ETF／債券 ETF 除息（00986B、00950B、00966B、00959B、00983B、00984B），C1 一併列入，當月表有的話也要是 NULL。

## 決策 SQL
```sql
WITH k AS (
  SELECT stk_code, trade_date, close, change FROM pop.ohlcv_daily
  WHERE stk_code IN ('4735','6160','4749') AND trade_date = DATE '2026-11-30'
  UNION
  SELECT stk_code, trade_date, close, change FROM pop.ohlcv_daily_current
  WHERE stk_code IN ('4735','6160','4749') AND trade_date BETWEEN DATE '2026-11-30' AND DATE '2026-12-04'
)
SELECT s.stk_code, b.close AS close_1130, e.close AS close_1204,
       round(100 * (e.close / NULLIF(b.close, 0) - 1), 2) AS ret_pct, x.ex_days,
       CASE WHEN b.close IS NULL OR e.close IS NULL THEN '資料不足'
            WHEN x.ex_days > 0 THEN '週內有除權息日：改用還原價判斷'
            WHEN e.close / b.close - 1 < -0.03 THEN '短線轉弱'
            WHEN e.close / b.close - 1 > 0.03 THEN '短線轉強'
            ELSE '不動作' END AS signal
FROM unnest(ARRAY['4735','6160','4749']) AS s(stk_code)
LEFT JOIN (SELECT DISTINCT stk_code, close FROM k WHERE trade_date = DATE '2026-11-30') b ON b.stk_code = s.stk_code
LEFT JOIN (SELECT stk_code, close FROM k WHERE trade_date = DATE '2026-12-04') e ON e.stk_code = s.stk_code
LEFT JOIN (SELECT stk_code, count(*) FILTER (WHERE change IS NULL AND close IS NOT NULL AND trade_date > DATE '2026-11-30') AS ex_days
           FROM k GROUP BY 1) x ON x.stk_code = s.stk_code
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 validity — exDailyQ 2026-12-01～12-04 的 9 個上櫃除權息事件，若當月表有那一天，漲跌必須是 NULL（全表；I043 的上櫃守門）
```sql
-- golden：https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ?startDate=2026/11/02&endDate=2026/12/04&response=json（2026-12-05 下載）
WITH ex(stk_code, ex_date) AS (VALUES
  ('00986B', DATE '2026-12-01'), ('4735', DATE '2026-12-01'), ('00950B', DATE '2026-12-02'), ('00966B', DATE '2026-12-02'),
  ('00959B', DATE '2026-12-03'), ('00983B', DATE '2026-12-03'), ('00984B', DATE '2026-12-03'), ('6160', DATE '2026-12-03'),
  ('4749', DATE '2026-12-04'))
SELECT c.stk_code, c.trade_date, c.close, c.change
FROM ex JOIN pop.ohlcv_daily_current c ON c.stk_code = ex.stk_code AND c.trade_date = ex.ex_date
WHERE c.change IS NOT NULL
```

可比對列數（當月表有的除權息事件，必須 > 0）：
```sql
WITH ex(stk_code, ex_date) AS (VALUES
  ('00986B', DATE '2026-12-01'), ('4735', DATE '2026-12-01'), ('00950B', DATE '2026-12-02'), ('00966B', DATE '2026-12-02'),
  ('00959B', DATE '2026-12-03'), ('00983B', DATE '2026-12-03'), ('00984B', DATE '2026-12-03'), ('6160', DATE '2026-12-03'),
  ('4749', DATE '2026-12-04'))
SELECT count(*) FROM ex JOIN pop.ohlcv_daily_current c ON c.stk_code = ex.stk_code AND c.trade_date = ex.ex_date
```

### C2 accuracy — 除權息前一個交易日的收盤（當月表或歷史表）= exDailyQ「除權息前收盤價」（3 個事件）
```sql
WITH g(stk_code, ex_date, pre_close) AS (VALUES
  ('4735', DATE '2026-12-01', 34.35), ('6160', DATE '2026-12-03', 10.15), ('4749', DATE '2026-12-04', 702.00)
), allk AS (
  SELECT stk_code, trade_date, close FROM pop.ohlcv_daily WHERE stk_code IN ('4735','6160','4749') AND close IS NOT NULL
  UNION
  SELECT stk_code, trade_date, close FROM pop.ohlcv_daily_current WHERE stk_code IN ('4735','6160','4749') AND close IS NOT NULL
)
SELECT g.stk_code, g.ex_date, g.pre_close,
       (SELECT a.close FROM allk a WHERE a.stk_code = g.stk_code AND a.trade_date < g.ex_date ORDER BY a.trade_date DESC LIMIT 1) AS db_pre_close
FROM g
WHERE (SELECT a.close FROM allk a WHERE a.stk_code = g.stk_code AND a.trade_date < g.ex_date ORDER BY a.trade_date DESC LIMIT 1)
      IS DISTINCT FROM g.pre_close
```

### C3 completeness — 3 檔在 11-30～12-04 的 5 個交易日都拿得到：12-01～12-04 在當月表、11-30 在歷史表
2026-12-21 改寫（[I058](../issues/I058-first-week-cards-bound-to-moving-seed-window.md)；原版要求 11-30 也在當月表）：`ohlcv_current_day_list` 的起點是「當月 1 號與 7 天前較早者」，12 月第二週起已不含 11-30，重建前 insert 的 11-30 當月列在 2026-12-20 清空、補不回來。原意（5 個交易日都拿得到、當月第一天接得上歷史表）改成「12-01 ～ 12-04 在當月表、11-30 在歷史表」。
```sql
WITH e AS (
  SELECT s.stk_code, d::date AS trade_date
  FROM unnest(ARRAY['4735','6160','4749']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2026-11-30', DATE '2026-12-04', INTERVAL '1 day') AS d
)
SELECT e.stk_code, e.trade_date, c.close AS current_close, d.close AS monthly_close
FROM e
LEFT JOIN pop.ohlcv_daily_current c ON c.stk_code = e.stk_code AND c.trade_date = e.trade_date
LEFT JOIN pop.ohlcv_daily d ON d.stk_code = e.stk_code AND d.trade_date = e.trade_date
WHERE (e.trade_date >= DATE '2026-12-01' AND c.close IS NULL) OR (e.trade_date = DATE '2026-11-30' AND d.close IS NULL)
```

## 已知限制
- C1 的除權息日清單寫死一週 9 個事件；當月表沒有存除權息標記，看不出其他日子的 NULL 原因。
- 只比除權息前收盤，不驗參考價（除權的參考價公式和除息不同）；成交量口徑見 [I044](../issues/I044-otc-volume-definition-differs-between-paths.md)，本題不比成交量。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題（第 101 輪）：SQL 都可執行、沒有 WARN；三檔當月表還沒爬：C1 可比對 0（INCONCLUSIVE）、C2 FAIL 3、C3 FAIL 15；dry-run 15（dailyQuotes 已快取）；出題前直接呼叫 `/api/ohlcv`：4749 12-04（當月 dailyQuotes）、3680 11-12（歷史 tradingStock）除權息日 change 都是 null；golden exDailyQ 2026-11-02～12-04 2026-12-05 下載 |
| 2026-12-05 | PASS 3／3 | [run](../runs/2026-12-05_Q100_r103.md) | 第一次執行（第 103 輪）：補爬當月 15 列（dailyQuotes 快取）；三檔除權息日漲跌都是 NULL、除權息前收盤 = exDailyQ；決策三檔都「改用還原價判斷」 |
| 2026-12-21 | FAIL 1／3 | [r142](../runs/2026-12-21_Q100_r142.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 12 列 |
| 2026-12-21 | PASS 3／3 | [r143](../runs/2026-12-21_Q100_r143.md) | 修復同步（§11.0 第 6 條）：I058 修後（`370c698`）重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
