---
id: Q001
title: 2330、2317、6488 目前本益比在自身近 3 年的第幾百分位？
strategy: valuation
status: passing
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
  - seed: foreign_ownership_monthly_list
    filters: {stk_code: ["2330", "2317", "6488"]}
    order_by: ["month_start_date"]
    since: 2022-07-05        # C6 的股數區間：最早的比對（as_of 2023-11）用 2022Q3–2023Q2，要從 2022-07 起的股數
    budget: 113              # 2026-12-02 補 2022-07～2025-08：TWSE 74 列、TPEx 39 列；上游日檔 TWSE 24＋TPEx 59 次
issues: []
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

### C6 cross-source — 估值隱含 EPS（收盤價 ÷ PER，TWSE BWIBBU／TPEx）÷ MOPS 近四季單季 EPS 合計，落在股數變動區間內（排除 3 月取樣）
兩邊獨立：PER 來自交易所估值表，EPS 來自 MOPS 季報，不同發布者、不同 adapter。2026-11-29 加入，取代原 C3 的互推。
2026-12-02 依 [I036](../issues/I036-implied-eps-vs-share-count-change.md) 改成比值區間（L0）：交易所 PER 的分母是 as_of 當時的發行股數，公告 EPS 用四季的加權平均股數。四季內股本變動時，比值 = 加權平均股數 ÷ 當時股數，落在「四季期間最少股數 ÷ 當時股數」與「最多股數 ÷ 當時股數」之間。股數取 `foreign_ownership.issued_shares`（每月 5 日；期間 = 最早一季的季初到 as_of），區間兩端各放寬 2%，且差距 ≤ 0.05 元時不算違規。股本沒變的公司區間就是 0.98–1.02，等於原本的 ±2%。特別股的寫法見 [Q010](Q010-financial-holding-valuation.md) C2（同一個股數因子，下限再乘普通股比例）。
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps, available_date
  FROM pop.mops_quarterly_financials WHERE stk_code IN ('2330','2317','6488') AND eps IS NOT NULL
), m AS (
  SELECT v.stk_code, v.as_of, v.eps_ttm, s.n_q, s.span, s.mops_4q, s.win_start, sh.sh_min, sh.sh_max, sh.sh_end
  FROM pop.company_valuation v
  CROSS JOIN LATERAL (
    SELECT count(*) AS n_q, sum(eps) AS mops_4q,
           max(fiscal_year * 4 + quarter) - min(fiscal_year * 4 + quarter) AS span,
           min(make_date(fiscal_year::INT, (quarter::INT - 1) * 3 + 1, 1)) AS win_start
    FROM (SELECT fiscal_year, quarter, eps FROM q
          WHERE q.stk_code = v.stk_code AND q.available_date <= v.as_of
          ORDER BY fiscal_year DESC, quarter DESC LIMIT 4) last4) s
  CROSS JOIN LATERAL (
    SELECT min(f.issued_shares) AS sh_min, max(f.issued_shares) AS sh_max,
           max(f.issued_shares) FILTER (WHERE f.as_of = v.as_of) AS sh_end
    FROM pop.foreign_ownership f
    WHERE f.stk_code = v.stk_code AND f.as_of BETWEEN s.win_start AND v.as_of) sh
  WHERE v.stk_code IN ('2330','2317','6488') AND v.as_of >= DATE '2023-11-01'
    AND v.eps_ttm IS NOT NULL AND extract(month FROM v.as_of) <> 3
), b AS (
  SELECT *, least(1, coalesce(sh_min / sh_end, 1)) - 0.02 AS lo,
            greatest(1, coalesce(sh_max / sh_end, 1)) + 0.02 AS hi
  FROM m WHERE n_q = 4 AND span = 3
)
SELECT stk_code, as_of, round(eps_ttm, 3) AS twse_implied_eps, mops_4q,
       round(eps_ttm / NULLIF(mops_4q, 0), 4) AS ratio, round(lo, 4) AS lo, round(hi, 4) AS hi
FROM b
WHERE abs(eps_ttm - mops_4q) > 0.05
  AND (mops_4q <= 0 OR eps_ttm / mops_4q NOT BETWEEN lo AND hi)
```
可比對列數（必須 > 0，否則 INCONCLUSIVE；2026-11-29 為 78：2330 34、2317 30、6488 14；2026-12-02 為 92：2330 34、2317 30、6488 28，全部有股數、27 列四季內股本有變動）：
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
- C6 的股數是每月 5 日的取樣：月中增資、減資會讓區間略寬或略窄，兩端放寬 2% 吸收。6488 2024-09～2025-02 的比值 0.928–0.951（2024 上半年現金增資，435.2 → 478.1 百萬股），落在區間內。
- C6 的可比對列數少於 3 檔 × 37 月：要有連續 4 季 MOPS EPS 才比。6488 的 MOPS 從 2024Q3 才爬，2317 從 2023Q1，所以 6488 從 2025-06 起、2317 從 2024-04 起才可比。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-25 | FAIL（C1、C2） | [run](../runs/2026-11-25_Q001.md) | 6488 無估值；2330／2317 通過 |
| 2026-11-25 | FAIL（C2） | — | 指令 5 後重跑：C1 PASS（[I004](../issues/I004-normalized-as-of-from-response.md) 修正）；C2 仍為 [I005](../issues/I005-otc-valuation-missing.md)（上櫃無估值） |
| 2026-11-26 | PASS | — | 資料庫重建＋retry_failed 後：5／5 PASS（[I005](../issues/I005-otc-valuation-missing.md) 上櫃估值補上，6488 可用） |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q001.md) | 6／6 PASS。C3 改寫成只驗範圍（原互推必定成立），新增 C6（TWSE 隱含 EPS vs MOPS，78 列可比對） |
| 2026-12-02 | failing（C6 FAIL，其餘 PASS） | [run](../runs/2026-12-02_Q001.md) | 第 52 輪回歸：Q007 補爬 6488 舊季度後 C6 多出 3 列，6488 增資 → 隱含 EPS 用期末股數（[I036](../issues/I036-implied-eps-vs-share-count-change.md)） |
| 2026-12-02 | passing（6／6） | [run](../runs/2026-12-02_Q001b.md) | 指令 5 修 I036：C6 改成股數變動區間（補爬 `foreign_ownership` 113 列）；舊規則 6 列違規（全是 6488 增資期間）→ 0，可比對 92 列 |
