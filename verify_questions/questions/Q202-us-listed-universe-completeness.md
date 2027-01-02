---
id: Q202
title: 選股時用的美股全上市清單完整嗎？每個代號都對得到公司（CIK）嗎？哪些證券沒有收錄？
strategy: 橫斷面
status: draft
stocks: []
window: {since: 2027-01-02}
pop_tables: [us_listed_check, us_listed_change, sec_company]
crawl:
  - seed: us_listed_check_list
    filters: {}
    order_by: ["obtained_date ASC"]
    since: 2027-01-02
    budget: 30               # 每列 = 一天的快照；只讀本機，不打 SEC
issues: []
last_run: null
---

## 決策情境
決策時點 T = 最新一份快照的 `available_date`。從清單挑出可以研究的公司：在 NYSE、Nasdaq、CBOE、TXSE，代號看不出是特別股、權證、單位或權利。`security_kind` 是由代號推論，空白是看不出來，不代表普通股，所以還要用別的來源確認。

**決策規則**：清單超過 3 天沒有更新 → 不選股；否則列出各交易所可研究的代號數。

## 決策 SQL
```sql
WITH latest AS (SELECT max(available_date) AS d FROM pop.us_listed_check WHERE ticker_count IS NOT NULL),
listed AS (SELECT DISTINCT ON (ticker, cik) ticker, cik, exchange, security_kind, change_type FROM pop.us_listed_change ORDER BY ticker, cik, obtained_date DESC)
SELECT coalesce(exchange, 'none') AS exchange, count(*) AS tickers, count(DISTINCT cik) AS companies,
       count(*) FILTER (WHERE security_kind IS NULL OR security_kind = 'share_class') AS candidates, max(latest.d) AS as_of,
       CASE WHEN max(latest.d) < (now() AT TIME ZONE 'Asia/Taipei')::date - 3 THEN '清單太舊，不選股' ELSE '可用' END AS decision
FROM listed CROSS JOIN latest WHERE change_type <> 'removed' GROUP BY 1 ORDER BY 2 DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每一天都有回應，由異動累積出來的清單和當天公布的代號數、公司數相同
```sql
SELECT k.obtained_date, k.ticker_count, count(s.ticker) AS tickers, k.company_count, count(DISTINCT s.cik) AS companies
FROM pop.us_listed_check k
LEFT JOIN LATERAL (SELECT * FROM (SELECT DISTINCT ON (ticker, cik) ticker, cik, change_type FROM pop.us_listed_change c WHERE c.obtained_date <= k.obtained_date ORDER BY ticker, cik, c.obtained_date DESC) AS x WHERE change_type <> 'removed') AS s ON TRUE
GROUP BY 1, 2, 4 HAVING k.ticker_count IS DISTINCT FROM count(s.ticker) OR k.company_count IS DISTINCT FROM count(DISTINCT s.cik)
```

### C2 validity — 代號與 CIK 格式正確，異動種類與推論種類是已知的幾種
```sql
SELECT obtained_date, ticker, cik, change_type, security_kind FROM pop.us_listed_change
WHERE ticker IS NULL OR ticker !~ '^[A-Z0-9]+(-[A-Z0-9]+)?$' OR cik IS NULL OR cik <= 0
   OR change_type IS NULL OR change_type NOT IN ('first', 'added', 'changed', 'removed')
   OR security_kind NOT IN ('preferred', 'warrant', 'unit', 'right', 'when_issued', 'share_class')
   OR (security_kind IS NULL) <> (kind_basis IS NULL)
```

### C3 uniqueness — 同一天、同一代號、同一公司只有一筆異動
```sql
SELECT obtained_date, ticker, cik, count(*) FROM pop.us_listed_change GROUP BY 1, 2, 3 HAVING count(*) > 1
```

### C4 reasonableness — 沒有代號或 CIK 的列低於 1%，沒有交易所的低於 5%，NYSE 與 Nasdaq 各超過 2,000 個
```sql
SELECT obtained_date, missing_cik, missing_ticker, missing_exchange, exchanges FROM pop.us_listed_check
WHERE missing_cik + missing_ticker > ticker_count * 0.01 OR missing_exchange > ticker_count * 0.05
   OR coalesce((exchanges->>'NYSE')::int, 0) < 2000 OR coalesce((exchanges->>'Nasdaq')::int, 0) < 2000
```

### C5 cross-source — 個別公司資料（SEC submissions）列出的代號，95% 以上在清單上，而且 CIK 相同
```sql
WITH company AS (SELECT DISTINCT ON (cik) cik::bigint AS cik, tickers FROM pop.sec_company WHERE cik IS NOT NULL ORDER BY cik, obtained_date DESC),
t AS (SELECT c.cik, x AS ticker FROM company c CROSS JOIN LATERAL jsonb_array_elements_text(c.tickers) AS x),
m AS (SELECT t.*, EXISTS (SELECT 1 FROM pop.us_listed_change u WHERE u.ticker = t.ticker AND u.cik = t.cik) AS listed FROM t)
SELECT count(*) AS tickers, count(*) FILTER (WHERE listed) AS listed FROM m HAVING count(*) = 0 OR count(*) FILTER (WHERE listed) < 0.95 * count(*)
```

## 已知限制
- SEC 不保證完整。ETF 只收錄一部分（2027-01-02 有 SPY、沒有 QQQ），所以不能當成 ETF 清單。
- 沒有 ETF、測試代號、財務狀態、每手股數欄位。
- C5 的兩份資料都來自 SEC，只能確認彼此一致，不能證明 SEC 沒有漏。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2027-01-02 | 試跑 | — | 出題（未部署共享 DB）：拋棄式 Postgres＋分支 API；真實檔案 1 天，前面加 2 天改造過的試驗資料。C1–C5 都是 0 違規，還要用真實的第二天重驗 |
