---
id: Q170
title: 同一件事有兩個來源時，資料庫裡的兩邊對得上嗎？
strategy: risk              # §5.1 風險
status: passing
stocks: []
window: {}
pop_tables: [openfun_company_version, company_basic_info_list, delisted_company_list, openfun_company, comtrade_trade, us_trade_hs4_monthly, sec_filing, sec_financial]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一可得日。

**品質目的**：格式和範圍檢查抓不到「看起來合理但錯了」的值。這題用不同發布單位的數字互相核對，全期、全部公司都比。

## 決策 SQL
```sql
SELECT b.stk_code, b.company_name, b.paid_in_capital, o.paid_in_capital AS registry_capital, o.approval_date FROM pop.company_basic_info_list b JOIN (SELECT DISTINCT ON (stk_code) * FROM pop.openfun_company_version ORDER BY stk_code, version_no DESC) o USING (stk_code) WHERE b.paid_in_capital::numeric <> o.paid_in_capital ORDER BY o.approval_date DESC LIMIT 10
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 實收資本額：公司登記（經濟部）和公開資訊觀測站差 15% 內，97.5% 以上完全相同
```sql
SELECT b.stk_code, b.paid_in_capital::text AS mops, o.paid_in_capital::text AS registry FROM pop.company_basic_info_list b JOIN (SELECT DISTINCT ON (stk_code) * FROM pop.openfun_company_version ORDER BY stk_code, version_no DESC) o USING (stk_code) WHERE abs(o.paid_in_capital / nullif(b.paid_in_capital::numeric, 0) - 1) > 0.15
UNION ALL SELECT 'all', count(*)::text, count(*) FILTER (WHERE o.paid_in_capital <> b.paid_in_capital::numeric)::text FROM pop.company_basic_info_list b JOIN (SELECT DISTINCT ON (stk_code) * FROM pop.openfun_company_version ORDER BY stk_code, version_no DESC) o USING (stk_code) HAVING count(*) FILTER (WHERE o.paid_in_capital <> b.paid_in_capital::numeric) > 0.025 * count(*)
```

### C2 accuracy — 設立日期：兩邊相同的公司在 95.5% 以上
```sql
SELECT count(*) AS n, count(*) FILTER (WHERE o.setup_date <> b.incorporation_date::date) AS differ FROM pop.company_basic_info_list b JOIN (SELECT DISTINCT ON (stk_code) * FROM pop.openfun_company_version ORDER BY stk_code, version_no DESC) o USING (stk_code) HAVING count(*) FILTER (WHERE o.setup_date <> b.incorporation_date::date) > 0.045 * count(*)
```

### C3 consistency — 統一編號：歐噴和公開資訊觀測站完全相同
```sql
SELECT b.stk_code, b.tax_id AS mops, o.tax_id AS openfun FROM pop.company_basic_info_list b JOIN pop.openfun_company o USING (stk_code) WHERE o.tax_id <> b.tax_id
```

### C4 accuracy — 美國進口（台灣、全世界）：Comtrade 的 FOB 和普查局每個月都差 15% 內，差超過 3% 的少於 1%
```sql
SELECT 'month' AS t, partner_code, commodity, period FROM (SELECT DISTINCT ON (partner_code, commodity, period) partner_code, commodity, period, fob_usd, value_usd FROM pop.comtrade_trade WHERE frequency = 'M' AND reporter_code = 842 AND flow = 'M' AND length(commodity) = 4 AND partner_code IN (0, 490) ORDER BY partner_code, commodity, period, available_date DESC, obtained_date DESC) c
JOIN (SELECT DISTINCT ON (data_month, country_code, hs4) CASE country_code WHEN '-' THEN 0 ELSE 490 END AS partner_code, hs4 AS commodity, to_char(data_month, 'YYYYMM') AS period, value_usd AS census FROM pop.us_trade_hs4_monthly WHERE flow = 'imports' ORDER BY data_month, country_code, hs4, available_date DESC, vintage_date DESC) u USING (partner_code, commodity, period) WHERE census > 0 AND abs(fob_usd / census - 1) > 0.15
UNION ALL SELECT 'share', count(*)::int, NULL, NULL FROM (SELECT DISTINCT ON (partner_code, commodity, period) partner_code, commodity, period, fob_usd, value_usd FROM pop.comtrade_trade WHERE frequency = 'M' AND reporter_code = 842 AND flow = 'M' AND length(commodity) = 4 AND partner_code IN (0, 490) ORDER BY partner_code, commodity, period, available_date DESC, obtained_date DESC) c
JOIN (SELECT DISTINCT ON (data_month, country_code, hs4) CASE country_code WHEN '-' THEN 0 ELSE 490 END AS partner_code, hs4 AS commodity, to_char(data_month, 'YYYYMM') AS period, value_usd AS census FROM pop.us_trade_hs4_monthly WHERE flow = 'imports' ORDER BY data_month, country_code, hs4, available_date DESC, vintage_date DESC) u USING (partner_code, commodity, period) WHERE census > 0 HAVING count(*) FILTER (WHERE abs(fob_usd / census - 1) > 0.03) > 0.01 * count(fob_usd) OR count(*) < 1000
```

### C5 accuracy — 10-K 與 10-Q 的報告期末日，和財報數字的最新期末差 10 天內的在 99.5% 以上
```sql
SELECT count(*) AS n, count(*) FILTER (WHERE abs(f.report_date - x.period_end) > 10) AS differ FROM pop.sec_filing f
JOIN (SELECT accession_number, max(period_end) AS period_end FROM pop.sec_financial WHERE metric IN ('revenue', 'net_income', 'total_assets', 'equity') GROUP BY 1) x USING (accession_number)
WHERE f.form IN ('10-K', '10-Q') HAVING count(*) FILTER (WHERE abs(f.report_date - x.period_end) > 10) > 0.005 * count(*)
```

### C6 completeness — 每家本國上市櫃公司（KY 與已下市除外）兩個來源都有登記資料
```sql
SELECT b.stk_code, b.company_name FROM pop.company_basic_info_list b WHERE b.company_name NOT LIKE '%-KY%'
AND NOT EXISTS (SELECT 1 FROM pop.openfun_company_version v WHERE v.stk_code = b.stk_code) AND NOT EXISTS (SELECT 1 FROM pop.delisted_company_list d WHERE d.stk_code = b.stk_code)
```

### C7 consistency — internal — 同一家公司各版本的設立日期相同，不同的公司少於 1.5%
```sql
SELECT count(*) AS n, count(*) FILTER (WHERE d > 1) AS differ FROM (SELECT stk_code, count(DISTINCT setup_date) AS d FROM pop.openfun_company_version GROUP BY 1) x HAVING count(*) FILTER (WHERE d > 1) > 0.015 * count(*)
```

### C8 completeness — 公司登記版本：可得日空白少於 0.1%，設立日期少於 0.5%，偵測時間少於 4%，營業項目空白少於 2%
```sql
SELECT count(*) AS n, count(*) FILTER (WHERE available_date IS NULL) AS no_day, count(*) FILTER (WHERE setup_date IS NULL) AS no_setup, count(*) FILTER (WHERE detected_at IS NULL) AS no_detected, count(*) FILTER (WHERE coalesce(jsonb_array_length(business_item_codes), 0) = 0) AS no_items FROM pop.openfun_company_version HAVING count(*) FILTER (WHERE available_date IS NULL) > 0.001 * count(*) OR count(*) FILTER (WHERE setup_date IS NULL) > 0.005 * count(*) OR count(*) FILTER (WHERE detected_at IS NULL) > 0.04 * count(*) OR count(*) FILTER (WHERE coalesce(jsonb_array_length(business_item_codes), 0) = 0) > 0.02 * count(*)
```

## 已知限制
- C1 差異都是還沒反映的增資：36 家的資本額不同，兩邊更新時間不同，現金增資上市前後最多差 12%。
- C2 有 78 家不同：KY 公司登記的是台灣分公司、控股公司登記的是前身，兩邊各自沒錯。
- C4 只比四碼貨品 8471、8473、8517、8542。Comtrade 較早的月份沒有 FOB，那些月份不比。
- C5 有 18 份申報的報告期末日填成申報日或去年，是申報人填錯，照原樣保留。
- C6 排除 99 家 KY 公司：外國公司，經濟部的公司登記沒有它們。

## 歷次結果

| 日期 | 結果 | 紀錄 |
| --- | --- | --- |
| 2026-12-30 | 8／8 PASS | [run](../runs/2026-12-30_Q170_r158.md) | 第 158 輪：新題第一次執行。 |
| 2026-12-30 | 8／8 PASS | 部署後回歸，I065～I073 |
