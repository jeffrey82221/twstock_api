-- us_history_daily
-- 上游：raw_us_history_price
-- 欄位 align UsHistoryBar（items[] 攤平，每家公司、每個交易日、每個版本一列）
-- 主鍵：(security_id, trade_date, obtained_date)
-- 和 us_stock_daily 是不同來源（DoltHub，含已下市公司），互不覆蓋。定義相同的欄位：open…close、split_factor、total_return_factor、available_date。
-- security_id 是公司，symbol 是當天的代號：FB 改名 META 後 security_id 不變；COHR 換給另一家公司後 security_id 不同。
-- 報酬：兩天的 close × total_return_factor 相除。期間含 return_status <> 'ok' 或 price_check = 'stale_close' 的日子不可用；
--   days_since_previous > 1 代表中間缺資料，這天的報酬是好幾天的。
-- 股利：dividend 是採用的值，dividend_listed 是上游原值，dividend_basis 說明為什麼不同。'listed' 代表沒有第二個來源核對過。
-- PIT：決策日 T（台北）只取 available_date <= T，再取每個 (security_id, trade_date) 中 obtained_date 最大的一列。
--   change_type = 'removed'：來源後來拿掉這天，價格與因子是 NULL；取完最新版本之後才可排除。
--   return_status = 'dividend_gap' 是事後才看得出來的品質標記，不可當訊號。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    security_id,
    custom.parse_iso_date(item->>'trade_date') AS trade_date,
    item->>'symbol' AS symbol,
    (item->>'open')::NUMERIC AS open,
    (item->>'high')::NUMERIC AS high,
    (item->>'low')::NUMERIC AS low,
    (item->>'close')::NUMERIC AS close,
    (item->>'volume')::BIGINT AS volume,
    (item->>'dividend')::NUMERIC AS dividend,
    (item->>'dividend_listed')::NUMERIC AS dividend_listed,
    item->>'dividend_basis' AS dividend_basis,
    (item->>'split_ratio')::NUMERIC AS split_ratio,
    item->>'event_kind' AS event_kind,
    (item->>'split_factor')::DOUBLE PRECISION AS split_factor,
    (item->>'total_return_factor')::DOUBLE PRECISION AS total_return_factor,
    item->>'return_status' AS return_status,
    item->>'price_check' AS price_check,
    (item->>'days_since_previous')::INT AS days_since_previous,
    item->>'change_type' AS change_type,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    item->>'available_basis' AS available_basis,
    obtained_date
FROM {{ schema }}.raw_us_history_price
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(us_history_price->'items', '[]'::jsonb)) AS item
