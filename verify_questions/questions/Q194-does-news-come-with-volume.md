---
id: Q194
title: 公司出現新聞的那天，成交量有沒有放大？值得追嗎？
strategy: 事件
status: passing
stocks: []
window: {since: 2019-01-02, until: 2026-12-30}
pop_tables: [finmind_news_daily, finmind_news_daily_list, raw_finmind_news_daily, ohlcv_daily, company_basic_info_list]
crawl: []                    # 第 163 輪抽樣 423 家，每家 1 天，對齊已有行情的月份
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：新聞當天收盤後。

**決策規則**：當天有新聞、成交量是前後一個月平均的 2 倍以上、而且收漲 → 列入觀察；有新聞但量沒放大 → 不追。沒有行情就不判斷。

要先分清楚「當天沒有新聞」和「來源沒有收錄」，否則沒有新聞的那一組會混進錯的日子。

## 決策 SQL
```sql
SELECT r.stk_code, r.as_of, jsonb_array_length(COALESCE(r.finmind_news->'items', '[]'::jsonb)) AS n_news, round(o.volume / NULLIF(m.avg_volume, 0), 2) AS volume_ratio, o.change,
       CASE WHEN o.volume IS NULL OR m.avg_volume IS NULL THEN '資料不足' WHEN r.finmind_news IS NOT NULL AND o.volume >= 2 * m.avg_volume AND o.change > 0 THEN 'watch' ELSE 'pass' END AS verdict
FROM pop.raw_finmind_news_daily r LEFT JOIN pop.ohlcv_daily o ON o.stk_code = r.stk_code AND o.trade_date = r.as_of
LEFT JOIN LATERAL (SELECT avg(p.volume) AS avg_volume FROM pop.ohlcv_daily p WHERE p.stk_code = r.stk_code AND p.trade_date <> r.as_of AND p.trade_date BETWEEN r.as_of - 31 AND r.as_of + 31) m ON true
ORDER BY verdict DESC, volume_ratio DESC NULLS LAST
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 取樣日都在來源開始收錄新聞（2021-02）之後，空的一天才代表沒有新聞
```sql
SELECT stk_code, news_date FROM pop.finmind_news_daily_list WHERE news_date < DATE '2021-02-01'
```

### C2 availability — 每個取樣日都有回應列，而且沒有把上游失敗存進來
```sql
SELECT s.stk_code, s.news_date FROM pop.finmind_news_daily_list s LEFT JOIN pop.raw_finmind_news_daily r ON r.stk_code = s.stk_code AND r.as_of = s.news_date WHERE r.stk_code IS NULL OR r.finmind_news ? 'source_errors'
```

### C3 internal — 展開後的則數，等於回應裡的則數
```sql
SELECT r.stk_code, r.as_of FROM pop.raw_finmind_news_daily r LEFT JOIN (SELECT stk_code, as_of, count(*) AS n FROM pop.finmind_news_daily GROUP BY 1, 2) d USING (stk_code, as_of) WHERE jsonb_array_length(COALESCE(r.finmind_news->'items', '[]'::jsonb)) <> COALESCE(d.n, 0)
```

### C4 uniqueness — 同一家公司同一天，同一個連結只有一則
```sql
SELECT stk_code, as_of, link, count(*) FROM pop.finmind_news_daily GROUP BY 1, 2, 3 HAVING count(*) > 1
```

### C5 point-in-time — 新聞日就是取樣日，不會用到隔天才有的新聞
```sql
SELECT stk_code, as_of, data_date, news_date FROM pop.finmind_news_daily WHERE news_date IS DISTINCT FROM as_of OR data_date IS DISTINCT FROM as_of
```

### C6 validity — 標題與來源不是空的、連結是網址，沒有亂碼或網頁標籤
```sql
SELECT stk_code, as_of, link FROM pop.finmind_news_daily WHERE COALESCE(btrim(title), '') = '' OR COALESCE(btrim(source), '') = '' OR link !~ '^https?://' OR strpos(title, chr(65533)) > 0 OR title ~* '<[a-z]+[ >]|&(amp|quot|lt|gt|nbsp)'
```

### C7 reasonableness — 至少 95% 的標題提到公司的代號或簡稱（低於這個比例代表新聞配錯公司）
```sql
SELECT count(*) AS n, count(*) FILTER (WHERE hit) AS n_hit FROM (SELECT strpos(n.title, b.stk_code) > 0 OR strpos(n.title, regexp_replace(b.short_name, '[-*].*$', '')) > 0 AS hit FROM pop.finmind_news_daily n JOIN pop.company_basic_info_list b USING (stk_code)) t HAVING count(*) FILTER (WHERE hit) < 0.95 * count(*)
```
可比對列數：
```sql
SELECT count(*) FROM pop.finmind_news_daily JOIN pop.company_basic_info_list USING (stk_code)
```

### C8 timeliness — 取樣日不早於上市日，也不晚於取得日的前一天
```sql
SELECT s.stk_code, s.news_date, b.listing_date FROM pop.finmind_news_daily_list s JOIN pop.company_basic_info_list b USING (stk_code) WHERE s.news_date < b.listing_date OR s.news_date >= (now() AT TIME ZONE 'Asia/Taipei')::date
```

## 已知限制
- FinMind 是用公司名稱找新聞，名稱是常用詞或球隊名時會混進無關的新聞（例：運動新聞）。標題比對抓不出這一種。
- 每家公司只有一天，可以檢查資料，不能當成事件研究的結論。
- 沒有第二個新聞來源可以核對則數，所以沒有準確性的斷言。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 7／8 PASS，C1 FAIL | [run](../runs/2026-12-31_Q194_r163.md) | 第 163 輪：新題第一次執行 |
| 2026-12-31 | 8／8 PASS | [run](../runs/2026-12-31_Q194_r164.md) | 第 164 輪：I086 部署後通過 |
