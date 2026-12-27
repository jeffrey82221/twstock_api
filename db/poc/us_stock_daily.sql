-- us_stock_daily
-- 上游：raw_us_stock_price
-- 欄位 align UsStockBar（items[] 攤平，每個代號、每個交易日、每個版本一列）
-- 主鍵：(symbol, trade_date, obtained_date)
-- 三種價格不可混用：
--   open…close 是當天實際成交價，也是當天唯一看得到的價格。
--   分割調整價 = close × split_factor；含息還原價 = close × total_return_factor。因子只含當天以前的事件，歷史列不會因之後的分割改變。
--   以 T 日為基準的還原價 = close × 因子 ÷ T 日的因子。兩天的 close × total_return_factor 相除就是含息報酬。
-- PIT：決策日 T（台北）只取 available_date <= T，再取每個 (symbol, trade_date) 中 obtained_date 最大的一列。
--   trade_date 是美東日期，收盤是台灣隔天凌晨。
-- return_status <> 'ok' 的日子（分拆價值不明、股利可疑），期間含有它的報酬不可用。分割調整價從不含分拆記成 dividend 的價值，比較報酬要用含息還原價。
-- price_check = 'failed' 的價格水準不可用。event_kind = 'spin_off' 只調整價格，股數不變（share_ratio = 1）。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    symbol,
    custom.parse_iso_date(item->>'trade_date') AS trade_date,
    (item->>'open')::NUMERIC AS open,
    (item->>'high')::NUMERIC AS high,
    (item->>'low')::NUMERIC AS low,
    (item->>'close')::NUMERIC AS close,
    (item->>'volume')::BIGINT AS volume,
    (item->>'dividend')::NUMERIC AS dividend,
    (item->>'split_ratio')::NUMERIC AS split_ratio,
    item->>'event_kind' AS event_kind,
    (item->>'share_ratio')::NUMERIC AS share_ratio,
    (item->>'split_factor')::DOUBLE PRECISION AS split_factor,
    (item->>'total_return_factor')::DOUBLE PRECISION AS total_return_factor,
    item->>'return_status' AS return_status,
    item->>'price_check' AS price_check,
    item->>'change_type' AS change_type,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    item->>'available_basis' AS available_basis,
    obtained_date
FROM {{ schema }}.raw_us_stock_price
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(us_stock_price->'items', '[]'::jsonb)) AS item
