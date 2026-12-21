---
id: Q042
title: 2330、2317、2454、2882、1101 近 3 個月成交量是否萎縮？DB 日 K 的月高低點、成交股數、筆數和 TWSE 個股月成交資訊一樣嗎？
strategy: technical          # §5.1 技術
status: passing
stocks: ["2330", "2317", "2454", "2882", "1101"]
window: {since: 2026-05-01, until: 2026-10-31}
pop_tables: [ohlcv_daily]
crawl:
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["month_start_date"]
    since: 2026-05-01        # 出題時（2026-11-29）5–10 月 30 列都已爬
    budget: 10               # TWSE STOCK_DAY
issues: []
last_run: 2026-11-29
---

## 決策情境
近 3 個月（2026-08 ～ 10）平均月成交股數 < 前 3 個月（05 ～ 07）的 70% → 「量縮」，突破訊號要等放量確認，不追價；
> 130% → 「放量」，趨勢可能延續，列入觀察；其餘不判斷。C1 FAIL 時結論不可信。

邊界案例：2 月（春節）不在窗口內；2454 是高價股（升降單位 5 元），2882 是金控，1101 是低價股。

## 決策 SQL
```sql
WITH m AS (
  SELECT stk_code, date_trunc('month', trade_date)::date AS mon, sum(volume) AS vol
  FROM pop.ohlcv_daily
  WHERE stk_code IN ('2330','2317','2454','2882','1101') AND trade_date >= DATE '2026-05-01' AND trade_date < DATE '2026-11-01'
  GROUP BY 1, 2
)
SELECT stk_code,
       round(avg(vol) FILTER (WHERE mon >= DATE '2026-08-01')) AS recent_avg,
       round(avg(vol) FILTER (WHERE mon < DATE '2026-08-01')) AS prior_avg,
       round(100.0 * avg(vol) FILTER (WHERE mon >= DATE '2026-08-01') / avg(vol) FILTER (WHERE mon < DATE '2026-08-01'), 1) AS ratio_pct,
       CASE WHEN avg(vol) FILTER (WHERE mon >= DATE '2026-08-01') < 0.7 * avg(vol) FILTER (WHERE mon < DATE '2026-08-01') THEN '量縮'
            WHEN avg(vol) FILTER (WHERE mon >= DATE '2026-08-01') > 1.3 * avg(vol) FILTER (WHERE mon < DATE '2026-08-01') THEN '放量'
            ELSE '不判斷' END AS signal
FROM m GROUP BY stk_code ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 日 K 的月最高價、月最低價、月成交股數、月成交筆數 = TWSE 個股月成交資訊（FMSRFK），完全相等
golden 來自 `rwd/zh/afterTrading/FMSRFK?stockNo=<代號>`（個股年查詢，每月一列），管線用的是 `exchangeReport/STOCK_DAY`（個股月查詢，每日一列，`app/ohlcv_source.py`）。兩者同為 TWSE 發布，所以驗的是 adapter 與補爬的完整度：月成交股數完全相等，代表那個月沒有漏掉任何一個交易日、也沒有重複的日子。
```sql
WITH golden(stk_code, mon, hi, lo, vol, cnt) AS (VALUES
  ('2330',  5, 2375.00, 2185.00, 817932521, 3334569),   -- 出處：twse.com.tw/rwd/zh/afterTrading/FMSRFK?date=20260101&stockNo=2330，取得於 2026-11-29
  ('2330',  6, 2535.00, 2210.00, 907722708, 4460947),
  ('2330',  7, 2505.00, 2180.00, 893870933, 4979401),
  ('2330',  8, 2445.00, 2310.00, 475654777, 1973858),
  ('2330',  9, 2510.00, 2375.00, 453270542, 1919455),
  ('2330', 10, 2590.00, 2360.00, 540192773, 3470676),
  ('2317',  5, 289.00, 223.50, 2047923182, 1667063),     -- 出處：同上，stockNo=2317
  ('2317',  6, 314.00, 246.00, 1788489111, 1780824),
  ('2317',  7, 259.50, 226.50, 1204105861, 1143928),
  ('2317',  8, 274.50, 238.00,  924214852,  959053),
  ('2317',  9, 259.00, 243.50,  619023711,  537743),
  ('2317', 10, 266.50, 237.00,  810355746,  753770),
  ('2454',  5, 4690.00, 2870.00, 250837013, 1365198),   -- 出處：同上，stockNo=2454
  ('2454',  6, 4970.00, 3825.00, 300387345, 1932440),
  ('2454',  7, 4380.00, 2990.00, 209025990, 1563029),
  ('2454',  8, 4400.00, 3655.00, 176026913, 1083534),
  ('2454',  9, 5480.00, 4230.00, 185906479, 1365610),
  ('2454', 10, 5165.00, 3805.00, 165626958, 2066803),
  ('2882',  5,  86.40,  75.80,  828867148,  342621),     -- 出處：同上，stockNo=2882
  ('2882',  6, 117.50,  85.30, 1054739196,  445991),
  ('2882',  7, 102.50,  92.50,  678740313,  313807),
  ('2882',  8, 111.00,  97.00,  440781048,  230360),
  ('2882',  9, 117.00, 108.00,  431391107,  196491),
  ('2882', 10, 118.00, 109.00,  405749778,  149887),
  ('1101',  5,  25.70,  23.65,  614243120,  203535),     -- 出處：同上，stockNo=1101
  ('1101',  6,  25.40,  23.55,  724044107,  200211),
  ('1101',  7,  25.05,  22.40,  649737733,  219164),
  ('1101',  8,  25.70,  23.45, 1092528357,  188923),
  ('1101',  9,  26.70,  23.75,  768088162,  229026),
  ('1101', 10,  28.50,  24.80,  924221809,  292992)
), d AS (
  SELECT stk_code, extract(month FROM trade_date)::int AS mon,
         max(high) AS hi, min(low) AS lo, sum(volume) AS vol, sum(transaction_count) AS cnt
  FROM pop.ohlcv_daily
  WHERE stk_code IN ('2330','2317','2454','2882','1101') AND trade_date >= DATE '2026-05-01' AND trade_date < DATE '2026-11-01'
  GROUP BY 1, 2
)
SELECT g.stk_code, g.mon, g.hi, d.hi AS db_hi, g.lo, d.lo AS db_lo, g.vol, d.vol AS db_vol, g.cnt, d.cnt AS db_cnt
FROM golden g LEFT JOIN d ON d.stk_code = g.stk_code AND d.mon = g.mon
WHERE d.stk_code IS NULL OR d.hi <> g.hi OR d.lo <> g.lo OR d.vol <> g.vol OR d.cnt <> g.cnt
```
可比對列數（預期 30）：
```sql
SELECT count(*) FROM (
  SELECT DISTINCT stk_code, date_trunc('month', trade_date) FROM pop.ohlcv_daily
  WHERE stk_code IN ('2330','2317','2454','2882','1101') AND trade_date >= DATE '2026-05-01' AND trade_date < DATE '2026-11-01'
) x
```

### C2 completeness — 每檔在 2330 的每個交易日都有一列（以 2330 當交易日曆；停牌日要寫進已知限制）
```sql
WITH cal AS (
  SELECT DISTINCT trade_date FROM pop.ohlcv_daily
  WHERE stk_code = '2330' AND trade_date >= DATE '2026-05-01' AND trade_date < DATE '2026-11-01'
)
SELECT s.stk_code, c.trade_date AS missing_trade_date
FROM unnest(ARRAY['2317','2454','2882','1101']) AS s(stk_code) CROSS JOIN cal c
WHERE NOT EXISTS (SELECT 1 FROM pop.ohlcv_daily o WHERE o.stk_code = s.stk_code AND o.trade_date = c.trade_date)
```

### C3 uniqueness — 同一檔同一交易日只有一列
```sql
SELECT stk_code, trade_date, count(*) AS n
FROM pop.ohlcv_daily
WHERE stk_code IN ('2330','2317','2454','2882','1101')
GROUP BY 1, 2 HAVING count(*) > 1
```

### C4 validity — 量、值、筆數不為負，最低價 > 0 且不高於最高價（全表）
出題時（2026-11-29）全表 26,587 列、0 違規。
```sql
SELECT stk_code, trade_date, low, high, volume, trade_value, transaction_count
FROM pop.ohlcv_daily
WHERE volume < 0 OR trade_value < 0 OR transaction_count < 0 OR low <= 0 OR high < low
```

## 已知限制
- C1 的 golden 與管線同為 TWSE 發布，驗的是 adapter 與完整度，不是 TWSE 的統計本身。
- 沒有用「成交均價（成交金額 ÷ 成交股數）落在當日高低價之間」當合理性斷言：全表 26,573 列有 49 列偏出 1% 以上，都不是錯值。上市股是鉅額交易（價格另議，不受當日高低限制，例：1103 2021-10-08 只有 263 筆卻成交 1,241 萬股，均價 20.02 低於最低價 20.35）；上櫃小型股是 TPEx 的量與值都以千為單位捨入（例：3288 2023-11-02 量 1,000 股、值 23,000 元）。
- 只驗上市股；上櫃日 K 來自 TPEx，不在本題範圍。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1 30／30 相符，C2–C4 0 違規 |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q042.md) | 4／4 PASS；1101 放量 → 列入觀察，其餘 4 檔量縮 |
| 2026-12-21 | PASS 4／4 | [r141](../runs/2026-12-21_Q042_r141.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
