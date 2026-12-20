---
id: Q110
title: 台積電、鴻海、中華電、台泥、國泰金 2026-12-05 的本益比比 2026-06-05 低 20% 以上嗎？估值用的財報年／季（BWIBBU 的「財報年/季」）在每個取樣日都是當時已公布、期限一過就換到新一季、不會倒退嗎？2026-05-05、06-05 的財報年／季與本益比、淨值比、殖利率對得上證交所 BWIBBU_d、2026 每月取樣都在嗎？
strategy: valuation          # §5.1 估值（時點正確性）
status: passing
stocks: ["2330", "2317", "2412", "1101", "2882"]
window: {since: 2026-01-05, until: 2026-12-05}
pop_tables: [company_valuation]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2330", "2317", "2412", "1101", "2882"]}
    order_by: ["valuation_date"]
    since: 2026-01-05
    until: 2026-12-05
    budget: 60               # TWSE BWIBBU_d；12 個取樣日 × 5 檔（全市場日檔跨股共用，上游約 12 次）；2330、2317 已在庫
issues: []
last_run: 2026-12-20
---

## 決策情境
決策時點 T = 2026-12-05。本益比 ≤ 2026-06-05 的 0.8 倍 → 「估值修正」，列入加碼觀察；≥ 1.2 倍 → 「估值擴張」；其餘不動作。本益比沒有值（虧損，BWIBBU 顯示「-」）→ 「不適用」。

**品質目的**：本益比、淨值比的分母是「當時最新一季財報」。BWIBBU 的「財報年/季」（`financial_report_period`）決定用哪一季：取樣日如果拿到還沒公布的一季就是前視偏誤；期限過了還停在舊一季就是落後；同一檔前後倒退代表取樣混用了不同日期的檔。時點正確性是出題分數最高的維度（DATA_QUALITY_DIMENSIONS §4.3），`company_valuation` 的時點斷言（Q041 C4、Q082 C3 等）都驗資料日，沒有驗財報年／季。

邊界案例（2026-12-20 下載證交所 BWIBBU_d）：
- 2026-05-05：1,072 檔裡 991 檔是 114/4、**81 檔已經是 115/1**（第一季期限 5/15 前就公布的公司）；五檔都還是 114/4。所以 C1 不能要求「期限前一律是舊一季」，只能擋「季末後 14 天內就出現」這種不可能的情況。
- 2026-06-05：1,078 檔全部 115/1（期限 5/15；金控 5/30）。
- 1101 台泥兩天的本益比都是「-」（近四季虧損），`per` 應為 NULL。

| 股票 | 05-05 財報 | 本益比 | 淨值比 | 殖利率 | 06-05 財報 | 本益比 | 淨值比 | 殖利率 |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| 2330 | 114/4 | 33.97 | 10.77 | 0.98 | 115/1 | 31.80 | 10.41 | 0.93 |
| 2317 | 114/4 | 17.66 | 1.89 | 3.01 | 115/1 | 20.21 | 2.24 | 2.53 |
| 2412 | 114/4 | 27.25 | 2.73 | 3.82 | 115/1 | 28.03 | 2.76 | 3.69 |
| 1101 | 114/4 | - | 0.80 | 3.32 | 115/1 | - | 0.78 | 3.28 |
| 2882 | 114/4 | 11.68 | 1.35 | 4.53 | 115/1 | 15.17 | 2.00 | 3.50 |

## 決策 SQL
```sql
WITH a AS (SELECT DISTINCT stk_code, per FROM pop.company_valuation WHERE as_of = DATE '2026-06-05' AND stk_code IN ('2330','2317','2412','1101','2882')),
     b AS (SELECT DISTINCT stk_code, per, financial_report_period FROM pop.company_valuation WHERE as_of = DATE '2026-12-05' AND stk_code IN ('2330','2317','2412','1101','2882'))
SELECT b.stk_code, a.per AS per_0605, b.per AS per_1205, b.financial_report_period, round(b.per / nullif(a.per, 0), 3) AS ratio,
       CASE WHEN a.per IS NULL OR b.per IS NULL THEN '不適用'
            WHEN b.per <= a.per * 0.8 THEN '估值修正'
            WHEN b.per >= a.per * 1.2 THEN '估值擴張'
            ELSE '不動作' END AS signal
FROM b LEFT JOIN a USING (stk_code)
ORDER BY b.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 point-in-time — 全表：財報年／季的季末到資料日至少 14 天（不可能更早公布，出現就是前視）
季報最快也要季末後數週才公布；季末後 14 天內就用上那一季，代表取到事後的檔。民國年 + 1911；季 × 3 是季末月份。
```sql
SELECT stk_code, as_of, data_date, financial_report_period
FROM (
  SELECT DISTINCT stk_code, as_of, data_date, financial_report_period,
         (make_date(split_part(financial_report_period, '/', 1)::int + 1911, split_part(financial_report_period, '/', 2)::int * 3, 1)
          + INTERVAL '1 month' - INTERVAL '1 day')::date AS quarter_end
  FROM pop.company_valuation
  WHERE financial_report_period ~ '^[0-9]+/[1-4]$'
) x
WHERE quarter_end + 14 > data_date
```

### C2 timeliness — 五檔：期限過了一週以上的取樣日，財報年／季已經換到該季（或更新）
期限（證交所）：年報 3/31；一般公司 Q1 5/15、Q2 8/14、Q3 11/14；金控（2882）Q1 5/30、Q2 8/31、Q3 11/29。取樣日 04-05、06-05、09-05、12-05 都在所有期限後。從期待集合出發（README §7.2），沒有列也算違規。
```sql
WITH g(as_of, min_period) AS (VALUES
  (DATE '2026-04-05', '114/4'), (DATE '2026-06-05', '115/1'), (DATE '2026-09-05', '115/2'), (DATE '2026-12-05', '115/3')),
s(stk_code) AS (VALUES ('2330'), ('2317'), ('2412'), ('1101'), ('2882')),
v AS (SELECT DISTINCT stk_code, as_of, financial_report_period FROM pop.company_valuation)
SELECT s.stk_code, g.as_of, g.min_period, v.financial_report_period
FROM s CROSS JOIN g LEFT JOIN v ON v.stk_code = s.stk_code AND v.as_of = g.as_of
WHERE v.financial_report_period IS NULL
   OR (split_part(v.financial_report_period, '/', 1)::int * 10 + split_part(v.financial_report_period, '/', 2)::int)
    < (split_part(g.min_period, '/', 1)::int * 10 + split_part(g.min_period, '/', 2)::int)
```

### C3 consistency — 全表：同一檔的財報年／季不隨取樣日倒退
```sql
SELECT stk_code, as_of, financial_report_period, prev_period
FROM (
  SELECT stk_code, as_of, financial_report_period,
         lag(financial_report_period) OVER (PARTITION BY stk_code ORDER BY as_of) AS prev_period
  FROM (SELECT DISTINCT stk_code, as_of, financial_report_period FROM pop.company_valuation
        WHERE financial_report_period ~ '^[0-9]+/[1-4]$') d
) x
WHERE prev_period IS NOT NULL
  AND (split_part(financial_report_period, '/', 1)::int * 10 + split_part(financial_report_period, '/', 2)::int)
    < (split_part(prev_period, '/', 1)::int * 10 + split_part(prev_period, '/', 2)::int)
```

### C4 accuracy — 五檔 2026-05-05、06-05 的財報年／季、本益比、淨值比、殖利率 = 證交所 BWIBBU_d
golden：`https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?date=YYYYMMDD&selectType=ALL&response=json`（2026-12-20 下載）。本益比「-」= NULL。
```sql
WITH g(stk_code, as_of, period, per, pbr, yld) AS (VALUES
  ('2330', DATE '2026-05-05', '114/4', 33.97, 10.77, 0.98), ('2317', DATE '2026-05-05', '114/4', 17.66, 1.89, 3.01),
  ('2412', DATE '2026-05-05', '114/4', 27.25, 2.73, 3.82), ('1101', DATE '2026-05-05', '114/4', NULL, 0.80, 3.32),
  ('2882', DATE '2026-05-05', '114/4', 11.68, 1.35, 4.53),
  ('2330', DATE '2026-06-05', '115/1', 31.80, 10.41, 0.93), ('2317', DATE '2026-06-05', '115/1', 20.21, 2.24, 2.53),
  ('2412', DATE '2026-06-05', '115/1', 28.03, 2.76, 3.69), ('1101', DATE '2026-06-05', '115/1', NULL, 0.78, 3.28),
  ('2882', DATE '2026-06-05', '115/1', 15.17, 2.00, 3.50))
SELECT g.*, v.financial_report_period, v.per AS db_per, v.pbr AS db_pbr, v.dividend_yield_pct AS db_yld
FROM g JOIN (SELECT DISTINCT stk_code, as_of, financial_report_period, per, pbr, dividend_yield_pct FROM pop.company_valuation) v USING (stk_code, as_of)
WHERE v.financial_report_period IS DISTINCT FROM g.period OR v.per IS DISTINCT FROM g.per
   OR v.pbr IS DISTINCT FROM g.pbr OR v.dividend_yield_pct IS DISTINCT FROM g.yld
```
可比對列數（預期 10）：
```sql
SELECT count(*) FROM (SELECT DISTINCT stk_code, as_of FROM pop.company_valuation
  WHERE stk_code IN ('2330','2317','2412','1101','2882') AND as_of IN (DATE '2026-05-05', DATE '2026-06-05') AND close_price IS NOT NULL) x
```

### C5 completeness — 五檔 × 2026 年 12 個取樣日（每月 5 日）都有估值列、有收盤價
```sql
SELECT s.stk_code, d::date AS as_of
FROM unnest(ARRAY['2330','2317','2412','1101','2882']) s(stk_code)
CROSS JOIN generate_series(DATE '2026-01-05', DATE '2026-12-05', INTERVAL '1 month') d
WHERE NOT EXISTS (SELECT 1 FROM pop.company_valuation v WHERE v.stk_code = s.stk_code AND v.as_of = d::date AND v.close_price IS NOT NULL)
```

## 已知限制
- C1 只擋「季末 14 天內」：早公布的公司（2026-05-05 有 81 檔已是 115/1）合法，抓不到「期限前一週拿到還沒公布的季報」這類較細的前視；要逐家公告日（MOPS）才驗得到。
- C4 的 golden 與管線同一個上游（BWIBBU_d），只驗管線沒有抓錯、存錯；本益比本身的對錯見 Q041（BWIBBU 個股頁）。
- 範圍只有上市；上櫃（TPEx peQryStock）的財報期別欄另外出題。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 118 輪）：SQL 都可執行、沒有 WARN §5.2；2412、1101、2882 的估值還沒爬：C2 FAIL 12、C5 FAIL 36（都是未爬的三檔）、C4 可比對 4／10 0 違規（2330、2317）、C1、C3 全表 0 違規；dry-run company_valuation_monthly_list 36；golden BWIBBU_d 2026-05-05、06-05，2026-12-20 下載 |
| 2026-12-20 | PASS（5／5） | [r122](../runs/2026-12-20_Q110_r122.md) | 第一次執行（第 122 輪）：補爬 36 列（BWIBBU_d 日檔已快取，0.4 s）；C4 可比對 10；2317、2330、2882 估值修正；抽查 2330 用 MOPS 近四季 EPS 98.26 重算 PER 23.0 相同 |
