---
id: Q061
title: 2330 最新取樣日的新聞數（link 去重）是否比前 6 個月平均高 50% 以上？新聞的 raw 拿不到時都是「沒有新聞」、連結與標題有效、日期不超前嗎？
strategy: event              # §5.1 事件
status: passing
stocks: ["2330"]
window: {since: 2025-12-01, until: 2026-11-30}
pop_tables: [finmind_news, raw_finmind_news]
crawl:                       # 2026-12-05 資料庫清空後改成自足（README §10.7）
  - seed: finmind_news_monthly_list
    filters: {stk_code: ["2330"]}
    order_by: ["month_start_date"]
    since: 2025-12-01
    until: yesterday         # 今天的取樣日當天還沒結束，新聞數會凍結成半天（I037 同類）
    budget: 13               # 2025-12 ～ 2026-11 每月 5 日（FinMind 上限 20）  # 2026-12-21 第 142 輪：重建缺口 13 列，原 12
issues: []
last_run: 2026-12-05
---

## 決策情境
2026-11-05 的新聞數（同一 link 只算一次，[I018](../issues/I018-finmind-news-duplicates-single-day.md)）> 前 6 個取樣日平均的 1.5 倍 → 「熱度異常」，查有沒有重大訊息再決定是否調整部位；否則不判斷。

邊界案例：FinMind 每月只收取樣日當天的新聞（[I018](../issues/I018-finmind-news-duplicates-single-day.md)），所以是「取樣日」的熱度，不是整月；同一篇文章有多個標題版本（[I018](../issues/I018-finmind-news-duplicates-single-day.md)），必須 link 去重。

## 決策 SQL
```sql
WITH n AS (
  SELECT as_of, count(DISTINCT link) AS links FROM pop.finmind_news
  WHERE stk_code = '2330' AND as_of >= DATE '2026-05-01' GROUP BY as_of
)
SELECT (SELECT links FROM n WHERE as_of = DATE '2026-11-05') AS latest_links,
       round((SELECT avg(links) FROM n WHERE as_of < DATE '2026-11-05'), 1) AS prior_6_avg,
       CASE WHEN (SELECT links FROM n WHERE as_of = DATE '2026-11-05') > 1.5 * (SELECT avg(links) FROM n WHERE as_of < DATE '2026-11-05')
            THEN '熱度異常' ELSE '不判斷' END AS signal
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 availability — 拿不到的新聞 raw（NULL 或 found≠true），最近一次 HTTP 狀態都是 404（沒有新聞），不是 5xx（全表）
`raw_finmind_news` 可用率 72.6% 是盤點最低的三個之一；26 列不可用，全部是 2019–2021 年與 2024-04-05 的 404。上游 5xx 被凍結時（[I010](../issues/I010-t86-failed-day-cached-as-empty.md) 類）會出現在這裡。
```sql
SELECT r.stk_code, r.as_of,
       (SELECT h.status_code FROM job_control.http_log h
         WHERE h.url LIKE '%/' || r.stk_code || '/news/finmind?as_of=' || r.as_of::text || '%'
         ORDER BY h.started_at DESC LIMIT 1) AS last_status
FROM pop.raw_finmind_news r
WHERE (r.finmind_news IS NULL OR r.finmind_news->>'found' <> 'true')
  AND (SELECT h.status_code FROM job_control.http_log h
        WHERE h.url LIKE '%/' || r.stk_code || '/news/finmind?as_of=' || r.as_of::text || '%'
        ORDER BY h.started_at DESC LIMIT 1) IS DISTINCT FROM 404
```

### C2 validity — 新聞連結是 http(s) 網址、標題不為空（全表）
出題時全表 1,955 列、0 違規。
```sql
SELECT stk_code, as_of, news_date, title, link
FROM pop.finmind_news
WHERE link !~ '^https?://' OR title IS NULL OR btrim(title) = ''
```

### C3 point-in-time — 新聞日期不晚於取樣日、也不早於取樣日 31 天以上（全表）
```sql
SELECT stk_code, as_of, news_date, title
FROM pop.finmind_news
WHERE news_date > as_of OR news_date < as_of - 31
```

### C4 completeness — 2330 每月 5 日都有 found=true 的新聞 raw（2025-12 起，到台北時間昨天）
```sql
SELECT (date_trunc('month', g) + INTERVAL '4 days')::date AS missing_as_of
FROM generate_series(DATE '2025-12-01', CURRENT_DATE, INTERVAL '1 month') AS g
WHERE (date_trunc('month', g) + INTERVAL '4 days')::date < (now() AT TIME ZONE 'Asia/Taipei')::date
  AND NOT EXISTS (SELECT 1 FROM pop.raw_finmind_news r WHERE r.stk_code = '2330'
                  AND r.as_of = (date_trunc('month', g) + INTERVAL '4 days')::date AND r.finmind_news->>'found' = 'true')
```

## 已知限制
- 沒有錯值防線：新聞只有 FinMind 一個來源；沒有寫唯一性，因為 link 重複是已知的 [I018](../issues/I018-finmind-news-duplicates-single-day.md)（決策已去重）。
- C4 不期待「今天」的取樣日：FinMind 只收取樣日當天的新聞，當天還沒結束就爬會凍結成半天的新聞數（2026-12-05 第 54 輪，[I037](../issues/I037-mi-qfiis-today-empty-body-frozen.md) 方案 B 的同類），所以補爬寫 `until: yesterday`。
- C1 依賴 `job_control.http_log` 保留的紀錄；http_log 被清掉時要改成重打一次 API（會用到 FinMind 額度）。
- 同一個 URL 在 2026-11-25 前有 500 也有 404，C1 只看最近一次。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-11-30 | PASS（d） | — | 出題試跑：C1–C4 0 違規 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q061.md) | 資料庫清空後重爬 12 個取樣日（until yesterday）；11-05 37 則 < 40 → 不判斷；C1 本次無不可用列 |
| 2026-12-21 | PASS 4／4 | [r142](../runs/2026-12-21_Q061_r142.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 13 列；budget `finmind_news_monthly_list` 12→13 |
