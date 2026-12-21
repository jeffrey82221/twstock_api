---
id: Q050
title: 2330、2454、2317、1101 最新一季毛利率是否高於近 8 季平均？季報的三率和公司公布的一樣、季營收與 EPS 的變動合理嗎？
strategy: quality            # §5.1 體質
status: passing
stocks: ["2330", "2454", "2317", "1101"]
window: {since: 2024-10-01, until: 2026-09-30}
pop_tables: [mops_quarterly_financials]
crawl:                       # 出題時（2026-11-29）4 檔 2024Q4–2026Q3 共 32 季都已爬（Q002、Q012、Q034、Q037、Q039）；2026-12-21 依 §10.7 第 6 條改成自足（清空前假設資料已在庫）
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2330", "2454", "2317", "1101"]}
    order_by: ["quarter_end"]
    since: 2024-10-01
    budget: 32               # MOPS；2024Q4 起
issues: []
last_run: 2026-11-29
---

## 決策情境
2026Q3 毛利率比 2024Q4–2026Q3 的 8 季平均高 1 個百分點以上 → 「獲利能力改善」，列入觀察；低 1 個百分點以上 → 「獲利能力轉弱」；其餘不判斷。C1 FAIL 時結論不可信。

邊界案例：2882 等金融股沒有毛利率（[I009](../issues/I009-mops-quarterly-financial-companies.md)，營益分析表不含金融業），不在本題；1101 2025Q2 的 EPS 0.00 但稅後純益率 2.06%（少數股權與累計相減，見 C3 門檻）。

## 決策 SQL
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, gross_margin_pct AS gm
  FROM pop.mops_quarterly_financials
  WHERE stk_code IN ('2330','2454','2317','1101') AND (fiscal_year, quarter) BETWEEN (2024, 4) AND (2026, 3)
)
SELECT stk_code, count(gm) AS n_quarters, round(avg(gm), 2) AS avg_8q,
       max(gm) FILTER (WHERE fiscal_year = 2026 AND quarter = 3) AS gm_2026q3,
       CASE WHEN max(gm) FILTER (WHERE fiscal_year = 2026 AND quarter = 3) >= avg(gm) + 1 THEN '改善'
            WHEN max(gm) FILTER (WHERE fiscal_year = 2026 AND quarter = 3) <= avg(gm) - 1 THEN '轉弱'
            ELSE '不判斷' END AS signal
FROM q GROUP BY stk_code ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 單季毛利率、營業利益率、稅後純益率 = 公司公布值（公布到 0.1 個百分點，容許 0.05）
管線的三率來自 MOPS 營益分析（t163sb06，`app/mops_quarterly_financials.py`），Q2–Q4 由累計值換算成單季（[I001](../issues/I001-mops-quarterly-financials-ytd.md)）；golden 是公司新聞稿與法說會，不經過 MOPS。過去 accuracy 只驗過季營收與 EPS（[Q012](Q012-annual-eps-accuracy.md)、[Q034](Q034-tsmc-quarterly-accuracy.md)、[Q037](Q037-foxconn-ytd-eps-accuracy.md)、[Q039](Q039-mediatek-q3-accuracy.md)），這是第一次驗三率。
```sql
WITH golden(stk_code, fiscal_year, quarter, metric, value) AS (VALUES
  ('2330', 2025, 4, 'gm', 62.3), ('2330', 2025, 4, 'om', 54.0), ('2330', 2025, 4, 'nm', 48.3),   -- 出處：台積電 2025Q4 財報新聞稿 pr.tsmc.com/chinese/news/3281（經濟日報 money.udn.com/money/amp/story/5607/9267211 同），取得於 2026-11-29
  ('2330', 2026, 3, 'gm', 66.4), ('2330', 2026, 3, 'om', 58.7), ('2330', 2026, 3, 'nm', 51.1),   -- 出處：台積電 2026Q3 財報新聞稿 pr.tsmc.com/chinese/news/3346，取得於 2026-11-29
  ('2454', 2026, 3, 'gm', 46.3)                                                                    -- 出處：科技新報 finance.technews.tw/2026/10/30/mediateks-third-quarter-eps-reached-nt17-5-with-a-gross-margin-of-46-3/（Q039 同一篇），取得於 2026-11-29
), m AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, gross_margin_pct AS gm, operating_margin_pct AS om, net_margin_pct AS nm
  FROM pop.mops_quarterly_financials WHERE stk_code IN ('2330','2454')
), d AS (
  SELECT g.*, CASE g.metric WHEN 'gm' THEN m.gm WHEN 'om' THEN m.om ELSE m.nm END AS db
  FROM golden g LEFT JOIN m USING (stk_code, fiscal_year, quarter)
)
SELECT stk_code, fiscal_year, quarter, metric, value AS golden, db FROM d
WHERE db IS NULL OR abs(db - value) > 0.05
```
可比對列數（預期 7）：
```sql
SELECT count(*) FROM (VALUES ('2330', 2025, 4, 'gm'), ('2330', 2025, 4, 'om'), ('2330', 2025, 4, 'nm'),
                             ('2330', 2026, 3, 'gm'), ('2330', 2026, 3, 'om'), ('2330', 2026, 3, 'nm'), ('2454', 2026, 3, 'gm')) g(stk_code, fiscal_year, quarter, metric)
JOIN (SELECT DISTINCT stk_code, fiscal_year, quarter, gross_margin_pct, operating_margin_pct, net_margin_pct FROM pop.mops_quarterly_financials) m
  USING (stk_code, fiscal_year, quarter)
WHERE CASE g.metric WHEN 'gm' THEN m.gross_margin_pct WHEN 'om' THEN m.operating_margin_pct ELSE m.net_margin_pct END IS NOT NULL
```

### C2 reasonableness — 相鄰兩季的單季營收比值在 0.5–2 倍之間（全表）
門檻理由：全表 357 組相鄰季度 0 組超出。累計值換算單季（[I001](../issues/I001-mops-quarterly-financials-ytd.md)）若用錯基期（例：Q4 = 全年 − Q1 而不是 − Q1～Q3），單季營收會跳成兩三倍。
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, revenue_millions AS r FROM pop.mops_quarterly_financials WHERE fiscal_year IS NOT NULL
), l AS (
  SELECT *, lag(r) OVER w AS prev_r, lag(fiscal_year * 4 + quarter) OVER w AS prev_k
  FROM q WINDOW w AS (PARTITION BY stk_code ORDER BY fiscal_year, quarter)
)
SELECT stk_code, fiscal_year, quarter, prev_r, r, round(r / prev_r, 2) AS ratio FROM l
WHERE prev_k = fiscal_year * 4 + quarter - 1 AND prev_r > 0 AND (r / prev_r > 2 OR r / prev_r < 0.5)
```

### C3 internal — 單季 EPS（綜合損益表 t163sb04）與稅後純益率（營益分析 t163sb06）同號（全表；|EPS| ≥ 0.05 且 |純益率| ≥ 1 才比）
兩個不同的 MOPS 報表。門檻理由：純益率含少數股權、EPS 只算母公司，而且 Q2–Q4 的單季 EPS 是累計相減（[I001](../issues/I001-mops-quarterly-financials-ytd.md)），兩者接近 0 時可以異號（全表 7 列，例：1201 2016Q3 EPS −0.03、純益率 0.66%；1101 2025Q2 EPS 0.00、純益率 2.06%），超過門檻的 0 列。
```sql
SELECT DISTINCT stk_code, fiscal_year, quarter, eps, net_margin_pct
FROM pop.mops_quarterly_financials
WHERE eps IS NOT NULL AND net_margin_pct IS NOT NULL
  AND sign(eps) <> sign(net_margin_pct) AND abs(eps) >= 0.05 AND abs(net_margin_pct) >= 1
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM (SELECT DISTINCT stk_code, fiscal_year, quarter FROM pop.mops_quarterly_financials
                      WHERE eps IS NOT NULL AND net_margin_pct IS NOT NULL AND abs(eps) >= 0.05 AND abs(net_margin_pct) >= 1) x
```

### C4 completeness — 4 檔 2024Q4–2026Q3 每季都有毛利率
```sql
SELECT s.stk_code, k.y, k.q
FROM unnest(ARRAY['2330','2454','2317','1101']) AS s(stk_code)
CROSS JOIN (VALUES (2024, 4), (2025, 1), (2025, 2), (2025, 3), (2025, 4), (2026, 1), (2026, 2), (2026, 3)) AS k(y, q)
WHERE NOT EXISTS (SELECT 1 FROM pop.mops_quarterly_financials m
                  WHERE m.stk_code = s.stk_code AND m.fiscal_year = k.y AND m.quarter = k.q AND m.gross_margin_pct IS NOT NULL)
```

## 已知限制
- 營業利益率可以高於毛利率、稅後純益率可以超過 100%：IFRS 下處分利益可列在營業利益內，投資利益也很大（1103 嘉泥 2020Q4 營益率 228%、2019Q2 純益率 146%），所以沒有寫「營益率 ≤ 毛利率」的合理性規則。
- golden 只有 7 個值（2 家公司、2 季）；2317、1101 的三率沒有找公司公布值。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1 7／7 相符，C2–C4 0 違規；2330 毛利率 66.4% 比 8 季平均 62.32% 高 → 改善 |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q050.md) | 4／4 PASS；2330 毛利率改善 → 列入觀察 |
| 2026-12-21 | PASS 4／4 | [r146](../runs/2026-12-21_Q050_r146.md) | §10.7 第 6 條：原本 `crawl: []`（清空前資料已在庫），本輪寫成自足的 crawl 區塊後重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
