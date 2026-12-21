---
id: Q096
title: 長榮、中華電、兆豐金 12 月第一週（11-30 收盤 → 12-04 收盤）漲超過 3% 嗎？當月日 K（MI_INDEX 日檔路徑）對得上證交所個股日成交資訊（STOCK_DAY）嗎？月份結束後同一天在歷史表與當月表的值相同嗎？當月日 K 都是收盤後才抓的嗎？
strategy: technical          # §5.1 技術／短線動能
status: passing
stocks: ["2603", "2412", "2886"]
window: {since: 2026-11-30, until: 2026-12-04}
pop_tables: [ohlcv_daily_current, ohlcv_daily]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: ohlcv_current_day_list
    filters: {stk_code: ["2603", "2412", "2886"]}
    order_by: ["trade_date"]
    since: 2026-11-30
    until: 2026-12-04
    budget: 15               # 5 個交易日 × 3 檔；/api/ohlcv 單日 → MI_INDEX 全市場日檔（磁碟快取跨股共用，上游約 5 次）
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2603", "2412", "2886"]}
    order_by: ["month_start_date"]
    since: 2026-11-01
    until: 2026-11-01
    budget: 3                # TWSE STOCK_DAY 單股單月（11-30 的基準收盤＋C2 的重疊日）
issues: [I058]
last_run: 2026-12-06
---

## 決策情境
決策時點 T = 2026-12-04 收盤後（台北 2026-12-05 取資料；只用 `trade_date ≤ T`）。12-04 收盤 ÷ 11-30 收盤 − 1 > 3% → 「短線轉強」，列入觀察；< −3% → 「短線轉弱」；其餘不動作。

**品質目的**：當月日 K 走另一條管線（I021 修法）：`ohlcv_current_day_list` → `raw_ohlcv_current_day`（`/api/ohlcv?from=D&to=D`，單日 → TWSE MI_INDEX 全市場日檔）→ `ohlcv_daily_current`；歷史月份走 `ohlcv_monthly_list` → STOCK_DAY 個股月檔 → `ohlcv_daily`。db/poc/README 寫「月份結束後同一天兩張表都有、值相同，UNION 去重」，但沒有斷言守住：兩條路徑解析的欄位、單位（股 vs 千股）、漲跌符號不一致時，UNION 不會去重，同一天會出現兩列。這題用管線外直接下載的 STOCK_DAY 驗當月路徑，並對全表比對兩條路徑的重疊日。

邊界案例：
- 11-30（週一）是 11 月最後一個交易日：當月表的 seed 下界是 `LEAST(月初, 今天 − 7)` = 11-28，所以 11-30 在兩張表都有，是 C2 的重疊日。
- 11-28（週六）、11-29（週日）不在 seed（`ISODOW < 6`）。
- 兆豐金 12-01 漲 1.95 元（+4.07%），之後三天連跌；長榮 12-03 單日 +13.50 元（+5.27%）。
- 今天（12-05）是週六，seed 上界 `CURRENT_DATE − 1` = 12-04；C4 守住「盤中不抓」。

## 決策 SQL
```sql
WITH k AS (               -- 歷史表優先、當月表 anti-join 補（db/poc README 查詢契約，I044）
  SELECT stk_code, trade_date, close FROM pop.ohlcv_daily
  WHERE stk_code IN ('2603','2412','2886') AND trade_date = DATE '2026-11-30'
  UNION ALL
  SELECT c.stk_code, c.trade_date, c.close FROM pop.ohlcv_daily_current c
  WHERE c.stk_code IN ('2603','2412','2886') AND c.trade_date IN (DATE '2026-11-30', DATE '2026-12-04')
    AND NOT EXISTS (SELECT 1 FROM pop.ohlcv_daily d WHERE d.stk_code = c.stk_code AND d.trade_date = c.trade_date)
)
SELECT s.stk_code, b.close AS close_1130, e.close AS close_1204,
       round(100 * (e.close / NULLIF(b.close, 0) - 1), 2) AS ret_pct,
       CASE WHEN b.close IS NULL OR e.close IS NULL THEN '資料不足'
            WHEN e.close / b.close - 1 > 0.03 THEN '短線轉強（列入觀察）'
            WHEN e.close / b.close - 1 < -0.03 THEN '短線轉弱'
            ELSE '不動作' END AS signal
FROM unnest(ARRAY['2603','2412','2886']) AS s(stk_code)
LEFT JOIN (SELECT stk_code, close FROM k WHERE trade_date = DATE '2026-11-30') b ON b.stk_code = s.stk_code
LEFT JOIN (SELECT stk_code, close FROM k WHERE trade_date = DATE '2026-12-04') e ON e.stk_code = s.stk_code
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 當月表 12-01～12-04 的開高低收、成交股數 = TWSE STOCK_DAY（3 檔 × 4 天，完全相等）
```sql
-- golden：https://www.twse.com.tw/exchangeReport/STOCK_DAY?response=json&date=20261201&stockNo=XXXX（2026-12-05 下載）
WITH g(stk_code, trade_date, open, high, low, close, volume) AS (VALUES
  ('2603', DATE '2026-12-01', 252.50, 255.50, 250.00, 254.00, 33828552),
  ('2603', DATE '2026-12-02', 254.00, 256.50, 249.00, 256.00, 35760886),
  ('2603', DATE '2026-12-03', 256.00, 270.00, 254.00, 269.50, 17803438),
  ('2603', DATE '2026-12-04', 270.00, 271.00, 264.00, 266.50,  9970915),
  ('2412', DATE '2026-12-01', 166.00, 167.50, 161.50, 162.50, 31395165),
  ('2412', DATE '2026-12-02', 162.50, 163.50, 160.50, 161.00, 24804418),
  ('2412', DATE '2026-12-03', 161.00, 162.00, 157.50, 159.50, 19103205),
  ('2412', DATE '2026-12-04', 159.00, 163.00, 158.00, 161.00, 20498873),
  ('2886', DATE '2026-12-01',  47.60,  51.10,  47.60,  49.85, 81792792),
  ('2886', DATE '2026-12-02',  49.80,  50.70,  49.00,  49.00, 80837560),
  ('2886', DATE '2026-12-03',  49.00,  49.30,  47.70,  48.00, 53413866),
  ('2886', DATE '2026-12-04',  48.00,  48.40,  47.45,  47.45, 15169500)
)
SELECT g.stk_code, g.trade_date, c.open, g.open, c.high, g.high, c.low, g.low, c.close, g.close, c.volume, g.volume
FROM g JOIN pop.ohlcv_daily_current c ON c.stk_code = g.stk_code AND c.trade_date = g.trade_date
WHERE c.open IS DISTINCT FROM g.open OR c.high IS DISTINCT FROM g.high OR c.low IS DISTINCT FROM g.low
   OR c.close IS DISTINCT FROM g.close OR c.volume IS DISTINCT FROM g.volume
```

可比對列數：
```sql
SELECT count(*) FROM pop.ohlcv_daily_current
WHERE stk_code IN ('2603','2412','2886') AND trade_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-04'
```

### C2 cross-source — 同一檔同一天同時在歷史表與當月表時，開高低收、漲跌完全相同；成交股數上市完全相同，上櫃差 = 當天鉅額交易股數 ± 500（全表；I044 方案 A 改寫）
上市兩條路徑（STOCK_DAY 月檔、MI_INDEX 日檔）口徑相同；上櫃當月（dailyQuotes）含鉅額交易、單位股，歷史（tradingStock）不含、張 × 1000（[I044](../issues/I044-otc-volume-definition-differs-between-paths.md)），所以上櫃的 `當月 − 歷史` 應落在 [−500, 鉅額股數 + 500]。
```sql
-- golden（上櫃鉅額交易股數）：TPEx OpenAPI https://www.tpex.org.tw/openapi/v1/tpex_daily_trading_block（2026-12-05 下載；只列重疊日有鉅額交易的上櫃股）
WITH blk(stk_code, trade_date, block_shares) AS (VALUES
  ('3105', DATE '2026-11-30', 3000), ('5347', DATE '2026-11-30', 24000), ('6488', DATE '2026-11-30', 11000))
SELECT d.stk_code, d.trade_date, m.market, d.close, c.close, d.volume, c.volume, c.volume - d.volume AS vol_diff, b.block_shares, d.change, c.change
FROM pop.ohlcv_daily d
JOIN pop.ohlcv_daily_current c ON c.stk_code = d.stk_code AND c.trade_date = d.trade_date
LEFT JOIN pop.company_basic_info_list m ON m.stk_code = d.stk_code
LEFT JOIN blk b ON b.stk_code = d.stk_code AND b.trade_date = d.trade_date
WHERE d.open IS DISTINCT FROM c.open OR d.high IS DISTINCT FROM c.high OR d.low IS DISTINCT FROM c.low
   OR d.close IS DISTINCT FROM c.close OR d.change IS DISTINCT FROM c.change
   OR (m.market IS DISTINCT FROM '上櫃' AND d.volume IS DISTINCT FROM c.volume)
   OR (m.market = '上櫃' AND (d.volume IS NULL OR c.volume IS NULL
        OR c.volume - d.volume < -500 OR c.volume - d.volume > coalesce(b.block_shares, 0) + 500))
```

可比對列數（重疊的 檔 × 日，必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM pop.ohlcv_daily d JOIN pop.ohlcv_daily_current c ON c.stk_code = d.stk_code AND c.trade_date = d.trade_date
```

### C3 completeness — 3 檔在 11-30～12-04 的 5 個交易日都拿得到：12-01～12-04 在當月表、11-30 在歷史表
2026-12-21 改寫（[I058](../issues/I058-first-week-cards-bound-to-moving-seed-window.md)；原版要求 11-30 也在當月表）：`ohlcv_current_day_list` 的起點是「當月 1 號與 7 天前較早者」，12 月第二週起已不含 11-30，重建前 insert 的 11-30 當月列在 2026-12-20 清空、補不回來。原意（5 個交易日都拿得到、當月第一天接得上歷史表）改成「12-01 ～ 12-04 在當月表、11-30 在歷史表」。
```sql
WITH e AS (
  SELECT s.stk_code, d::date AS trade_date
  FROM unnest(ARRAY['2603','2412','2886']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2026-11-30', DATE '2026-12-04', INTERVAL '1 day') AS d
)
SELECT e.stk_code, e.trade_date, c.close AS current_close, d.close AS monthly_close
FROM e
LEFT JOIN pop.ohlcv_daily_current c ON c.stk_code = e.stk_code AND c.trade_date = e.trade_date
LEFT JOIN pop.ohlcv_daily d ON d.stk_code = e.stk_code AND d.trade_date = e.trade_date
WHERE (e.trade_date >= DATE '2026-12-01' AND c.close IS NULL) OR (e.trade_date = DATE '2026-11-30' AND d.close IS NULL)
```

### C4 point-in-time — 當月表每根日 K 第一次被抓的時間（台北）晚於該交易日 14:30（全表；[Q065](Q065-momentum-bar-record-time.md) C1 只驗 3 檔，I021 的盤中凍結）
```sql
WITH f AS (
  SELECT substring(url FROM 'stk_code=([0-9A-Z]+)') AS stk_code,
         substring(url FROM 'from=([0-9]{4}-[0-9]{2}-[0-9]{2})')::date AS f_from,
         substring(url FROM 'to=([0-9]{4}-[0-9]{2}-[0-9]{2})')::date AS f_to, first_at
  FROM job_control.fetch_record WHERE url LIKE '%/api/ohlcv?%'
)
SELECT c.stk_code, c.trade_date, f.first_at AT TIME ZONE 'Asia/Taipei' AS first_fetch_taipei
FROM pop.ohlcv_daily_current c
JOIN f ON f.stk_code = c.stk_code AND c.trade_date BETWEEN f.f_from AND f.f_to AND f.f_from = f.f_to
WHERE f.first_at AT TIME ZONE 'Asia/Taipei' < c.trade_date + TIME '14:30'
```

## 已知限制
- golden 只有 3 檔 × 4 天；C2 的重疊日目前只有月底那一天（當月表 seed 只回看 7 天）。
- STOCK_DAY 與 MI_INDEX 都是 TWSE 發布，數字同源；抓得到的是兩條 adapter 的解析、單位與欄位對應錯，抓不到 TWSE 本身的錯。
- 只驗上市；上櫃當月走 TPEx dailyQuotes，歷史走 tradingStock（I042），重疊比對同一條 C2 也會涵蓋上櫃（全表）。上櫃重疊日的成交量口徑不同（[I044](../issues/I044-otc-volume-definition-differs-between-paths.md)，方案 A 揭露）：C2 的上櫃成交量容差用寫死的鉅額交易清單（目前只有 11-30 三檔）；之後新的重疊日（12-31 起）若有上櫃鉅額交易，C2 會報差額 = 鉅額股數的列，要補 `blk` 清單（TPEx `tpex_daily_trading_block`）再判斷。成交金額、筆數不比。`market` 取 `company_basic_info_list`，ETF 不在表內時按上市（完全相同）比。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題（第 94 輪）：SQL 都可執行、沒有 WARN；C1 可比對 2（2412、2886 的 12-04 已在當月表）0 違規；C2 全表重疊 3 列（2330、2317、2454 的 11-30）0 違規；C3 FAIL 13（還沒爬）；C4 全表當月 17 列 0 違規；dry-run 當月 13、月檔 3；golden STOCK_DAY 202612 2026-12-05 下載 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q096_r98.md) | 第一次執行（第 98 輪）：補爬當月 13、月檔 3 列；C1 12／12 完全相等、C2 全表重疊 6 列、C4 全表當月 30 根都在收盤後抓；2603 短線轉強 |
| 2026-12-06 | PASS 4／4 | [run](../runs/2026-12-06_Q096_r105.md) | 修復同步 I044（第 105 輪）：C2 依方案 A 改寫（上櫃成交量差 ≤ 鉅額 + 500），重疊日 9 列（含上櫃 3 列）PASS；`blk` 對 TPEx 核對相符 |
| 2026-12-21 | PASS 3／4（C2 INCONCLUSIVE） | [r143](../runs/2026-12-21_Q096_r143.md) | 修復同步（§11.0 第 6 條）：I058 修後（`370c698`）重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
