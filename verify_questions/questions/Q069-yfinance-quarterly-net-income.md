---
id: Q069
title: 2330、2454、6488 最近兩個季報期限的淨利 TTM 是否成長、營業利益率是否改善？yfinance 季財報的 EPS 有值、最新一季是期限要的那一季、位數與範圍合理嗎？
strategy: growth             # §5.1 成長
status: failing
stocks: ["2330", "2454", "6488"]
window: {since: 2026-08-31, until: 2026-11-14}
pop_tables: [financial_quarterly_yfinance, raw_quarterly_financials_yfinance, financial_yearly_yfinance, mops_quarterly_financials]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: financial_quarter_yfinance_list
    filters: {stk_code: ["2330", "2454", "6488"]}
    budget: 6                # 期限 2026-08-31、2026-11-14 × 3 檔（Yahoo 寬鬆）
  - seed: financial_year_yfinance_list
    filters: {stk_code: ["2330", "2454", "6488"]}
    budget: 3                # 期限 2026-03-31；已在 Yahoo 窗口外（I016），只驗唯一性與有效性
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-12-05。比較 as_of 2026-11-14（TTM 到 2026Q3）與 2026-08-31（TTM 到 2026Q2）：淨利 TTM 成長 **且** 營業利益率上升 → 列入成長觀察；淨利 TTM 下降 → 降低權重；其餘不動作。

邊界案例：
- 6488（環球晶）是上櫃（`.TWO`）。出題時直接打 API：as_of 2026-08-31 整包 NULL（Yahoo 窗口還沒有／已滾出要的季），決策會是 NULL → 不動作。
- 每列是「期限當天」的 PIT 快照（I016 方案 A）：期限一過就爬，之後凍結也沒關係；本題補爬時已是 12-05，as_of 08-31 要的 2025Q3 還在 Yahoo 窗口內（2330 窗口到 2025-06-30）。
- I039：Yahoo 拿掉了台股的 EPS 列，`eps_ttm`、`latest_quarter_eps`、`latest_quarter_date` 都是 NULL；決策只用淨利與營業利益率。

## 決策 SQL
```sql
WITH f AS (
  SELECT stk_code, as_of, net_income_ttm, operating_margin_pct FROM pop.financial_quarterly_yfinance
  WHERE stk_code IN ('2330','2454','6488') AND as_of IN (DATE '2026-08-31', DATE '2026-11-14')
)
SELECT b.stk_code, a.net_income_ttm AS ni_ttm_0831, b.net_income_ttm AS ni_ttm_1114,
       round(a.operating_margin_pct, 2) AS opm_0831, round(b.operating_margin_pct, 2) AS opm_1114,
       CASE WHEN b.net_income_ttm > a.net_income_ttm AND b.operating_margin_pct > a.operating_margin_pct THEN '列入成長觀察'
            WHEN b.net_income_ttm < a.net_income_ttm THEN '降低權重'
            ELSE '不動作' END AS signal
FROM f b LEFT JOIN f a ON a.stk_code = b.stk_code AND a.as_of = DATE '2026-08-31'
WHERE b.as_of = DATE '2026-11-14'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 三檔兩個期限，最新一季 EPS 有值（淨利有值的列）
淨利 TTM 有值代表 4 季都在 Yahoo 窗口內，這時最新一季 EPS 應該也有（I016 修好時 1,540 列中 1,536 列有）。出題時全部 NULL（I039）。
```sql
SELECT stk_code, as_of, net_income_ttm, latest_quarter_eps, raw.financials->>'reason' AS reason
FROM pop.financial_quarterly_yfinance f
JOIN pop.raw_quarterly_financials_yfinance raw USING (stk_code, as_of)
WHERE f.stk_code IN ('2330','2454','6488') AND f.net_income_ttm IS NOT NULL AND f.latest_quarter_eps IS NULL
```
可比對列數（淨利 TTM 有值的列，必須 > 0）：
```sql
SELECT count(*) FROM pop.financial_quarterly_yfinance WHERE stk_code IN ('2330','2454','6488') AND net_income_ttm IS NOT NULL
```

### C2 freshness — 淨利的最新一季 = 該期限應有的那一季（`expected_quarter`），淨利 TTM 有值的列（三檔）
期限 11-14 → 2026-09-30；08-31 → 2026-06-30。Yahoo 還沒更新最新一季時，adapter 回 `expected_quarter_not_on_yahoo_yet`、TTM 為 NULL（不會拿舊的 4 季冒充，I016），所以 TTM 有值時最新一季必須是期待的那一季。
```sql
SELECT stk_code, as_of, financials->'net_income'->>'latest_quarter_date' AS latest_q, financials->>'expected_quarter' AS expected_q
FROM pop.raw_quarterly_financials_yfinance
WHERE stk_code IN ('2330','2454','6488') AND financials->'net_income'->>'ttm' IS NOT NULL
  AND financials->'net_income'->>'latest_quarter_date' IS DISTINCT FROM financials->>'expected_quarter'
```

### C3 uniqueness — 兩張 yfinance 財報表的 (stk_code, as_of) 不重複（全表）
```sql
SELECT 'quarterly' AS t, stk_code, as_of, count(*) FROM pop.financial_quarterly_yfinance GROUP BY 1, 2, 3 HAVING count(*) > 1
UNION ALL
SELECT 'yearly', stk_code, as_of, count(*) FROM pop.financial_yearly_yfinance GROUP BY 1, 2, 3 HAVING count(*) > 1
```

### C4 validity — `expected_quarter` 是 as_of 對應期限的季末日（Q1 5/15、Q2 8/31、Q3 11/14、Q4 隔年 3/31；兩張表全表）
守 `app/service.py` `_yf_expected_quarter` 與 seed 的期限一致（I016）：期待錯季時，C2 會跟著錯而不自知。
```sql
WITH r AS (
  SELECT 'quarterly' AS t, stk_code, as_of, financials->>'expected_quarter' AS eq FROM pop.raw_quarterly_financials_yfinance
  UNION ALL
  SELECT 'yearly', stk_code, as_of, financials->>'expected_quarter' FROM pop.raw_yearly_financials_yfinance
)
SELECT * FROM r
WHERE eq IS DISTINCT FROM (CASE to_char(as_of, 'MM-DD')
                             WHEN '05-15' THEN make_date(extract(year FROM as_of)::int, 3, 31)
                             WHEN '08-31' THEN make_date(extract(year FROM as_of)::int, 6, 30)
                             WHEN '11-14' THEN make_date(extract(year FROM as_of)::int, 9, 30)
                             WHEN '03-31' THEN make_date(extract(year FROM as_of)::int - 1, 12, 31)
                           END)::text
```

### C5 precision — 淨利 TTM、營收 TTM 是千元的整數倍（台股財報單位千元；全表）
不是整數倍代表被換算過（例如美元、或 Yahoo 的四捨五入改成百萬）。
```sql
SELECT stk_code, as_of, net_income_ttm, revenue_ttm FROM pop.financial_quarterly_yfinance
WHERE net_income_ttm % 1000 <> 0 OR revenue_ttm % 1000 <> 0
```

### C6 reasonableness — 營業利益率在 −100% ～ 100%，營收 TTM > 0（全表，有值的列）
```sql
SELECT stk_code, as_of, operating_margin_pct, revenue_ttm FROM pop.financial_quarterly_yfinance
WHERE operating_margin_pct NOT BETWEEN -100 AND 100 OR revenue_ttm <= 0
```

### C7 accuracy — yfinance 最新一季 EPS 對 MOPS 同季 EPS 差 ≤ 0.01（全表；[I039](../issues/I039-yahoo-dropped-basic-eps-rows.md) 方案 A 後 EPS 來自 `earnings_history.epsActual`，不是公司公布值；0.01 是兩邊都捨入到 2 位的差）
```sql
SELECT y.stk_code, y.as_of, y.financials->'eps'->>'latest_quarter_date' AS q,
       (y.financials->'eps'->>'latest_quarter_value')::numeric AS yf, m.eps AS mops
FROM pop.raw_quarterly_financials_yfinance y
JOIN pop.mops_quarterly_financials m
  ON m.stk_code = y.stk_code AND m.data_date = (y.financials->'eps'->>'latest_quarter_date')::date
WHERE abs((y.financials->'eps'->>'latest_quarter_value')::numeric - m.eps) > 0.01
```

## 已知限制
- 沒有準確性斷言：淨利 TTM 可以對 MOPS 單季淨利加總，但那是兩條管線的比對（一致性，已有 Q054）；官網 golden 要逐季抄。
- 年表（`financial_yearly_yfinance`）2026-03-31 已在 Yahoo 窗口外（I016 第 5 點），本題只驗它的唯一性與有效性；2027-03-31 起期限後 5 個月內爬才有值。
- C1 是 I039 的復發防線：Yahoo 連 `earnings_history` 都拿掉時會再 FAIL。2026-12-05 I039 修好（方案 A）後 PASS。
- **C7 保留 FAIL（使用者決定方案 A 時已看過 MOPS 對照、接受落差）**：yfinance 的 EPS 來自 `earnings_history.epsActual`，修復 agent 實測 42 季中 21 同、12 差 0.01、9 差更多（2026Q1 2882、3264、6488 差 30%–50%）。第 86 輪 pop 內 8 組可比，1 組違規：2317 2026Q2 4.24 vs MOPS 4.28。TTM 也受影響：6488 as_of 2026-11-14 18.63 vs MOPS 19.61（C7 只比最新一季）。需要公告 EPS 的決策用 MOPS／FinMind；本題的決策只用淨利與營業利益率，不受影響。C7 的 FAIL 列變多或差距擴大時要看；門檻要放寬由使用者決定。
- earnings_history 只有最近 4 季：as_of 較早的列（例：2026-08-31 要 2025Q3）TTM 仍 NULL（`eps_not_reported_on_yahoo`）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；資料還沒爬，C1 可比對 0（INCONCLUSIVE），C2–C6 0 違規 |
| 2026-12-05 | FAIL 5／6 | [run](../runs/2026-12-05_Q069.md) | 第一次執行；C1 FAIL 5／5（I039）；2330、2454 列入成長觀察，6488 08-31 窗口外 → 不動作 |
| 2026-12-05 | FAIL 6／7 | [run](../runs/2026-12-05_Q069_r86.md) | 第 86 輪修復同步：I039 修後重跑並關單；C1 FAIL → PASS（comparable 5）；新增 C7 準確性 FAIL 1／8（2317 2026Q2 4.24 vs 4.28，方案 A 已知限制，保留）；決策同前 |
