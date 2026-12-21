---
id: Q087
title: 統一、遠東新、中鋼（子公司多、非控制權益大）2025 下半年 EPS 高於上半年嗎？財務分析頁（t51sb02）的 EPS、純益率和季報（t163sb06）四季一致嗎？——I041 的範圍掃描
strategy: quality            # §5.1 體質
status: passing
stocks: ["1216", "1402", "2002"]
window: {since: 2024-01-01, until: 2025-12-31}
pop_tables: [financial_analysis, mops_quarterly_financials]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: financial_analysis_year_list
    filters: {stk_code: ["1216", "1402", "2002"], year: [2025]}
    budget: 3                # MOPS t51sb02
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["1216", "1402", "2002"]}
    order_by: ["quarter_end"]
    since: 2025-03-31
    until: 2025-12-31
    budget: 12               # MOPS t163sb06，3 檔 × 4 季（MOPS 合計 15 ≤ 18）
issues: []
last_run: 2026-12-07
---

## 決策情境
決策時點 T = 2026-12-05。2025 年下半年 EPS（Q3＋Q4，季報損益表口徑）高於上半年（Q1＋Q2）→ 獲利動能向上，維持持有；否則降低權重。用季報不用財務分析頁，是因為 [I041](../issues/I041-t51sb02-eps-margin-mismatch-nci.md)：財務分析頁對非控制權益大的公司可能不是公告 EPS。

**本題的品質目的是量 I041 的範圍**：I041 只在 5347 看到（6 家裡 1 家），5347 是唯一非控制權益明顯的公司。三檔都是子公司多、非控制權益占合併淨利比例高的集團：統一（統一超等）、遠東新（遠傳等）、中鋼（中鋼鋁業、中鴻等）。若三檔都一致，I041 可能只是 5347 的申報問題；若都不一致，就是 MOPS 對非控制權益的系統性口徑。

邊界案例：
- 季報 Q4 EPS 是全年累計減前三季（I001），四季加總 = 年報損益表的全年 EPS。
- EPS 有負值（虧損季）時「下半年 > 上半年」仍可比較。

## 決策 SQL
```sql
WITH q AS (
  SELECT DISTINCT stk_code, quarter, eps FROM pop.mops_quarterly_financials
  WHERE stk_code IN ('1216','1402','2002') AND fiscal_year = 2025 AND available_date <= DATE '2026-12-05'
)
SELECT s.stk_code,
       (SELECT sum(eps) FROM q WHERE q.stk_code = s.stk_code AND quarter IN (1, 2)) AS eps_h1,
       (SELECT sum(eps) FROM q WHERE q.stk_code = s.stk_code AND quarter IN (3, 4)) AS eps_h2,
       CASE WHEN (SELECT count(*) FROM q WHERE q.stk_code = s.stk_code) <> 4 THEN '資料不足'
            WHEN (SELECT sum(eps) FROM q WHERE q.stk_code = s.stk_code AND quarter IN (3, 4))
               > (SELECT sum(eps) FROM q WHERE q.stk_code = s.stk_code AND quarter IN (1, 2)) THEN '維持持有'
            ELSE '降低權重' END AS signal
FROM unnest(ARRAY['1216','1402','2002']) AS s(stk_code)
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 cross-source — 財務分析頁的 2025 年 EPS = 季報四季 EPS 加總（誤差 0.01 元）
兩個 MOPS 頁面、兩個 adapter（`app/mops_financial_analysis.py` vs `app/mops_quarterly_financials.py`），季報這邊是損益表口徑（歸屬母公司）。Q052 C2 對全表做過同樣的比對（清空前 84 組 0 違規），本題專挑非控制權益大的公司。
```sql
WITH q AS (
  SELECT stk_code, sum(eps) AS eps4, count(*) AS n
  FROM (SELECT DISTINCT stk_code, fiscal_year, quarter, eps FROM pop.mops_quarterly_financials
        WHERE stk_code IN ('1216','1402','2002') AND fiscal_year = 2025 AND eps IS NOT NULL) d
  GROUP BY 1
)
SELECT f.stk_code, f.eps AS t51sb02_eps, q.eps4 AS quarterly_sum
FROM pop.financial_analysis f JOIN q ON q.stk_code = f.stk_code
WHERE f.year = 2025 AND q.n = 4 AND abs(f.eps - q.eps4) > 0.01
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.financial_analysis f
WHERE f.stk_code IN ('1216','1402','2002') AND f.year = 2025 AND f.eps IS NOT NULL
  AND (SELECT count(DISTINCT quarter) FROM pop.mops_quarterly_financials m
       WHERE m.stk_code = f.stk_code AND m.fiscal_year = 2025 AND m.eps IS NOT NULL) = 4
```

### C2 consistency — 財務分析頁的純益率 = 季報純益率以營收加權（誤差 0.2 個百分點）
Q076 C2、Q084 C2 同一寫法。
```sql
WITH q AS (
  SELECT stk_code, sum(revenue_millions * net_margin_pct) / sum(revenue_millions) AS nm_weighted, count(*) AS n
  FROM (SELECT DISTINCT stk_code, fiscal_year, quarter, revenue_millions, net_margin_pct FROM pop.mops_quarterly_financials
        WHERE stk_code IN ('1216','1402','2002') AND fiscal_year = 2025
          AND revenue_millions IS NOT NULL AND net_margin_pct IS NOT NULL) d
  GROUP BY stk_code
)
SELECT f.stk_code, f.net_profit_margin, round(q.nm_weighted, 2) AS quarterly_weighted
FROM pop.financial_analysis f JOIN q ON q.stk_code = f.stk_code
WHERE f.year = 2025 AND q.n = 4 AND f.net_profit_margin IS NOT NULL
  AND abs(f.net_profit_margin - q.nm_weighted) > 0.2
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.financial_analysis f
WHERE f.stk_code IN ('1216','1402','2002') AND f.year = 2025 AND f.net_profit_margin IS NOT NULL
  AND (SELECT count(DISTINCT quarter) FROM pop.mops_quarterly_financials m
       WHERE m.stk_code = f.stk_code AND m.fiscal_year = 2025 AND m.revenue_millions IS NOT NULL AND m.net_margin_pct IS NOT NULL) = 4
```

### C3 completeness — 三檔 2025 年財務分析有 EPS 與純益率、季報四季都有 EPS（期待集合 LEFT JOIN）
```sql
SELECT s.stk_code, f.eps, f.net_profit_margin,
       (SELECT count(DISTINCT quarter) FROM pop.mops_quarterly_financials m
        WHERE m.stk_code = s.stk_code AND m.fiscal_year = 2025 AND m.eps IS NOT NULL) AS n_quarters
FROM unnest(ARRAY['1216','1402','2002']) AS s(stk_code)
LEFT JOIN pop.financial_analysis f ON f.stk_code = s.stk_code AND f.year = 2025
WHERE f.eps IS NULL OR f.net_profit_margin IS NULL
   OR (SELECT count(DISTINCT quarter) FROM pop.mops_quarterly_financials m
       WHERE m.stk_code = s.stk_code AND m.fiscal_year = 2025 AND m.eps IS NOT NULL) <> 4
```

### C4 point-in-time — 財務分析列的可用日 = 2026-03-31、季報 Q4 的可用日 = 2026-03-31，都不晚於決策時點（三檔）
```sql
SELECT 'analysis' AS src, s.stk_code, f.available_date FROM unnest(ARRAY['1216','1402','2002']) AS s(stk_code)
LEFT JOIN pop.financial_analysis f ON f.stk_code = s.stk_code AND f.year = 2025
WHERE f.available_date IS DISTINCT FROM DATE '2026-03-31'
UNION ALL
SELECT 'quarterly_q4', stk_code, available_date FROM pop.mops_quarterly_financials
WHERE stk_code IN ('1216','1402','2002') AND fiscal_year = 2025 AND quarter = 4
  AND (available_date IS DISTINCT FROM DATE '2026-03-31' OR available_date > DATE '2026-12-05')
```

## 已知限制
- 沒有管線外的 golden（本題是 I041 的範圍掃描，比的是 MOPS 兩個頁面）；三家公司的公告 EPS 若需要，另出題。
- 「非控制權益大」是依集團結構挑的，沒有量化（DB 沒有非控制權益欄位）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；沒有 WARN §5.2；還沒爬，C1、C2 INCONCLUSIVE、C3、C4 FAIL（期待集合）；決策原本比 2024／2025 全年（crawl 沒補 2024，一定是資料不足），改成 2025 下半年對上半年；dry-run 3＋12 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q087.md) | 第一次執行；三檔 EPS、純益率兩頁一致（2002 純益率差 0.15，門檻 0.2）→ I041 不是非控制權益的系統性口徑，只剩 5347 一家；1402 維持持有，1216、2002 降低權重 |
| 2026-12-07 | PASS（4／4） | [run](../runs/2026-12-07_Q087_r106.md) | 第 106 輪修復同步 I041＋I046：斷言不改（刻意比自填值，I041 範圍掃描）；自填欄修復前後不變 |
| 2026-12-21 | PASS 4／4 | [r142](../runs/2026-12-21_Q087_r142.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 15 列 |
