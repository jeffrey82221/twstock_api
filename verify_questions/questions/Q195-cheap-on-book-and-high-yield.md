---
id: Q195
title: 股價淨值比低於 1.5、殖利率高於 6% 的台股，是真的便宜，還是換股之後數字沒跟上？
strategy: 價值
status: passing
stocks: []
window: {since: 2017-01-03, until: 2026-12-04}
pop_tables: [company_valuation, company_valuation_monthly_list, foreign_ownership, company_basic_info_list]
crawl: []                    # 第 162 輪的分層抽樣，唯讀
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：取樣日收盤後。

**決策規則**：本益比在 0～15、股價淨值比低於 1.5、殖利率高於 6% → 列入候選。三個比率的每股基準狀態都要是 `ok`，其他狀態先不判斷。

股數大幅變動前後，官方的每股盈餘、每股淨值、每股股利不會同一天換成新股數。例如寶雅換股後，淨值比有一段時間低了約 10 倍，看起來很便宜。

## 決策 SQL
```sql
SELECT stk_code, data_date, per, pbr, dividend_yield_pct, per_basis_status, pbr_basis_status, dividend_yield_basis_status,
       CASE WHEN per IS NULL OR pbr IS NULL OR dividend_yield_pct IS NULL THEN '資料不足' WHEN per_basis_status = 'ok' AND pbr_basis_status = 'ok' AND dividend_yield_basis_status = 'ok' THEN CASE WHEN per BETWEEN 0 AND 15 AND pbr < 1.5 AND dividend_yield_pct > 6 THEN 'candidate' ELSE 'pass' END ELSE '每股基準有疑問，不判斷' END AS verdict
FROM pop.company_valuation ORDER BY data_date DESC, stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每個取樣日都有估值列；沒有收盤價的列都寫明原因（剛掛牌 62 天內官方表還沒列的除外）
```sql
SELECT s.stk_code, s.valuation_date FROM pop.company_valuation_monthly_list s LEFT JOIN pop.company_valuation v ON v.stk_code = s.stk_code AND v.as_of = s.valuation_date WHERE v.stk_code IS NULL OR (v.close_price IS NULL AND v.reason IS NULL AND NOT EXISTS (SELECT 1 FROM pop.company_basic_info_list b WHERE b.stk_code = s.stk_code AND s.valuation_date - b.listing_date BETWEEN 0 AND 62))
```

### C2 uniqueness — 同一家公司同一個取樣日只有一列
```sql
SELECT stk_code, as_of, count(*) FROM pop.company_valuation GROUP BY 1, 2 HAVING count(*) > 1
```

### C3 consistency — 同一個財報季內股數變動超過 20%、每股淨值卻沒有調整的列，淨值比都標成 `shares_changed`
```sql
WITH v AS (SELECT stk_code, data_date, financial_report_period AS f, estimated_shares AS s, close_price / NULLIF(pbr, 0) AS b, pbr_basis_status AS st, first_value(estimated_shares) OVER w AS s0, first_value(close_price / NULLIF(pbr, 0)) OVER w AS b0 FROM pop.company_valuation WHERE financial_report_period IS NOT NULL AND pbr > 0 WINDOW w AS (PARTITION BY stk_code, financial_report_period ORDER BY data_date))
SELECT stk_code, data_date, f, round(s / s0, 2) AS shares_ratio, round(b / b0, 2) AS bvps_ratio, st FROM v WHERE abs(s / s0 - 1) > 0.2 AND abs(b / b0 - 1) < 0.05 AND st IS DISTINCT FROM 'shares_changed'
```
可比對列數：
```sql
SELECT count(*) FROM (SELECT data_date, min(data_date) OVER (PARTITION BY stk_code, financial_report_period) AS d0 FROM pop.company_valuation WHERE financial_report_period IS NOT NULL AND pbr > 0) t WHERE data_date > d0
```

### C4 reasonableness — 殖利率超過 100%（股利比股價高）的列都有警示
```sql
SELECT stk_code, data_date, dividend_yield_pct, dividend_yield_basis_status FROM pop.company_valuation WHERE dividend_yield_pct > 100 AND dividend_yield_basis_status IS DISTINCT FROM 'dividend_exceeds_price'
```

### C5 validity — 本益比與淨值比不是 0 或負數，殖利率不是負數（虧損公司應該是空值）
```sql
SELECT stk_code, data_date, per, pbr, dividend_yield_pct FROM pop.company_valuation WHERE per <= 0 OR pbr <= 0 OR dividend_yield_pct < 0
```

### C6 internal — 每股盈餘、每股淨值、每股股利乘回比率等於收盤價，市值等於收盤價乘股數
```sql
SELECT stk_code, data_date FROM pop.company_valuation
WHERE (per > 0 AND abs(eps_ttm - close_price / per) > 0.02 + 0.01 * abs(eps_ttm)) OR (pbr > 0 AND abs(bvps - close_price / pbr) > 0.02 + 0.01 * bvps)
   OR abs(dps - close_price * dividend_yield_pct / 100) > 0.02 + 0.01 * dps OR abs(market_cap - close_price * estimated_shares) > 1
```

### C7 point-in-time — 估值日不晚於取樣日，而且最多早 31 天
```sql
SELECT stk_code, as_of, data_date FROM pop.company_valuation WHERE data_date > as_of OR as_of - data_date > 31
```

### C8 cross-source — 外資持股比率等於外資股數除以發行股數，外資股數不超過發行股數（股數的分母可信）
```sql
SELECT stk_code, data_date FROM pop.foreign_ownership WHERE issued_shares > 0 AND (foreign_investment_shares > issued_shares OR abs(foreign_investment_ratio_pct - 100 * foreign_investment_shares / issued_shares) > 0.011)
```

### C9 temporal — 本益比單獨一次跳開（和前後兩次取樣都差 5 倍以上，各在 100 天內）的列都有警示
```sql
WITH v AS (SELECT stk_code, data_date, per, per_basis_status AS st, lag(per) OVER w AS p0, lead(per) OVER w AS p1, lag(data_date) OVER w AS d0, lead(data_date) OVER w AS d1 FROM pop.company_valuation WINDOW w AS (PARTITION BY stk_code ORDER BY data_date))
SELECT stk_code, data_date, per, p0, p1, st FROM v WHERE per > 0 AND st NOT IN ('eps_moved_5x', 'shares_changed') AND data_date - d0 <= 100 AND d1 - data_date <= 100
  AND ((per > 5 * p0 AND per > 5 * p1) OR (per < p0 / 5 AND per < p1 / 5))
```
可比對列數：
```sql
SELECT count(*) FROM (SELECT per, lag(per) OVER w AS p0, lead(per) OVER w AS p1, data_date - lag(data_date) OVER w AS g0, lead(data_date) OVER w - data_date AS g1 FROM pop.company_valuation WINDOW w AS (PARTITION BY stk_code ORDER BY data_date)) t WHERE per > 0 AND p0 > 0 AND p1 > 0 AND g0 <= 100 AND g1 <= 100
```

### C10 validity — 有收盤價的列都有四個狀態，而且只用文件列出的值
```sql
SELECT stk_code, data_date, shares_status, per_basis_status, pbr_basis_status, dividend_yield_basis_status FROM pop.company_valuation WHERE close_price IS NOT NULL
  AND (COALESCE(shares_status, '') NOT IN ('ok', 'changed', 'suspect', 'unknown') OR COALESCE(per_basis_status, '') NOT IN ('ok', 'shares_changed', 'eps_moved_5x', 'no_value', 'unknown')
   OR COALESCE(pbr_basis_status, '') NOT IN ('ok', 'shares_changed', 'no_value', 'unknown') OR COALESCE(dividend_yield_basis_status, '') NOT IN ('ok', 'shares_changed', 'dividend_exceeds_price', 'no_value', 'unknown'))
```

## 已知限制
- 第 165 輪起，C3、C4、C9 從「不可以有失真的列」改成「失真的列都要有警示」：官方原值刻意保留（I087），原本的寫法永遠不會通過。
- C4 原本的門檻 30% 太嚴：全市場有真的 20%～64% 的殖利率。30%～100% 的失真要靠 `shares_changed` 標示，C4 不檢查。
- `unknown` 表示沒有財報季別或缺比較資料，無法判斷，不代表沒問題。
- C9 要有下一次取樣才能判斷，是事後檢查，不能當成決策當天的規則。
- C3 只比同一季裡抽到的日子；整季都在換股之後才抽到的，抓不出來。上櫃 2025 年以前沒有財報季別，不檢查。
- 官方原表就是這些數字（2026-12-31 對照櫃買三天），所以是來源的限制，不是抓錯。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 6／9 PASS，C3、C4、C9 FAIL | [run](../runs/2026-12-31_Q195_r164.md) | 第 164 輪：新題第一次執行 |
| 2026-12-31 | 10／10 PASS | [run](../runs/2026-12-31_Q195_r165.md) | 第 165 輪：I087 部署後重跑；改寫前的斷言仍是 6／9，違規的 6 列都有警示；C3、C4、C9 改寫，加 C10 |
