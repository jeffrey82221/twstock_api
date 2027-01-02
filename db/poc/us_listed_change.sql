-- us_listed_change
-- 上游：raw_us_listed_check
-- 欄位 align UsListedChange（changes[] 攤平，每個異動一列；第一天每個代號一列）
-- 主鍵：(obtained_date, ticker, cik)
-- 只存異動，不存每天的整份清單。某日 T 的清單 = 每個 (ticker, cik) 在 available_date <= T 的最新一列，去掉 change_type = 'removed'。
-- removed 只代表不在 SEC 這份清單，不等於已確認下市。代號會換公司用，所以鍵含 cik。
-- 效能：每列只讀 item，不讀 us_listed_check->>…（rule 同 listed_company_factory：否則每列都重新解析整包 JSON）。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    obtained_date,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    item->>'change_type' AS change_type,
    item->>'ticker' AS ticker,
    (item->>'cik')::BIGINT AS cik,
    item->>'company_name' AS company_name,
    item->>'exchange' AS exchange,
    item->>'security_kind' AS security_kind,
    item->>'kind_basis' AS kind_basis,
    item->>'previous_company_name' AS previous_company_name,
    item->>'previous_exchange' AS previous_exchange,
    item->>'previous_security_kind' AS previous_security_kind,
    item->>'related_ticker' AS related_ticker
FROM {{ schema }}.raw_us_listed_check
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(us_listed_check->'changes', '[]'::jsonb)) AS item
