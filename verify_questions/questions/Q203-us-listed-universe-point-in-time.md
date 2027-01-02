---
id: Q203
title: 一檔美股從清單消失，是改代號、換公司使用，還是漏抓？回測某一天時會不會看到之後才有的資料？
strategy: 事件
status: draft
stocks: []
window: {since: 2027-01-02}
pop_tables: [us_listed_check, us_listed_security]
crawl:
  - seed: us_listed_check_list
    filters: {}
    order_by: ["obtained_date ASC"]
    since: 2027-01-02
    budget: 1
issues: []
last_run: null
---

## 決策情境
決策時點 T = 每個出現異動的 `available_date`。持有的代號從清單消失時，先分類再決定要不要處理。

**決策規則**：同公司、同種類在同一天剛好一個代號消失、一個新增 → 可能改代號，查證後換成新代號；同一天有別家公司使用同一代號 → 代號換人，不可沿用；其他 → 只能說「不在清單」，查公告，不可直接當成下市。前面有漏掉的日子時，實際日期不明。

## 決策 SQL
```sql
WITH days AS (SELECT obtained_date, lag(obtained_date) OVER (ORDER BY obtained_date) AS before FROM pop.us_listed_check WHERE ticker_count IS NOT NULL),
removed AS (SELECT d.obtained_date, d.obtained_date - d.before - 1 AS missed_days, o.ticker, o.cik, o.company_name, o.security_kind
            FROM days d JOIN pop.us_listed_security o ON o.obtained_date = d.before
            LEFT JOIN pop.us_listed_security n ON n.obtained_date = d.obtained_date AND n.ticker = o.ticker AND n.cik = o.cik WHERE n.ticker IS NULL),
added AS (SELECT d.obtained_date, n.ticker, n.cik, n.security_kind
          FROM days d JOIN pop.us_listed_security n ON n.obtained_date = d.obtained_date
          LEFT JOIN pop.us_listed_security o ON o.obtained_date = d.before AND o.ticker = n.ticker AND o.cik = n.cik
          WHERE d.before IS NOT NULL AND o.ticker IS NULL),
renamed AS (SELECT r.obtained_date, r.cik, r.security_kind, min(a.ticker) AS related_ticker
            FROM removed r JOIN added a ON a.obtained_date = r.obtained_date AND a.cik = r.cik AND a.security_kind IS NOT DISTINCT FROM r.security_kind
            GROUP BY 1, 2, 3 HAVING count(*) = 1)
SELECT r.obtained_date, r.ticker, r.cik, r.company_name, m.related_ticker, a.cik AS new_cik, r.missed_days,
       CASE WHEN m.related_ticker IS NOT NULL THEN '可能改代號，要查證' WHEN a.cik IS NOT NULL THEN '代號換公司使用' ELSE '不在清單，原因不明' END AS decision
FROM removed r
LEFT JOIN renamed m ON m.obtained_date = r.obtained_date AND m.cik = r.cik AND m.security_kind IS NOT DISTINCT FROM r.security_kind
LEFT JOIN added a ON a.obtained_date = r.obtained_date AND a.ticker = r.ticker AND a.cik <> r.cik
ORDER BY 1 DESC, 2 LIMIT 200
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 point-in-time — 可用日就是取得日，不在未來；取得時間的台北日期也相同
```sql
SELECT obtained_date, available_date, obtained_at FROM pop.us_listed_check
WHERE available_date IS DISTINCT FROM obtained_date OR left(obtained_at, 10) IS DISTINCT FROM obtained_date::text
   OR obtained_date > (now() AT TIME ZONE 'Asia/Taipei')::date
```

### C2 point-in-time — 資料庫第一次收到那一天的回應，就在那一天（沒有事後補的清單）；2027-01-02 是匯入當天存下的檔案
```sql
SELECT k.obtained_date, f.first_at FROM pop.us_listed_check k
LEFT JOIN job_control.fetch_record f ON f.url LIKE '%/api/us-listed/checks/' || k.obtained_date
WHERE (f.first_at AT TIME ZONE 'Asia/Taipei')::date IS DISTINCT FROM k.obtained_date
```

### C3 completeness — 從 2027-01-04 起，到昨天為止沒有漏掉的日子
```sql
SELECT d::date AS missed FROM generate_series(DATE '2027-01-04', (now() AT TIME ZONE 'Asia/Taipei')::date - 1, INTERVAL '1 day') AS d
WHERE NOT EXISTS (SELECT 1 FROM pop.us_listed_check k WHERE k.obtained_date = d::date AND k.ticker_count IS NOT NULL)
```

### C4 internal — 內容的雜湊相同，就沒有任何代號、名稱、交易所不同；雜湊不同就一定有
```sql
WITH days AS (SELECT obtained_date, lag(obtained_date) OVER (ORDER BY obtained_date) AS before FROM pop.us_listed_check WHERE ticker_count IS NOT NULL),
diff AS (SELECT d.obtained_date, d.before, (SELECT count(*) FROM (
           (SELECT ticker, cik, company_name, exchange FROM pop.us_listed_security WHERE obtained_date = d.before
            EXCEPT SELECT ticker, cik, company_name, exchange FROM pop.us_listed_security WHERE obtained_date = d.obtained_date)
           UNION ALL
           (SELECT ticker, cik, company_name, exchange FROM pop.us_listed_security WHERE obtained_date = d.obtained_date
            EXCEPT SELECT ticker, cik, company_name, exchange FROM pop.us_listed_security WHERE obtained_date = d.before)) AS x) AS n
         FROM days d WHERE d.before IS NOT NULL)
SELECT diff.* FROM diff JOIN pop.us_listed_check a ON a.obtained_date = diff.obtained_date JOIN pop.us_listed_check b ON b.obtained_date = diff.before
WHERE (a.list_sha256 = b.list_sha256) <> (diff.n = 0)
```

### C5 reasonableness — 和前一天相比，新增或消失不超過 3%（每漏一天多算 3%）；超過代表檔案可能不完整
```sql
WITH days AS (SELECT obtained_date, lag(obtained_date) OVER (ORDER BY obtained_date) AS before FROM pop.us_listed_check WHERE ticker_count IS NOT NULL)
SELECT d.obtained_date, d.before, count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM pop.us_listed_security n WHERE n.obtained_date = d.obtained_date AND n.ticker = o.ticker AND n.cik = o.cik)) AS removed,
       k.ticker_count - count(*) AS net, count(*) AS tickers
FROM days d JOIN pop.us_listed_security o ON o.obtained_date = d.before JOIN pop.us_listed_check k ON k.obtained_date = d.obtained_date
GROUP BY 1, 2, k.ticker_count
HAVING greatest(count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM pop.us_listed_security n WHERE n.obtained_date = d.obtained_date AND n.ticker = o.ticker AND n.cik = o.cik)),
                k.ticker_count - count(*) + count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM pop.us_listed_security n WHERE n.obtained_date = d.obtained_date AND n.ticker = o.ticker AND n.cik = o.cik)))
       > 0.03 * (d.obtained_date - d.before) * count(*)
```

## 已知限制
- 只有一天的快照時，C4、C5 沒有前一天可以比對，結果不算有效的 PASS。
- C3 的起始日 2027-01-04 是預定啟用排程的日子；實際啟用較晚時要改成那一天。2027-01-03 沒有資料時補不回來。
- SEC 更新檔案的時間不固定，新上市與消失可能晚幾天才反映。
- 改代號是推論：同公司、同種類，同一天一個消失、一個新增。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2027-01-02 | 試跑 | — | 出題（未部署共享 DB）：拋棄式 Postgres＋分支 API；真實檔案 1 天，前面加 2 天改造過的試驗資料。C1–C5 都是 0 違規，還要用真實的第二天重驗 |
| 2027-01-02 | 試跑 | — | 改成直接寫入 Postgres 後重寫 SQL：拋棄式 Postgres＋分支 API，真實的 2027-01-02 加 2 天改造過的資料，按部署步驟升級。C3–C5 是 0 違規；C1、C2 因為試驗用假時鐘而有違規，要在正式資料庫重驗 |
