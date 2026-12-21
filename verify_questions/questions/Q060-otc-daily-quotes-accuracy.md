---
id: Q060
title: 上櫃 5483、3105、3264、6488 從 10-05 到 11-05 跌了多少、有沒有超跌（> 25%）？DB 的上櫃日 K 和櫃買中心每日收盤行情一樣嗎？量值的精度夠嗎？
strategy: technical          # §5.1 技術
status: passing
stocks: ["5483", "3105", "3264", "6488"]
window: {since: 2026-09-01, until: 2026-11-05}
pop_tables: [ohlcv_daily]
crawl:
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["5483", "3105", "3264", "6488"]}
    order_by: ["month_start_date"]
    since: 2026-09-01        # 出題時（2026-11-30）9–11 月 12 列都已爬（11 月那列 insert 當天凍結，I021；本題只用到 11-05）
    budget: 4                # TPEx tradingStock
issues: []
last_run: 2026-11-30
---

## 決策情境
2026-10-05 收盤到 11-05 收盤跌幅 > 25% → 「超跌」，列入反彈觀察（搭配 [Q059](Q059-otc-valuation-accuracy-peqrystock.md)：同期 PER 也修正）；漲幅 > 25% → 「過熱」；其餘不判斷。C1 FAIL 時結論不可信。

邊界案例：6488 一個月腰斬；9-05 是週六，取樣日回溯到 9-04。

## 決策 SQL
```sql
WITH o AS (
  SELECT stk_code, trade_date, close FROM pop.ohlcv_daily
  WHERE stk_code IN ('5483','3105','3264','6488') AND trade_date IN (DATE '2026-10-05', DATE '2026-11-05')
)
SELECT c.stk_code, p.close AS close_1005, c.close AS close_1105, round(100 * (c.close / p.close - 1), 1) AS change_pct,
       CASE WHEN c.close < 0.75 * p.close THEN '超跌' WHEN c.close > 1.25 * p.close THEN '過熱' ELSE '不判斷' END AS signal
FROM o c JOIN o p ON p.stk_code = c.stk_code AND p.trade_date = DATE '2026-10-05'
WHERE c.trade_date = DATE '2026-11-05' ORDER BY c.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 上櫃日 K 的開高低收、漲跌、成交筆數 = 櫃買中心「上櫃股票行情」（每日收盤行情），完全相等
golden 來自 `tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?date=<YYYY/MM/DD>&type=EW`（全市場日查詢），管線用的是 `afterTrading/tradingStock`（個股月查詢，`app/ohlcv_source.py`）。同一發布者的不同 endpoint，驗的是 adapter。量與值的精度另由 C2 驗。
```sql
WITH golden(stk_code, trade_date, open, high, low, close, change, volume, trade_value, cnt) AS (VALUES
  ('3105', DATE '2026-09-04', 465.00, 465.00, 438.50, 449.50, 3.00, 24240777, 10868746863, 26420),   -- 出處：tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?date=2026/09/04&type=EW，取得於 2026-11-29（以下同，日期依列）
  ('3264', DATE '2026-09-04', 231.00, 232.00, 224.50, 227.00, 1.00, 3131721, 713742960, 4795),
  ('5483', DATE '2026-09-04', 181.50, 185.00, 180.00, 183.50, 7.50, 10928185, 1993730211, 10145),
  ('6488', DATE '2026-09-04', 953.00, 983.00, 940.00, 981.00, 54.00, 8479505, 8185360883, 17795),
  ('3105', DATE '2026-10-05', 614.00, 630.00, 604.00, 615.00, 24.00, 48127911, 29694939981, 46423),
  ('3264', DATE '2026-10-05', 249.00, 249.00, 239.50, 241.50, -3.50, 19553892, 4735915155, 20461),
  ('5483', DATE '2026-10-05', 225.00, 229.00, 213.00, 214.50, -7.00, 33175153, 7265935607, 39950),
  ('6488', DATE '2026-10-05', 1220.00, 1235.00, 1175.00, 1180.00, -10.00, 18982607, 22887612060, 38341),
  ('3105', DATE '2026-11-05', 468.50, 487.00, 451.00, 451.00, -50.00, 24515235, 11488201172, 27976),
  ('3264', DATE '2026-11-05', 190.00, 192.00, 179.00, 179.50, -17.50, 10612409, 1958437198, 11169),
  ('5483', DATE '2026-11-05', 160.50, 163.00, 147.50, 148.00, -12.50, 10358683, 1596790417, 10447),
  ('6488', DATE '2026-11-05', 601.00, 619.00, 558.00, 564.00, -55.00, 18953974, 11018999667, 40954)
)
SELECT g.stk_code, g.trade_date, g.open, o.open AS db_open, g.high, o.high AS db_high, g.low, o.low AS db_low,
       g.close, o.close AS db_close, g.change, o.change AS db_change, g.cnt, o.transaction_count AS db_cnt
FROM golden g LEFT JOIN pop.ohlcv_daily o ON o.stk_code = g.stk_code AND o.trade_date = g.trade_date
WHERE o.stk_code IS NULL OR o.open <> g.open OR o.high <> g.high OR o.low <> g.low OR o.close <> g.close
   OR o.change IS DISTINCT FROM g.change OR o.transaction_count <> g.cnt
```
可比對列數（預期 12）：
```sql
SELECT count(*) FROM pop.ohlcv_daily
WHERE stk_code IN ('5483','3105','3264','6488') AND trade_date IN (DATE '2026-09-04', DATE '2026-10-05', DATE '2026-11-05')
```

### C2 precision — 上櫃成交股數、成交金額與每日收盤行情的差 ≤ 500（管線的個股月查詢以千股、千元為單位，捨入誤差最多半個單位）
`tradingStock` 回的是「成交仟股」「成交仟元」，adapter 乘 1,000 存成股與元；`dailyQuotes` 是精確的股數與元。出題時 12 列最大差：股數 495、金額 417（皆 ≤ 500，接近半個單位正是捨入的特徵）。超過半個單位代表單位錯（例：張當成股、千元當成元）或抓錯日。
```sql
WITH golden(stk_code, trade_date, volume, trade_value) AS (VALUES
  ('3105', DATE '2026-09-04', 24240777, 10868746863), ('3264', DATE '2026-09-04', 3131721, 713742960),
  ('5483', DATE '2026-09-04', 10928185, 1993730211), ('6488', DATE '2026-09-04', 8479505, 8185360883),
  ('3105', DATE '2026-10-05', 48127911, 29694939981), ('3264', DATE '2026-10-05', 19553892, 4735915155),
  ('5483', DATE '2026-10-05', 33175153, 7265935607), ('6488', DATE '2026-10-05', 18982607, 22887612060),
  ('3105', DATE '2026-11-05', 24515235, 11488201172), ('3264', DATE '2026-11-05', 10612409, 1958437198),
  ('5483', DATE '2026-11-05', 10358683, 1596790417), ('6488', DATE '2026-11-05', 18953974, 11018999667)   -- 出處：同 C1
)
SELECT g.stk_code, g.trade_date, g.volume, o.volume AS db_volume, g.trade_value, o.trade_value AS db_value
FROM golden g JOIN pop.ohlcv_daily o ON o.stk_code = g.stk_code AND o.trade_date = g.trade_date
WHERE abs(o.volume - g.volume) > 500 OR abs(o.trade_value - g.trade_value) > 500
```
可比對列數（預期 12）：
```sql
SELECT count(*) FROM pop.ohlcv_daily
WHERE stk_code IN ('5483','3105','3264','6488') AND trade_date IN (DATE '2026-09-04', DATE '2026-10-05', DATE '2026-11-05')
```

### C3 completeness — 4 檔在 9–10 月每個交易日都有日 K（以 2330 當交易日曆）
```sql
WITH cal AS (
  SELECT DISTINCT trade_date FROM pop.ohlcv_daily WHERE stk_code = '2330' AND trade_date >= DATE '2026-09-01' AND trade_date < DATE '2026-11-01'
)
SELECT s.stk_code, c.trade_date AS missing_trade_date
FROM unnest(ARRAY['5483','3105','3264','6488']) AS s(stk_code) CROSS JOIN cal c
WHERE NOT EXISTS (SELECT 1 FROM pop.ohlcv_daily o WHERE o.stk_code = s.stk_code AND o.trade_date = c.trade_date)
```

### C4 internal — 相鄰交易日：今日收盤 − 漲跌 = 前一日收盤（4 檔，9 月起；除權息日漲跌為 NULL 不比）
漲跌與收盤都是櫃買中心原樣給的欄位，adapter 沒有互算。缺日或日期錯位時等式不成立。
```sql
WITH o AS (
  SELECT stk_code, trade_date, close, change, lag(close) OVER (PARTITION BY stk_code ORDER BY trade_date) AS prev_close
  FROM pop.ohlcv_daily WHERE stk_code IN ('5483','3105','3264','6488') AND trade_date >= DATE '2026-08-25' AND close IS NOT NULL
)
SELECT stk_code, trade_date, prev_close, close, change, close - change AS implied_prev
FROM o WHERE trade_date >= DATE '2026-09-01' AND change IS NOT NULL AND prev_close IS NOT NULL AND close - change <> prev_close
```

## 已知限制
- C1 的 golden 與管線同為櫃買中心發布，驗的是 adapter。
- 上櫃的成交量、成交金額在 DB 裡只到千股、千元（C2）；上市的 STOCK_DAY 是精確股數與元。拿上櫃量做比例（例：[Q028](Q028-otc-institutional-share-of-volume.md) 法人買賣超占成交量）時誤差 < 0.01%，不影響結論。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-30 | PASS（d） | — | 出題試跑：C1、C2 12／12 相符，C3、C4 0 違規；4 檔一個月都跌超過 25% |
| 2026-11-30 | PASS | [run](../runs/2026-11-30_Q060.md) | 4／4 PASS；4 檔超跌 26–52% |
| 2026-12-21 | PASS 4／4 | [r143](../runs/2026-12-21_Q060_r143.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
