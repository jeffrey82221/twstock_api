---
id: Q065
title: 2330、2317、2454 近 20 個交易日漲跌是否超過 10%？每根日 K 都是收盤後才抓的、兩張日 K 表重疊的日子值一樣、借券資料是最新的嗎？
strategy: technical          # §5.1 技術
status: passing
stocks: ["2330", "2317", "2454"]
window: {since: 2026-10-01, until: 2026-12-04}
pop_tables: [ohlcv_daily, ohlcv_daily_current, sbl_history, company_valuation]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2330", "2317", "2454"]}
    order_by: ["month_start_date"]
    since: 2026-10-01
    budget: 6                # 10、11 月 × 3 檔
  - seed: ohlcv_current_day_list
    filters: {stk_code: ["2330", "2317", "2454"]}
    order_by: ["trade_date"]
    since: 2026-11-28
    budget: 15               # 11-28、12-01 ～ 12-04 × 3 檔（每天一次全市場呼叫）
  - seed: sbl_history_monthly_list
    filters: {stk_code: ["2330", "2317", "2454"]}
    order_by: ["month_start_date"]
    since: 2026-06-05
    until: yesterday         # 今天的取樣日不補（I037）
    budget: 18               # 6 月 × 3 檔
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2330", "2317", "2454"]}
    order_by: ["valuation_date"]
    since: 2026-10-05
    until: yesterday
    budget: 6                # C5 的估值收盤價（TWSE 合計 45 ≤ 120）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-05（週六）；用的是最後一個已收盤交易日 12-04 的收盤價，成交在下一個交易日 12-07（§13.3 第 2 條）。
近 20 個交易日報酬 < −10% → 避開；> +10% → 列入動能觀察；其餘不動作。近 90 天的完成還券張數只是參考（`sbl_history` 是**已完成還券**，不是放空壓力，§5.1）。

邊界案例：當月的日 K 在 `ohlcv_daily_current`（I021 方案 B），上個月在 `ohlcv_daily`；`ohlcv_current_day_list` 從「月初與 7 天前較早者」開始，月初前幾天會和上個月的月表重疊（2026-12-05 時是 11-28），查詢必須用 `UNION` 去重。

## 決策 SQL
```sql
WITH t AS (SELECT DATE '2026-12-04' AS d),
bars AS (
  SELECT stk_code, trade_date, close FROM pop.ohlcv_daily WHERE stk_code IN ('2330','2317','2454')
  UNION
  SELECT stk_code, trade_date, close FROM pop.ohlcv_daily_current WHERE stk_code IN ('2330','2317','2454')
), r AS (
  SELECT b.stk_code, b.trade_date, b.close, row_number() OVER (PARTITION BY b.stk_code ORDER BY b.trade_date DESC) AS rn
  FROM bars b, t WHERE b.trade_date <= t.d AND b.close IS NOT NULL
)
SELECT a.stk_code, a.trade_date, a.close, b.trade_date AS base_date, b.close AS base_close,
       round(100 * (a.close / b.close - 1), 2) AS ret_20d,
       (SELECT sum(s.quantity_lots) FROM pop.sbl_history s, t
         WHERE s.stk_code = a.stk_code AND s.completion_date > t.d - 90 AND s.completion_date <= t.d) AS returned_lots_90d,
       CASE WHEN a.close < 0.9 * b.close THEN '避開' WHEN a.close > 1.1 * b.close THEN '列入動能觀察' ELSE '不動作' END AS signal
FROM r a JOIN r b ON b.stk_code = a.stk_code AND b.rn = 21
WHERE a.rn = 1 ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 point-in-time — 每根日 K 第一次被抓的時間（台北）晚於該交易日 14:30（收盤價、成交量盤後才定案）
記錄時間是 `job_control.fetch_record.first_at`（I035，README §13.2）。盤中抓到的日 K 會被凍結成半天的量價；`ohlcv_current_day_list` 的上界是 `CURRENT_DATE - 1` 正是為了避開它，本斷言守住這個設計。URL 的 `from`／`to` 涵蓋該交易日就算是它的來源（月表一個 URL 一個月，日表一天）。
```sql
WITH b AS (
  SELECT 'monthly' AS src, stk_code, trade_date FROM pop.ohlcv_daily
  WHERE stk_code IN ('2330','2317','2454') AND trade_date >= DATE '2026-10-01'
  UNION ALL
  SELECT 'current', stk_code, trade_date FROM pop.ohlcv_daily_current WHERE stk_code IN ('2330','2317','2454')
), f AS (
  SELECT substring(url FROM 'stk_code=([0-9A-Z]+)') AS stk_code,
         substring(url FROM 'from=([0-9]{4}-[0-9]{2}-[0-9]{2})')::date AS f_from,
         substring(url FROM 'to=([0-9]{4}-[0-9]{2}-[0-9]{2})')::date AS f_to, first_at
  FROM job_control.fetch_record WHERE url LIKE '%/api/ohlcv?%'
)
SELECT b.src, b.stk_code, b.trade_date, f.first_at AT TIME ZONE 'Asia/Taipei' AS first_fetch_taipei
FROM b JOIN f ON f.stk_code = b.stk_code AND b.trade_date BETWEEN f.f_from AND f.f_to
WHERE f.first_at AT TIME ZONE 'Asia/Taipei' < b.trade_date + TIME '14:30'
```
可比對列數（日 K × 來源 URL，必須 > 0，否則 INCONCLUSIVE）：
```sql
WITH b AS (
  SELECT stk_code, trade_date FROM pop.ohlcv_daily WHERE stk_code IN ('2330','2317','2454') AND trade_date >= DATE '2026-10-01'
  UNION ALL
  SELECT stk_code, trade_date FROM pop.ohlcv_daily_current WHERE stk_code IN ('2330','2317','2454')
), f AS (
  SELECT substring(url FROM 'stk_code=([0-9A-Z]+)') AS stk_code,
         substring(url FROM 'from=([0-9]{4}-[0-9]{2}-[0-9]{2})')::date AS f_from,
         substring(url FROM 'to=([0-9]{4}-[0-9]{2}-[0-9]{2})')::date AS f_to
  FROM job_control.fetch_record WHERE url LIKE '%/api/ohlcv?%'
)
SELECT count(*) FROM b JOIN f ON f.stk_code = b.stk_code AND b.trade_date BETWEEN f.f_from AND f.f_to
```

### C2 freshness — 借券資料最新的取樣日是「台北昨天以前最近的 5 日」（raw 可用）
今天的取樣日不期待（I037：當天還沒結束）。12-05 → 期待 11-05；12-06 起期待 12-05。用 raw 看：沒有還券紀錄的月份 `sbl_history` 沒有列，但 raw 仍是 found。
```sql
WITH t AS (SELECT (now() AT TIME ZONE 'Asia/Taipei')::date AS d),
e AS (SELECT (date_trunc('month', d - 5) + INTERVAL '4 days')::date AS expected_as_of FROM t)
SELECT s.stk_code, max(h.as_of) AS latest_as_of, e.expected_as_of
FROM unnest(ARRAY['2330','2317','2454']) AS s(stk_code) CROSS JOIN e
LEFT JOIN pop.raw_sbl_history h ON h.stk_code = s.stk_code AND h.sbl_history->>'found' = 'true'
GROUP BY s.stk_code, e.expected_as_of
HAVING max(h.as_of) IS DISTINCT FROM e.expected_as_of
```

### C3 uniqueness — 同一檔同一天同時在月表與當月表時，量價完全相同（否則 UNION 去不掉，同一天算兩次）
```sql
SELECT d.stk_code, d.trade_date, d.close AS monthly_close, c.close AS current_close, d.volume AS monthly_volume, c.volume AS current_volume
FROM pop.ohlcv_daily d JOIN pop.ohlcv_daily_current c USING (stk_code, trade_date)
WHERE d.stk_code IN ('2330','2317','2454')
  AND (d.open, d.high, d.low, d.close, d.volume) IS DISTINCT FROM (c.open, c.high, c.low, c.close, c.volume)
```
可比對列數（重疊的日子；2026-12-05 預期 11-28 × 3 檔 = 3）：
```sql
SELECT count(*) FROM pop.ohlcv_daily d JOIN pop.ohlcv_daily_current c USING (stk_code, trade_date)
WHERE d.stk_code IN ('2330','2317','2454')
```

### C4 completeness — 2026-10-01 起，任一檔有日 K 的交易日，三檔都有（交易日曆一致）
```sql
WITH bars AS (
  SELECT stk_code, trade_date FROM pop.ohlcv_daily WHERE stk_code IN ('2330','2317','2454') AND trade_date >= DATE '2026-10-01'
  UNION
  SELECT stk_code, trade_date FROM pop.ohlcv_daily_current WHERE stk_code IN ('2330','2317','2454')
), days AS (SELECT DISTINCT trade_date FROM bars)
SELECT s.stk_code, d.trade_date AS missing_date
FROM unnest(ARRAY['2330','2317','2454']) AS s(stk_code) CROSS JOIN days d
WHERE NOT EXISTS (SELECT 1 FROM bars b WHERE b.stk_code = s.stk_code AND b.trade_date = d.trade_date)
```

### C5 cross-source — 估值收盤價（TWSE BWIBBU）= 同一天的日 K 收盤價（TWSE STOCK_DAY／當日行情），誤差 1%
兩個 endpoint、兩個 adapter（`app/valuation_source.py`、`app/ohlcv_source.py`），不是互推。
```sql
WITH o AS (
  SELECT stk_code, trade_date, close FROM pop.ohlcv_daily WHERE stk_code IN ('2330','2317','2454')
  UNION
  SELECT stk_code, trade_date, close FROM pop.ohlcv_daily_current WHERE stk_code IN ('2330','2317','2454')
)
SELECT v.stk_code, v.as_of, v.data_date, v.close_price, o.close
FROM pop.company_valuation v JOIN o ON o.stk_code = v.stk_code AND o.trade_date = v.data_date
WHERE v.stk_code IN ('2330','2317','2454') AND abs(v.close_price - o.close) > 0.01 * o.close
```
可比對列數（預期 2026-10、11 月取樣 × 3 檔 = 6）：
```sql
WITH o AS (
  SELECT stk_code, trade_date FROM pop.ohlcv_daily WHERE stk_code IN ('2330','2317','2454')
  UNION
  SELECT stk_code, trade_date FROM pop.ohlcv_daily_current WHERE stk_code IN ('2330','2317','2454')
)
SELECT count(*) FROM pop.company_valuation v JOIN o ON o.stk_code = v.stk_code AND o.trade_date = v.data_date
WHERE v.stk_code IN ('2330','2317','2454')
```

### C6 reasonableness — 單日漲跌不超過 10% 漲跌停（用 `change` 推前一日參考價）
```sql
WITH o AS (
  SELECT stk_code, trade_date, close, change FROM pop.ohlcv_daily WHERE stk_code IN ('2330','2317','2454')
  UNION
  SELECT stk_code, trade_date, close, change FROM pop.ohlcv_daily_current WHERE stk_code IN ('2330','2317','2454')
)
SELECT stk_code, trade_date, close, change, round(100 * change / (close - change), 2) AS pct
FROM o WHERE change IS NOT NULL AND close - change > 0 AND abs(change) > 0.10 * (close - change) + 0.01
```

## 已知限制
- C1 只能驗 2026-12-02 起才有的記錄時間（I035）；資料庫 2026-12-05 清空後，所有列的記錄時間都是重爬當天，歷史月份的日 K 一定「晚於收盤」，C1 實際上只對最近幾天有鑑別力（盤中被凍結的當天 K 棒）。
- C4 只驗三檔之間的日曆一致，抓不到三檔同時缺的交易日（例：整天的全市場呼叫失敗）。
- 決策用 12-04 收盤，12-05 是週六；週一 12-07 才能成交。
- 出題時（2026-12-05）三檔還沒有日 K、借券與估值，試跑只確認 SQL 可執行。C6 的規則已在清空前對全表驗過（README §7.1）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；資料還沒爬，C1、C3、C5 可比對 0（INCONCLUSIVE）、C2 FAIL（還沒爬），C4、C6 0 違規 |
| 2026-12-05 | PASS 6／6 | [run](../runs/2026-12-05_Q065.md) | 第一次執行；2454 列入動能觀察（+13.57%）；C1 可比對 141、C3 3、C5 6；抽查 2454 11-06 弱相符、12-04 INCONCLUSIVE |
| 2026-12-21 | PASS 5／6（C3 INCONCLUSIVE） | [r141](../runs/2026-12-21_Q065_r141.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 7 列；C3 月中沒有月表 ↔ 當月表重疊日，可比對 0 |
