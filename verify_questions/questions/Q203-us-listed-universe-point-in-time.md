---
id: Q203
title: 一檔美股從清單消失，是改代號、換公司使用，還是漏抓？回測某一天時會不會看到之後才有的資料？
strategy: 事件
status: draft
stocks: []
window: {since: 2027-01-02}
pop_tables: [us_listed_check, us_listed_change]
crawl:
  - seed: us_listed_check_list
    filters: {}
    order_by: ["obtained_date ASC"]
    since: 2027-01-02
    budget: 30
issues: []
last_run: null
---

## 決策情境
決策時點 T = 每個出現異動的 `available_date`。持有的代號從清單消失時，先分類再決定要不要處理。

**決策規則**：有 `related_ticker` → 可能改代號，查證後換成新代號；同一天有別家公司使用同一代號 → 代號換人，不可沿用；其他 → 只能說「不在清單」，查公告，不可直接當成下市。前面有漏掉的日子時，實際日期不明。

## 決策 SQL
```sql
SELECT r.available_date, r.ticker, r.cik, r.company_name, r.related_ticker, n.cik AS new_cik, k.missed_days,
       CASE WHEN r.related_ticker IS NOT NULL THEN '可能改代號，要查證' WHEN n.cik IS NOT NULL THEN '代號換公司使用' ELSE '不在清單，原因不明' END AS decision
FROM pop.us_listed_change r
JOIN pop.us_listed_check k USING (obtained_date)
LEFT JOIN pop.us_listed_change n ON n.obtained_date = r.obtained_date AND n.ticker = r.ticker AND n.cik <> r.cik AND n.change_type = 'added'
WHERE r.change_type = 'removed' ORDER BY 1 DESC, 2 LIMIT 200
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 point-in-time — 可用日就是取得日，不在未來；取得時間的台北日期也相同
```sql
SELECT obtained_date, available_date, obtained_at FROM pop.us_listed_check
WHERE available_date IS DISTINCT FROM obtained_date OR left(obtained_at, 10) IS DISTINCT FROM obtained_date::text
   OR obtained_date > (now() AT TIME ZONE 'Asia/Taipei')::date
```

### C2 point-in-time — 「第一份快照就有」只出現在第一天，之後都是異動
```sql
SELECT obtained_date, change_type, count(*) FROM pop.us_listed_change
WHERE (change_type = 'first') <> (obtained_date = (SELECT min(obtained_date) FROM pop.us_listed_check)) GROUP BY 1, 2
```

### C3 internal — 漏掉的日子標示正確：missed_days 等於和前一列相差的天數減 1，previous_date 就是前一列
```sql
SELECT * FROM (SELECT obtained_date, previous_date, missed_days, lag(obtained_date) OVER (ORDER BY obtained_date) AS before FROM pop.us_listed_check) AS x
WHERE previous_date IS DISTINCT FROM before OR missed_days IS DISTINCT FROM coalesce(obtained_date - before - 1, 0)
```

### C4 internal — 異動筆數和當天公布的相同；內容沒變的日子沒有異動
```sql
SELECT k.obtained_date, k.is_new_list, k.added_count, k.changed_count, k.removed_count, count(c.ticker) AS rows
FROM pop.us_listed_check k LEFT JOIN pop.us_listed_change c ON c.obtained_date = k.obtained_date AND c.change_type <> 'first'
GROUP BY 1, 2, 3, 4, 5, k.list_date HAVING count(c.ticker) <> k.added_count + k.changed_count + k.removed_count
   OR (NOT k.is_new_list AND count(c.ticker) > 0) OR k.is_new_list <> (k.list_date = k.obtained_date)
```

### C5 reasonableness — 一天的新增或消失不超過 3%（每漏一天多算 3%）；超過代表檔案可能不完整
```sql
SELECT obtained_date, ticker_count, added_count, removed_count, missed_days FROM pop.us_listed_check
WHERE greatest(added_count, removed_count) > 0.03 * (1 + missed_days) * ticker_count
```

## 已知限制
- 只有一天的快照時，C4、C5 沒有異動可以比對，結果不算有效的 PASS。
- SEC 更新檔案的時間不固定，新上市與消失可能晚幾天才反映。
- `related_ticker` 是推論：同公司、同種類，同一天一個消失、一個新增。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2027-01-02 | 試跑 | — | 出題（未部署共享 DB）：拋棄式 Postgres＋分支 API；真實檔案 1 天，前面加 2 天改造過的試驗資料。C1–C5 都是 0 違規，還要用真實的第二天重驗 |
