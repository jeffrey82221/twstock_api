---
id: Q052
title: 2330、2317、2454、2882、1101 的 2025 年 ROE 是否比 2024 年高且超過 15%？年度財務比率每年只有一列、年度 EPS 和四季加總對得起來、比率在合理範圍嗎？
strategy: quality            # §5.1 體質
status: passing
stocks: ["2330", "2317", "2454", "2882", "1101"]
window: {since: 2023, until: 2025}
pop_tables: [financial_analysis, mops_quarterly_financials]
crawl:                       # 出題時（2026-11-29）5 檔 2023–2025 年都已爬（Q003、Q012、Q019）；2026-12-21 依 §10.7 第 6 條改成自足（清空前假設資料已在庫）
  - seed: financial_analysis_year_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["year"]
    since: 2023
    budget: 15               # MOPS；2023～2025
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2330", "2317", "2454", "2882", "1101"]}
    order_by: ["quarter_end"]
    since: 2023-01-01
    budget: 60               # MOPS；2023Q1～2025Q4（四季 EPS 合計）
issues: []
last_run: 2026-12-02
---

## 決策情境
2025 年 ROE > 15% 且比 2024 年高 → 「體質強化」，長期持有清單加分；ROE ≤ 15% 或下滑 → 不加分。2882 是金控（負債比 93%，ROE 與一般產業不可比），1101 2025 年虧損（ROE −3.95%），都是邊界案例。

## 決策 SQL
決策用查核財報重算的 `_audited` 欄（I041、I046 方案 A，2026-12-07 第 106 輪修復同步改；README §7.4「資料要盡量真實」）；自填值只作對照。
```sql
SELECT c.stk_code, p.roe_audited AS roe_2024, c.roe_audited AS roe_2025, round(c.roe_audited - p.roe_audited, 2) AS change_pt,
       CASE WHEN c.roe_audited > 15 AND c.roe_audited > p.roe_audited THEN '體質強化' ELSE '不加分' END AS signal
FROM pop.financial_analysis c
JOIN pop.financial_analysis p ON p.stk_code = c.stk_code AND p.year = 2024
WHERE c.stk_code IN ('2330','2317','2454','2882','1101') AND c.year = 2025
  AND c.available_date <= (now() AT TIME ZONE 'Asia/Taipei')::date   -- PIT（README §13.3，I032）：2025 年度在 2026-03-31 才公開
ORDER BY c.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 uniqueness — 每家公司每個年度只有一列（全表）
過去唯一性只靠 §7.5 剖析；決策用前後年度相減，重複會讓 JOIN 多出列。出題時全表 300 列、300 個 (代號, 年度)。
```sql
SELECT stk_code, year, count(*) AS n
FROM pop.financial_analysis
GROUP BY stk_code, year HAVING count(*) > 1
```

### C2 cross-source — 年度查核 EPS（`eps_audited`，年報損益表 Q4 累計）= 四季單季 EPS 加總（綜合損益表 t163sb04）（全表，誤差 0.03 元：四季各自四捨五入）
第 106 輪（I041、I046 修復同步）起比 `eps_audited`：自填 `eps` 和財報不同是上游現實（5347 填稀釋 EPS），列在 `audited_mismatch_fields`，不算 FAIL（README §7.4）。現在兩邊都來自 t163sb04，本斷言驗的是季報路徑把年初至今換算成單季（I001）有沒有出錯；不同 adapter（`app/mops_annual_statements.py` vs `app/mops_quarterly_financials.py`）。範圍比 [Q003](Q003-quality-roe-debt.md) C4 大（全表 25 檔）。出題時 84 組可比對、最大差 0.01。
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps FROM pop.mops_quarterly_financials WHERE eps IS NOT NULL
), s AS (
  SELECT stk_code, fiscal_year, sum(eps) AS eps_4q FROM q GROUP BY 1, 2 HAVING count(*) = 4
)
SELECT f.stk_code, f.year, f.eps_audited AS annual_eps, f.eps AS filed_eps, s.eps_4q
FROM pop.financial_analysis f JOIN s ON s.stk_code = f.stk_code AND s.fiscal_year = f.year
WHERE f.eps_audited IS NOT NULL AND abs(f.eps_audited - s.eps_4q) > 0.03
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps FROM pop.mops_quarterly_financials WHERE eps IS NOT NULL
), s AS (
  SELECT stk_code, fiscal_year FROM q GROUP BY 1, 2 HAVING count(*) = 4
)
SELECT count(*) FROM pop.financial_analysis f JOIN s ON s.stk_code = f.stk_code AND s.fiscal_year = f.year WHERE f.eps_audited IS NOT NULL
```

### C3 validity — 比率在定義範圍內（全表）：負債比 0–100%、速動比率不大於流動比率、週轉率不為負、ROE ±200%、ROA ±100%
出題時全表 300 列、0 違規。速動資產是流動資產扣掉存貨與預付，速動比率大於流動比率代表欄位錯位。
```sql
SELECT stk_code, year, debt_ratio, current_ratio, quick_ratio, roe, roa, ar_turnover, inventory_turnover, fixed_asset_turnover, total_asset_turnover
FROM pop.financial_analysis
WHERE debt_ratio < 0 OR debt_ratio > 100
   OR current_ratio < 0 OR quick_ratio < 0 OR quick_ratio > current_ratio + 0.01
   OR roe < -200 OR roe > 200 OR roa < -100 OR roa > 100
   OR ar_turnover < 0 OR inventory_turnover < 0 OR fixed_asset_turnover < 0 OR total_asset_turnover < 0
```

### C4 completeness — 5 檔 2023–2025 年都有 ROE 與負債比
```sql
SELECT s.stk_code, y AS year
FROM unnest(ARRAY['2330','2317','2454','2882','1101']) AS s(stk_code) CROSS JOIN generate_series(2023, 2025) AS y
WHERE NOT EXISTS (SELECT 1 FROM pop.financial_analysis f WHERE f.stk_code = s.stk_code AND f.year = y
                  AND f.roe IS NOT NULL AND f.debt_ratio IS NOT NULL)
```

### C5 point-in-time — 全表：`available_date` 是年報期限（隔年 3/31），晚於會計年度結束
[I032](../issues/I032-pit-no-known-time-product-revenue-financial-analysis.md)：表裡原本只有 `year`，查詢端要自己知道「2025 年度要到 2026-03-31 才看得到」；改成欄位後由這條守住。
```sql
SELECT stk_code, year, available_date FROM pop.financial_analysis
WHERE available_date IS NULL OR available_date <> make_date(year + 1, 3, 31)
```

## 已知限制
- 沒有 `accuracy`：年度比率的 accuracy 由 [Q012](Q012-annual-eps-accuracy.md) C1（EPS）負責；ROE 沒有找公司公布值。
- 沒有寫「ROE ≥ ROA」：全表兩者都為正的 252 列有 8 列 ROE < ROA（台灣的 ROA 分子加回稅後利息，高負債公司可以反過來），不是錯值。
- C2 的兩邊在 Q4 有共用：Q4 單季 EPS 是全年累計減 Q1～Q3（[I001](../issues/I001-mops-quarterly-financials-ytd.md)），所以四季加總等於 t163sb04 的全年 EPS；比的是 t163sb04 與 t51sb02 兩份報表的全年 EPS。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-29 | PASS（d） | — | 出題試跑：C1–C4 0 違規，C2 可比對 84 組；只有 2330 體質強化（35.39%，2024 年 30.29%） |
| 2026-11-29 | PASS | [run](../runs/2026-11-29_Q052.md) | 4／4 PASS；2330 體質強化（ROE 抽查 35.4% 相符） |
| 2026-12-02 | passing（5／5） | [run](../runs/2026-12-02_Q052.md) | 指令 5 修 I032：新增 C5（available_date＝隔年 3/31）；決策加 available_date ≤ T |
| 2026-12-21 | PASS 5／5 | [r147](../runs/2026-12-21_Q052_r147.md) | §10.7 第 6 條：原本 `crawl: []`（清空前資料已在庫），第 146 輪寫成自足的 crawl 區塊後重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
