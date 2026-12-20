---
id: Q112
title: 環球晶、世界、群聯、茂生農經、中美晶（上櫃）2026 前三季是不是業外撐盈餘（稅前純益率比營業利益率高 3 個百分點以上）？季報三季加權的毛利率、營業利益率、稅前、稅後純益率與三季營收加總，等於櫃買中心 OpenAPI 綜合損益表（mopsfin_t187ap06_O_ci）的前三季累計嗎？三季都在嗎？
strategy: growth             # §5.1 成長（獲利品質，上櫃邊界）
status: passing
stocks: ["6488", "5347", "8299", "1240", "5483"]
window: {since: 2026-01-01, until: 2026-09-30}
pop_tables: [mops_quarterly_financials]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["6488", "5347", "8299", "1240", "5483"]}
    order_by: ["quarter_end"]
    since: 2026-01-01
    budget: 15               # 3 季 × 5 檔（MOPS t163sb06／04 全市場頁磁碟快取）；6488 已在庫
issues: []
last_run: 2026-12-20
---

## 決策情境
同 [Q111](Q111-quarterly-margins-vs-t187ap06.md)：決策時點 T = 2026-12-05。前三季稅前純益率 − 營業利益率 ≥ 3 個百分點 → 「業外撐盈餘」；營業利益率 < 0 → 「本業虧損」；其餘不動作。利益率用三季營收加權。

**品質目的**：Q111 用證交所 `t187ap06_L_ci` 驗上市的季報利益率；上櫃走同一個 MOPS 營益分析（`ajax_t163sb06`），但營收、利益率都沒有對過交易所介面。櫃買中心 OpenAPI `mopsfin_t187ap06_O_ci`（上櫃公司綜合損益表，一般業）給前三季累計的營業收入、營業毛利、營業利益、稅前淨利、本期淨利（千元），是另一個介面（README §7.1 accuracy 第 1 類）。容許 0.01 個百分點（單季利益率存 2 位、加權回累計有兩次四捨五入）；出題時 6488 最大差 0.006（營業利益率 9.869 vs 9.875）。

golden（`https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap06_O_ci`，Date 1151219、115 年第 3 季，2026-12-20 下載；利益率 = 項目 ÷ 營業收入，3 位；毛利用「營業毛利（毛損）淨額」，第 125 輪更正）：

| 股票 | 營收（百萬） | 毛利率 | 營業利益率 | 稅前純益率 | 稅後純益率 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 6488 | 44,069.86 | 20.477 | 9.875 | 19.564 | 16.292 |
| 5347 | 42,478.50 | 31.919 | 19.911 | 22.392 | 18.973 |
| 8299 | 194,931.54 | 61.991 | 38.018 | 43.579 | 36.906 |
| 1240 | 2,217.73 | 14.638 | 5.747 | 8.843 | 7.622 |
| 5483 | 61,380.23 | 22.624 | 11.053 | 18.773 | 15.565 |

邊界案例：
- 1240 茂生農經的營業毛利含「原始認列生物資產及農產品之利益」34,506 千元與「生物資產公允價值變動利益」31,998 千元（營收 − 成本 = 258,127；毛利 324,631）；MOPS 營益分析的毛利率若只用營收 − 成本會是 11.64%，不是 14.64%。
- 6488 環球晶、5483 中美晶、8299 群聯、1240 茂生農經稅前比營業利益率高 9.7、7.7、5.6、3.1 個百分點（業外收益），觸發「業外撐盈餘」；5347 世界只差 2.5，不觸發。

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
      WHERE stk_code IN ('6488','5347','8299','1240','5483') AND fiscal_year = 2026 AND quarter <= 3) q
GROUP BY stk_code
ORDER BY stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 前三季加權毛利率 = t187ap06_O 營業毛利淨額 ÷ 營業收入（容許 0.01 個百分點）
```sql
WITH g(stk_code, rev, gm, om, pm, nm) AS (VALUES
  ('6488', 44069.86, 20.477, 9.875, 19.564, 16.292), ('5347', 42478.50, 31.919, 19.911, 22.392, 18.973), ('8299', 194931.54, 61.991, 38.018, 43.579, 36.906), ('1240', 2217.73, 14.638, 5.747, 8.843, 7.622), ('5483', 61380.23, 22.624, 11.053, 18.773, 15.565)),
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
WHERE stk_code IN ('6488','5347','8299','1240','5483') AND fiscal_year = 2026 AND quarter <= 3 AND revenue_millions IS NOT NULL
```

### C2 accuracy — 前三季加權稅前純益率 = t187ap06_O 稅前淨利 ÷ 營業收入（容許 0.01）
```sql
WITH g(stk_code, pm) AS (VALUES ('6488', 19.564), ('5347', 22.392), ('8299', 43.579), ('1240', 8.843), ('5483', 18.773)),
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
WHERE stk_code IN ('6488','5347','8299','1240','5483') AND fiscal_year = 2026 AND quarter <= 3 AND revenue_millions IS NOT NULL
```

### C3 cross-source — 前三季加權營業利益率、稅後純益率 = t187ap06_O（容許 0.01）
```sql
WITH g(stk_code, om, nm) AS (VALUES ('6488', 9.875, 16.292), ('5347', 19.911, 18.973), ('8299', 38.018, 36.906), ('1240', 5.747, 7.622), ('5483', 11.053, 15.565)),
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
WHERE stk_code IN ('6488','5347','8299','1240','5483') AND fiscal_year = 2026 AND quarter <= 3 AND revenue_millions IS NOT NULL
```

### C4 completeness — 五檔 × 2026 Q1–Q3 都有營收與四個利益率
```sql
SELECT s.stk_code, q.quarter
FROM unnest(ARRAY['6488','5347','8299','1240','5483']) s(stk_code) CROSS JOIN generate_series(1, 3) q(quarter)
WHERE NOT EXISTS (SELECT 1 FROM pop.mops_quarterly_financials m
                  WHERE m.stk_code = s.stk_code AND m.fiscal_year = 2026 AND m.quarter = q.quarter
                    AND m.revenue_millions IS NOT NULL AND m.gross_margin_pct IS NOT NULL AND m.operating_margin_pct IS NOT NULL
                    AND m.pretax_margin_pct IS NOT NULL AND m.net_margin_pct IS NOT NULL)
```

### C5 accuracy — 前三季營收加總（百萬元，2 位）= t187ap06_O 營業收入 ÷ 1000
上櫃的季報營收沒有對過交易所介面（Q102 的 `t187ap14_L` 只有上市）。
```sql
WITH g(stk_code, rev) AS (VALUES ('6488', 44069.86), ('5347', 42478.50), ('8299', 194931.54), ('1240', 2217.73), ('5483', 61380.23)),
y AS (
  SELECT stk_code, sum(revenue_millions) AS rev, count(*) AS n
  FROM (SELECT DISTINCT stk_code, fiscal_year, quarter, revenue_millions FROM pop.mops_quarterly_financials
        WHERE fiscal_year = 2026 AND quarter <= 3) q
  GROUP BY stk_code)
SELECT g.stk_code, y.n, y.rev, g.rev
FROM g JOIN y USING (stk_code)
WHERE y.n <> 3 OR round(y.rev, 2) <> g.rev
```
可比對列數（預期 5）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.mops_quarterly_financials
WHERE stk_code IN ('6488','5347','8299','1240','5483') AND fiscal_year = 2026 AND quarter <= 3 AND revenue_millions IS NOT NULL
```

## 已知限制
- 毛利用「營業毛利（毛損）淨額」（扣掉未實現銷貨損益後），MOPS 營益分析的毛利率是這個口徑。8299 群聯有未實現銷貨利益 368,383 千元：未扣是 62.180%、扣掉是 61.991%；出題時用了未扣的，第 125 輪 C1 FAIL 後更正（卡片設計，L7）。其他 9 檔（含 Q111 五檔）兩個口徑相同。
- `mopsfin_t187ap06_O_ci` 只有最新一季的年初至今，golden 寫在 `VALUES`；只有一般業。
- 1240 的生物資產利益：兩個介面的毛利都含生物資產利益（第 125 輪 C1 1240 通過，14.64%）。
- 與 MOPS 營益分析同一份公司申報；一致只代表管線沒有抓錯、換算錯、存錯。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 121 輪）：SQL 都可執行、沒有 WARN §5.2；5347、8299、1240、5483 的 2026 季報還沒爬：C4 FAIL 12、C1–C3、C5 可比對 1／5 0 違規（6488）；dry-run mops_quarterly_financials_quarter_list 12；golden mopsfin_t187ap06_O_ci 115 年第 3 季，2026-12-20 下載 |
| 2026-12-20 | PASS（5／5，卡片更正後） | [r125](../runs/2026-12-20_Q112_r125.md) | 第一次執行（第 125 輪）：補爬 12 列；第一次 C1 FAIL 1（8299 毛利率 61.989 vs golden 62.180）：golden 用了未扣未實現銷貨利益的「營業毛利」，MOPS 是「營業毛利淨額」（61.991）→ 卡片設計（L7），更正後 5／5；1240、5483、6488、8299 業外撐盈餘 |
