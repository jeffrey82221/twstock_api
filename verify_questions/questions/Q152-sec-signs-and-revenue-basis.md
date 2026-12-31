---
id: Q152
title: 用 SEC 財報比較各公司的成長與獲利時，數字的正負號和營收口徑是對的嗎？
strategy: growth              # §5.1 成長
status: passing
stocks: []
window: {since: 2009-07-01}
pop_tables: [sec_financial, sec_filing, sec_event, openfun_company_version, company_basic_info_list]
crawl: []                    # 唯讀：只檢查已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：任一申報公開日。模型用當時已知的季營收年增率和營業利益排序公司。

**品質目的**：公司在 XBRL 裡會把正負號填反，或把未消除部門間銷售的合計標成營收。數字看起來正常，年增率卻會變成 −200%，或多出 28%。

## 決策 SQL
```sql
SELECT cik, period_end, value FROM pop.sec_financial WHERE metric = 'revenue' AND period_type = 'quarter' AND NOT scale_suspect ORDER BY cik, period_end DESC LIMIT 100
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每家公司最新一份 10-K／10-Q（申報滿 7 天）都有財報數字
```sql
SELECT s.cik, s.accession_number, s.form, s.filing_date
FROM (SELECT DISTINCT ON (cik) * FROM pop.sec_filing WHERE form IN ('10-K', '10-Q') AND filing_date <= CURRENT_DATE - 7 ORDER BY cik, filing_date DESC, accession_number DESC) s
WHERE s.cik <> 1288776 AND NOT EXISTS (SELECT 1 FROM pop.sec_financial f WHERE f.cik = s.cik AND f.accession_number = s.accession_number)
```

### C2 reasonableness — SEC — 沒有標成可疑的營收、成本、研發費用、資本支出，申報值不是負數
```sql
SELECT cik, metric, period_type, period_end, value, form, filing_date, accession_number FROM pop.sec_financial
WHERE metric IN ('revenue', 'cost_of_revenue', 'research_and_development', 'capital_expenditure') AND value < 0 AND NOT is_derived AND NOT scale_suspect
```

### C3 temporal — 更正後的營業利益、現金流、權益不會剛好是前一版的相反數，除非標成可疑
```sql
SELECT f.cik, f.metric, f.period_type, f.period_end, f.previous_value, f.value, f.filing_date FROM pop.sec_financial f
WHERE f.metric IN ('operating_income', 'operating_cash_flow', 'equity') AND f.value <> 0 AND NOT f.scale_suspect AND NOT f.is_derived AND abs(f.value + f.previous_value) <= 0.002 * abs(f.value)
  AND NOT EXISTS (SELECT 1 FROM pop.sec_financial b WHERE b.cik = f.cik AND b.metric = f.metric AND b.unit = f.unit AND b.period_end = f.period_end
                  AND b.period_start IS NOT DISTINCT FROM f.period_start AND b.value = f.previous_value AND b.scale_suspect)
```

### C4 consistency — internal — 同一份申報裡，營收不會比成本加毛利大超過 15%
```sql
SELECT cik, accession_number, unit, period_start, period_end,
       max(value) FILTER (WHERE metric = 'revenue') AS revenue, max(value) FILTER (WHERE metric = 'cost_of_revenue') AS cost, max(value) FILTER (WHERE metric = 'gross_profit') AS gross
FROM pop.sec_financial WHERE metric IN ('revenue', 'cost_of_revenue', 'gross_profit') AND NOT is_derived AND NOT scale_suspect
GROUP BY 1, 2, 3, 4, 5
HAVING abs(max(value) FILTER (WHERE metric = 'revenue') - max(value) FILTER (WHERE metric = 'cost_of_revenue') - max(value) FILTER (WHERE metric = 'gross_profit'))
       > 0.15 * abs(max(value) FILTER (WHERE metric = 'revenue'))
```

### C5 consistency — unit — 公司虧損時，EPS 不會是大小相同的正數，除非標成可疑
```sql
SELECT i.cik, i.accession_number, i.period_type, i.period_end, i.value AS net_income, s.value AS shares, e.value AS eps
FROM pop.sec_financial i JOIN pop.sec_financial s USING (cik, accession_number, period_start, period_end) JOIN pop.sec_financial e USING (cik, accession_number, period_start, period_end)
WHERE i.metric = 'net_income' AND i.value < 0 AND s.metric = 'diluted_shares' AND s.value > 0 AND NOT s.scale_suspect AND e.metric = 'eps_diluted' AND e.unit = i.unit || '/shares'
  AND e.value > 0 AND NOT e.scale_suspect AND abs(i.value / s.value + e.value) <= 0.0051 + 0.02 * e.value
```

### C6 validity — 2004 年起的 8-K，事件日不晚於申報日
```sql
SELECT cik, accession_number, item_code, event_date, filing_date FROM pop.sec_event WHERE event_date > filing_date AND filing_date >= '2004-01-01'
```

### C7 reasonableness — 公司登記的實收資本額大於 0、不超過章定資本額（無面額股的公司沒有章定資本額，是空值）
```sql
SELECT stk_code, version_no, approval_date, authorized_capital, paid_in_capital FROM pop.openfun_company_version
WHERE paid_in_capital <= 0 OR paid_in_capital > authorized_capital
```

### C8 cross-source — 歐噴最新的實收資本額，和證交所／櫃買中心公司基本資料相差不超過兩成
```sql
SELECT v.stk_code, v.approval_date, v.paid_in_capital AS registry, b.paid_in_capital AS exchange
FROM (SELECT DISTINCT ON (stk_code) * FROM pop.openfun_company_version ORDER BY stk_code, version_no DESC) v JOIN pop.company_basic_info_list b USING (stk_code)
WHERE abs(b.paid_in_capital::NUMERIC / nullif(v.paid_in_capital, 0) - 1) > 0.2
```

## 已知限制
- C1：2012 年以來 10,712 份 10-K／10-Q 有 25 份沒有數字列。其中 22 份在 SEC `companyfacts` 完全沒有資料，另外 3 份（T、CHTR、VISN）有資料，但沒有產生新的版本；不是漏抓。CIK 1288776 是 Google Inc. 的舊登記號，2015 年起由 Alphabet（1652044）申報，所以排除。
- C3：兩版互為相反數時，無法從資料判斷哪一版才對，只要求標成可疑。
- C4：Snap-on 的營收含金融收入，最多比成本加毛利多 9%，所以門檻是 15%。
- C7：2026-12-31 查登記原文，7812、6969 是無面額股，資本總額已改成空白，是程式沿用舊值（I080）。原本排除這兩家的例外已拿掉。6968 第 19 版的設立日（2021-02-04）晚於核准日（2020-12-24），原因未查明。
- C8：兩邊更新時間不同，現金增資或減資期間會短暫不一致，目前最大差 13.7%。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-29 | 4／8 PASS，C2、C3、C4、C5 FAIL | [run](../runs/2026-12-29_Q152_r153.md) | 第 153 輪：新題第一次執行。C2～C5 抓到同一類問題 → 開 [I066](../issues/I066-sec-sign-errors-and-revenue-before-eliminations.md)。C1 原版多 1 列（Google Inc. 的舊登記號），排除後 PASS。 |
| 2026-12-30 | 8／8 PASS | 部署後回歸，I065～I073 |
| 2026-12-31 | 7／8 PASS，C7 FAIL | [run](../runs/2026-12-31_Q152_r161.md) | 第 161 輪：C7 拿掉 6969、7812 的例外後抓到 33 列 → [I080](../issues/I080-authorized-capital-kept-after-it-was-withdrawn.md) |
| 2026-12-31 | 8／8 PASS | [run](../runs/2026-12-31_Q152_r162.md) | 第 162 輪：I080 部署後通過 |
