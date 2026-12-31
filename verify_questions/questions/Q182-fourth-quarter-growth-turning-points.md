---
id: Q182
title: 美股第四季的單季營收是加速還是轉弱？每一季的數字是那一季的嗎？
strategy: quality
status: passing
stocks: []
window: {}
pop_tables: [sec_financial, sec_filing]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：任一交易日。

**決策規則**：第四季單季營收年增率高於第三季就視為加速。年報常只給全年數字；單季標成全年或標錯年份時，成長率會差好幾倍，不判斷。

## 決策 SQL
```sql
SELECT cik, period_end, value / 1e6 AS revenue_million, is_derived, derivation FROM pop.sec_financial WHERE metric = 'revenue' AND period_type = 'quarter' AND cik IN (1652044, 1045810, 1341439) ORDER BY period_end DESC LIMIT 12
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 internal — 單季的營收與成本，不等於同一份申報、同一期末的全年金額
```sql
SELECT q.cik, q.metric, q.period_end, q.accession_number FROM pop.sec_financial q JOIN pop.sec_financial a USING (cik, metric, unit, period_end, accession_number)
WHERE q.period_type = 'quarter' AND a.period_type = 'annual' AND q.metric IN ('revenue', 'cost_of_revenue') AND q.value = a.value AND abs(q.value) >= 1e6
```

### C2 temporal — 更正過的單季金額，不會變成次年同季的金額（差距 2% 以內時，要同一份 10-K 有兩個以上或金額有 5 位以上有效數字才算，其餘可能是巧合）
```sql
WITH q AS MATERIALIZED (SELECT DISTINCT cik, metric, unit, period_end, value, previous_value, form, accession_number FROM pop.sec_financial WHERE period_type = 'quarter' AND metric IN ('revenue', 'gross_profit', 'net_income', 'operating_income', 'capital_expenditure', 'operating_cash_flow')),
m AS (SELECT a.*, abs(a.value - a.previous_value) > 0.02 * abs(a.previous_value) AS far, count(*) OVER (PARTITION BY a.accession_number) AS in_filing FROM q a WHERE a.previous_value IS NOT NULL AND a.value <> a.previous_value AND a.value <> 0 AND EXISTS (SELECT 1 FROM q b WHERE b.cik = a.cik AND b.metric = a.metric AND b.unit = a.unit AND b.value = a.value AND b.period_end BETWEEN a.period_end + 354 AND a.period_end + 374))
SELECT cik, metric, period_end, accession_number FROM m WHERE far OR (form = '10-K' AND (in_filing >= 2 OR length(rtrim(trunc(abs(value))::text, '0')) >= 5))
```

### C3 accuracy — Alphabet 2020、2021 年第四季營收和公司公布的相同
```sql
SELECT g.d, g.v FROM (VALUES ('2020-12-31'::date, 56898), ('2021-12-31', 75325)) AS g(d, v) WHERE NOT EXISTS (SELECT 1 FROM pop.sec_financial f WHERE f.cik = 1652044 AND f.metric = 'revenue' AND f.period_type = 'quarter' AND f.period_end = g.d AND round(f.value / 1e6) = g.v)
```

### C4 completeness — 同時有前三季累計與全年數字的年度，97% 以上有第四季
```sql
WITH y AS (SELECT DISTINCT cik, metric, period_start, period_end FROM pop.sec_financial WHERE period_type = 'annual' AND metric IN ('revenue', 'net_income') AND period_end >= '2012-01-01'), n AS (SELECT DISTINCT cik, metric, period_start FROM pop.sec_financial WHERE period_type = 'ytd_9m'), q AS (SELECT DISTINCT cik, metric, period_end FROM pop.sec_financial WHERE period_type = 'quarter')
SELECT metric, count(*) AS years, count(*) FILTER (WHERE q.period_end IS NULL) AS missing FROM y JOIN n USING (cik, metric, period_start) LEFT JOIN q USING (cik, metric, period_end) GROUP BY 1 HAVING count(*) FILTER (WHERE q.period_end IS NULL) > 0.03 * count(*)
```

### C5 point-in-time — 相減推算的單季，不早於被減的那份申報公開
```sql
SELECT f.cik, f.metric, f.period_end FROM pop.sec_financial f JOIN (SELECT DISTINCT cik, accession_number, available_at FROM pop.sec_filing) s ON s.cik = f.cik AND s.accession_number = f.derived_from_accession WHERE f.is_derived AND f.available_at < s.available_at
```

### C6 consistency — 同一欄的兩種數字，不會一起變成次年同期的（全年、累計、單季都看，含每股盈餘與股數）
```sql
WITH q AS MATERIALIZED (SELECT cik, metric, CASE WHEN metric LIKE 'eps%' OR metric LIKE 'net_income%' THEN 'net_income' ELSE metric END AS family, unit, period_type, period_start, period_end, value, previous_value, accession_number FROM pop.sec_financial WHERE period_start IS NOT NULL AND value <> 0 AND NOT is_derived),
m AS (SELECT a.* FROM q a WHERE a.previous_value IS NOT NULL AND a.value <> a.previous_value AND EXISTS (SELECT 1 FROM q b WHERE b.cik = a.cik AND b.metric = a.metric AND b.unit = a.unit AND b.period_type = a.period_type AND b.value = a.value AND b.period_end BETWEEN a.period_end + 354 AND a.period_end + 374))
SELECT cik, accession_number, period_start, period_end, count(DISTINCT family) AS families FROM m GROUP BY 1, 2, 3, 4 HAVING count(DISTINCT family) >= 2
```

### C7 reasonableness — 更正過的金額，不會變成相差 2～4 年同期的金額
```sql
WITH q AS MATERIALIZED (SELECT cik, metric, unit, period_type, period_start, period_end, value, previous_value, accession_number FROM pop.sec_financial WHERE period_start IS NOT NULL AND value <> 0 AND NOT is_derived AND unit = 'USD')
SELECT cik, metric, period_start, period_end, accession_number, round(value/1e6,3) FROM q a WHERE previous_value IS NOT NULL AND value <> previous_value AND abs(value - previous_value) >= 5000 * power(10::numeric, length(trunc(abs(value))::text) - length(rtrim(trunc(abs(value))::text, '0'))) AND EXISTS (SELECT 1 FROM q b, generate_series(2, 4) AS n WHERE b.cik = a.cik AND b.metric = a.metric AND b.period_type = a.period_type AND b.value = a.value AND abs(abs(b.period_end - a.period_end) - 365.25 * n) <= 10)
```

### C8 consistency — 每股盈餘等於淨利 ÷ 股數；更正後不符、又等於別年同期的，是別年的數字
```sql
WITH v AS MATERIALIZED (SELECT DISTINCT ON (cik, metric, period_type, period_start, period_end) cik, metric, period_type, period_start, period_end, value, previous_value, accession_number FROM pop.sec_financial WHERE metric IN ('eps_diluted', 'net_income', 'diluted_shares') AND period_start IS NOT NULL ORDER BY cik, metric, period_type, period_start, period_end, available_at DESC),
e AS MATERIALIZED (SELECT cik, period_type, period_start, period_end, max(value) FILTER (WHERE metric = 'eps_diluted') AS eps, max(previous_value) FILTER (WHERE metric = 'eps_diluted') AS before, max(accession_number) FILTER (WHERE metric = 'eps_diluted') AS accession_number, max(value) FILTER (WHERE metric = 'net_income') / nullif(max(value) FILTER (WHERE metric = 'diluted_shares'), 0) AS own FROM v GROUP BY 1, 2, 3, 4)
SELECT a.cik, a.period_start, a.period_end, a.accession_number, a.before, a.eps, round(a.own, 3) AS income_per_share FROM e a JOIN e b ON b.cik = a.cik AND b.period_type = a.period_type AND b.eps = a.eps AND abs(b.eps - b.own) <= 0.01 + 0.05 * abs(b.own) AND abs(b.period_end - a.period_end) BETWEEN 354 AND 1471 AND abs(b.period_end - a.period_end - 365.25 * round((b.period_end - a.period_end) / 365.25)) <= 10
WHERE abs(a.eps - a.before) >= 0.1 AND abs(a.before - a.own) <= 0.01 + 0.05 * abs(a.own) AND abs(a.eps - a.own) > 0.02 + 0.15 * abs(a.own)
```

## 已知限制
- C7 的金額要移動 5,000 個最小單位以上才算，差距小的可能是巧合。C8 看不出股票分割：分割後的每股盈餘剛好等於別年的，會誤報（名單外 2,150 家公司有約 10 列，名單內沒有）。
- Alphabet 第四季營收：[2020](https://abc.xyz/investor/static/pdf/2020Q4_alphabet_earnings_release.pdf) 56,898、[2021](https://abc.xyz/investor/static/pdf/2021Q4_alphabet_earnings_release.pdf) 75,325 百萬美元。
- C6 把淨利、含少數股權的淨利與每股盈餘算成一種：它們一起變動，剛好相同不算證據。
- C1 不看淨利：前三季合計接近 0 時，第四季淨利可以等於全年（例如 GameStop 2024 年）。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-30 | 2／5 PASS | [run](../runs/2026-12-30_Q182_r160.md) | 第 160 輪：新題第一次執行。C1、C2、C3 FAIL |
| 2026-12-30 | 4／5 PASS | [run](../runs/2026-12-30_Q182_r160_deploy.md) | I075、I076 部署並重載後。C2 FAIL（110 → 12 列）；C2 加強後（同日）是 29 列 |
| 2026-12-31 | 4／8 PASS | [run](../runs/2026-12-31_Q182_r160_column.md) | 再加 C7（2 列）、C8（15 列），都 FAIL，等同一個修復 |
| 2026-12-31 | 4／6 PASS | [run](../runs/2026-12-31_Q182_r160_column.md) | 新增 C6。C2（29 列）、C6（22 列）FAIL，等 I076 的後續修復部署 |
| 2026-12-31 | 8／8 PASS | [run](../runs/2026-12-31_Q182_r162.md) | 第 162 輪：I076 部署後通過 |
