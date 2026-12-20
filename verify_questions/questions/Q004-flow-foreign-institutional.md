---
id: Q004
title: 2330、2317、6488 近 12 個月外資持股比是否上升、法人是否淨買超、借券是否增加？
strategy: flow
status: passing
stocks: ["2330", "2317", "6488"]
window: {since: 2025-12-05, until: 2026-11-25}
pop_tables: [institutional_net_buy_sell, foreign_ownership, sbl_history]
crawl:
  - seed: institutional_monthly_list
    filters: {stk_code: ["2330", "2317", "6488"]}
    order_by: ["month_start_date"]
    since: 2025-12-05
    until: 2026-12-05        # C1、C3 期待到 CURRENT_DATE − 4 所在月的 5 日
    budget: 39               # TWSE T86／TPEx；13 個取樣日 × 3 檔（T86 全市場日檔跨股共用）
  - seed: foreign_ownership_monthly_list
    filters: {stk_code: ["2330", "2317", "6488"]}
    order_by: ["month_start_date"]
    since: 2025-12-05
    until: 2026-12-05        # C1、C3 期待到 CURRENT_DATE − 4 所在月的 5 日
    budget: 39               # TWSE MI_QFIIS／TPEx；13 × 3
  - seed: sbl_history_monthly_list
    filters: {stk_code: ["2330", "2317", "6488"]}
    order_by: ["month_start_date"]
    since: 2025-12-05
    until: 2026-12-05        # C1、C3 期待到 CURRENT_DATE − 4 所在月的 5 日
    budget: 39               # TWSE t13sa870；13 × 3
issues: [I006, I007, I010]
last_run: 2026-12-20
---

## 決策情境
外資持股比 12 個月上升 > 1 個百分點、且取樣日外資淨買超為正的月份過半 → 籌碼面偏多。
6488（上櫃）是邊界案例：MI_QFIIS 與 SBL 是否涵蓋上櫃股。

借券**不列入**減碼條件：`sbl_history` 來自 TWSE t13sa870，是「已完成還券」的合約紀錄，不是借券賣出量，
也不是未還券餘額，無法衡量放空壓力（見「已知限制」）。決策 SQL 只把它當參考數字輸出，
欄名標明是「按借券成交日分組的已完成還券合約量」。

## 決策 SQL
```sql
WITH fo AS (
  SELECT stk_code, as_of, foreign_investment_ratio_pct,
         first_value(foreign_investment_ratio_pct) OVER w AS first_ratio,
         last_value(foreign_investment_ratio_pct) OVER w AS last_ratio
  FROM pop.foreign_ownership
  WHERE stk_code IN ('2330','2317','6488') AND as_of >= DATE '2025-12-05'
  WINDOW w AS (PARTITION BY stk_code ORDER BY as_of ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
), inst AS (
  SELECT stk_code, count(*) FILTER (WHERE foreign_investors_net_buy_sell > 0) AS buy_days,
         count(foreign_investors_net_buy_sell) AS sampled_days
  FROM pop.institutional_net_buy_sell
  WHERE stk_code IN ('2330','2317','6488') AND as_of >= DATE '2025-12-05' GROUP BY 1
), sbl AS (
  SELECT stk_code,
         -- 已完成還券的合約，按「借券成交日」分組；不是借券賣出量或未還餘額
         sum(quantity_lots) FILTER (WHERE transaction_date >= DATE '2026-06-01') AS returned_lots_borrowed_recent_6m,
         sum(quantity_lots) FILTER (WHERE transaction_date < DATE '2026-06-01') AS returned_lots_borrowed_prior
  FROM pop.sbl_history
  WHERE stk_code IN ('2330','2317','6488') AND as_of >= DATE '2025-12-05' GROUP BY 1
)
SELECT s.stk_code, max(fo.first_ratio) AS ratio_start, max(fo.last_ratio) AS ratio_end,
       max(inst.buy_days) AS foreign_buy_days, max(inst.sampled_days) AS sampled_days,
       max(sbl.returned_lots_borrowed_recent_6m) AS sbl_returned_lots_borrowed_recent_6m,
       max(sbl.returned_lots_borrowed_prior) AS sbl_returned_lots_borrowed_prior
FROM unnest(ARRAY['2330','2317','6488']) AS s(stk_code)
LEFT JOIN fo ON fo.stk_code = s.stk_code
LEFT JOIN inst ON inst.stk_code = s.stk_code
LEFT JOIN sbl ON sbl.stk_code = s.stk_code
GROUP BY s.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每個取樣日都取得實際交易日的法人買賣超（取樣日遇假日要回溯）
```sql
WITH e AS (
  SELECT s.stk_code, (date_trunc('month', g) + INTERVAL '4 days')::date AS as_of
  FROM unnest(ARRAY['2330','2317','6488']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2025-12-01', CURRENT_DATE - 4, INTERVAL '1 month') AS g   -- 上限 −4：月初 1–4 日不可期待本月 5 日（未來的取樣日，§13.5）
)
SELECT e.stk_code, e.as_of, extract(isodow FROM e.as_of) AS iso_dow, i.trade_date
FROM e LEFT JOIN pop.institutional_net_buy_sell i ON i.stk_code = e.stk_code AND i.as_of = e.as_of
WHERE i.trade_date IS NULL
```

### C2 internal — 三大法人合計 = 外資 + 外資自營 + 投信 + 自營商（2017-12-18 前與 TPEx 舊版沒有外資自營欄、外資已含自營 → 以 0 計）
```sql
SELECT stk_code, as_of, total_institutional_net_buy_sell,
       foreign_investors_net_buy_sell + coalesce(foreign_dealers_net_buy_sell, 0)
         + investment_trust_net_buy_sell + dealers_net_buy_sell AS parts
FROM pop.institutional_net_buy_sell
WHERE stk_code IN ('2330','2317','6488')
  AND total_institutional_net_buy_sell IS DISTINCT FROM
      foreign_investors_net_buy_sell + coalesce(foreign_dealers_net_buy_sell, 0)
        + investment_trust_net_buy_sell + dealers_net_buy_sell
  AND trade_date IS NOT NULL
```

### C3 completeness — 每個取樣月都有外資持股比
```sql
WITH e AS (
  SELECT s.stk_code, (date_trunc('month', g) + INTERVAL '4 days')::date AS as_of
  FROM unnest(ARRAY['2330','2317','6488']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2025-12-01', CURRENT_DATE - 4, INTERVAL '1 month') AS g   -- 上限 −4：月初 1–4 日不可期待本月 5 日（未來的取樣日，§13.5）
)
SELECT e.stk_code, e.as_of, f.foreign_investment_ratio_pct
FROM e LEFT JOIN pop.foreign_ownership f ON f.stk_code = e.stk_code AND f.as_of = e.as_of
WHERE f.foreign_investment_ratio_pct IS NULL
```

### C4 validity — 外資持股比介於 0 與投資上限之間，資料日落後取樣日 ≤ 12 天
```sql
SELECT stk_code, as_of, data_date, foreign_investment_ratio_pct, foreign_investment_limit_ratio_pct
FROM pop.foreign_ownership
WHERE stk_code IN ('2330','2317','6488')
  AND (foreign_investment_ratio_pct < 0
       OR foreign_investment_ratio_pct > foreign_investment_limit_ratio_pct
       OR data_date < as_of - 12)
```

### C5 availability — 已爬的借券 raw 列都可用
```sql
SELECT stk_code, as_of
FROM pop.raw_sbl_history
WHERE stk_code IN ('2330','2317','6488') AND as_of >= DATE '2025-12-05'
  AND (sbl_history IS NULL OR sbl_history->>'found' = 'false')
```

## 已知限制
- 每月只取樣一天（5 日），法人買賣超是當日數字，不代表整月；決策只看方向與比例。
- 借券：`sbl_history`（t13sa870）只有**已完成還券**的合約。尚未還券的部位看不到，借券後是否賣出也看不到，
  所以加總 `quantity_lots` 不能當放空壓力。按 `transaction_date` 分組只反映這批已還券合約的借券成交日，
  越近的月份越低估（還沒還的合約還不在表裡）。要判斷放空壓力，需要借券賣出／借券餘額來源
  （例：TWSE TWT93U 信用額度總量管制餘額表），目前 pipeline 沒有。
- 2026-11-25 run 紀錄的「借券 近 6 月／之前（張）」欄是上述已還券合約量，不是借券賣出量。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-25 | FAIL（C1、C3） | [run](../runs/2026-11-25_Q004.md) | 假日取樣缺；6488 無外資持股 |
| 2026-11-25 | FAIL（C1、C3） | — | 指令 5 後重跑：C1 違規 9 → 8（[I007](../issues/I007-institutional-weekend-no-fallback.md) 重爬中斷，等 [I010](../issues/I010-t86-failed-day-cached-as-empty.md)）；C3 為 [I006](../issues/I006-otc-foreign-ownership-missing.md) |
| 2026-11-26 | PASS | — | [I006](../issues/I006-otc-foreign-ownership-missing.md) 上櫃外資持股、[I007](../issues/I007-institutional-weekend-no-fallback.md)／[I010](../issues/I010-t86-failed-day-cached-as-empty.md) 法人重爬完成；C2 舊版欄位以 0 計：5／5 PASS |
| 2026-12-05 | PASS 5／5 | [run](../runs/2026-12-05_Q004_r96.md) | 清空前重跑（第 96 輪）：crawl 補 since／until（2025-12-05 ～ 2026-12-05），補爬法人 30、借券 27 列（外資持股已在庫）；6488 籌碼面偏多 |
| 2026-12-20 | PASS 5／5 | [r117](../runs/2026-12-20_Q004_r117.md) | 重建後重跑（第 117 輪）：從空資料庫補爬法人 39、借券 39 列（外資持股已由 Q001 補）；決策數字與第 96 輪相同；6488 籌碼面偏多，抽查 2026-07-03 外資持股 27.91% 同玩股網 |
