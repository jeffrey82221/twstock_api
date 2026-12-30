---
id: Q142
title: 用美股新聞判斷隔天台股時，會不會用到開盤前其實還沒發布的新聞？
strategy: event              # §5.1 事件
status: passing
stocks: []
window: {since: 2026-01-01}
pop_tables: [finnhub_news, finnhub_news_day]
crawl:
  - seed: finnhub_news_update_list
    filters: {}
    order_by: ["obtained_date", "symbol", "news_month"]
    since: 2026-12-26
    budget: 700
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T：台股開盤前（09:00）。只能用 `available_at < T 09:00` 的新聞。

**品質目的**：上游的 `datetime` 標為 UNIX 時間，但 CNBC、SeekingAlpha 其實是美東牆鐘時間，Benzinga 是固定 UTC-4。直接當 UTC 用會早 4–5 小時：台灣上午與開盤後才發布的新聞，會被當成開盤前就知道。

**結果只留在本機**：不寫公司、則數或標題（Finnhub 條款）。

## 決策 SQL
```sql
SELECT medium, clock_basis, count(DISTINCT article_id) AS articles,
       count(DISTINCT article_id) FILTER (WHERE (finnhub_datetime + INTERVAL '8 hours')::time < TIME '09:00'
         AND (published_at::time >= TIME '09:00' OR published_at::date > (finnhub_datetime + INTERVAL '8 hours')::date)) AS wrongly_before_open
FROM pop.finnhub_news WHERE change_type = 'first' GROUP BY 1, 2 ORDER BY 3 DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 point-in-time — 沒有任何新聞早於上游標示的時間可得，也沒有晚於取得日的新聞
```sql
SELECT symbol, article_id, medium, finnhub_datetime, published_at, available_at, obtained_date FROM pop.finnhub_news
WHERE published_at < finnhub_datetime + INTERVAL '8 hours' OR available_at < published_at OR available_date > obtained_date
```

### C2 accuracy — 各媒體的時區換算，用資料庫自己的時區規則重算一次
```sql
SELECT symbol, article_id, medium, clock_basis, finnhub_datetime, published_at FROM pop.finnhub_news
WHERE published_at <> CASE clock_basis
  WHEN 'utc' THEN finnhub_datetime + INTERVAL '8 hours'
  WHEN 'utc_minus_4' THEN finnhub_datetime + INTERVAL '12 hours'
  WHEN 'unverified' THEN finnhub_datetime + INTERVAL '13 hours'
  ELSE (finnhub_datetime AT TIME ZONE 'America/New_York') AT TIME ZONE 'Asia/Taipei' END
```

### C3 point-in-time — 改寫的版本只從取得日起算，而且一定有更早的第一版
```sql
SELECT n.symbol, n.article_id, n.change_type, n.available_date, n.obtained_date FROM pop.finnhub_news n
WHERE n.change_type = 'revised' AND (n.available_basis <> 'obtained' OR n.available_date < n.obtained_date
  OR NOT EXISTS (SELECT 1 FROM pop.finnhub_news f WHERE f.symbol = n.symbol AND f.article_id = n.article_id
                 AND f.change_type = 'first' AND f.obtained_date < n.obtained_date))
```

### C4 validity — 沒有驗證過時區的媒體不超過 2%
```sql
SELECT medium, count(*) AS articles, sum(count(*)) OVER () AS unverified, (SELECT count(*) FROM pop.finnhub_news) AS total
FROM pop.finnhub_news WHERE clock_basis = 'unverified' GROUP BY 1
HAVING (SELECT count(*) FROM pop.finnhub_news WHERE clock_basis = 'unverified') > 0.02 * (SELECT count(*) FROM pop.finnhub_news)
```

### C5 point-in-time — 事後補抓的新聞都有標記
```sql
SELECT symbol, article_id, published_at, obtained_date FROM pop.finnhub_news
WHERE change_type = 'first' AND ((published_at < obtained_date - 3 AND NOT is_backfilled) OR (published_at >= obtained_date - 2 AND is_backfilled))
```

## 已知限制
- SeekingAlpha 擋住沒有帳號的讀者，時區由新聞編號的順序推估，不是逐則核對。
- Yahoo 轉載的少數網站，原文頁面的時間比 Finnhub 晚（多半是原站後來改過時間），最多差約 6 小時。保守的做法是多等一個交易日。
- Finnhub 收錄新聞比發布晚（中位數約 1 小時，九成在半天內）。`available_at` 是公開時間，不是 Finnhub 使用者看得到的時間。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-27 | 試跑 C1–C5 全部 0 違規 | — | 拋棄式 Postgres（pg_ivm）加分支 API，部分公司、約 1 年；共用資料庫部署後再正式跑 |
| 2026-12-29 | 5／5 PASS | [run](../runs/2026-12-29_Q142_r150.md) | 第 150 輪第一次正式執行 |
| 2026-12-30 | 5／5 PASS | 部署後回歸，I065～I073 |
