---
id: Q049
title: 2330、2317、2454、2882、1101 取樣日外資買賣超方向和當天漲跌一致的比例多高？法人與日 K 的 raw 都拿得到、交易日對得起來嗎？
strategy: flow               # §5.1 籌碼（搭配技術）
status: passing
stocks: ["2330", "2317", "2454", "2882", "1101"]
window: {since: 2025-12-01, until: 2026-11-29}
pop_tables: [institutional_net_buy_sell, ohlcv_daily]
crawl:
  - seed: institutional_monthly_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["month_start_date"]
    since: 2025-12-01        # 出題時（2026-11-29）窗口內 60 列都已爬
    budget: 39               # TWSE T86  # 2026-12-21 第 139 輪：重建缺口 39 列，原 10
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["month_start_date"]
    since: 2025-12-01        # 出題時 60 列都已爬（11 月那列 insert 當天凍結，I021；本題只用 11-05 以前的取樣日）
    budget: 36               # TWSE STOCK_DAY  # 2026-12-21 第 139 輪：重建缺口 36 列，原 10
  - seed: ohlcv_current_day_list   # I057：當月日 K（I021 方案 B；12-05 取樣日要用）
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    budget: 70               # 當月 1 號起每個平日 × 檔數（每天一次全市場 payload，所有股票共用）
issues: [I057]
last_run: 2026-11-29
---

## 決策情境
近 12 個取樣日中，外資買賣超方向與當天漲跌方向一致（買超且上漲、賣超且下跌）的比例 ≥ 80% → 「外資主導價格」，外資動向可當作短線參考；< 60% → 「外資不主導」；其餘不判斷。平盤日不計。

邊界案例：2025-12-05、2026-09-05 是週五／週六，取樣回溯；除權息日 `change` 為 NULL（README §7.1），不計。

## 決策 SQL
2026-12-21 起（[I057](../issues/I057-current-month-sample-joins-monthly-ohlcv-only.md)）：[I021](../issues/I021-ohlcv-current-month-frozen.md) 方案 B 以後 `ohlcv_daily` 只有已結束的月份、當月日 K 在 `ohlcv_daily_current`；本題所有讀日 K 的 SQL 都讀兩張表的 `UNION`（同 [Q011](Q011-technical-ma60-volatility.md)），當月取樣日才 JOIN 得到。
```sql
SELECT i.stk_code,
       count(*) FILTER (WHERE o.change <> 0) AS n_days,
       count(*) FILTER (WHERE o.change <> 0 AND sign(i.foreign_investors_net_buy_sell) = sign(o.change)) AS same_direction,
       round(100.0 * count(*) FILTER (WHERE o.change <> 0 AND sign(i.foreign_investors_net_buy_sell) = sign(o.change))
             / NULLIF(count(*) FILTER (WHERE o.change <> 0), 0), 1) AS pct,
       CASE WHEN count(*) FILTER (WHERE o.change <> 0 AND sign(i.foreign_investors_net_buy_sell) = sign(o.change)) >= 0.8 * count(*) FILTER (WHERE o.change <> 0) THEN '外資主導'
            WHEN count(*) FILTER (WHERE o.change <> 0 AND sign(i.foreign_investors_net_buy_sell) = sign(o.change)) < 0.6 * count(*) FILTER (WHERE o.change <> 0) THEN '外資不主導'
            ELSE '不判斷' END AS signal
FROM pop.institutional_net_buy_sell i
JOIN (SELECT * FROM pop.ohlcv_daily UNION SELECT * FROM pop.ohlcv_daily_current) o ON o.stk_code = i.stk_code AND o.trade_date = i.trade_date
WHERE i.stk_code IN ('2330','2317','2454','2882','1101') AND i.as_of >= DATE '2025-12-01'
GROUP BY i.stk_code ORDER BY i.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 availability — 日 K 的 raw 都是 found=true，沒有 source_errors（2025-12 起；與 C2 比對範圍不同）
```sql
SELECT stk_code, month_start_date, ohlcv->>'found' AS found, ohlcv ? 'source_errors' AS has_errors
FROM pop.raw_ohlcv_monthly
WHERE stk_code IN ('2330','2317','2454','2882','1101') AND month_start_date >= DATE '2025-12-01'
  AND (ohlcv IS NULL OR ohlcv->>'found' <> 'true' OR ohlcv ? 'source_errors')
```

### C2 availability — 法人買賣超的 raw 都是 found=true，沒有 source_errors（2025-12 起；與 C1 比對範圍不同）
```sql
SELECT stk_code, as_of, institutional_net_buy_sell->>'found' AS found, institutional_net_buy_sell ? 'source_errors' AS has_errors
FROM pop.raw_institutional_net_buy_sell
WHERE stk_code IN ('2330','2317','2454','2882','1101') AND as_of >= DATE '2025-12-01'
  AND (institutional_net_buy_sell IS NULL OR institutional_net_buy_sell->>'found' <> 'true' OR institutional_net_buy_sell ? 'source_errors')
```

### C3 cross-source — 法人資料的交易日（T86）都是日 K（STOCK_DAY）裡的交易日（全表，只看該月日 K 已爬的列）
兩個不同 endpoint、不同 adapter（`app/institutional_source.py` vs `app/ohlcv_source.py`）。法人的取樣日回溯若算錯（例：回溯到休市日、民國年轉錯），日 K 不會有那一天。出題時全表 578 列中 529 列可比對、0 違規。
```sql
SELECT i.stk_code, i.as_of, i.trade_date
FROM pop.institutional_net_buy_sell i
WHERE i.trade_date IS NOT NULL
  AND EXISTS (SELECT 1 FROM (SELECT * FROM pop.ohlcv_daily UNION SELECT * FROM pop.ohlcv_daily_current) o WHERE o.stk_code = i.stk_code AND date_trunc('month', o.trade_date) = date_trunc('month', i.trade_date))
  AND NOT EXISTS (SELECT 1 FROM (SELECT * FROM pop.ohlcv_daily UNION SELECT * FROM pop.ohlcv_daily_current) o WHERE o.stk_code = i.stk_code AND o.trade_date = i.trade_date)
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM pop.institutional_net_buy_sell i
WHERE i.trade_date IS NOT NULL
  AND EXISTS (SELECT 1 FROM (SELECT * FROM pop.ohlcv_daily UNION SELECT * FROM pop.ohlcv_daily_current) o WHERE o.stk_code = i.stk_code AND date_trunc('month', o.trade_date) = date_trunc('month', i.trade_date))
```

### C4 completeness — 窗口內每個法人取樣日，日 K 都有那一天的收盤價（決策的 JOIN 不會掉列）
```sql
SELECT i.stk_code, i.as_of, i.trade_date, o.close
FROM pop.institutional_net_buy_sell i
LEFT JOIN (SELECT * FROM pop.ohlcv_daily UNION SELECT * FROM pop.ohlcv_daily_current) o ON o.stk_code = i.stk_code AND o.trade_date = i.trade_date
WHERE i.stk_code IN ('2330','2317','2454','2882','1101') AND i.as_of >= DATE '2025-12-01'
  AND o.close IS NULL
```

## 已知限制
- 沒有 `accuracy`：法人買賣超的 accuracy 由 [Q040](Q040-institutional-accuracy-twt38u.md) C1、日 K 由 [Q042](Q042-ohlcv-monthly-accuracy-fmsrfk.md) C1 負責；本題的錯值防線是 C3（兩個 endpoint 的交易日曆）。
- 一個月只有一個取樣日，12 個點的比例只是粗略參考。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1–C4 0 違規，C3 可比對 529 列；2317 100%、1101 90.9%、2330 83.3% 外資主導 |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q049.md) | 4／4 PASS；2317、1101、2330 外資主導 |
| 2026-12-21 | FAIL 3／4 | [r139](../runs/2026-12-21_Q049_r139.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 75 列；budget `institutional_monthly_list` 10→39、`ohlcv_monthly_list` 10→36 |
| 2026-12-21 | PASS 4／4 | [r140](../runs/2026-12-21_Q049_r140.md) | 修復同步（§11.0 第 6 條）：I057 修後（`852eb10`）重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
