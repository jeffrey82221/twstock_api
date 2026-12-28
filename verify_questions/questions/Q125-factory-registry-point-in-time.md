---
id: Q125
title: 用登記工廠名錄選股時，有沒有用到決策日還看不到的資料？第一份快照以前的日期是不是明確回「沒有資料」，而不是拿現在的名錄回填？
strategy: event              # §5.1 事件
status: passing
stocks: ["2330", "2317", "3324"]
window: {since: 2026-12-25}
pop_tables: [raw_factory_registry, listed_company_factory]
crawl:
  - seed: factory_registry_snapshot_list
    filters: {}
    order_by: ["available_date"]
    since: 2026-12-25
    budget: 1
issues: []
last_run: 2026-12-29
---

## 決策情境
決策時點 T：第一份快照的前一天、第一份快照當天、最新一份快照當天。每個 T 只能用 `available_date <= T` 的最新一份快照。第一份快照以前一律是「沒有資料」：名錄沒有歷史版本，核准日期再早，也不代表當時已經知道。

**品質目的**：登記核准日期多半早於快照很多年。用核准日期當可用日，等於把現在的名錄（已排除歇業的工廠）套到過去，會有存活者偏差與前視偏差。

## 決策 SQL
```sql
WITH bounds AS (SELECT min(available_date) AS first_day, max(available_date) AS last_day FROM pop.raw_factory_registry),
t AS (
  SELECT first_day - 1 AS t FROM bounds UNION SELECT first_day FROM bounds UNION SELECT last_day FROM bounds),
expected AS (SELECT unnest(ARRAY['2330', '2317', '3324']) AS stk_code),
used AS (
  SELECT t.t, (SELECT max(r.available_date) FROM pop.raw_factory_registry r
               WHERE r.available_date <= t.t AND r.factory_registry IS NOT NULL) AS available_date
  FROM t)
SELECT u.t, e.stk_code, u.available_date, count(f.factory_id) AS factories,
       CASE WHEN u.available_date IS NULL THEN '沒有資料（早於第一份快照）' ELSE '可用' END AS decision
FROM used u CROSS JOIN expected e
LEFT JOIN pop.listed_company_factory f ON f.available_date = u.available_date AND f.stk_code = e.stk_code
GROUP BY u.t, e.stk_code, u.available_date
ORDER BY u.t, e.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 point-in-time — 取得日不早於資料月份的月底，也不在未來
```sql
SELECT DISTINCT available_date, data_month_end
FROM pop.listed_company_factory
WHERE available_date < data_month_end OR available_date > (now() AT TIME ZONE 'Asia/Taipei')::date
```

### C2 point-in-time — 快照不是事後補的：第一次抓取不早於取得日，也不晚於取得日之後 14 天
```sql
SELECT r.available_date, (f.first_at AT TIME ZONE 'Asia/Taipei')::date AS first_fetch
FROM pop.raw_factory_registry r
LEFT JOIN job_control.fetch_record f
  ON f.url LIKE '%/api/factory-registry/listed-factories?available_date=' || r.available_date::text
WHERE f.first_at IS NULL
   OR (f.first_at AT TIME ZONE 'Asia/Taipei')::date NOT BETWEEN r.available_date AND r.available_date + 14
```

### C3 validity — 核准日期不晚於取得日（晚於取得日的是上游錯值，要是 NULL）
```sql
SELECT available_date, stk_code, factory_id, establishment_approval_date, registration_approval_date
FROM pop.listed_company_factory
WHERE establishment_approval_date > available_date OR registration_approval_date > available_date
```

### C4 uniqueness — 相鄰兩份快照的內容不同（同一版本沒有重複存）
```sql
SELECT available_date, sha FROM (
  SELECT available_date, factory_registry->>'source_sha256' AS sha,
         lag(factory_registry->>'source_sha256') OVER (ORDER BY available_date) AS previous
  FROM pop.raw_factory_registry WHERE factory_registry IS NOT NULL) AS s
WHERE sha = previous
```

## 已知限制
- 只有一份快照時，C4 沒有可比對的列；第二份快照以後才有意義。
- 工廠從新快照消失，可能是歇業、註銷，也可能是登記的統編改變；名錄不說明原因。
- 超過 14 天才把快照寫進資料庫時 C2 會列出來：快照本身的取得日仍然正確，查明後記在歷次結果。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-25 | 試跑 | — | 出題（未部署共享 DB）：獨立拋棄式 Postgres（pg_ivm，port 55432）＋分支 API（port 5003）；C1–C4 全部 0 違規；第一份快照前一天的 3 檔都回「沒有資料」。只有一份快照，C4 還沒有可比對的列 |
| 2026-12-29 | 4／4 PASS | [run](../runs/2026-12-29_Q125_r150.md) | 第 150 輪第一次正式執行 |
