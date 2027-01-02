-- us_listed_check
-- 上游：raw_us_listed_check
-- 每個讀到清單的日子一列：統計與缺漏。主鍵：obtained_date
-- 漏掉的日子沒有列；和前一天的比較用 SQL 算（db/poc/README.md），pg_ivm 不支援 window 與 outer join。
-- 設計理念（rule 13）：不做 WHERE；raw 為 NULL 時只有 obtained_date 有值。
SELECT
    obtained_date,
    custom.parse_iso_date(us_listed_check->>'available_date') AS available_date,
    us_listed_check->>'obtained_at' AS obtained_at,
    us_listed_check->>'list_sha256' AS list_sha256,
    (us_listed_check->>'ticker_count')::INTEGER AS ticker_count,
    (us_listed_check->>'company_count')::INTEGER AS company_count,
    (us_listed_check->>'missing_cik')::INTEGER AS missing_cik,
    (us_listed_check->>'missing_ticker')::INTEGER AS missing_ticker,
    (us_listed_check->>'missing_name')::INTEGER AS missing_name,
    (us_listed_check->>'missing_exchange')::INTEGER AS missing_exchange,
    (us_listed_check->>'duplicate_rows')::INTEGER AS duplicate_rows,
    us_listed_check->'exchanges' AS exchanges
FROM {{ schema }}.raw_us_listed_check
