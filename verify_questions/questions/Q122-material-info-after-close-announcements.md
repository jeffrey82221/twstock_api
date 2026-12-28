---
id: Q122
title: 2024-11-11 ～ 11-17 這週，2330、3533、8069 哪些重大訊息在收盤後才發布、最早只能在下一個交易日反應？這 7 天（含週末）是不是每天都有抓到、發言時間對得上 MOPS、更正公告沒有蓋掉原公告？
strategy: event              # §5.1 事件
status: passing
stocks: ["2330", "3533", "8069"]
window: {since: 2024-11-11, until: 2024-11-17}
pop_tables: [raw_market_material_info, material_info]
crawl:
  - seed: market_material_info_day_list
    filters: {}
    order_by: ["spoke_date"]
    since: 2024-11-11
    until: 2024-11-17
    budget: 7                # 每列 = 全市場一天，打 MOPS 一次（最多 2.6 MB）
issues: []
last_run: 2026-12-29
---

## 決策情境
決策時點 T = 公告的 `announced_at`（發言日期＋發言時間）。`session = 'after_close'` → 當天已經不能成交，事件研究的第 0 日用下一個交易日；`before_open`、`trading_hours` → 第 0 日用當天。把收盤後的公告算成當天反應，等於用了還不知道的消息。

**品質目的**：`material_info` 是新表，這題是第一次驗：
1. 完整性：7 天（含週六、週日）raw 都不是 NULL。沒有公告是 `items=[]`，NULL 只代表上游失敗。
2. 時點：每則公告的發言日期 = 抓取日（t05st02 頁面含前一日 17:30 以後的訊息，沒有濾掉就會重複並錯置一天）。
3. 更正：3533 在 11-11 17:30:40 更正 16:22:59 的財報公告，兩則都要在。

golden（MOPS 新版網站「歷史重大訊息」https://mops.twse.com.tw/mops/#/web/t05st01 ，2026-12-24 查詢；與 adapter 用的 t05st02 是不同的查詢介面）：

| 股票 | 發言日期 | 發言時間（序號） |
| --- | --- | --- |
| 3533 | 2024-11-11 | 16:22:59（1）、16:23:19（2）、17:30:40（3，更正） |
| 2330 | 2024-11-11 | 16:54:34（1） |
| 2330 | 2024-11-12 | 18:08:52（1）、18:27:08（2）、18:44:56（3）、18:54:04（4）、19:18:25（5）、19:22:40（6）、19:27:32（7）、19:40:08（8）、19:42:08（9） |

## 決策 SQL
```sql
WITH expected AS (
  SELECT s.stk_code, d::DATE AS as_of
  FROM unnest(ARRAY['2330', '3533', '8069']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2024-11-11', DATE '2024-11-17', INTERVAL '1 day') AS d
)
SELECT e.stk_code, e.as_of, m.announced_at, m.session, m.correction_type, left(m.subject, 40) AS subject,
       CASE WHEN r.material_info IS NULL THEN '資料不足'
            WHEN m.stk_code IS NULL THEN '當天沒有公告'
            WHEN m.session = 'after_close' THEN '第 0 日 = 下一個交易日'
            ELSE '第 0 日 = 當天（休市日順延）' END AS event_day_rule
FROM expected e
LEFT JOIN pop.raw_market_material_info r ON r.spoke_date = e.as_of
LEFT JOIN pop.material_info m ON m.as_of = e.as_of AND m.stk_code = e.stk_code
ORDER BY e.stk_code, e.as_of, m.announced_at
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 7 天（含週末）raw 都有回應，則數 = 攤平後的列數
```sql
SELECT d::DATE AS spoke_date, r.material_info->>'count' AS raw_count,
       (SELECT count(*) FROM pop.material_info m WHERE m.as_of = d::DATE) AS flattened
FROM generate_series(DATE '2024-11-11', DATE '2024-11-17', INTERVAL '1 day') AS d
LEFT JOIN pop.raw_market_material_info r ON r.spoke_date = d::DATE
WHERE r.material_info IS NULL
   OR (r.material_info->>'is_complete')::BOOLEAN IS NOT TRUE
   OR (r.material_info->>'count')::INT <> (SELECT count(*) FROM pop.material_info m WHERE m.as_of = d::DATE)
```

### C2 accuracy — 2330、3533 的公告時間與序號 = MOPS 新版網站（雙向比對，多一則或少一則都算違規）
```sql
WITH g(stk_code, as_of, spoke_time, seq_no) AS (VALUES
  ('3533', DATE '2024-11-11', '16:22:59', 1), ('3533', DATE '2024-11-11', '16:23:19', 2),
  ('3533', DATE '2024-11-11', '17:30:40', 3), ('2330', DATE '2024-11-11', '16:54:34', 1),
  ('2330', DATE '2024-11-12', '18:08:52', 1), ('2330', DATE '2024-11-12', '18:27:08', 2),
  ('2330', DATE '2024-11-12', '18:44:56', 3), ('2330', DATE '2024-11-12', '18:54:04', 4),
  ('2330', DATE '2024-11-12', '19:18:25', 5), ('2330', DATE '2024-11-12', '19:22:40', 6),
  ('2330', DATE '2024-11-12', '19:27:32', 7), ('2330', DATE '2024-11-12', '19:40:08', 8),
  ('2330', DATE '2024-11-12', '19:42:08', 9)),
p AS (
  SELECT stk_code, as_of, spoke_time, seq_no FROM pop.material_info
  WHERE (stk_code, as_of) IN (('3533', DATE '2024-11-11'), ('2330', DATE '2024-11-11'), ('2330', DATE '2024-11-12')))
SELECT 'missing' AS problem, x.* FROM (SELECT * FROM g EXCEPT SELECT * FROM p) AS x
UNION ALL
SELECT 'extra' AS problem, y.* FROM (SELECT * FROM p EXCEPT SELECT * FROM g) AS y
```
可比對列數（預期 13）：
```sql
SELECT count(*) FROM pop.material_info
WHERE (stk_code, as_of) IN (('3533', DATE '2024-11-11'), ('2330', DATE '2024-11-11'), ('2330', DATE '2024-11-12'))
```

### C3 point-in-time — 全表：發言日期 = 抓取日、公告時間不在未來、時段標記與時鐘一致
MOPS 早期少數公告沒有記錄時間（值為 `0`，例：1993-06-15 的 2015），三個時間欄都要是 NULL，不可變成午夜；2000 年以後缺時間一律算違規。
```sql
SELECT stk_code, as_of, spoke_date, announced_at, session
FROM pop.material_info
WHERE spoke_date IS DISTINCT FROM as_of
   OR (announced_at IS NULL) <> (spoke_time IS NULL)
   OR (spoke_time IS NULL AND as_of >= DATE '2000-01-01')
   OR announced_at > (now() AT TIME ZONE 'Asia/Taipei')
   OR session IS DISTINCT FROM CASE WHEN spoke_time IS NULL THEN NULL
                                    WHEN spoke_time < '09:00:00' THEN 'before_open'
                                    WHEN spoke_time <= '13:30:00' THEN 'trading_hours'
                                    ELSE 'after_close' END
```

### C4 uniqueness — 全表：同一公司、同一時間、同一序號只有一列（前一晚的公告沒有重複入庫）
```sql
SELECT stk_code, spoke_date, spoke_time, seq_no, count(*) AS n
FROM pop.material_info
GROUP BY stk_code, spoke_date, spoke_time, seq_no
HAVING count(*) > 1
```

### C5 internal — 3533 的更正公告和原公告並存，而且更正較晚
```sql
SELECT count(*) FILTER (WHERE correction_type IS NULL AND spoke_time = '16:22:59') AS original,
       count(*) FILTER (WHERE correction_type = '更正' AND spoke_time = '17:30:40') AS corrected
FROM pop.material_info
WHERE stk_code = '3533' AND as_of = DATE '2024-11-11'
HAVING count(*) FILTER (WHERE correction_type IS NULL AND spoke_time = '16:22:59') <> 1
    OR count(*) FILTER (WHERE correction_type = '更正' AND spoke_time = '17:30:40') <> 1
```

### C6 validity — 全表：代號、主旨、說明不是空的，市場別在已知清單內
```sql
SELECT stk_code, as_of, spoke_time, market
FROM pop.material_info
WHERE coalesce(stk_code, '') = '' OR coalesce(subject, '') = '' OR coalesce(description, '') = ''
   OR market IS NULL OR market NOT IN ('sii', 'otc', 'rotc', 'pub')
```

## 已知限制
- `session` 只看時鐘（現行 09:00–13:30），不知道休市日；「下一個交易日」要用 `ohlcv_daily` 的交易日曆算。
- `company_name`、`market` 是 MOPS 現在的值，不要拿來篩歷史母體。
- 序號可以不連續（例：8069 2008-12-30 只有序號 2，MOPS 網站也是），所以不寫「序號連續」的斷言。
- `correction_type` 由主旨文字判斷，主旨沒寫「更正」「補充」的修改抓不到。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-24 | 試跑 | — | 出題（未部署共享 DB）：獨立拋棄式 Postgres（pg_ivm，port 55432）以分支 SQL 建 76 個 pop 物件，經分支 API（port 5003）實際爬取；C1–C6 全部 0 違規，C2 可比對 13 |
| 2026-12-29 | C1–C6 皆 0 列（PASS） | [run](../runs/2026-12-29_Q122_r149.md) | 第 149 輪第一次正式執行；補 7 列，C2 可比對 13 |
