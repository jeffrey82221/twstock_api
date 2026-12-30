---
id: Q187
title: 美股公布財報時，新聞會變多嗎？新聞量能當成市場關注度嗎？
strategy: 事件
status: passing
stocks: []
window: {}
pop_tables: [finnhub_news, finnhub_news_day, sec_event]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：公司公布財報（8-K 第 2.02 項）的當天或隔天。

**決策規則**：當天新聞量超過前一個月平日中位數 1.5 倍，才算市場高度關注。新聞被截斷的日子只當成「至少這麼多」。

## 決策 SQL
```sql
SELECT d.symbol, d.news_day, d.article_count, d.is_capped FROM pop.finnhub_news_day d WHERE d.news_day >= DATE '2026-11-01' ORDER BY d.article_count DESC, d.symbol LIMIT 20
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每檔股票在有資料的期間，每天都有一列（沒有新聞也要有 0）
```sql
WITH r AS (SELECT symbol, min(news_day) AS a, max(news_day) AS z, count(*) AS n FROM pop.finnhub_news_day GROUP BY 1) SELECT symbol, a, z, n FROM r WHERE n <> z - a + 1
```

### C2 consistency — 同一篇新聞出現在多檔股票時，標題和網址都相同，時間不同的不超過 1%
```sql
WITH a AS (SELECT article_id, count(DISTINCT headline) AS headlines, count(DISTINCT url) AS urls, count(DISTINCT finnhub_datetime) AS times FROM pop.finnhub_news GROUP BY 1) SELECT count(*) AS articles, count(*) FILTER (WHERE headlines > 1 OR urls > 1) AS different, count(*) FILTER (WHERE times > 1) AS other_time FROM a HAVING count(*) FILTER (WHERE headlines > 1 OR urls > 1) > 0 OR count(*) FILTER (WHERE times > 1) > 0.01 * count(*)
```

### C3 reasonableness — 至少 90% 的財報公布日，新聞量超過前一個月平日中位數的 1.5 倍（SEC 的公布日對新聞量）
```sql
WITH e AS (SELECT DISTINCT c.ticker AS symbol, v.filing_date AS d FROM pop.sec_event v JOIN pop.sec_company c USING (cik) WHERE v.item_code = '2.02' AND v.filing_date BETWEEN DATE '2026-02-15' AND DATE '2026-12-15' AND EXISTS (SELECT 1 FROM pop.finnhub_news n WHERE n.symbol = c.ticker)),
n AS (SELECT symbol, news_day, count(DISTINCT article_id) AS a FROM pop.finnhub_news GROUP BY 1, 2),
z AS (SELECT e.symbol, e.d, (SELECT max(a) FROM n WHERE n.symbol = e.symbol AND n.news_day BETWEEN e.d AND e.d + 1) AS top, (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY a) FROM n WHERE n.symbol = e.symbol AND n.news_day BETWEEN e.d - 40 AND e.d - 8 AND extract(isodow FROM n.news_day) < 6) AS mid FROM e)
SELECT count(*) AS n, count(*) FILTER (WHERE top > 1.5 * mid) AS busier FROM z WHERE mid >= 5 HAVING count(*) < 50 OR count(*) FILTER (WHERE top > 1.5 * mid) < 0.9 * count(*)
```

### C4 point-in-time — 標成「已完整」的日子，是在那一天結束之後才抓的
```sql
SELECT symbol, news_day, obtained_date, is_settled FROM pop.finnhub_news_day WHERE obtained_date < news_day OR (is_settled AND obtained_date <= news_day)
```

### C5 precision — 新聞被截斷的日子，記下從幾點起完整（精確到秒，落在當天）
```sql
SELECT symbol, news_day, is_capped, complete_from FROM pop.finnhub_news_day WHERE is_capped <> (complete_from IS NOT NULL) OR complete_from::date <> news_day
```

## 已知限制
- 每日篇數沒有準確性可以檢查：篇數是 Finnhub 自己收錄的數量，沒有其他權威來源可比，在矩陣標成 N/A。
- 約 0.5% 的新聞在不同股票的時間不同：同一個網頁過一陣子又被重新發布。每檔股票各記自己的時間，可用時間也跟著它，不會提前。
- 使用條款不允許公開新聞內容或衍生結果，紀錄只寫通過與否和件數。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 5／5 PASS | [run](../runs/2026-12-31_Q187_r161.md) | 第 161 輪：新題第一次執行 |
