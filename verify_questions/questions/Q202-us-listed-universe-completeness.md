---
id: Q202
title: 選股時用的美股全上市清單完整嗎？每個代號都對得到公司（CIK）嗎？哪些證券沒有收錄？
strategy: 橫斷面
status: draft
stocks: []
window: {since: 2027-01-02}
pop_tables: [us_listed_check, us_listed_security, sec_company]
crawl:
  - seed: us_listed_check_list
    filters: {}
    order_by: ["obtained_date ASC"]
    since: 2027-01-02
    budget: 30               # 只有今天這一列；打 SEC 一次
issues: []
last_run: null
---

## 決策情境
決策時點 T = 最新一份快照的 `available_date`。從清單挑出可以研究的公司：在 NYSE、Nasdaq、CBOE、TXSE，代號看不出是特別股、權證、單位或權利。`security_kind` 是由代號推論，空白是看不出來，不代表普通股，所以還要用別的來源確認。

**決策規則**：清單超過 3 天沒有更新 → 不選股；否則列出各交易所可研究的代號數。

## 決策 SQL
```sql
WITH latest AS (SELECT max(available_date) AS d FROM pop.us_listed_check WHERE ticker_count IS NOT NULL),
listed AS (SELECT s.* FROM pop.us_listed_security s JOIN latest ON s.obtained_date = latest.d)
SELECT coalesce(exchange, 'none') AS exchange, count(*) AS tickers, count(DISTINCT cik) AS companies,
       count(*) FILTER (WHERE security_kind IS NULL OR security_kind = 'share_class') AS candidates, max(latest.d) AS as_of,
       CASE WHEN max(latest.d) < (now() AT TIME ZONE 'Asia/Taipei')::date - 3 THEN '清單太舊，不選股' ELSE '可用' END AS decision
FROM listed CROSS JOIN latest GROUP BY 1 ORDER BY 2 DESC
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每一天都有回應，攤平後的代號數、公司數和當天回應的統計相同
```sql
SELECT k.obtained_date, k.ticker_count, count(s.ticker) AS tickers, k.company_count, count(DISTINCT s.cik) AS companies
FROM pop.us_listed_check k LEFT JOIN pop.us_listed_security s USING (obtained_date)
GROUP BY 1, 2, 4 HAVING k.ticker_count IS DISTINCT FROM count(s.ticker) OR k.company_count IS DISTINCT FROM count(DISTINCT s.cik)
```

### C2 validity — 代號與 CIK 格式正確，推論種類是已知的幾種，而且都有依據
```sql
SELECT obtained_date, ticker, cik, security_kind, kind_basis FROM pop.us_listed_security
WHERE ticker IS NULL OR ticker !~ '^[A-Z0-9]+(-[A-Z0-9]+)?$' OR cik IS NULL OR cik <= 0
   OR security_kind NOT IN ('preferred', 'warrant', 'unit', 'right', 'when_issued', 'share_class')
   OR (security_kind IS NULL) <> (kind_basis IS NULL)
```

### C3 uniqueness — 同一天、同一代號、同一公司只有一列
```sql
SELECT obtained_date, ticker, cik, count(*) FROM pop.us_listed_security GROUP BY 1, 2, 3 HAVING count(*) > 1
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
t AS (SELECT c.cik, x->>'ticker' AS ticker FROM company c CROSS JOIN LATERAL jsonb_array_elements(c.tickers) AS x),
m AS (SELECT t.*, EXISTS (SELECT 1 FROM pop.us_listed_security u WHERE u.ticker = t.ticker AND u.cik = t.cik) AS listed FROM t)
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
| 2027-01-02 | 試跑 | — | 改成直接寫入 Postgres 後重寫 SQL：拋棄式 Postgres＋分支 API，真實的 2027-01-02 加 2 天改造過的資料，按部署步驟升級。C1–C5 都是 0 違規。C5 先前把代號物件當成字串比對，已修正；正式資料庫 932 個代號有 913 個在清單上（98.0%） |
