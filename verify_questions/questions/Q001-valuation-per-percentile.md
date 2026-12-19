---
id: Q001
title: 2330、2317、6488 目前本益比在自身近 3 年的第幾百分位？
strategy: valuation
status: passing
stocks: ["2330", "2317", "6488"]
window: {since: 2023-11-01, until: 2026-12-05}
pop_tables: [company_valuation, ohlcv_daily, mops_quarterly_financials]
crawl:                       # 2026-12-05 第 88 輪起寫成「從空資料庫也能跑」（§10.7 第 6 條）；母體由 crawl_card.py 自動補（§8.1）
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2330", "2317", "6488"]}
    order_by: ["valuation_date"]
    since: 2023-11-01        # 沒寫 since 時 pending 145 列全是窗口外的舊月份（2026-11-29）
    budget: 114              # 從空資料庫：2023-11 ～ 2026-12 共 38 個取樣日 × 3 檔（2026-12-20 第 108 輪 dry run 114；原本 110 少 4 列，最舊的 2023-11-05 沒補到）；BWIBBU／TPEx 是全市場日檔，同日期 Q010 已抓過，多數命中快取
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2330", "2317", "6488"]}
    order_by: ["month_start_date"]
    since: 2023-11-01
    budget: 111              # 從空資料庫：37 個月 × 3 檔（2026-12-20 第 108 輪 dry run 111；原本 107）；TWSE STOCK_DAY 個股月檔 2330、2317 約 71 次（已結束月份有磁碟快取）、TPEx 6488 約 36 次
  - seed: foreign_ownership_monthly_list
    filters: {stk_code: ["2330", "2317", "6488"]}
    order_by: ["month_start_date"]
    since: 2022-01-05        # C6 可判定條件：最早的比對（as_of 2023-11）用 2022Q3–2023Q2，股數要從該會計年度 1/1 起（2022-01～06 尚未補爬，補爬前那幾列是不可判定）
    budget: 180              # 從空資料庫：2022-01 ～ 2026-12 共 60 月 × 3 檔；MI_QFIIS／TPEx 是全市場日檔，同日期 Q010 已抓過（上市），TPEx 約 60 次
  - seed: mops_quarterly_financials_quarter_list   # C6 的 MOPS 單季 EPS（2026-12-05 第 88 輪補：清空前 pop 已有，卡片沒寫，§10.7 第 6 條）
    filters: {stk_code: ["2330", "2317", "6488"]}
    order_by: ["quarter_end"]
    since: 2022-01-01
    budget: 57               # 從空資料庫：2022Q1 ～ 2026Q3 共 19 季 × 3 檔（2026-12-20 第 108 輪 dry run 57；原本 41 是 2330 已有部分季度時的差額）
issues: []
last_run: 2026-12-20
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

### C6 cross-source — 估值隱含 EPS（收盤價 ÷ PER，TWSE BWIBBU／TPEx）≈ MOPS 近四季單季 EPS 合計（±2%），只判股本不變的列（排除 3 月取樣）
兩邊獨立：PER 來自交易所估值表，EPS 來自 MOPS 季報，不同發布者、不同 adapter。2026-11-29 加入，取代原 C3 的互推。
2026-12-05 依 PR #85 review 改寫（[I036](../issues/I036-implied-eps-vs-share-count-change.md)）：交易所 PER 的分母是 as_of 當時的發行股數；MOPS 單季 EPS 是累計 EPS 相減（`single_quarter()`，I001），累計 EPS 用「會計年度年初起」的加權平均股數。股本在期間內變動時，四季單季 EPS 合計不等於「四季淨利 ÷ 任何一個股數」，所以 2026-12-02 的「最少／最多股數區間」也會把正確資料判成 FAIL。改成：
- **可判定**：連續 4 季，且「最早一季所屬年度的 1/1 到 as_of」每個月都有股數取樣（`foreign_ownership.issued_shares`，每月 5 日），期間股數變動 ≤ 0.5%。這些列用 ±2%（差距 ≤ 0.05 元不算違規）。0.5% 的股數變動對 EPS 合計的影響 < 0.5%，在 2% 內。
- **不可判定**：其餘列（股本有變動、或期間股數取樣不全）。不算違規，也不算可比對列，數量在下面的可比對列數查詢一起列出。
特別股的寫法見 [Q010](Q010-financial-holding-valuation.md) C2（同一個可判定條件，下限改成普通股比例）。
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps, available_date
  FROM pop.mops_quarterly_financials WHERE stk_code IN ('2330','2317','6488') AND eps IS NOT NULL
), m AS (
  SELECT v.stk_code, v.as_of, v.eps_ttm, s.n_q, s.span, s.mops_4q, s.fy_start,
         sh.sh_min, sh.sh_max, sh.sh_months,
         (EXTRACT(YEAR FROM v.as_of) * 12 + EXTRACT(MONTH FROM v.as_of))
           - (EXTRACT(YEAR FROM s.fy_start) * 12 + 1) + 1 AS months_needed
  FROM pop.company_valuation v
  CROSS JOIN LATERAL (
    SELECT count(*) AS n_q, sum(eps) AS mops_4q,
           max(fiscal_year * 4 + quarter) - min(fiscal_year * 4 + quarter) AS span,
           make_date(min(fiscal_year)::INT, 1, 1) AS fy_start   -- 累計 EPS 的加權股數從會計年度年初算
    FROM (SELECT fiscal_year, quarter, eps FROM q
          WHERE q.stk_code = v.stk_code AND q.available_date <= v.as_of
          ORDER BY fiscal_year DESC, quarter DESC LIMIT 4) last4) s
  CROSS JOIN LATERAL (
    SELECT min(f.issued_shares) AS sh_min, max(f.issued_shares) AS sh_max,
           count(DISTINCT date_trunc('month', f.as_of)) AS sh_months
    FROM pop.foreign_ownership f
    WHERE f.stk_code = v.stk_code AND f.as_of BETWEEN s.fy_start AND v.as_of
      AND f.issued_shares IS NOT NULL) sh
  WHERE v.stk_code IN ('2330','2317','6488') AND v.as_of >= DATE '2023-11-01'
    AND v.eps_ttm IS NOT NULL AND extract(month FROM v.as_of) <> 3
), judged AS (
  SELECT * FROM m
  WHERE n_q = 4 AND span = 3 AND sh_months >= months_needed AND sh_max <= sh_min * 1.005
)
SELECT stk_code, as_of, round(eps_ttm, 3) AS twse_implied_eps, mops_4q,
       round(eps_ttm / NULLIF(mops_4q, 0), 4) AS ratio
FROM judged
WHERE abs(eps_ttm - mops_4q) > 0.05
  AND (mops_4q <= 0 OR eps_ttm / mops_4q NOT BETWEEN 0.98 AND 1.02)
```
可比對列數（單列：第一欄 `comparable` 必須 > 0，否則 INCONCLUSIVE；`undeterminable` 是連續 4 季但股本有變動或股數取樣不全的列；`by_stock` 逐股列出「可比對/不可判定」）。2026-12-02 舊規則（區間）為 92 列：2330 34、2317 30、6488 28，其中 27 列四季內股本有變動；新規則 2026-12-05 第 88 輪（清空重建後）：comparable 69、undeterminable 36（2330 35／0、2317 22／13、6488 12／23）：
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps, available_date
  FROM pop.mops_quarterly_financials WHERE stk_code IN ('2330','2317','6488') AND eps IS NOT NULL
), m AS (
  SELECT v.stk_code, v.as_of, s.n_q, s.span, sh.sh_min, sh.sh_max, sh.sh_months,
         (EXTRACT(YEAR FROM v.as_of) * 12 + EXTRACT(MONTH FROM v.as_of))
           - (EXTRACT(YEAR FROM s.fy_start) * 12 + 1) + 1 AS months_needed
  FROM pop.company_valuation v
  CROSS JOIN LATERAL (
    SELECT count(*) AS n_q, max(fiscal_year * 4 + quarter) - min(fiscal_year * 4 + quarter) AS span,
           make_date(min(fiscal_year)::INT, 1, 1) AS fy_start
    FROM (SELECT fiscal_year, quarter FROM q
          WHERE q.stk_code = v.stk_code AND q.available_date <= v.as_of
          ORDER BY fiscal_year DESC, quarter DESC LIMIT 4) last4) s
  CROSS JOIN LATERAL (
    SELECT min(f.issued_shares) AS sh_min, max(f.issued_shares) AS sh_max,
           count(DISTINCT date_trunc('month', f.as_of)) AS sh_months
    FROM pop.foreign_ownership f
    WHERE f.stk_code = v.stk_code AND f.as_of BETWEEN s.fy_start AND v.as_of
      AND f.issued_shares IS NOT NULL) sh
  WHERE v.stk_code IN ('2330','2317','6488') AND v.as_of >= DATE '2023-11-01'
    AND v.eps_ttm IS NOT NULL AND extract(month FROM v.as_of) <> 3
), c AS (
  SELECT stk_code, coalesce(sh_months >= months_needed AND sh_max <= sh_min * 1.005, false) AS ok
  FROM m WHERE n_q = 4 AND span = 3
)
-- 單列彙總：run_checks 讀第一列的 comparable（= 0 → INCONCLUSIVE）；by_stock 是逐股「可比對/不可判定」診斷
SELECT count(*) FILTER (WHERE ok) AS comparable,
       count(*) FILTER (WHERE NOT ok) AS undeterminable,
       (SELECT string_agg(stk_code || ' ' || n_ok || '/' || n_bad, ', ' ORDER BY stk_code)
        FROM (SELECT stk_code, count(*) FILTER (WHERE ok) AS n_ok, count(*) FILTER (WHERE NOT ok) AS n_bad
              FROM c GROUP BY stk_code) s) AS by_stock
FROM c
```

## 已知限制
- 虧損期間 PER 為 NULL，這是定義上的空值，不是缺值；百分位只算非 NULL 月份。
- C5 容忍 12 天：2022-02-05 取樣日的實際資料日是 2022-01-26（春節休市 10 天）。
- C6 排除 3 月取樣：公司常在 3/31 期限前公告年報，交易所先換 EPS 基準，本系統的 PIT 以期限為準（2330 2024-03、2025-03 都對不上，見 README §6.1）。
- C6 只判股本不變的列：股本有變動時，MOPS 單季 EPS（累計值相減）合計沒有可比的股數基準，列為不可判定，不放寬區間硬比（2026-12-05，PR #85 review）。例：6488 2024 上半年現金增資（435.2 → 478.1 百萬股），增資之後、而且期間從 2024 年或更早開始的取樣都是不可判定（舊規則 6 列違規全在這段）；2317 股本小幅變動的列看變動是否 > 0.5%。股數是每月 5 日的取樣，月中變動要到下個月才看得到。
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
| 2026-12-05 | passing（6／6） | [run](../runs/2026-12-05_Q001_r88.md) | 第 88 輪清空前重跑（§10.7 第 8 條）：從空資料庫補爬 438 列（估值 110、日 K 107、外資持股 180、MOPS 41），卡片 crawl 補上 MOPS seed、budget 改成自足；C4 可比對 111；C6 新規則第一次跑 69／36；三檔都不在買進或不追價區間 |
| 2026-12-20 | passing（6／6） | [run](../runs/2026-12-20_Q001_r108.md) | 第 108 輪重建後重跑（§10.7 第 9 條）：從空資料庫補爬 458 列；第一次 C1 FAIL 4 是 budget 不夠（110 → 114），日 K、MOPS budget 也改成自足（111、57）；C4 可比對 111、C6 69／36，與第 88 輪相同；2317 百分位 23.7、三檔都不動作 |
