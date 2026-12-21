---
id: Q057
title: 2330、2317、2454、2882、1101 誰是「隱含 ROE ≥ 20% 且 PBR ≤ 10」的品質合理價？估值隱含的 ROE 合理、和財報 ROE 對得起來嗎？
strategy: valuation          # §5.1 估值
status: passing
stocks: ["2330", "2317", "2454", "2882", "1101"]
window: {since: 2022-05-01, until: 2026-11-30}
pop_tables: [company_valuation, financial_analysis]
crawl:                       # 出題時（2026-11-30）5 檔的估值與年度比率都已爬（Q001、Q016、Q041、Q052）；2026-12-21 依 §10.7 第 6 條改成自足（清空前假設資料已在庫）
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["valuation_date"]
    since: 2022-05-01
    budget: 275               # TWSE BWIBBU_d；2022-05 起每月 5 日
  - seed: financial_analysis_year_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["year"]
    since: 2021
    budget: 25               # MOPS
issues: []
last_run: 2026-11-30
---

## 決策情境
最新取樣日的隱含 ROE（PBR ÷ PER，即近四季 EPS ÷ 每股淨值）≥ 20% 且 PBR ≤ 10 → 「品質合理價」，列入觀察；隱含 ROE ≥ 20% 但 PBR > 10 → 「品質好但貴」；其餘不判斷。虧損（PER 為 NULL）排除。

邊界案例：2882 金控的 ROE 本來就低；1101 虧損 PER 為 NULL；2454 PBR 13 倍。

## 決策 SQL
```sql
SELECT stk_code, as_of, per, pbr, round(100 * pbr / per, 1) AS implied_roe,
       CASE WHEN per IS NULL THEN '排除（虧損）'
            WHEN 100 * pbr / per >= 20 AND pbr <= 10 THEN '品質合理價'
            WHEN 100 * pbr / per >= 20 THEN '品質好但貴'
            ELSE '不判斷' END AS signal
FROM pop.company_valuation
WHERE stk_code IN ('2330','2317','2454','2882','1101') AND as_of = DATE '2026-11-05'
ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 reasonableness — 隱含 ROE（100 × PBR ÷ PER）在 0–100% 之間（全表，PER、PBR 都為正的列）
門檻理由：PER、PBR 都為正時隱含 ROE 必為正；全表 1,634 列最大 52.6%。PER 與 PBR 欄位對調、或其中一個單位錯（例：百分比當倍數），隱含 ROE 會跳出這個範圍。
```sql
SELECT stk_code, as_of, per, pbr, round(100 * pbr / per, 2) AS implied_roe
FROM pop.company_valuation
WHERE per > 0 AND pbr > 0 AND (100 * pbr / per > 100 OR 100 * pbr / per < 0)
```

### C2 cross-source — 5–6 月取樣的隱含 ROE 與前一年度財報 ROE 相差不超過 25%（相對）或 3 個百分點（絕對）（5 檔，2022 年起）
兩個不同來源：TWSE BWIBBU（PER、PBR）vs MOPS 年報查核財報重算的 ROE（`roe_audited`，I046 方案 A 起；第 106 輪以前比 t51sb02 自填 `roe`）。5–6 月時 TWSE 的 EPS 基準已換成前一年度年報。門檻理由：隱含 ROE 用期末淨值、財報 ROE 用平均淨值，成長快的公司會差 10–15%（2330 2023：33.8% vs 39.76%）；ROE 很低時相對差會放大（1101 2025：3.8% vs 5.56%，相對 −32%、絕對 1.8 個百分點），所以另給 3 個百分點的絕對容許。出題時 14 組可比對、0 違規。
```sql
WITH v AS (
  SELECT stk_code, extract(year FROM as_of)::int AS y, avg(100 * pbr / per) AS implied_roe
  FROM pop.company_valuation
  WHERE stk_code IN ('2330','2317','2454','2882','1101') AND per > 0 AND pbr > 0
    AND extract(month FROM as_of) IN (5, 6) AND as_of >= DATE '2022-05-01'
  GROUP BY 1, 2
)
SELECT v.stk_code, v.y, round(v.implied_roe, 2) AS implied_roe, f.roe_audited AS report_roe_prev_year
FROM v JOIN pop.financial_analysis f ON f.stk_code = v.stk_code AND f.year = v.y - 1
WHERE f.roe_audited > 0 AND abs(v.implied_roe / f.roe_audited - 1) > 0.25 AND abs(v.implied_roe - f.roe_audited) > 3
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
WITH v AS (
  SELECT stk_code, extract(year FROM as_of)::int AS y FROM pop.company_valuation
  WHERE stk_code IN ('2330','2317','2454','2882','1101') AND per > 0 AND pbr > 0
    AND extract(month FROM as_of) IN (5, 6) AND as_of >= DATE '2022-05-01'
  GROUP BY 1, 2
)
SELECT count(*) FROM v JOIN pop.financial_analysis f ON f.stk_code = v.stk_code AND f.year = v.y - 1 WHERE f.roe_audited > 0
```

### C3 completeness — 5 檔在 2026-11-05 都有估值列，且 PBR 有值（PER 虧損時可為 NULL）
```sql
SELECT s.stk_code
FROM unnest(ARRAY['2330','2317','2454','2882','1101']) AS s(stk_code)
WHERE NOT EXISTS (SELECT 1 FROM pop.company_valuation v WHERE v.stk_code = s.stk_code AND v.as_of = DATE '2026-11-05' AND v.pbr IS NOT NULL)
```

### C4 freshness — 5 檔最新一筆估值是最近一個已過的 5 日（台北時間）
```sql
SELECT s.stk_code, max(v.as_of) AS latest_as_of,
       (date_trunc('month', (now() AT TIME ZONE 'Asia/Taipei')::date - 4) + INTERVAL '4 days')::date AS expected_as_of
FROM unnest(ARRAY['2330','2317','2454','2882','1101']) AS s(stk_code)
LEFT JOIN pop.company_valuation v ON v.stk_code = s.stk_code AND v.pbr IS NOT NULL
GROUP BY s.stk_code
HAVING max(v.as_of) IS DISTINCT FROM (date_trunc('month', (now() AT TIME ZONE 'Asia/Taipei')::date - 4) + INTERVAL '4 days')::date
```

## 已知限制
- 隱含 ROE 是 PER、PBR 兩個 TWSE 公布值相除，不是 adapter 的推導欄位（`eps_ttm`、`bvps` 才是），所以 C2 不是互推。
- 沒有寫「殖利率 × PER ≤ 300%」（配發率上限）：全表 18 列超過，虧損年仍配息時配發率可以很高。
- C4 在每月 1–4 日之間跑會要求上個月 5 日的資料，5 日後要先補爬當月才會通過。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-30 | PASS（d） | — | 出題試跑：C1–C4 0 違規，C2 可比對 14 組；2330 品質合理價（隱含 ROE 34.8%、PBR 9.03） |
| 2026-11-30 | PASS | [run](../runs/2026-11-30_Q057.md) | 4／4 PASS；2330 品質合理價、2454 品質好但貴 |
| 2026-12-21 | PASS 4／4 | [r147](../runs/2026-12-21_Q057_r147.md) | §10.7 第 6 條：原本 `crawl: []`（清空前資料已在庫），第 146 輪寫成自足的 crawl 區塊後重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 130 列 |
