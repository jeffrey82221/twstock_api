---
id: Q107
title: 統一、長榮、玉山金 2025 年底收盤比全年平均收盤高 10% 以上嗎？2025 全年日 K 的最高、最低（含日期）對得上證交所 OpenAPI 上市個股年成交資訊 FMNPTK_ALL、全年成交股數、金額、筆數加總與平均收盤也相等嗎？每個月的交易日數等於 FMTQIK、全表每股每天一列、開高低收的大小關係成立嗎？
strategy: technical          # §5.1 技術
status: passing
stocks: ["1216", "2603", "2884"]
window: {since: 2025-01-01, until: 2025-12-31}
pop_tables: [ohlcv_daily]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["1216", "2603", "2884"]}
    order_by: ["month_start_date"]
    since: 2025-01-01
    until: 2025-12-01
    budget: 36               # TWSE STOCK_DAY 單股單月；12 個月 × 3 檔（§8.3 TWSE 上限 120）
issues: []
last_run: 2026-12-20
---

## 決策情境
回測：2025-12-31 收盤後檢視全年。年底收盤 ≥ 全年平均收盤 × 1.10 → 「年底強勢」，隔年初列入動能觀察；≤ × 0.90 → 「年底弱勢」；其餘不動作。全年平均收盤用日 K 的收盤平均。

**品質目的**：歷史日 K（`ohlcv_daily`，TWSE STOCK_DAY 單股單月）的準確性驗過很多次（13 條），都是**抽幾天**的單日值。證交所 OpenAPI `FMNPTK_ALL`（上市個股年成交資訊，民國 114 年 = 2025）給每檔的全年成交股數、金額、筆數、最高價與日期、最低價與日期、平均收盤價，是交易所的另一個介面（README §7.1 accuracy 第 1 類），管線沒有用到。加總值同時檢查 243 個交易日：少一天、多一天、某天量錯，總和都會差。`FMTQIK`（集中市場每日市場成交資訊）的每月天數是交易日的期待集合。

邊界案例（2026-12-20 下載）：
- 2025 年交易日 243 天（FMTQIK 逐月：1 月 15、2 月 19、3 月 21、4 月 20、5 月 20、6 月 21、7 月 23、8 月 21、9 月 21、10 月 20、11 月 20、12 月 22）；1 月有春節封關、4 月有清明連假。
- 三檔的全年最低都在 4 月關稅衝擊（1216 04-07 73.80、2603 04-09 171.00、2884 04-09 25.50）。
- 日 K 與 FMNPTK 都是原始價（不還原除權息），可以直接比。

## 決策 SQL
```sql
WITH d AS (
  SELECT DISTINCT stk_code, trade_date, close FROM pop.ohlcv_daily
  WHERE stk_code IN ('1216','2603','2884') AND trade_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'
), a AS (
  SELECT stk_code, avg(close) AS avg_close, max(trade_date) AS last_day, count(*) AS n FROM d GROUP BY stk_code
)
SELECT a.stk_code, a.n, round(a.avg_close, 2) AS avg_close, d.close AS year_end_close,
       round(100 * (d.close / a.avg_close - 1), 1) AS vs_avg_pct,
       CASE WHEN d.close IS NULL OR a.last_day <> DATE '2025-12-31' THEN '資料不足'
            WHEN d.close >= a.avg_close * 1.10 THEN '年底強勢'
            WHEN d.close <= a.avg_close * 0.90 THEN '年底弱勢'
            ELSE '不動作' END AS signal
FROM a LEFT JOIN d ON d.stk_code = a.stk_code AND d.trade_date = a.last_day
ORDER BY a.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 2025 全年最高價、最低價 = FMNPTK_ALL，而且 FMNPTK 標的日期那天的最高（最低）就是全年最高（最低）
golden：`https://openapi.twse.com.tw/v1/exchangeReport/FMNPTK_ALL`（Year 114，2026-12-20 下載）。同一個極值可能出現在好幾天，所以不比「DB 哪一天最大」，改驗 golden 那一天的值。
```sql
WITH g(stk_code, hi, hi_date, lo, lo_date) AS (VALUES
  ('1216', 87.20, DATE '2025-07-23', 73.80, DATE '2025-04-07'),
  ('2603', 265.00, DATE '2025-05-23', 171.00, DATE '2025-04-09'),
  ('2884', 35.40, DATE '2025-07-17', 25.50, DATE '2025-04-09')
), y AS (
  SELECT stk_code, max(high) AS hi, min(low) AS lo FROM pop.ohlcv_daily
  WHERE stk_code IN ('1216','2603','2884') AND trade_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'
  GROUP BY stk_code
)
SELECT g.stk_code, y.hi, g.hi, h.high AS high_on_hi_date, y.lo, g.lo, l.low AS low_on_lo_date
FROM g JOIN y USING (stk_code)
LEFT JOIN (SELECT DISTINCT stk_code, trade_date, high FROM pop.ohlcv_daily) h ON h.stk_code = g.stk_code AND h.trade_date = g.hi_date
LEFT JOIN (SELECT DISTINCT stk_code, trade_date, low FROM pop.ohlcv_daily) l ON l.stk_code = g.stk_code AND l.trade_date = g.lo_date
WHERE y.hi <> g.hi OR y.lo <> g.lo OR h.high IS DISTINCT FROM g.hi OR l.low IS DISTINCT FROM g.lo
```
可比對列數（預期 3）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.ohlcv_daily
WHERE stk_code IN ('1216','2603','2884') AND trade_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31'
```

### C2 cross-source — 2025 全年成交股數、成交金額、成交筆數加總 = FMNPTK_ALL（完全相等）；平均收盤 = FMNPTK 平均收盤價（交易所先四捨五入到 3 位、再到 2 位）
第 118 輪第一次執行：2603 全年 243 天收盤和 49,510.00（與 STOCK_DAY 逐日相同）÷ 243 = 203.74486，直接四捨五入是 203.74，FMNPTK 是 203.75：交易所先到 3 位（203.745）再到 2 位（兩段式四捨五入），比對改成同樣的兩段式、完全相等。
```sql
WITH g(stk_code, vol, val, txn, avg_close) AS (VALUES
  ('1216', 2850008597::bigint, 225664781299::bigint, 1646289::bigint, 79.19),
  ('2603', 3813284462::bigint, 809873348137::bigint, 3303687::bigint, 203.75),
  ('2884', 8493023395::bigint, 265171682695::bigint, 3116230::bigint, 31.00)
), y AS (
  SELECT stk_code, sum(volume) AS vol, sum(trade_value) AS val, sum(transaction_count) AS txn, avg(close) AS avg_close, count(*) AS n
  FROM (SELECT DISTINCT stk_code, trade_date, volume, trade_value, transaction_count, close FROM pop.ohlcv_daily
        WHERE stk_code IN ('1216','2603','2884') AND trade_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31') x
  GROUP BY stk_code
)
SELECT g.stk_code, y.n, y.vol, g.vol, y.val, g.val, y.txn, g.txn, round(y.avg_close, 4) AS db_avg, g.avg_close
FROM g JOIN y USING (stk_code)
WHERE y.vol <> g.vol OR y.val <> g.val OR y.txn <> g.txn OR round(round(y.avg_close, 3), 2) <> g.avg_close
```
可比對列數（預期 3）：同 C1 的查詢。
```sql
SELECT count(DISTINCT stk_code) FROM pop.ohlcv_daily
WHERE stk_code IN ('1216','2603','2884') AND trade_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31' AND volume IS NOT NULL
```

### C3 completeness — 3 檔 × 2025 年每個月的日 K 天數 = FMTQIK 的交易日數（全年 243）；沒有收盤價的那天必須是當天零成交（個股暫停交易）
golden：`https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?date=2025MM01&response=json`（逐月，2026-12-20 下載）。從期待集合出發（README §7.2）：缺月份也會回報。第 118 輪第一次執行：2884 玉山金 2025-11-05 證交所 STOCK_DAY 本來就是零成交、價格「--」（11-06 標 X 不比價），列在、收盤 NULL 是正確的；FMTQIK 是市場的交易日，個股暫停交易那天也要有一列，只是零成交。所以天數改成「有收盤價，或成交股數 = 0 的列」，收盤 NULL 而有成交量才算缺。
```sql
WITH g(m, days) AS (VALUES (1, 15), (2, 19), (3, 21), (4, 20), (5, 20), (6, 21), (7, 23), (8, 21), (9, 21), (10, 20), (11, 20), (12, 22)),
s(stk_code) AS (VALUES ('1216'), ('2603'), ('2884')),
c AS (
  SELECT stk_code, extract(month FROM trade_date)::int AS m, count(DISTINCT trade_date) AS n
  FROM pop.ohlcv_daily
  WHERE stk_code IN ('1216','2603','2884') AND trade_date BETWEEN DATE '2025-01-01' AND DATE '2025-12-31' AND (close IS NOT NULL OR volume = 0)
  GROUP BY 1, 2
)
SELECT s.stk_code, g.m, g.days, coalesce(c.n, 0) AS db_days
FROM s CROSS JOIN g LEFT JOIN c ON c.stk_code = s.stk_code AND c.m = g.m
WHERE coalesce(c.n, 0) <> g.days
```

### C4 uniqueness — 全表：歷史日 K 同一檔同一天只有一列（實體鍵 stk_code、trade_date）
相鄰月份的取樣窗口重疊、或同一個月被兩個 as_of 抓到，會讓加總多算一天。
```sql
SELECT stk_code, trade_date, count(*) FROM pop.ohlcv_daily
GROUP BY 1, 2 HAVING count(*) > 1
```

### C5 validity — 全表：最低 ≤ 開盤、收盤 ≤ 最高，量、值、筆數不為負
欄位錯置（開高低收順序換掉、千分位解析錯）會破壞大小關係。
```sql
SELECT stk_code, trade_date, open, high, low, close, volume, trade_value, transaction_count
FROM pop.ohlcv_daily
WHERE close IS NOT NULL
  AND (low > least(open, close) OR high < greatest(open, close) OR low > high
       OR volume < 0 OR trade_value < 0 OR transaction_count < 0)
```

## 已知限制
- FMNPTK_ALL 只給最近一個完整年度：2027 年初換成 2026 年，C1、C2 的 golden 寫在 `VALUES`。
- FMNPTK 與 STOCK_DAY 都是證交所同一份成交資料；一致只代表管線沒有抓錯、少抓、存錯。
- 加總相等抓不到「兩天的量互換」這類不改變總和的錯（單日值由其他題抽查）。
- 個股暫停交易日（例：2884 2025-11-05）在日 K 是零成交、收盤 NULL；全年平均收盤（決策與 C2）只平均有收盤的日子，與 FMNPTK 的口徑相同（2884 242 天平均 31.00）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 112 輪）：SQL 都可執行、沒有 WARN §5.2；三檔 2025 日 K 還沒爬：C1、C2 可比對 0（INCONCLUSIVE）、C3 FAIL 36、C4、C5 全表 2,260 列 0 違規；dry-run ohlcv_monthly_list 36；golden FMNPTK_ALL（Year 114）、FMTQIK 2025 逐月 243 天，2026-12-20 下載 |
| 2026-12-20 | PASS（5／5，卡片更正後） | [r118](../runs/2026-12-20_Q107_r118.md) | 第一次執行（第 118 輪）：補爬 36 列；第一次跑 C2 FAIL 1（2603 平均收盤 203.7449 vs FMNPTK 203.75：交易所兩段式四捨五入）、C3 FAIL 1（2884 2025-11-05 個股零成交，STOCK_DAY 本來就是「--」）都是卡片設計（L7），更正後 5／5；三檔都不動作 |
