---
id: Q179
title: 四大雲端公司的資本支出還在加速嗎？NVIDIA 營收與美國自台灣進口的伺服器跟上了嗎？
strategy: growth
status: passing
stocks: []
window: {}
pop_tables: [sec_financial, comtrade_trade, us_trade_hs4_monthly, sec_company]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一交易日。

**決策規則**：資本支出合計年增超過 30%，而且 NVIDIA 營收與美國自台灣進口的伺服器（HS 8471）都年增，就續抱台灣伺服器供應鏈；任一項轉負就減碼。缺任何一季就不判斷。

## 決策 SQL
```sql
SELECT f.calendar_period, sum(f.value) / 1e9 AS capex_billion, count(DISTINCT f.cik) AS companies FROM (SELECT DISTINCT ON (cik, period_end) cik, period_end, calendar_period, value FROM pop.sec_financial WHERE cik IN (789019, 1652044, 1018724, 1326801) AND metric = 'capital_expenditure' AND period_type = 'quarter' ORDER BY cik, period_end, available_at DESC) f GROUP BY 1 ORDER BY 1 DESC LIMIT 8
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 五家公司 2015Q1～2026Q3 每一季都有營收
```sql
WITH f AS (SELECT DISTINCT ON (c.ticker, f.metric, f.calendar_period) c.ticker, f.metric, f.calendar_period AS q, f.period_end, f.value FROM pop.sec_financial f JOIN (SELECT DISTINCT cik, ticker FROM pop.sec_company) c USING (cik) WHERE c.ticker IN ('MSFT', 'GOOGL', 'AMZN', 'META', 'NVDA') AND f.period_type = 'quarter' AND f.metric IN ('capital_expenditure', 'revenue') AND f.calendar_period >= '2015Q1' ORDER BY c.ticker, f.metric, f.calendar_period, f.available_at DESC), g AS (SELECT to_char(d, 'YYYY"Q"Q') AS q FROM generate_series('2015-01-01'::date, '2026-07-01'::date, '3 months') d) SELECT t.ticker, t.metric, g.q FROM g CROSS JOIN (SELECT DISTINCT ticker, metric FROM f) t LEFT JOIN f USING (ticker, metric, q) WHERE f.value IS NULL AND t.metric = 'revenue'
```

### C2 reasonableness — 四家雲端公司的資本支出和 NVIDIA 營收長期同向，相關在 0.85 以上
```sql
WITH f AS (SELECT DISTINCT ON (c.ticker, f.metric, f.calendar_period) c.ticker, f.metric, f.calendar_period AS q, f.period_end, f.value FROM pop.sec_financial f JOIN (SELECT DISTINCT cik, ticker FROM pop.sec_company) c USING (cik) WHERE c.ticker IN ('MSFT', 'GOOGL', 'AMZN', 'META', 'NVDA') AND f.period_type = 'quarter' AND f.metric IN ('capital_expenditure', 'revenue') AND f.calendar_period >= '2015Q1' ORDER BY c.ticker, f.metric, f.calendar_period, f.available_at DESC), a AS (SELECT q, sum(value) FILTER (WHERE metric = 'capital_expenditure' AND ticker <> 'NVDA') AS capex, max(value) FILTER (WHERE metric = 'revenue' AND ticker = 'NVDA') AS nvda FROM f GROUP BY 1) SELECT count(*) AS n, corr(ln(capex), ln(nvda)) AS k FROM a HAVING corr(ln(capex), ln(nvda)) < 0.85 OR corr(ln(capex), ln(nvda)) IS NULL
```

### C3 accuracy — NVIDIA 兩個會計年度的營收和公司公布的相同
```sql
WITH a AS (SELECT DISTINCT ON (f.period_end) f.period_end, f.value FROM pop.sec_financial f WHERE f.cik = 1045810 AND f.metric = 'revenue' AND f.period_type = 'annual' ORDER BY f.period_end, f.available_at DESC)
SELECT g.d, g.v FROM (VALUES ('2024-01-28'::date, 60922), ('2025-01-26', 130497)) AS g(d, v) LEFT JOIN a ON a.period_end = g.d WHERE a.value IS NULL OR round(a.value / 1e6) <> g.v
```

### C4 validity — 單季資本支出大於 0，而且不超過營收
```sql
WITH f AS (SELECT DISTINCT ON (c.ticker, f.metric, f.calendar_period) c.ticker, f.metric, f.calendar_period AS q, f.period_end, f.value FROM pop.sec_financial f JOIN (SELECT DISTINCT cik, ticker FROM pop.sec_company) c USING (cik) WHERE c.ticker IN ('MSFT', 'GOOGL', 'AMZN', 'META', 'NVDA') AND f.period_type = 'quarter' AND f.metric IN ('capital_expenditure', 'revenue') AND f.calendar_period >= '2015Q1' ORDER BY c.ticker, f.metric, f.calendar_period, f.available_at DESC), a AS (SELECT ticker, q, max(value) FILTER (WHERE metric = 'capital_expenditure') AS capex, max(value) FILTER (WHERE metric = 'revenue') AS revenue FROM f GROUP BY 1, 2) SELECT ticker, q, capex, revenue FROM a WHERE capex <= 0 OR capex > revenue
```

### C5 cross-source — 聯合國與美國普查局的美國自台灣進口額，每年相差在 -3%～+6%（伺服器、零件、晶片）
```sql
WITH c AS (SELECT DISTINCT ON (period, commodity) to_date(period, 'YYYYMM') AS m, commodity, coalesce(value_usd, cif_usd) AS v FROM pop.comtrade_trade WHERE frequency = 'M' AND reporter_code = 842 AND partner_code = 490 AND flow = 'M' AND commodity IN ('8471', '8473', '8542') AND period >= '201001' ORDER BY period, commodity, available_date DESC), u AS (SELECT DISTINCT ON (data_month, hs4) data_month AS m, hs4 AS commodity, value_usd AS v FROM pop.us_trade_hs4_monthly WHERE flow = 'imports' AND country_code = '5830' AND hs4 IN ('8471', '8473', '8542') ORDER BY data_month, hs4, available_date DESC)
SELECT commodity, extract(year FROM m)::int AS y, count(*) AS n, sum(c.v) / sum(u.v) AS ratio, corr(c.v, u.v) AS k FROM c JOIN u USING (m, commodity) GROUP BY 1, 2 HAVING sum(c.v) / sum(u.v) NOT BETWEEN 0.97 AND 1.06
```

### C6 point-in-time — 財報數字在期末之後才看得到
```sql
SELECT cik, metric, period_end, available_at FROM pop.sec_financial WHERE cik IN (789019, 1652044, 1018724, 1326801, 1045810) AND period_type = 'quarter' AND available_date <= period_end
```

## 已知限制
- NVIDIA 營收：會計年度 2024、2025 為 60,922、130,497 百萬美元，取自[公司新聞稿](https://nvidianews.nvidia.com/news/nvidia-announces-financial-results-for-fourth-quarter-and-fiscal-2025)。
- 資本支出仍有幾季沒有單季值（例如 Amazon 2017Q4、2018Q4），因為公司重編了舊期間，不能相減。決策 SQL 的公司數不到 4 家的季不能比較。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-30 | 5／6 PASS | [run](../runs/2026-12-30_Q179_r160.md) | 第 160 輪：新題第一次執行。C1 FAIL |
| 2026-12-30 | 6／6 PASS | [run](../runs/2026-12-30_Q179_r160_deploy.md) | I075、I076 部署並重載後 |
