---
id: Q189
title: 董事長和大股東持股高的公司值得投資嗎？董監持股的數字可靠嗎？
strategy: 體質
status: passing
stocks: []
window: {}
pop_tables: [openfun_company_board_seat, openfun_company_version]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：公司變更登記被公開查到之後。

**決策規則**：法人董事持股占實收資本 10% 以上才算大股東坐鎮。持股超過公司全部股數的，不判斷。

## 決策 SQL
```sql
SELECT b.stk_code, b.represented_entity, b.shares, round(b.shares * 1000.0 / v.paid_in_capital, 1) AS pct_at_par_10 FROM pop.openfun_company_board_seat b JOIN pop.openfun_company_version v USING (stk_code, version_no) WHERE b.title = '董事長' AND b.stk_code IN ('2330', '2317', '2412', '1301', '2603') AND v.available_date >= DATE '2026-01-01' ORDER BY b.stk_code, b.version_no DESC LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 至少 99% 的董監名單有董事長
```sql
SELECT count(*) AS lists, count(*) FILTER (WHERE chairs = 0) AS without FROM (SELECT count(*) FILTER (WHERE title = '董事長') AS chairs FROM pop.openfun_company_board_seat GROUP BY stk_code, version_no) z HAVING count(*) FILTER (WHERE chairs = 0) > 0.01 * count(*)
```

### C2 uniqueness — 同一份名單的席次不重複，出現兩位董事長的名單不超過 0.1%
```sql
WITH l AS (SELECT stk_code, version_no, count(*) - count(DISTINCT seat_no) AS repeated, count(*) FILTER (WHERE title = '董事長') AS chairs FROM pop.openfun_company_board_seat GROUP BY 1, 2) SELECT count(*) AS lists, count(*) FILTER (WHERE repeated > 0) AS repeated, count(*) FILTER (WHERE chairs > 1) AS two_chairs FROM l HAVING count(*) FILTER (WHERE repeated > 0) > 0 OR count(*) FILTER (WHERE chairs > 1) > 0.001 * count(*)
```

### C3 accuracy — 台積電 2026 年 4 月時有 10 席董事、7 席獨立董事，國發基金持有 1,653,709,980 股
```sql
-- 出處：台積電 2026-04-16 的 20-F（0001628280-26-025362）Item 6 與 Item 7，SEC EDGAR，讀取於 2026-12-31
WITH v AS (SELECT version_no FROM pop.openfun_company_board_seat WHERE stk_code = '2330' AND available_date <= DATE '2026-04-16' ORDER BY version_no DESC LIMIT 1), b AS (SELECT count(*) AS seats, count(*) FILTER (WHERE is_independent) AS independent, max(shares) FILTER (WHERE represented_entity ~ '國家發展基金') AS fund FROM pop.openfun_company_board_seat JOIN v USING (version_no) WHERE stk_code = '2330' AND NOT is_vacant)
SELECT seats, independent, fund FROM b WHERE (seats, independent, fund) IS DISTINCT FROM (10::bigint, 7::bigint, 1653709980::bigint)
```

可比對列數：
```sql
SELECT count(*) AS comparable FROM pop.openfun_company_board_seat WHERE stk_code = '2330' AND available_date <= DATE '2026-04-16'
```

### C4 reasonableness — 沒有一席的持股超過公司歷來最大的實收資本額（元），同時又是同一席前後各版的 8 倍以上
```sql
WITH s AS (SELECT b.stk_code, b.version_no, b.seat_no, b.title, b.represented_entity, b.shares, m.paid_in_capital, b.available_date, lag(b.shares) OVER w AS before, lead(b.shares) OVER w AS after FROM pop.openfun_company_board_seat b JOIN (SELECT stk_code, max(paid_in_capital) AS paid_in_capital FROM pop.openfun_company_version GROUP BY 1) m USING (stk_code) WHERE b.shares > 0 WINDOW w AS (PARTITION BY b.stk_code, b.title, coalesce(b.represented_entity, b.seat_no::text) ORDER BY b.version_no, b.seat_no))
SELECT stk_code, version_no, seat_no, shares, before, after, paid_in_capital, available_date FROM s WHERE shares > paid_in_capital AND coalesce(before, after) IS NOT NULL AND shares >= 8 * coalesce(before, 0) AND shares >= 8 * coalesce(after, 0)
```

### C5 validity — 職稱是登記用的職稱，不是空字串或「請選擇」（沒填寫的是空值）
```sql
SELECT stk_code, version_no, seat_no, title FROM pop.openfun_company_board_seat WHERE title !~ '(董事|監察人)' OR title ~ '請選擇'
```

### C6 point-in-time — 名單的可用日等於那一版登記的可用日，不早於核准日
```sql
SELECT b.stk_code, b.version_no, b.available_date, v.available_date AS version_available, b.approval_date FROM pop.openfun_company_board_seat b LEFT JOIN pop.openfun_company_version v USING (stk_code, version_no) WHERE v.stk_code IS NULL OR b.available_date IS DISTINCT FROM v.available_date OR b.approval_date > b.available_date
```

### C7 precision — 持股記到 1 股：剛好是 1,000 股倍數的不超過三成
```sql
SELECT count(*) AS n, count(*) FILTER (WHERE shares % 1000 = 0) AS lots FROM pop.openfun_company_board_seat WHERE shares > 0 HAVING count(*) FILTER (WHERE shares % 1000 = 0) > 0.3 * count(*)
```

### C8 internal — 標成獨立董事的席次，職稱也寫獨立董事，代表法人的不超過 0.5%
```sql
SELECT count(*) AS independent, count(*) FILTER (WHERE title NOT LIKE '%獨立董事%') AS other_title, count(*) FILTER (WHERE represented_entity IS NOT NULL) AS with_entity FROM pop.openfun_company_board_seat WHERE is_independent OR title LIKE '%獨立董事%' HAVING count(*) FILTER (WHERE is_independent IS NOT TRUE OR title NOT LIKE '%獨立董事%') > 0 OR count(*) FILTER (WHERE represented_entity IS NOT NULL) > 0.005 * count(*)
```

可比對列數：
```sql
SELECT count(*) AS comparable FROM pop.openfun_company_board_seat WHERE is_independent
```

## 已知限制
- 持股是登記時（通常是選任時）的股數，之後買賣不會更新，不能當成目前持股。
- 有 15 份名單同時有新舊兩位董事長（例如台積電 2021-07），是交接時登記原文就這樣寫，下一版恢復一位。
- 81 席獨立董事（0.1%）在登記原文有代表法人，法規不允許，屬於登記端的錯。
- C4 和歷來最大的資本額比，不和同一版比：現觀科（6906）2020-06 以前的資本額登成千元，和同一版比會把一席正確的持股當成錯。
- C4 只抓得到離譜的錯：沛亨 2019-01 的一席比前後版本多一個 0，但沒有超過實收資本額，抓不到。
- 決策 SQL 的比率假設面額 10 元，面額不同的公司（例如長科 6548）不適用。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 6／8 PASS，C4、C5 FAIL | [run](../runs/2026-12-31_Q189_r161.md) | 第 161 輪：新題第一次執行；I077、I078 |
| 2026-12-31 | 8／8 PASS | [run](../runs/2026-12-31_Q189_r162.md) | 第 162 輪：I077、I078 部署後通過 |
