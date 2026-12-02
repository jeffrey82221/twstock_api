---
id: Q001
title: 2330、2317、6488 目前本益比在自身近 3 年的第幾百分位？
strategy: valuation
status: failing
stocks: ["2330", "2317", "6488"]
window: {since: 2023-11-01, until: 2026-11-29}
pop_tables: [company_valuation, ohlcv_daily, mops_quarterly_financials]
crawl:
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2330", "2317", "6488"]}
    order_by: ["valuation_date"]
    since: 2023-11-01        # 沒寫 since 時 pending 145 列全是窗口外的舊月份（2026-11-29）
    budget: 72               # TWSE；3 年 × 12 月 × 3 檔扣掉已爬（2330 已滿、2317 缺 24、6488 未爬）
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2330", "2317", "6488"]}
    order_by: ["month_start_date"]
    since: 2023-11-01
    budget: 40               # TWSE／TPEx；2026-11-29 補 2317、6488 窗口內缺的 37 個月，讓 C4 涵蓋整個窗口
issues: [I036]
last_run: 2026-12-02
---

## 決策情境
目前 PER 低於自身 3 年第 20 百分位、且殖利率高於 3 年中位數 → 列入分批買進觀察；
PER 高於第 80 百分位 → 不追價。6488（上櫃）是邊界案例：估值資料源是否涵蓋上櫃股。

## 決策 SQL
```sql
WITH v AS (
  SELECT stk_code, as_of, per, dividend_yield_pct
  FROM pop.company_valuation
  WHERE stk_code IN ('2330','2317','6488') AND as_of >= DATE '2023-11-01'
), latest AS (
  SELECT DISTINCT ON (stk_code) stk_code, as_of, per, dividend_yield_pct
  FROM v ORDER BY stk_code, as_of DESC
)
SELECT l.stk_code, l.as_of, l.per,
       round(100.0 * (SELECT count(*) FROM v WHERE v.stk_code = l.stk_code AND v.per <= l.per)
             / NULLIF((SELECT count(per) FROM v WHERE v.stk_code = l.stk_code), 0), 1) AS per_pctile,
       l.dividend_yield_pct,
       (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY dividend_yield_pct)
          FROM v WHERE v.stk_code = l.stk_code) AS yield_median,
       (SELECT count(per) FROM v WHERE v.stk_code = l.stk_code) AS n_months_with_per
FROM latest l
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每檔每月 5 日都有一筆估值
```sql
WITH expected AS (
  SELECT s.stk_code, (date_trunc('month', g) + INTERVAL '4 days')::date AS as_of
  FROM unnest(ARRAY['2330','2317','6488']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2023-11-01', CURRENT_DATE, INTERVAL '1 month') AS g
)
SELECT e.stk_code, e.as_of AS missing_as_of
FROM expected e
LEFT JOIN pop.company_valuation v ON v.stk_code = e.stk_code AND v.as_of = e.as_of
WHERE v.stk_code IS NULL AND e.as_of <= CURRENT_DATE
```

### C2 availability — 已爬的估值 raw 列都可用（讀 raw：正規化表的 as_of 取自回應，失敗列的 as_of 會是 NULL，見 [I004](../issues/I004-normalized-as-of-from-response.md)）
```sql
SELECT stk_code, as_of
FROM pop.raw_company_valuation
WHERE stk_code IN ('2330','2317','6488') AND as_of >= DATE '2023-11-01'
  AND (company_valuation IS NULL OR company_valuation->>'found' = 'false')
```

### C3 validity — PER、PBR、殖利率在合理範圍
2026-11-29 改寫：原本的 C3 是 `internal`，比的是收盤價 ÷ EPS ≈ PER，但 `eps_ttm`、`bvps` 是 adapter 由 PER、PBR 反推的（`app/valuation_source.py`），必定成立（README §12.1）。只留範圍檢查，錯值防線改由 C6 負責。
```sql
SELECT stk_code, as_of, per, pbr, dividend_yield_pct
FROM pop.company_valuation
WHERE stk_code IN ('2330','2317','6488') AND as_of >= DATE '2023-11-01'
  AND (per <= 0 OR per > 300 OR pbr <= 0 OR pbr > 50
       OR dividend_yield_pct < 0 OR dividend_yield_pct > 25)
```

### C4 cross-source — 估值收盤價 = 日 K 收盤價（誤差 1%）
```sql
SELECT v.stk_code, v.data_date, v.close_price, o.close
FROM pop.company_valuation v
JOIN pop.ohlcv_daily o ON o.stk_code = v.stk_code AND o.trade_date = v.data_date
WHERE v.stk_code IN ('2330','2317','6488') AND abs(v.close_price - o.close) > 0.01 * o.close
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM pop.company_valuation v
JOIN pop.ohlcv_daily o ON o.stk_code = v.stk_code AND o.trade_date = v.data_date
WHERE v.stk_code IN ('2330','2317','6488')
```

### C5 timeliness — 實際資料日與取樣日差距 ≤ 12 天
```sql
SELECT stk_code, as_of, data_date, as_of - data_date AS lag_days
FROM pop.company_valuation
WHERE stk_code IN ('2330','2317','6488') AND data_date < as_of - 12
```

### C6 cross-source — 估值隱含 EPS（收盤價 ÷ PER，TWSE BWIBBU／TPEx）= MOPS 近四季單季 EPS 合計（誤差 2% 或 0.05 元，排除 3 月取樣）
兩邊獨立：PER 來自交易所估值表，EPS 來自 MOPS 季報，不同發布者、不同 adapter。2026-11-29 加入，取代原 C3 的互推。
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps, available_date
  FROM pop.mops_quarterly_financials WHERE stk_code IN ('2330','2317','6488') AND eps IS NOT NULL
), m AS (
  SELECT v.stk_code, v.as_of, v.eps_ttm, s.n_q, s.span, s.mops_4q
  FROM pop.company_valuation v
  CROSS JOIN LATERAL (
    SELECT count(*) AS n_q, sum(eps) AS mops_4q,
           max(fiscal_year * 4 + quarter) - min(fiscal_year * 4 + quarter) AS span
    FROM (SELECT fiscal_year, quarter, eps FROM q
          WHERE q.stk_code = v.stk_code AND q.available_date <= v.as_of
          ORDER BY fiscal_year DESC, quarter DESC LIMIT 4) last4) s
  WHERE v.stk_code IN ('2330','2317','6488') AND v.as_of >= DATE '2023-11-01'
    AND v.eps_ttm IS NOT NULL AND extract(month FROM v.as_of) <> 3
)
SELECT stk_code, as_of, round(eps_ttm, 3) AS twse_implied_eps, mops_4q
FROM m WHERE n_q = 4 AND span = 3 AND abs(eps_ttm - mops_4q) > greatest(0.05, 0.02 * abs(mops_4q))
```
可比對列數（必須 > 0，否則 INCONCLUSIVE；2026-11-29 為 78：2330 34、2317 30、6488 14）：
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps, available_date
  FROM pop.mops_quarterly_financials WHERE stk_code IN ('2330','2317','6488') AND eps IS NOT NULL
), m AS (
  SELECT v.stk_code, v.as_of, s.n_q, s.span
  FROM pop.company_valuation v
  CROSS JOIN LATERAL (
    SELECT count(*) AS n_q, max(fiscal_year * 4 + quarter) - min(fiscal_year * 4 + quarter) AS span
    FROM (SELECT fiscal_year, quarter FROM q
          WHERE q.stk_code = v.stk_code AND q.available_date <= v.as_of
          ORDER BY fiscal_year DESC, quarter DESC LIMIT 4) last4) s
  WHERE v.stk_code IN ('2330','2317','6488') AND v.as_of >= DATE '2023-11-01'
    AND v.eps_ttm IS NOT NULL AND extract(month FROM v.as_of) <> 3
)
SELECT count(*) FROM m WHERE n_q = 4 AND span = 3
```

## 已知限制
- 虧損期間 PER 為 NULL，這是定義上的空值，不是缺值；百分位只算非 NULL 月份。
- C5 容忍 12 天：2022-02-05 取樣日的實際資料日是 2022-01-26（春節休市 10 天）。
- C6 排除 3 月取樣：公司常在 3/31 期限前公告年報，交易所先換 EPS 基準，本系統的 PIT 以期限為準（2330 2024-03、2025-03 都對不上，見 README §6.1）。
- C6 的可比對列數少於 3 檔 × 37 月：要有連續 4 季 MOPS EPS 才比。6488 的 MOPS 從 2024Q3 才爬，2317 從 2023Q1，所以 6488 從 2025-06 起、2317 從 2024-04 起才可比。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-25 | FAIL（C1、C2） | [run](../runs/2026-11-25_Q001.md) | 6488 無估值；2330／2317 通過 |
| 2026-11-25 | FAIL（C2） | — | 指令 5 後重跑：C1 PASS（[I004](../issues/I004-normalized-as-of-from-response.md) 修正）；C2 仍為 [I005](../issues/I005-otc-valuation-missing.md)（上櫃無估值） |
| 2026-11-26 | PASS | — | 資料庫重建＋retry_failed 後：5／5 PASS（[I005](../issues/I005-otc-valuation-missing.md) 上櫃估值補上，6488 可用） |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q001.md) | 6／6 PASS。C3 改寫成只驗範圍（原互推必定成立），新增 C6（TWSE 隱含 EPS vs MOPS，78 列可比對） |
| 2026-12-02 | failing（C6 FAIL，其餘 PASS） | [run](../runs/2026-12-02_Q001.md) | 第 52 輪回歸：Q007 補爬 6488 舊季度後 C6 多出 3 列，6488 增資 → 隱含 EPS 用期末股數（[I036](../issues/I036-implied-eps-vs-share-count-change.md)） |
