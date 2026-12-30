---
id: Q141
title: 在決策日 T，哪些台灣供應鏈相關美股最近 5 天的公司新聞量明顯高於平常？
strategy: event              # §5.1 事件
status: passing
stocks: []
window: {since: 2026-01-01}
pop_tables: [raw_finnhub_news, finnhub_news, finnhub_news_day]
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
決策時點 T：3 個台灣日期。新聞量突然放大代表有事件發生，用來挑出要細看的美國客戶或同業，再對應到台股。只用 `available_date <= T` 的新聞，標題或摘要要提到該公司（`mention <> 'none'`）。

**品質目的**：上游一次最多給 250 則而且默默截斷。沒有下載、下載太早、被截斷，都會讓新聞量看起來偏低，必須和「真的沒有新聞」分開。

**結果只留在本機**：Finnhub 條款不允許散布資料與衍生結果，歷次結果只寫通過／失敗與違規列數，不寫公司、則數或標題。

## 決策 SQL
```sql
WITH t AS (SELECT unnest(ARRAY['2026-05-29', '2026-09-30', '2026-12-18']::date[]) AS t),
daily AS (
  SELECT t.t, n.symbol, count(DISTINCT n.article_id) FILTER (WHERE n.available_date > t.t - 5) / 5.0 AS recent,
         count(DISTINCT n.article_id) FILTER (WHERE n.available_date <= t.t - 5) / 60.0 AS usual
  FROM t JOIN pop.finnhub_news n ON n.available_date > t.t - 65 AND n.available_date <= t.t AND n.mention <> 'none'
  GROUP BY 1, 2),
cut AS (
  SELECT t.t, d.symbol, count(DISTINCT d.news_day) AS capped_days
  FROM t JOIN pop.finnhub_news_day d ON d.news_day > t.t - 66 AND d.news_day <= t.t AND d.is_capped GROUP BY 1, 2)
SELECT d.t, d.symbol, round(d.recent, 1) AS recent_per_day, round(d.usual, 1) AS usual_per_day,
       round(d.recent / nullif(d.usual, 0), 1) AS ratio, COALESCE(c.capped_days, 0) AS capped_days
FROM daily d LEFT JOIN cut c USING (t, symbol)
WHERE d.recent >= 1 AND d.recent > 2 * d.usual
ORDER BY 1, ratio DESC NULLS LAST
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每家公司下載過的期間，中間沒有缺日
```sql
SELECT symbol, min(news_day) AS first_day, max(news_day) AS last_day, count(DISTINCT news_day) AS days
FROM pop.finnhub_news_day GROUP BY 1 HAVING count(DISTINCT news_day) <> max(news_day) - min(news_day) + 1
```

### C2 completeness — 只下載過一次的日子，新聞列數等於上游回傳的則數
```sql
SELECT d.symbol, d.news_day, d.article_count, count(DISTINCT n.article_id) AS stored
FROM pop.finnhub_news_day d LEFT JOIN pop.finnhub_news n USING (symbol, news_day)
WHERE NOT EXISTS (SELECT 1 FROM pop.finnhub_news_day o WHERE o.symbol = d.symbol AND o.news_day = d.news_day AND o.obtained_date <> d.obtained_date)
GROUP BY 1, 2, 3 HAVING count(DISTINCT n.article_id) <> d.article_count
```

### C3 validity — 接近上限的日子都有標記，標記的日子都有完整起點
```sql
SELECT symbol, news_day, article_count, is_capped, complete_from FROM pop.finnhub_news_day
WHERE article_count > 250 OR (article_count >= 225 AND NOT is_capped) OR is_capped <> (complete_from IS NOT NULL)
```

### C4 validity — 主鍵唯一，必要欄位有值，raw 沒有失敗
```sql
SELECT 'duplicate' AS problem, symbol, article_id::text AS key FROM pop.finnhub_news GROUP BY symbol, article_id, obtained_date HAVING count(*) > 1
UNION ALL SELECT 'empty', symbol, article_id::text FROM pop.finnhub_news
  WHERE headline IS NULL OR headline = '' OR medium IS NULL OR url IS NULL OR mention IS NULL OR available_at IS NULL
UNION ALL SELECT 'raw failed', symbol, news_month::text FROM pop.raw_finnhub_news WHERE finnhub_news IS NULL
```

## 已知限制
- `mention` 用公司名稱比對，抓不到只寫產品名或執行長的新聞。
- 上游在同一次回應裡，標題相同的新聞只留一則，轉載數會偏低。
- 被截斷的日子（多半是 NVIDIA）則數有上限，比值會低估；看 `capped_days`。
- 歷史是一次補抓的，看不到取得日以前被刪除的新聞。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-27 | 試跑 C1–C4 全部 0 違規；C1 抓到一次「下載途中就補 seed」造成的缺日，照 db/poc/README.md 的步驟修復後通過 | — | 拋棄式 Postgres（pg_ivm）加分支 API，部分公司、約 1 年；共用資料庫部署後再正式跑 |
| 2026-12-29 | 4／4 PASS | [run](../runs/2026-12-29_Q141_r150.md) | 第 150 輪第一次正式執行 |
| 2026-12-30 | 4／4 PASS | 部署後回歸，I065～I073 |
