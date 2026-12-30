---
id: Q181
title: 公司宣布買回庫藏股是利多嗎？宣布之後有沒有真的執行、註銷？
strategy: event
status: passing
stocks: []
window: {}
pop_tables: [openfun_material_info, openfun_company_version]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一交易日。

**決策規則**：宣布買回、期滿公告也有執行，而且註銷後股本真的減少，才算利多。查不到後續公告就不判斷。

## 決策 SQL
```sql
SELECT stk_code, spoke_date, subject FROM pop.openfun_material_info WHERE clause = 35 AND subject ~ '董事會.*(決議|通過).*買回' ORDER BY spoke_date DESC, stk_code LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每年至少 95% 的買回決議，90 天內有執行情形的公告
```sql
WITH b AS (SELECT DISTINCT stk_code, spoke_date AS d FROM pop.openfun_material_info WHERE clause = 35 AND subject ~ '董事會.*(決議|通過).*買回' AND subject !~ '註銷|轉讓|子公司|更正|補充|公司債|特別股|消除|收回|限制|新股' AND spoke_date BETWEEN '2018-01-01' AND '2026-08-31'), e AS MATERIALIZED (SELECT DISTINCT stk_code, spoke_date AS d FROM pop.openfun_material_info WHERE subject ~ '買回|庫藏股' AND subject ~ '屆滿|執行|完成|期滿|完畢|結果' AND spoke_date >= '2018-01-01'), z AS (SELECT b.stk_code, b.d, min(e.d) AS done FROM b LEFT JOIN e ON e.stk_code = b.stk_code AND e.d BETWEEN b.d + 1 AND b.d + 90 GROUP BY 1, 2)
SELECT extract(year FROM d)::int AS y, count(*) AS n, count(done) AS finished FROM z GROUP BY 1 HAVING count(done) < 0.95 * count(*)
```

### C2 reasonableness — 2015-08、2020-03、2025-04 三次大跌的月份，買回決議是平常月份的 3 倍以上
```sql
WITH m AS (SELECT to_char(spoke_date, 'YYYY-MM') AS m, count(*) AS n FROM pop.openfun_material_info WHERE clause = 35 AND subject ~ '董事會.*(決議|通過).*買回' AND subject !~ '註銷|轉讓|子公司|更正|補充|公司債|特別股|消除|收回|限制|新股' GROUP BY 1), k AS (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY n) AS mid FROM m) SELECT g.m, m.n, k.mid FROM (VALUES ('2015-08'), ('2020-03'), ('2025-04')) AS g(m) CROSS JOIN k LEFT JOIN m USING (m) WHERE coalesce(m.n, 0) < 3 * k.mid
```

### C3 cross-source — 註銷減資公告寫的減資後實收資本額，至少 97% 在公司登記裡有一模一樣的金額
```sql
WITH e AS (SELECT DISTINCT stk_code, spoke_date AS d, description FROM pop.openfun_material_info WHERE subject ~ '庫藏股' AND subject ~ '減資.*變更登記完成' AND subject !~ '子公司|新股' AND spoke_date BETWEEN '2020-01-01' AND '2026-09-30' AND description ~ '[0-9]{1,3}(,[0-9]{3}){2,}' AND EXISTS (SELECT 1 FROM pop.openfun_company_version v WHERE v.stk_code = openfun_material_info.stk_code)),
z AS (SELECT e.d, EXISTS (SELECT 1 FROM pop.openfun_company_version v WHERE v.stk_code = e.stk_code AND v.approval_date BETWEEN e.d - 200 AND e.d + 30 AND e.description LIKE '%' || to_char(v.paid_in_capital, 'FM999,999,999,999,999') || '%') AS same FROM e)
SELECT count(*) AS n, count(*) FILTER (WHERE same) AS same FROM z HAVING count(*) < 100 OR count(*) FILTER (WHERE same) < 0.97 * count(*)
```

### C4 point-in-time — 公告日等於發言時間的日期，也不晚於取樣日
```sql
SELECT stk_code, spoke_date, seq_no, announced_at FROM pop.openfun_material_info WHERE clause = 35 AND (announced_at::date <> spoke_date OR as_of < spoke_date)
```

### C5 uniqueness — 同一家公司同一時間沒有主旨相同的重複公告
```sql
SELECT stk_code, announced_at, subject, count(DISTINCT seq_no) FROM pop.openfun_material_info WHERE clause = 35 GROUP BY 1, 2, 3 HAVING count(*) > 1
```

## 已知限制
- C3 不要求 100%：同時有可轉債轉換時，登記的金額會多一點（例如 6464、2231）。
- 買回決議用主旨判斷，不含註銷、轉讓、公司債與子公司。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-30 | 5／5 PASS | [run](../runs/2026-12-30_Q181_r160.md) | 第 160 輪：新題第一次執行 |
