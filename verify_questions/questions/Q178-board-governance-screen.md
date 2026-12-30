---
id: Q178
title: 選股時要排除公司治理薄弱的公司：誰的獨立董事太少、誰沒有監督機制？
strategy: governance
status: passing
stocks: []
window: {}
pop_tables: [openfun_company_board_seat, openfun_company, openfun_company_version]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：任一交易日。

**決策規則**：獨立董事少於 3 席或低於五分之一就列入觀察，不加碼。職稱讀錯會把正常的公司排除掉，不判斷。

## 決策 SQL
```sql
WITH l AS (SELECT DISTINCT ON (stk_code) stk_code, version_no FROM pop.openfun_company_board_seat ORDER BY stk_code, version_no DESC)
SELECT b.stk_code, count(*) FILTER (WHERE title ~ '董事') AS directors, count(*) FILTER (WHERE is_independent) AS independent, count(*) FILTER (WHERE title ~ '監察人') AS supervisors FROM pop.openfun_company_board_seat b JOIN l USING (stk_code, version_no) GROUP BY 1 HAVING count(*) FILTER (WHERE is_independent) < 3 OR count(*) FILTER (WHERE is_independent) < count(*) FILTER (WHERE title ~ '董事') / 5.0 ORDER BY 3, 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每家本國公司的最新名單至少 5 席，席次編號連續
```sql
WITH l AS (SELECT DISTINCT ON (stk_code) stk_code, version_no FROM pop.openfun_company_board_seat ORDER BY stk_code, version_no DESC), b AS (SELECT s.* FROM pop.openfun_company_board_seat s JOIN l USING (stk_code, version_no)) SELECT c.stk_code, count(b.seat_no) AS seats, max(b.seat_no) AS last_seat FROM pop.openfun_company c LEFT JOIN b USING (stk_code) WHERE c.found AND NOT EXISTS (SELECT 1 FROM pop.openfun_company_version v WHERE v.stk_code = c.stk_code AND v.company_name ~ '^(英屬|開曼|蓋曼|美商)') GROUP BY 1 HAVING count(b.seat_no) < 5 OR max(b.seat_no) <> count(b.seat_no)
```

### C2 validity — 職稱都是登記制度裡的職稱
```sql
SELECT stk_code, version_no, seat_no, title FROM pop.openfun_company_board_seat WHERE NOT is_vacant AND (stk_code, version_no) <> ('6498', 15) AND (title IS NULL OR title !~ '^(董事長|副董事長|董事|獨立董事|常務董事|常務董事\(獨立董事\)|監察人|常駐監察人|常務監察人|執行董事|董事兼.*)$')
```

### C3 reasonableness — 每家公司不是有 2 席以上獨立董事，就是有監察人
```sql
WITH l AS (SELECT DISTINCT ON (stk_code) stk_code, version_no FROM pop.openfun_company_board_seat ORDER BY stk_code, version_no DESC), b AS (SELECT s.* FROM pop.openfun_company_board_seat s JOIN l USING (stk_code, version_no)) SELECT stk_code, count(*) FILTER (WHERE is_independent) AS independent, count(*) FILTER (WHERE title ~ '監察人') AS supervisors FROM b GROUP BY 1 HAVING count(*) FILTER (WHERE is_independent) < 2 AND count(*) FILTER (WHERE title ~ '監察人') = 0
```

### C4 uniqueness — 每家公司最多一位董事長
```sql
WITH l AS (SELECT DISTINCT ON (stk_code) stk_code, version_no FROM pop.openfun_company_board_seat ORDER BY stk_code, version_no DESC), b AS (SELECT s.* FROM pop.openfun_company_board_seat s JOIN l USING (stk_code, version_no)) SELECT stk_code, count(*) FILTER (WHERE title = '董事長') AS chairs FROM b GROUP BY 1 HAVING count(*) FILTER (WHERE title = '董事長') > 1
```

### C5 internal — 獨立董事的標記和職稱一致
```sql
SELECT stk_code, version_no, seat_no, title, is_independent FROM pop.openfun_company_board_seat WHERE is_independent IS DISTINCT FROM (coalesce(title, '') ~ '獨立董事') AND NOT is_vacant
```

## 已知限制
- 境外公司（名稱以英屬、開曼、蓋曼、美商開頭，22 家）的登記資料沒有董監名單，C1 不計。
- 6498 第 15 版（2022-07）上游把一席登記成「--請選擇--」、獨立董事都登記成董事，9 天後更正，C2 不計這一版。
- 3718 是 2026-09 新設的控股公司，登記的是監察人，沒有獨立董事。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-30 | 5／5 PASS | [run](../runs/2026-12-30_Q178_r160.md) | 第 160 輪：新題第一次執行 |
