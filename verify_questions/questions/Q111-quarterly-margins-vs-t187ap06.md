---
id: Q111
title: 台積電、鴻海、聯發科、中華電、台泥 2026 前三季的本業（營業利益率）是不是比稅前純益率低 3 個百分點以上（業外撐盈餘）？季報三季加權的毛利率、營業利益率、稅前純益率、稅後純益率等於證交所 OpenAPI 綜合損益表（t187ap06_L_ci）的前三季累計嗎？三季都在、全表利益率在合理範圍嗎？
strategy: growth             # §5.1 成長（獲利品質）
status: passing
stocks: ["2330", "2317", "2454", "2412", "1101"]
window: {since: 2026-01-01, until: 2026-09-30}
pop_tables: [mops_quarterly_financials]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2330", "2317", "2454", "2412", "1101"]}
    order_by: ["quarter_end"]
    since: 2026-01-01
    budget: 15               # 3 季 × 5 檔（MOPS t163sb06／04 全市場頁磁碟快取）；2330、2317、2454 已在庫
issues: []
last_run: 2026-12-20
---

## 決策情境
決策時點 T = 2026-12-05（Q3 法定期限 11-14 已過）。前三季稅前純益率 − 營業利益率 ≥ 3 個百分點 → 「業外撐盈餘」，獲利品質打折、不列入成長股；營業利益率 < 0 → 「本業虧損」；其餘不動作。利益率用三季營收加權（Σ 單季營收 × 單季利益率 ÷ Σ 單季營收）。

**品質目的**：[Q102](Q102-quarterly-ytd-vs-twse-openapi.md) 用證交所 `t187ap14_L`（季財報摘要）驗了三季加總的 EPS 與營收，但摘要沒有營業毛利、稅前淨利，季報四個利益率欄（`gross_margin_pct`、`operating_margin_pct`、`pretax_margin_pct`、`net_margin_pct`）沒有對過外部來源。`t187ap06_L_ci`（上市公司綜合損益表，一般業）給每家前三季累計的營業收入、營業毛利、營業利益、稅前淨利、本期淨利（千元），是交易所的另一個介面（README §7.1 accuracy 第 1 類），管線走 MOPS `ajax_t163sb06`（營益分析），沒有用到它。

單季利益率是 MOPS 年初至今累計換算成單季後存到 2 位（I001），加權回前三季會帶兩次四捨五入：容許 0.01 個百分點。出題時直接算 2330、2317、2454 與 Q102 的五檔共 8 家，最大差 0.006（2002 稅前純益率 1.682 vs 1.676）。

golden（`https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci`，出表日期 1151220、115 年第 3 季，2026-12-20 下載；利益率 = 項目 ÷ 營業收入，3 位）：

| 股票 | 營收（百萬） | 毛利率 | 營業利益率 | 稅前純益率 | 稅後純益率 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2330 | 3,898,726.97 | 66.791 | 59.045 | 63.130 | 52.400 |
| 2317 | 7,661,061.74 | 6.096 | 3.731 | 3.754 | 2.844 |
| 2454 | 469,390.91 | 46.275 | 15.522 | 18.866 | 16.443 |
| 2412 | 188,945.08 | 37.929 | 22.094 | 22.590 | 18.396 |
| 1101 | 112,522.88 | 18.867 | 8.506 | 10.191 | 7.040 |

邊界案例：2330 台積電稅前比營業利益率高 4.1 個百分點、2454 聯發科高 3.3 個百分點（營業外收入），兩檔觸發「業外撐盈餘」；2317 鴻海只差 0.02；1101 台泥稅後純益率 7.04% 含非控制權益（歸屬母公司只有 4.5%），本期淨利與 MOPS 純益率同口徑（合併）。

## 決策 SQL
```sql
SELECT stk_code, round(sum(revenue_millions), 2) AS rev_ytd,
       round(sum(revenue_millions * operating_margin_pct) / sum(revenue_millions), 3) AS om_ytd,
       round(sum(revenue_millions * pretax_margin_pct) / sum(revenue_millions), 3) AS pm_ytd,
       count(*) AS quarters,
       CASE WHEN count(*) < 3 THEN '資料不足'
            WHEN sum(revenue_millions * operating_margin_pct) < 0 THEN '本業虧損'
            WHEN (sum(revenue_millions * pretax_margin_pct) - sum(revenue_millions * operating_margin_pct)) / sum(revenue_millions) >= 3 THEN '業外撐盈餘'
            ELSE '不動作' END AS signal
FROM (SELECT DISTINCT stk_code, fiscal_year, quarter, revenue_millions, operating_margin_pct, pretax_margin_pct
      FROM pop.mops_quarterly_financials
      WHERE stk_code IN ('2330','2317','2454','2412','1101') AND fiscal_year = 2026 AND quarter <= 3) q
GROUP BY stk_code
ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 前三季加權毛利率 = t187ap06 營業毛利 ÷ 營業收入（容許 0.01 個百分點）
```sql
WITH g(stk_code, rev, gm, om, pm, nm) AS (VALUES
  ('2330', 3898726.97, 66.791, 59.045, 63.130, 52.400), ('2317', 7661061.74, 6.096, 3.731, 3.754, 2.844),
  ('2454', 469390.91, 46.275, 15.522, 18.866, 16.443), ('2412', 188945.08, 37.929, 22.094, 22.590, 18.396),
  ('1101', 112522.88, 18.867, 8.506, 10.191, 7.040)),
y AS (
  SELECT stk_code, sum(revenue_millions * gross_margin_pct) / sum(revenue_millions) AS gm, count(*) AS n
  FROM (SELECT DISTINCT stk_code, fiscal_year, quarter, revenue_millions, gross_margin_pct FROM pop.mops_quarterly_financials
        WHERE fiscal_year = 2026 AND quarter <= 3) q
  GROUP BY stk_code)
SELECT g.stk_code, y.n, round(y.gm, 3) AS db_gm, g.gm
FROM g JOIN y USING (stk_code)
WHERE y.n <> 3 OR abs(y.gm - g.gm) > 0.01
```
可比對列數（預期 5）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.mops_quarterly_financials
WHERE stk_code IN ('2330','2317','2454','2412','1101') AND fiscal_year = 2026 AND quarter <= 3 AND revenue_millions IS NOT NULL
```

### C2 accuracy — 前三季加權稅前純益率 = t187ap06 稅前淨利 ÷ 營業收入（容許 0.01）
```sql
WITH g(stk_code, pm) AS (VALUES ('2330', 63.130), ('2317', 3.754), ('2454', 18.866), ('2412', 22.590), ('1101', 10.191)),
y AS (
  SELECT stk_code, sum(revenue_millions * pretax_margin_pct) / sum(revenue_millions) AS pm, count(*) AS n
  FROM (SELECT DISTINCT stk_code, fiscal_year, quarter, revenue_millions, pretax_margin_pct FROM pop.mops_quarterly_financials
        WHERE fiscal_year = 2026 AND quarter <= 3) q
  GROUP BY stk_code)
SELECT g.stk_code, y.n, round(y.pm, 3) AS db_pm, g.pm
FROM g JOIN y USING (stk_code)
WHERE y.n <> 3 OR abs(y.pm - g.pm) > 0.01
```
可比對列數（預期 5）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.mops_quarterly_financials
WHERE stk_code IN ('2330','2317','2454','2412','1101') AND fiscal_year = 2026 AND quarter <= 3 AND revenue_millions IS NOT NULL
```

### C3 cross-source — 前三季加權營業利益率、稅後純益率 = t187ap06（容許 0.01）
```sql
WITH g(stk_code, om, nm) AS (VALUES ('2330', 59.045, 52.400), ('2317', 3.731, 2.844), ('2454', 15.522, 16.443), ('2412', 22.094, 18.396), ('1101', 8.506, 7.040)),
y AS (
  SELECT stk_code, sum(revenue_millions * operating_margin_pct) / sum(revenue_millions) AS om,
         sum(revenue_millions * net_margin_pct) / sum(revenue_millions) AS nm, count(*) AS n
  FROM (SELECT DISTINCT stk_code, fiscal_year, quarter, revenue_millions, operating_margin_pct, net_margin_pct FROM pop.mops_quarterly_financials
        WHERE fiscal_year = 2026 AND quarter <= 3) q
  GROUP BY stk_code)
SELECT g.stk_code, y.n, round(y.om, 3) AS db_om, g.om, round(y.nm, 3) AS db_nm, g.nm
FROM g JOIN y USING (stk_code)
WHERE y.n <> 3 OR abs(y.om - g.om) > 0.01 OR abs(y.nm - g.nm) > 0.01
```
可比對列數（預期 5）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.mops_quarterly_financials
WHERE stk_code IN ('2330','2317','2454','2412','1101') AND fiscal_year = 2026 AND quarter <= 3 AND revenue_millions IS NOT NULL
```

### C4 completeness — 五檔 × 2026 Q1–Q3 都有營收與四個利益率
```sql
SELECT s.stk_code, q.quarter
FROM unnest(ARRAY['2330','2317','2454','2412','1101']) s(stk_code) CROSS JOIN generate_series(1, 3) q(quarter)
WHERE NOT EXISTS (SELECT 1 FROM pop.mops_quarterly_financials m
                  WHERE m.stk_code = s.stk_code AND m.fiscal_year = 2026 AND m.quarter = q.quarter
                    AND m.revenue_millions IS NOT NULL AND m.gross_margin_pct IS NOT NULL AND m.operating_margin_pct IS NOT NULL
                    AND m.pretax_margin_pct IS NOT NULL AND m.net_margin_pct IS NOT NULL)
```

### C5 reasonableness — 全表：有營收的季度，毛利率 ≤ 100%、四個利益率都在 −1000% 到 100% 之間
毛利率不可能超過 100%（成本為負）；利益率低於 −1000% 代表營收極小或單位錯（I001 單季相減時最容易出現）。
```sql
SELECT stk_code, fiscal_year, quarter, revenue_millions, gross_margin_pct, operating_margin_pct, pretax_margin_pct, net_margin_pct
FROM pop.mops_quarterly_financials
WHERE revenue_millions > 0
  AND (gross_margin_pct > 100 OR least(gross_margin_pct, operating_margin_pct, pretax_margin_pct, net_margin_pct) < -1000
       OR greatest(operating_margin_pct, pretax_margin_pct, net_margin_pct) > 100)
```

## 已知限制
- `t187ap06_L_ci` 只有最新一季的年初至今（2027 年初換成 115 年第 4 季），golden 寫在 `VALUES`；只有一般業，金控、銀行、保險在別的檔（`_basi`、`_ins`…），不在本題。
- 稅前純益率超過 100% 在投資控股公司可能合法（業外收益大於營收）；C5 對稅前、稅後也設 100% 上限，碰到時先查是不是控股公司再分流。
- t187ap06 與 MOPS 營益分析都來自公司申報的同一份財報；一致只代表管線沒有抓錯、換算錯、存錯。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 119 輪）：SQL 都可執行、沒有 WARN §5.2；2412、1101 的 2026 季報還沒爬：C4 FAIL 6、C1–C3 可比對 3／5 0 違規（2330、2317、2454）、C5 全表 0 違規；dry-run mops_quarterly_financials_quarter_list 6；golden t187ap06_L_ci 115 年第 3 季，2026-12-20 下載；另算 Q102 的五檔，8 家最大差 0.006 |
| 2026-12-20 | PASS（5／5） | [r124](../runs/2026-12-20_Q111_r124.md) | 第一次執行（第 124 輪）：補爬 6 列（MOPS 已快取）；C1 ～ C3 可比對 5；2330、2454 業外撐盈餘 |
