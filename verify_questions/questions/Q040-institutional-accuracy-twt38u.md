---
id: Q040
title: 2330、2317、2454、2882、1101 近 3 個取樣日外資與投信是否對作？DB 的法人買賣超和 TWSE 外資／投信買賣超彙總表一樣嗎？
strategy: flow               # §5.1 籌碼
status: passing
stocks: ["2330", "2317", "2454", "2882", "1101"]
window: {since: 2025-12-01, until: 2026-11-29}
pop_tables: [institutional_net_buy_sell]
crawl:
  - seed: institutional_monthly_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["month_start_date"]
    since: 2025-12-01        # 出題時（2026-11-29）窗口內 60 列都已爬；之後每月新增 5 列
    budget: 10               # TWSE T86
issues: []
last_run: 2026-11-29
---

## 決策情境
近 3 個取樣日（2026-09-05、10-05、11-05）中，外資賣超而投信同日買超的天數 ≥ 2 → 「土洋對作」，籌碼方向不明，暫不加碼；
外資與投信同日同為買超的天數 ≥ 2 → 「法人同步買超」，列入觀察；其餘不判斷。C1 FAIL 時結論不可信。

邊界案例：2026-09-05 是週六，取樣回溯到 09-04（[I007](../issues/I007-institutional-weekend-no-fallback.md) 的修正）；2882 是金控、1101 是傳產。

## 決策 SQL
```sql
WITH r AS (
  SELECT stk_code, as_of, foreign_investors_net_buy_sell AS f, investment_trust_net_buy_sell AS t
  FROM pop.institutional_net_buy_sell
  WHERE stk_code IN ('2330','2317','2454','2882','1101')
    AND as_of IN (DATE '2026-09-05', DATE '2026-10-05', DATE '2026-11-05')
)
SELECT stk_code,
       count(*) AS n_days,
       count(*) FILTER (WHERE f < 0 AND t > 0) AS foreign_sell_trust_buy,
       count(*) FILTER (WHERE f > 0 AND t > 0) AS both_buy,
       CASE WHEN count(*) FILTER (WHERE f < 0 AND t > 0) >= 2 THEN '土洋對作'
            WHEN count(*) FILTER (WHERE f > 0 AND t > 0) >= 2 THEN '法人同步買超'
            ELSE '不判斷' END AS signal
FROM r GROUP BY stk_code ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 外資（不含外資自營）、外資自營、投信買賣超股數 = TWSE 外資及陸資買賣超彙總表（TWT38U）與投信買賣超彙總表（TWT44U），完全相等
golden 來自 TWSE 另外兩個 endpoint（`rwd/zh/fund/TWT38U`、`rwd/zh/fund/TWT44U`），管線用的是 `rwd/zh/fund/T86`（`app/institutional_source.py`）。三表同一發布者，所以抓的是 adapter 的錯（欄位錯位、單位、日期回溯取錯日、上櫃／上市混用），不是 TWSE 本身的錯。TWT44U 只列當天有投信交易的股票；5 檔在 3 天都有列出。
```sql
WITH golden(stk_code, trade_date, foreign_inv, foreign_dlr, trust) AS (VALUES
  ('2330', DATE '2026-09-04',   1885085, 0,  -322024),   -- 出處：twse.com.tw/rwd/zh/fund/TWT38U?date=20260904、TWT44U?date=20260904，取得於 2026-11-29
  ('2317', DATE '2026-09-04',  26407791, 0,  1145278),
  ('2454', DATE '2026-09-04',    534504, 0,   339361),
  ('2882', DATE '2026-09-04',   2098088, 0,     2000),
  ('1101', DATE '2026-09-04',  -5210414, 0,   238000),
  ('2330', DATE '2026-10-05',   9770520, 0,   589108),   -- 出處：TWT38U、TWT44U?date=20261005，取得於 2026-11-29
  ('2317', DATE '2026-10-05',  13072342, 0,   -63478),
  ('2454', DATE '2026-10-05',   1297381, 0,   -61768),
  ('2882', DATE '2026-10-05',    461973, 0,  1061503),
  ('1101', DATE '2026-10-05', -11976480, 0,   -99000),
  ('2330', DATE '2026-11-05', -10252100, 0,  2739641),   -- 出處：TWT38U、TWT44U?date=20261105，取得於 2026-11-29
  ('2317', DATE '2026-11-05', -11173138, 0,  2349794),
  ('2454', DATE '2026-11-05',  -2875496, 0,   916860),
  ('2882', DATE '2026-11-05',  -4102872, 0,  5752223),
  ('1101', DATE '2026-11-05',  -5781354, 0,    54000)
)
SELECT g.stk_code, g.trade_date, g.foreign_inv, i.foreign_investors_net_buy_sell AS db_foreign_inv,
       g.foreign_dlr, i.foreign_dealers_net_buy_sell AS db_foreign_dlr, g.trust, i.investment_trust_net_buy_sell AS db_trust
FROM golden g
LEFT JOIN pop.institutional_net_buy_sell i ON i.stk_code = g.stk_code AND i.trade_date = g.trade_date
WHERE i.stk_code IS NULL
   OR i.foreign_investors_net_buy_sell IS DISTINCT FROM g.foreign_inv
   OR i.foreign_dealers_net_buy_sell IS DISTINCT FROM g.foreign_dlr
   OR i.investment_trust_net_buy_sell IS DISTINCT FROM g.trust
```
可比對列數（預期 15）：
```sql
SELECT count(*) FROM pop.institutional_net_buy_sell
WHERE stk_code IN ('2330','2317','2454','2882','1101')
  AND trade_date IN (DATE '2026-09-04', DATE '2026-10-05', DATE '2026-11-05')
```

### C2 completeness — 每檔每月 5 日都有一筆（2025-12 起）
```sql
WITH expected AS (
  SELECT s.stk_code, (date_trunc('month', g) + INTERVAL '4 days')::date AS as_of
  FROM unnest(ARRAY['2330','2317','2454','2882','1101']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2025-12-01', CURRENT_DATE, INTERVAL '1 month') AS g
)
SELECT e.stk_code, e.as_of AS missing_as_of
FROM expected e
LEFT JOIN pop.institutional_net_buy_sell v ON v.stk_code = e.stk_code AND v.as_of = e.as_of
WHERE v.stk_code IS NULL AND e.as_of <= CURRENT_DATE
```

### C3 uniqueness — 同一交易日只出現在一個 as_of（假日回溯時相鄰取樣可能對到同一天）
```sql
SELECT stk_code, trade_date, array_agg(as_of ORDER BY as_of) AS as_ofs
FROM pop.institutional_net_buy_sell
WHERE stk_code IN ('2330','2317','2454','2882','1101') AND trade_date IS NOT NULL
GROUP BY 1, 2 HAVING count(*) > 1
```

### C4 point-in-time — 交易日不晚於取樣日，且最多回溯 12 天（春節最長休市）
```sql
SELECT stk_code, as_of, trade_date
FROM pop.institutional_net_buy_sell
WHERE stk_code IN ('2330','2317','2454','2882','1101') AND as_of >= DATE '2025-12-01'
  AND (trade_date IS NULL OR trade_date > as_of OR trade_date < as_of - 12)
```

## 已知限制
- C1 的 golden 與管線同為 TWSE 發布，驗的是 adapter，不是 TWSE 的統計本身。
- 外資自營（`foreign_dealers_net_buy_sell`）在 3 天都是 0：TWT38U 的外資自營欄也是 0，不是缺值。
- 出題時（2026-11-29）全表跑過 C3、C4：0 違規。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1 15／15 相符，C2–C4 0 違規 |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q040.md) | 4／4 PASS；2882 法人同步買超 → 列入觀察，1101 土洋對作 |
| 2026-12-21 | PASS 4／4 | [r140](../runs/2026-12-21_Q040_r140.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
