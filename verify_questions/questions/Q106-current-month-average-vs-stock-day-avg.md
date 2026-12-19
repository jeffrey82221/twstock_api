---
id: Q106
title: 台積電、鴻海、中華電、台泥、大立光 12-18 收盤比 12 月均價低 3% 以上嗎？當月日 K 12-18 的開高低收量值筆數對得上證交所 OpenAPI STOCK_DAY_ALL、用當月日 K 算的 12 月均價等於 STOCK_DAY_AVG_ALL、12 月 14 個交易日都在、最新一天跟到 12-18、全表每股每天一列嗎？
strategy: technical          # §5.1 技術
status: passing
stocks: ["2330", "2317", "2412", "1101", "3008"]
window: {since: 2026-12-01, until: 2026-12-18}
pop_tables: [ohlcv_daily_current]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: ohlcv_current_day_list
    filters: {stk_code: ["2330", "2317", "2412", "1101", "3008"]}
    order_by: ["trade_date"]
    since: 2026-12-01
    until: 2026-12-18
    budget: 70               # 14 個交易日 × 5 檔；/api/ohlcv 單日 → MI_INDEX 全市場日檔（磁碟快取跨股共用，上游約 14 次）
issues: []
last_run: 2026-12-20
---

## 決策情境
決策時點 T = 2026-12-18（週五收盤後）。收盤 ≤ 12 月均價 × 0.97 → 「弱於月均」，暫緩加碼；收盤 ≥ 月均價 × 1.03 → 「強於月均」；其餘不動作。月均價用當月日 K 的收盤平均（12-01 ～ 12-18）。

**品質目的**：當月日 K（`ohlcv_daily_current`，I021 方案 B）走 `/api/ohlcv` 單日 → 證交所 MI_INDEX 全市場日檔，驗過的是單日值：Q096 對個股 STOCK_DAY 3 檔 5 天、Q099 漲跌欄。這題用證交所 OpenAPI 兩個沒用過的介面（README §7.1 accuracy 第 1 類，交易所的另一個介面，管線沒有用到）：
1. `STOCK_DAY_ALL`（上市個股日成交資訊，最新一個交易日）驗 12-18 的開高低收、成交股數、成交金額、成交筆數。
2. `STOCK_DAY_AVG_ALL`（上市個股日收盤價及月平均價）的月平均價是交易所用整個月的收盤算的：當月日 K 少一天、多一天、某天收盤錯，平均都會差。一個值同時檢查 14 天的收盤。

邊界案例（2026-12-20 下載，資料日期 1151218）：
- 3008 大立光 12-18 跌 250 元，最低 3,965、收 4,030，月均 4,227.14：收盤低於月均 4.7%，是唯一觸發「弱於月均」的一檔。
- 2412 中華電收 172.50、月均 166.96（+3.3%），2317 鴻海收 222.50、月均 216.61（+2.7%，沒到 3%）。
- 2330 台積電 12-10 除息 7 元（TWT49U），月均是原始收盤的平均，不還原；當月日 K 也存原始收盤。

## 決策 SQL
```sql
WITH m AS (
  SELECT stk_code, round(avg(close), 2) AS month_avg, count(*) AS n
  FROM (SELECT DISTINCT stk_code, trade_date, close FROM pop.ohlcv_daily_current
        WHERE stk_code IN ('2330','2317','2412','1101','3008') AND trade_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-18') x
  GROUP BY stk_code
), c AS (
  SELECT DISTINCT stk_code, close FROM pop.ohlcv_daily_current
  WHERE stk_code IN ('2330','2317','2412','1101','3008') AND trade_date = DATE '2026-12-18'
)
SELECT m.stk_code, c.close, m.month_avg, m.n, round(100 * (c.close / m.month_avg - 1), 2) AS vs_avg_pct,
       CASE WHEN c.close IS NULL THEN '資料不足'
            WHEN c.close <= m.month_avg * 0.97 THEN '弱於月均'
            WHEN c.close >= m.month_avg * 1.03 THEN '強於月均'
            ELSE '不動作' END AS signal
FROM m LEFT JOIN c USING (stk_code)
ORDER BY m.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 12-18 的開高低收、成交股數、成交金額、成交筆數 = 證交所 OpenAPI STOCK_DAY_ALL
golden：`https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL`（資料日期 1151218，2026-12-20 下載）。價格到 0.05 元（2 位小數），量值筆數是整數，完全相等。
```sql
WITH g(stk_code, o, h, l, c, vol, val, txn) AS (VALUES
  ('2330', 2155.00, 2165.00, 2105.00, 2125.00, 54350348::bigint, 115684916275::bigint, 79314),
  ('2317', 220.50, 222.50, 217.50, 222.50, 53052126::bigint, 11713935244::bigint, 26072),
  ('2412', 170.50, 172.50, 169.00, 172.50, 16176435::bigint, 2775408802::bigint, 12857),
  ('1101', 23.35, 24.00, 23.30, 23.60, 31794991::bigint, 752710301::bigint, 7480),
  ('3008', 4405.00, 4455.00, 3965.00, 4030.00, 2074452::bigint, 8581370405::bigint, 16263))
SELECT g.stk_code, d.open, d.high, d.low, d.close, d.volume, d.trade_value, d.transaction_count, g.*
FROM g JOIN (SELECT DISTINCT stk_code, open, high, low, close, volume, trade_value, transaction_count
             FROM pop.ohlcv_daily_current WHERE trade_date = DATE '2026-12-18') d USING (stk_code)
WHERE d.open <> g.o OR d.high <> g.h OR d.low <> g.l OR d.close <> g.c
   OR d.volume <> g.vol OR d.trade_value <> g.val OR d.transaction_count <> g.txn
```
可比對列數（預期 5）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.ohlcv_daily_current
WHERE stk_code IN ('2330','2317','2412','1101','3008') AND trade_date = DATE '2026-12-18' AND close IS NOT NULL
```

### C2 cross-source — 當月日 K 12-01 ～ 12-18 的收盤平均（四捨五入到 2 位）= STOCK_DAY_AVG_ALL 月平均價
golden：`https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_AVG_ALL`（資料日期 1151218，2026-12-20 下載）。交易所的月平均價是「當月到資料日期為止的收盤平均」，2 位小數；容許 0.005（末位的一半）。
```sql
WITH g(stk_code, avg_price) AS (VALUES
  ('2330', 2140.00), ('2317', 216.61), ('2412', 166.96), ('1101', 24.08), ('3008', 4227.14)
), m AS (
  SELECT stk_code, avg(close) AS a, count(*) AS n
  FROM (SELECT DISTINCT stk_code, trade_date, close FROM pop.ohlcv_daily_current
        WHERE trade_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-18') x
  GROUP BY stk_code
)
SELECT g.stk_code, m.n, round(m.a, 4) AS db_avg, g.avg_price
FROM g JOIN m USING (stk_code)
WHERE abs(round(m.a, 2) - g.avg_price) > 0.005
```
可比對列數（預期 5）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.ohlcv_daily_current
WHERE stk_code IN ('2330','2317','2412','1101','3008') AND trade_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-18'
```

### C3 completeness — 5 檔 × 12 月 14 個交易日（12-01 ～ 04、07 ～ 11、14 ～ 18）每天都有一根有收盤的日 K
從期待集合出發（README §7.2）；12 月沒有休市日（證交所 OpenAPI `holidaySchedule`）。
```sql
SELECT s.stk_code, d::date AS trade_date
FROM unnest(ARRAY['2330','2317','2412','1101','3008']) s(stk_code)
CROSS JOIN generate_series(DATE '2026-12-01', DATE '2026-12-18', INTERVAL '1 day') d
WHERE extract(isodow FROM d) < 6
  AND NOT EXISTS (SELECT 1 FROM pop.ohlcv_daily_current o
                  WHERE o.stk_code = s.stk_code AND o.trade_date = d::date AND o.close IS NOT NULL)
```

### C4 timeliness — 2026-12-20（週日）補爬後，5 檔當月日 K 的最新一天 = 上一個交易日 12-18
```sql
SELECT s.stk_code, max(o.trade_date) AS latest
FROM unnest(ARRAY['2330','2317','2412','1101','3008']) s(stk_code)
LEFT JOIN pop.ohlcv_daily_current o ON o.stk_code = s.stk_code
GROUP BY s.stk_code
HAVING max(o.trade_date) IS DISTINCT FROM DATE '2026-12-18'
```

### C5 uniqueness — 全表：當月日 K 同一檔同一天只有一列（實體鍵 stk_code、trade_date）
同一天被兩個取樣列抓到（或月份結束後重抓）會讓月均價、20 日均線多算一天。
```sql
SELECT stk_code, trade_date, count(*) FROM pop.ohlcv_daily_current
GROUP BY 1, 2 HAVING count(*) > 1
```

## 已知限制
- `STOCK_DAY_ALL`、`STOCK_DAY_AVG_ALL` 只有最新一個交易日：下一個交易日（12-21）起 golden 會換，C1、C2 改用寫在 `VALUES` 的值；C4 的「上一個交易日」寫死 12-18，2026-12-21 收盤後執行要改。
- 月均價是收盤平均，驗不到開高低與量；14 天中某天收盤錯 0.01 元，平均只差 0.0007，會被 0.005 的容許值吸收（單日錯值由 C1、Q096 抓）。
- 兩個 OpenAPI 與 MI_INDEX 都是證交所同一份成交資料，一致只代表管線沒有抓錯、存錯。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 110 輪）：SQL 都可執行、沒有 WARN §5.2；當月日 K 還沒爬（全表 0 列）：C1、C2 可比對 0（INCONCLUSIVE）、C3 FAIL 70、C4 FAIL 5、C5 0 違規；dry-run ohlcv_current_day_list 70（= 14 個交易日 × 5 檔，holidaySchedule 12 月沒有休市日）；golden STOCK_DAY_ALL、STOCK_DAY_AVG_ALL 資料日期 1151218，2026-12-20 下載；要在 12-21 收盤前跑（C4） |
| 2026-12-20 | PASS（5／5） | [r116](../runs/2026-12-20_Q106_r116.md) | 第一次執行（第 116 輪）：補爬 70 列（11.1 s）；C1、C2 可比對 5；3008 −4.66% 弱於月均、2412 +3.32% 強於月均 |
