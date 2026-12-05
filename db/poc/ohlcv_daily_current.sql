-- ohlcv_daily_current
-- 上游：raw_ohlcv_current_day（當月已結束的交易日；I021）
-- 用途：當月日 K 的正規化表，欄位與 ohlcv_daily 完全相同。
--   ohlcv_daily 只含已結束的月份（ohlcv_monthly_list 不產生當月）；要「歷史＋當月最新」時，查詢端合併兩張表：
--     SELECT * FROM pop.ohlcv_daily UNION SELECT * FROM pop.ohlcv_daily_current
--   （UNION 去重：月份結束後同一天會同時在兩張表，值相同）。合併不能寫成 view：pg_ivm 不支援 UNION（rule 16）。
-- 設計理念（rule 16 · pg_ivm 相容）：只用 CROSS JOIN LATERAL jsonb_array_elements(ohlcv->'rows')。
-- 設計理念（rule 13）：不做業務過濾；假日 rows=[] → 0 列。
SELECT
    custom.parse_iso_date(item->>'trade_date') AS trade_date,
    item->>'stk_code' AS stk_code,
    (item->>'open')::NUMERIC AS open,
    (item->>'high')::NUMERIC AS high,
    (item->>'low')::NUMERIC AS low,
    (item->>'close')::NUMERIC AS close,
    (item->>'volume')::NUMERIC AS volume,
    (item->>'trade_value')::NUMERIC AS trade_value,
    (item->>'transaction_count')::NUMERIC AS transaction_count,
    (item->>'change')::NUMERIC AS change
FROM {{ schema }}.raw_ohlcv_current_day
CROSS JOIN LATERAL custom.jsonb_array_elements(COALESCE(ohlcv->'rows', '[]'::jsonb)) AS item;
