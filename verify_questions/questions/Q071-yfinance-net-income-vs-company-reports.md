---
id: Q071
title: 2317、2454、6488 的 2026Q3 單季淨利比上一季成長超過 10% 嗎？yfinance 的單季淨利對得上公司公布的歸屬母公司淨利、營收 TTM 對得上 MOPS 四季合計嗎？
strategy: growth             # §5.1 成長
status: passing
stocks: ["2317", "2454", "6488"]
window: {since: 2025-10-01, until: 2026-11-14}
pop_tables: [financial_quarterly_yfinance, raw_quarterly_financials_yfinance, mops_quarterly_financials]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: financial_quarter_yfinance_list
    filters: {stk_code: ["2317", "2454", "6488"]}
    budget: 6                # 期限 2026-08-31、2026-11-14 × 3 檔
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2317", "2454", "6488"]}
    order_by: ["quarter_end"]
    since: 2025-10-01        # 2025Q4 ～ 2026Q3（C3 的 4 季）
    budget: 12
issues: [I059]
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-05。2026Q3 單季淨利（as_of 2026-11-14 那列的最新一季）比 2026Q2（as_of 2026-08-31 那列的最新一季）成長 > 10% → 列入獲利動能觀察；衰退 > 10% → 降低權重；其餘不動作。

邊界案例：
- 6488（環球晶，上櫃 `.TWO`）2026Q2 認列德國世創的評價利益，Q3 業外縮減，淨利大幅季減；as_of 2026-08-31 的淨利 **TTM** 是 NULL（Yahoo 窗口外，Q069 同），但**單季**淨利只要最新一季還在窗口內就有值（2026Q2 37.79 億），決策照常（第 64 輪執行時更正）。
- 公司公布的「稅後淨利」有兩種口徑：合併（含非控制權益）與歸屬母公司。yfinance 的 `Net Income` 是歸屬母公司（2454：合併 281.99 億、母公司 278.82 億，yfinance 27,882,349,000）。
- I039：EPS 全部 NULL，本題只用淨利與營收。

## 決策 SQL
```sql
WITH f AS (
  SELECT stk_code, as_of, latest_quarter_net_income AS ni FROM pop.financial_quarterly_yfinance
  WHERE stk_code IN ('2317','2454','6488') AND as_of IN (DATE '2026-08-31', DATE '2026-11-14')
)
SELECT b.stk_code, a.ni AS ni_2026q2, b.ni AS ni_2026q3, round(100.0 * (b.ni / a.ni - 1), 1) AS qoq_pct,
       CASE WHEN b.ni > 1.1 * a.ni THEN '列入獲利動能觀察' WHEN b.ni < 0.9 * a.ni THEN '降低權重' ELSE '不動作' END AS signal
FROM f b LEFT JOIN f a ON a.stk_code = b.stk_code AND a.as_of = DATE '2026-08-31'
WHERE b.as_of = DATE '2026-11-14'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 2026Q3 單季淨利 = 公司公布的歸屬母公司稅後淨利（誤差 0.005 億元，公布值捨入到 0.01 億）
golden 取自法說會新聞（2026-12-05 取得）：2317 775.24 億（優分析 uanalyze.com.tw/articles/3008659196、Sinotrade，11-12 公布）、2454 278.82 億（優分析 uanalyze.com.tw/articles/1867558064，歸屬母公司；合併 281.99 億）、6488 15.01 億（中時 wantrich.chinatimes.com/news/20261104900031-420101，歸屬母公司）。管線走 Yahoo，golden 走公司公告，彼此獨立（README §7.1 accuracy 第 2 類：財報）。抓得到 Yahoo 欄位錯置（合併 vs 母公司）、季別錯位、單位換算；抓不到公司事後重編。
```sql
WITH golden(stk_code, ni) AS (VALUES ('2317', 77524000000), ('2454', 27882000000), ('6488', 1501000000))
SELECT g.stk_code, f.latest_quarter_net_income, g.ni AS reported,
       r.financials->'net_income'->>'latest_quarter_date' AS latest_q
FROM golden g
LEFT JOIN pop.financial_quarterly_yfinance f ON f.stk_code = g.stk_code AND f.as_of = DATE '2026-11-14'
LEFT JOIN pop.raw_quarterly_financials_yfinance r ON r.stk_code = g.stk_code AND r.as_of = DATE '2026-11-14'
WHERE f.latest_quarter_net_income IS NULL
   OR abs(f.latest_quarter_net_income - g.ni) > 500000
   OR r.financials->'net_income'->>'latest_quarter_date' IS DISTINCT FROM '2026-09-30'
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.financial_quarterly_yfinance
WHERE stk_code IN ('2317','2454','6488') AND as_of = DATE '2026-11-14' AND latest_quarter_net_income IS NOT NULL
```

### C2 point-in-time — 每列的最新一季在 as_of 當天已過公告期限（季末 + 45 天，Q2 用 62 天、Q4 用 90 天；三檔）
yfinance 的列是「期限當天的快照」（I016 方案 A）；最新一季的期限晚於 as_of 代表拿到了 as_of 當時還沒公告的季度（前視）。本題補爬時已過期限三週，季度本身不會前視，但 Yahoo 若在期限後重編過，數字會是重編後的（已知限制）。
```sql
SELECT stk_code, as_of, financials->'net_income'->>'latest_quarter_date' AS latest_q
FROM pop.raw_quarterly_financials_yfinance
WHERE stk_code IN ('2317','2454','6488') AND financials->'net_income'->>'latest_quarter_date' IS NOT NULL
  AND (financials->'net_income'->>'latest_quarter_date')::date
      + CASE extract(month FROM (financials->'net_income'->>'latest_quarter_date')::date)
          WHEN 6 THEN 62 WHEN 12 THEN 90 ELSE 45 END > as_of
```

### C3 cross-source — yfinance 營收 TTM（as_of 2026-11-14）= MOPS 2025Q4 ～ 2026Q3 四季營收合計，誤差 1%
兩邊不同上游（Yahoo vs MOPS t163sb06）、不同 adapter（`app/yfinance_source.py` vs `app/mops_quarterly_financials.py`）。門檻 1%：MOPS 是百萬元捨入、Yahoo 是千元。
```sql
WITH m AS (
  SELECT stk_code, sum(revenue_millions) * 1e6 AS rev4, count(*) AS n
  FROM (SELECT DISTINCT stk_code, fiscal_year, quarter, revenue_millions FROM pop.mops_quarterly_financials
        WHERE stk_code IN ('2317','2454','6488') AND fiscal_year * 4 + quarter BETWEEN 2025 * 4 + 4 AND 2026 * 4 + 3
          AND revenue_millions IS NOT NULL) q
  GROUP BY stk_code
)
SELECT f.stk_code, f.revenue_ttm, m.rev4, m.n
FROM pop.financial_quarterly_yfinance f JOIN m ON m.stk_code = f.stk_code
WHERE f.as_of = DATE '2026-11-14' AND m.n = 4 AND f.revenue_ttm IS NOT NULL
  AND abs(f.revenue_ttm - m.rev4) > 0.01 * m.rev4
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.financial_quarterly_yfinance f
WHERE f.stk_code IN ('2317','2454','6488') AND f.as_of = DATE '2026-11-14' AND f.revenue_ttm IS NOT NULL
  AND (SELECT count(DISTINCT (fiscal_year, quarter)) FROM pop.mops_quarterly_financials m
       WHERE m.stk_code = f.stk_code AND m.fiscal_year * 4 + m.quarter BETWEEN 2025 * 4 + 4 AND 2026 * 4 + 3
         AND m.revenue_millions IS NOT NULL) = 4
```

## 已知限制
- golden 是媒體轉載的法說會數字（捨入到 0.01 億），不是 MOPS 綜合損益表原檔；三家都有兩家以上媒體一致。
- 只驗 2026Q3 一季；2026Q2（as_of 08-31）沒有 golden。
- 補爬晚於期限：Yahoo 期限後若重編，C1 對得上公布值但不是期限當天的快照（I016 已知限制）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；資料還沒爬，C1、C3 可比對 0（INCONCLUSIVE），C2 0 違規 |
| 2026-12-05 | PASS 3／3 | [run](../runs/2026-12-05_Q071.md) | 第一次執行；C1 3／3 在 0.004 億內；2317、2454 列入獲利動能觀察，6488 −60.3% 降低權重 |
| 2026-12-21 | PASS 2／3（C3 INCONCLUSIVE） | [r144](../runs/2026-12-21_Q071_r144.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 2 列 |
| 2026-12-21 | PASS 3／3 | [r145](../runs/2026-12-21_Q071_r145.md) | 修復同步（§11.0 第 6 條）：I059 修後（`3c27fb7`）重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
