---
id: Q076
title: 2330、2412、2603 的 2025 年 ROE > 15% 且負債比 < 50% 嗎？年度財務分析的 EPS 對得上公司公布值、純益率和四季季報加權一致、可用日是年報期限嗎？
strategy: quality            # §5.1 體質
status: passing
stocks: ["2330", "2412", "2603"]
window: {since: 2025-01-01, until: 2025-12-31}
pop_tables: [financial_analysis, mops_quarterly_financials]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: financial_analysis_year_list
    filters: {stk_code: ["2330", "2412", "2603"], year: [2025]}
    budget: 3                # MOPS t51sb02，3 檔 × 2025
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2330", "2412", "2603"]}
    order_by: ["quarter_end"]
    since: 2025-03-31        # 2025Q1 ～ Q4（C2 的 4 季）
    until: 2025-12-31
    budget: 12               # MOPS t163sb06，3 檔 × 4 季（MOPS 合計 15 ≤ 18）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-05（只用 `available_date ≤ T` 的年度，§13.3 第 1 條）。2025 年 ROE > 15% 且負債比 < 50% → 列入品質名單；否則不動作。

邊界案例：
- 2603（長榮）2025 年運價回落，淨利年減約 51%；2412（中華電信）是高股利、低成長的電信股。兩檔的 ROE 預期都在 15% 附近以下，是門檻的反例。
- 年報期限是隔年 3/31（`custom.annual_report_available_date`）；`financial_analysis_year_list` 的年度上限是「今天往前 4 個月的年份 − 1」，2026-12 時是 2025。
- 公司公布的 EPS 是歸屬母公司、加權平均股數；t51sb02 財務分析的 EPS 同一口徑（Q012 C1 已對 2330、2317、2454 驗過，本題補 2412、2603 兩家沒驗過的公司）。

## 決策 SQL
決策用查核財報重算的 `_audited` 欄（I041、I046 方案 A，2026-12-07 第 106 輪修復同步改；README §7.4「資料要盡量真實」）；自填值只作對照。
```sql
SELECT stk_code, year, roe_audited, debt_ratio_audited, net_profit_margin_audited, eps_audited,
       CASE WHEN roe_audited > 15 AND debt_ratio_audited < 50 THEN '列入品質名單' ELSE '不動作' END AS signal
FROM pop.financial_analysis
WHERE stk_code IN ('2330','2412','2603') AND year = 2025 AND available_date <= DATE '2026-12-05'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 2412、2603 的 2025 年查核 EPS（`eps_audited`）= 公司公布值（誤差 0.005 元）
2330 不放：法說會的 66.25 是稀釋 EPS，t51sb02 是基本 EPS 66.26（README §7.2「定義相同」，Q012 C1 已用基本 EPS 驗 2330）。golden（2026-12-05 取得，董事會通過的財報，新聞報的是基本 EPS）：2412 4.99（中華電信 2025 年財報，鉅亨 news.cnyes.com/news/id/6308119、優分析 uanalyze.com.tw/index.php/articles/6258845041）、2603 31.68（長榮董事會通過的 2025 年財報，中時 wantrich.chinatimes.com/news/20260312900749-420101）。管線走 MOPS t51sb02（`app/` 財務分析 adapter），golden 走公司公告（新聞轉載），README §7.1 accuracy 第 2 類。抓得到欄位錯位（EPS 和其他比率對調）、年度錯位（民國／西元）、單位；抓不到公司事後重編。
```sql
WITH golden(stk_code, eps) AS (VALUES ('2412', 4.99), ('2603', 31.68))
SELECT g.stk_code, f.eps_audited AS db_eps, g.eps AS reported
FROM golden g LEFT JOIN pop.financial_analysis f ON f.stk_code = g.stk_code AND f.year = 2025
WHERE f.eps_audited IS NULL OR abs(f.eps_audited - g.eps) > 0.005
```
可比對列數（預期 2）：
```sql
SELECT count(*) FROM pop.financial_analysis WHERE stk_code IN ('2412','2603') AND year = 2025 AND eps_audited IS NOT NULL
```

### C2 consistency — 年度查核純益率（`net_profit_margin_audited`，t163sb04）= 四季季報純益率以營收加權（t163sb06），誤差 0.2 個百分點
兩邊不同 MOPS 頁面、不同 adapter（年度財務分析 vs `app/mops_quarterly_financials.py`）。純益率 = 稅後淨利（含非控制權益）／營收，兩頁同一口徑；季報三率捨入到 0.01%、營收到百萬元，加權後誤差 < 0.05pp，門檻放到 0.2pp 容納 Q4 由全年減前三季推得的捨入。只比四季都在的公司。
```sql
WITH q AS (
  SELECT stk_code, sum(revenue_millions * net_margin_pct) / sum(revenue_millions) AS nm_weighted, count(*) AS n
  FROM (SELECT DISTINCT stk_code, fiscal_year, quarter, revenue_millions, net_margin_pct FROM pop.mops_quarterly_financials
        WHERE stk_code IN ('2330','2412','2603') AND fiscal_year = 2025
          AND revenue_millions IS NOT NULL AND net_margin_pct IS NOT NULL) d
  GROUP BY stk_code
)
SELECT f.stk_code, f.net_profit_margin_audited, round(q.nm_weighted, 2) AS quarterly_weighted
FROM pop.financial_analysis f JOIN q ON q.stk_code = f.stk_code
WHERE f.year = 2025 AND q.n = 4 AND f.net_profit_margin_audited IS NOT NULL
  AND abs(f.net_profit_margin_audited - q.nm_weighted) > 0.2
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.financial_analysis f
WHERE f.stk_code IN ('2330','2412','2603') AND f.year = 2025 AND f.net_profit_margin_audited IS NOT NULL
  AND (SELECT count(DISTINCT quarter) FROM pop.mops_quarterly_financials m
       WHERE m.stk_code = f.stk_code AND m.fiscal_year = 2025 AND m.revenue_millions IS NOT NULL AND m.net_margin_pct IS NOT NULL) = 4
```

### C3 point-in-time — 可用日 = 隔年 3/31（年報期限），且早於決策時點（三檔 2025）
可用日放早（例如用年度最後一天）會讓 1–3 月的回測提早用到還沒公告的年報。
```sql
SELECT stk_code, year, available_date FROM pop.financial_analysis
WHERE stk_code IN ('2330','2412','2603') AND year = 2025
  AND (available_date IS DISTINCT FROM make_date(year + 1, 3, 31) OR available_date > DATE '2026-12-05')
```

### C4 completeness — 三檔 2025 年都有 ROE、負債比、純益率、EPS（期待集合 LEFT JOIN，沒爬也會 FAIL）
```sql
SELECT s.stk_code, f.roe, f.debt_ratio, f.net_profit_margin, f.eps
FROM unnest(ARRAY['2330','2412','2603']) AS s(stk_code)
LEFT JOIN pop.financial_analysis f ON f.stk_code = s.stk_code AND f.year = 2025
WHERE f.roe IS NULL OR f.debt_ratio IS NULL OR f.net_profit_margin IS NULL OR f.eps IS NULL
```

## 已知限制
- golden 只有 2412、2603 的 EPS（2330 的公開數字是稀釋 EPS，見 C1）。ROE：第一次執行時 2330 的 35.39% 和台積電法說會的 35.4% 一致（出題時看到的 35.06% 是第三方網站自己算的），可以補進 golden，但公布值只到 0.1%；負債比只找到個體報表的數字（25.5%），財務分析頁是合併，不能比；年報 PDF 的財務分析表本機沒有 PDF 文字工具可讀（2026-12-05 試過）。
- 2412 的 4.99 來自 2 月的財報新聞（董事會通過），若會計師查核後有調整，C1 會 FAIL，要先查證再判斷。
- C2 只驗純益率；毛利率、營業利益率財務分析頁沒有。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；資料還沒爬，C1、C2 可比對 0（INCONCLUSIVE）、C4 FAIL（還沒爬），C3 0 違規；出題時 C1 原本含 2330 法說會 66.25（稀釋 EPS），對照 README §7.2 後拿掉 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q076.md) | 第一次執行；C2 三檔差 ≤ 0.002pp；2330 列入品質名單（ROE 35.39 抽查對法說會 35.4% 一致），2412、2603 ROE < 15% 不動作 |
| 2026-12-07 | PASS（4／4，唯讀） | — | 第 106 輪 I041＋I046 修復同步：決策 SQL、C1（`eps_audited`）、C2（`net_profit_margin_audited`）改用查核欄，唯讀重跑 4／4；2330 列入品質名單（查核 ROE 35.06、負債比 31.16） |
| 2026-12-21 | PASS 4／4 | [r143](../runs/2026-12-21_Q076_r143.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 6 列 |
