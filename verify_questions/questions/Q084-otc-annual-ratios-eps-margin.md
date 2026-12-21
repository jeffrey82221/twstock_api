---
id: Q084
title: 環球晶、世界、穩懋（上櫃）2025 年 ROE > 15% 且負債比 < 50% 嗎？上櫃公司的年度財務分析 EPS 對得上公司公布值、純益率和四季季報加權一致、可用日是年報期限嗎？
strategy: quality            # §5.1 體質
status: passing
stocks: ["6488", "5347", "3105"]
window: {since: 2025-01-01, until: 2025-12-31}
pop_tables: [financial_analysis, mops_quarterly_financials]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: financial_analysis_year_list
    filters: {stk_code: ["6488", "5347", "3105"], year: [2025]}
    budget: 3                # MOPS t51sb02
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["6488", "5347", "3105"]}
    order_by: ["quarter_end"]
    since: 2025-03-31
    until: 2025-12-31
    budget: 12               # MOPS t163sb06，3 檔 × 4 季（MOPS 合計 15 ≤ 18）
issues: []
last_run: 2026-12-07
---

## 決策情境
決策時點 T = 2026-12-05。2025 年 ROE > 15% 且負債比 < 50% → 列入品質名單；否則不動作。[Q076](Q076-annual-ratios-eps-margin-cross-source.md) 是上市版，本題用同樣的斷言驗上櫃三檔。

邊界案例：
- 6488（環球晶）2025 年 EPS 15.29、年減 27.4%，近年擴產（美國德州新廠），負債比可能是門檻的反例，以 DB 值為準。
- 5347（世界）配發率 104.65%（股利 4.5 > EPS 4.3）。
- 3105（穩懋）沒有找到公司公布的全年 EPS，只用在 C2–C4。

## 決策 SQL
決策用查核財報重算的 `_audited` 欄（I041、I046 方案 A，README §7.4「資料要盡量真實」）；自填值並列作對照。
```sql
SELECT stk_code, year, roe_audited, debt_ratio_audited, net_profit_margin_audited, eps_audited,
       roe AS roe_filed, debt_ratio AS debt_ratio_filed, eps AS eps_filed, audited_mismatch_fields,
       CASE WHEN roe_audited > 15 AND debt_ratio_audited < 50 THEN '列入品質名單' ELSE '不動作' END AS signal
FROM pop.financial_analysis
WHERE stk_code IN ('6488','5347','3105') AND year = 2025 AND available_date <= DATE '2026-12-05'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 6488、5347 的 2025 年查核 EPS（`eps_audited`）= 公司公布值（誤差 0.005 元）
golden（2026-12-05 取得，董事會通過的財報，新聞報的是基本 EPS）：6488 15.29（科技新報 finance.technews.tw/2026/03/11/globalwafers-eps-for-2025-is-15-29-yuan/、優分析 uanalyze.com.tw/index.php/articles/3019948450）、5347 4.30（中時 wantrich.chinatimes.com/news/20260203900222-420101、工商時報 ctee.com.tw/news/20260203700781-430201）。管線走 MOPS t163sb04 年報損益表（I041 方案 A 起；第 105 輪以前比的是 t51sb02 自填 `eps`），golden 走公司公告（README §7.1 accuracy 第 2 類）。
```sql
WITH golden(stk_code, eps) AS (VALUES ('6488', 15.29), ('5347', 4.30))
SELECT g.stk_code, f.eps_audited AS db_eps, f.eps AS filed_eps, g.eps AS reported
FROM golden g LEFT JOIN pop.financial_analysis f ON f.stk_code = g.stk_code AND f.year = 2025
WHERE f.eps_audited IS NULL OR abs(f.eps_audited - g.eps) > 0.005
```
可比對列數（預期 2）：
```sql
SELECT count(*) FROM pop.financial_analysis WHERE stk_code IN ('6488','5347') AND year = 2025 AND eps_audited IS NOT NULL
```

### C2 consistency — 年度查核純益率（`net_profit_margin_audited`，t163sb04）= 四季季報純益率以營收加權（t163sb06），誤差 0.2 個百分點
同 Q076 C2（上市三檔差 ≤ 0.002pp）。上櫃季報的準確性見 Q063。I041 方案 A 起比查核欄；自填的 `net_profit_margin`（5347 16.27）是公司申報值，不再當決策欄。
```sql
WITH q AS (
  SELECT stk_code, sum(revenue_millions * net_margin_pct) / sum(revenue_millions) AS nm_weighted, count(*) AS n
  FROM (SELECT DISTINCT stk_code, fiscal_year, quarter, revenue_millions, net_margin_pct FROM pop.mops_quarterly_financials
        WHERE stk_code IN ('6488','5347','3105') AND fiscal_year = 2025
          AND revenue_millions IS NOT NULL AND net_margin_pct IS NOT NULL) d
  GROUP BY stk_code
)
SELECT f.stk_code, f.net_profit_margin_audited, f.net_profit_margin AS filed, round(q.nm_weighted, 2) AS quarterly_weighted
FROM pop.financial_analysis f JOIN q ON q.stk_code = f.stk_code
WHERE f.year = 2025 AND q.n = 4 AND f.net_profit_margin_audited IS NOT NULL
  AND abs(f.net_profit_margin_audited - q.nm_weighted) > 0.2
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.financial_analysis f
WHERE f.stk_code IN ('6488','5347','3105') AND f.year = 2025 AND f.net_profit_margin_audited IS NOT NULL
  AND (SELECT count(DISTINCT quarter) FROM pop.mops_quarterly_financials m
       WHERE m.stk_code = f.stk_code AND m.fiscal_year = 2025 AND m.revenue_millions IS NOT NULL AND m.net_margin_pct IS NOT NULL) = 4
```

### C3 point-in-time — 可用日 = 隔年 3/31（年報期限），且早於決策時點（三檔 2025；期待集合 LEFT JOIN）
Q076 C3 直接 `FROM pop.financial_analysis`，沒爬時 0 列 = PASS；本題改成從期待集合出發（README §7.2）。
```sql
SELECT s.stk_code, f.available_date
FROM unnest(ARRAY['6488','5347','3105']) AS s(stk_code)
LEFT JOIN pop.financial_analysis f ON f.stk_code = s.stk_code AND f.year = 2025
WHERE f.available_date IS DISTINCT FROM DATE '2026-03-31' OR f.available_date > DATE '2026-12-05'
```

### C4 completeness — 三檔 2025 年都有自填與查核的 ROE、負債比、純益率、EPS（期待集合 LEFT JOIN）
```sql
SELECT s.stk_code, f.roe, f.debt_ratio, f.net_profit_margin, f.eps,
       f.roe_audited, f.debt_ratio_audited, f.net_profit_margin_audited, f.eps_audited
FROM unnest(ARRAY['6488','5347','3105']) AS s(stk_code)
LEFT JOIN pop.financial_analysis f ON f.stk_code = s.stk_code AND f.year = 2025
WHERE f.roe IS NULL OR f.debt_ratio IS NULL OR f.net_profit_margin IS NULL OR f.eps IS NULL
   OR f.roe_audited IS NULL OR f.debt_ratio_audited IS NULL OR f.net_profit_margin_audited IS NULL OR f.eps_audited IS NULL
```

### C5 consistency — 查核 EPS（年報 t163sb04 Q4）= 季報路徑的 Q4 年初至今 EPS（全表，誤差 0.005 元）
I046 修復的復發防線（fixes/I046「給驗證 agent」第 3(b) 條）：兩條路徑讀同一張 MOPS 損益表彙總（`financial_analysis` 經 `mops_annual_statements`、`mops_quarterly_financials` 經 `data_ytd`），值必須相同；不同代表其中一個解析錯欄（例：抓到稀釋 EPS 或別的樣板欄）。
```sql
SELECT f.stk_code, f.year, f.eps_audited, (r.quarterly_financials->'data_ytd'->>'eps')::NUMERIC AS q4_ytd_eps
FROM pop.financial_analysis f
JOIN pop.raw_mops_quarterly_financials r
  ON r.stk_code = f.stk_code
 AND (r.quarterly_financials->>'fiscal_year')::INT = f.year
 AND r.quarterly_financials->>'quarter' = '4'
WHERE f.eps_audited IS NOT NULL AND r.quarterly_financials->'data_ytd'->>'eps' IS NOT NULL
  AND abs(f.eps_audited - (r.quarterly_financials->'data_ytd'->>'eps')::NUMERIC) > 0.005
```
可比對列數：
```sql
SELECT count(*) FROM pop.financial_analysis f
JOIN pop.raw_mops_quarterly_financials r
  ON r.stk_code = f.stk_code AND (r.quarterly_financials->>'fiscal_year')::INT = f.year AND r.quarterly_financials->>'quarter' = '4'
WHERE f.eps_audited IS NOT NULL AND r.quarterly_financials->'data_ytd'->>'eps' IS NOT NULL
```

### C6 completeness — 有財務分析資料的列都有查核值（全表：`reason IS NULL` 的列 `audited_status = 'ok'`）
I046 修復的復發防線（第 3(a) 條）：查核財報下載失敗時 endpoint 回 502、不入庫，所以入庫的列不該缺查核值；`not_filed`（MOPS 查核財報沒有這家）要列出來查原因。
```sql
SELECT stk_code, year, audited_status
FROM pop.financial_analysis
WHERE reason IS NULL AND audited_status IS DISTINCT FROM 'ok'
```

## 已知限制
- golden 只有 2 檔的 EPS；3105 沒找到全年 EPS 報導。
- 自填值（t51sb02 `eps`、`net_profit_margin`、`roe` 等）是公司申報、未經查核：5347 自填 EPS 4.22 是稀釋 EPS（基本 4.30）、純益率 16.27（查核 15.99）、ROE 12.36（查核 10.21）；3105 自填 ROE 4.25（查核 2.69）。I041、I046 方案 A 起決策與斷言都用 `_audited` 欄，自填值只並列；兩者不一致列在 `audited_mismatch_fields`，是上游現實（L0），不算 FAIL。
- `_audited` 只有 6 個比率（負債比、流動比、ROE、稅前純益占股本、純益率、EPS）；速動比率、ROA、週轉率、現金流量比率彙總表重算不了，仍只有自填值（I046）。
- ROE、負債比沒有 golden（Q076 已知限制：要找公司自己公布的數字，不用第三方網站）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；沒有 WARN §5.2；還沒爬，C1、C2 可比對 0（INCONCLUSIVE）、C3、C4 FAIL（期待集合，還沒爬）；dry-run 3＋11 |
| 2026-12-05 | FAIL 2／4 | [run](../runs/2026-12-05_Q084.md) | 第一次執行；C1、C2 都是 5347：財務分析頁 EPS 4.22（公告與季報加總 4.30）、純益率 16.27（季報加權 15.99），原頁就是這個值（L0），開 I041 |
| 2026-12-07 | PASS（6／6） | [run](../runs/2026-12-07_Q084_r106.md) | 第 106 輪修復同步 I041＋I046：決策與 C1、C2、C4 改用查核欄（`eps_audited` 等），新增 C5（查核 EPS = 季報 Q4 年初至今，全表 23 列）、C6（全表 `audited_status = ok`）；5347 查核 EPS 4.30 = 公布值（自填 4.22 是稀釋 EPS），failing → passing |
| 2026-12-21 | PASS 6／6 | [r142](../runs/2026-12-21_Q084_r142.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 10 列 |
