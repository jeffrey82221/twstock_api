-- raw_ohlcv_current_day
-- 上游：ohlcv_current_day_list（當月已結束的交易日，每 (stk_code, trade_date) 一列；I021）
-- 對應 endpoint：GET /api/ohlcv?stk_code=XXXX&from=D&to=D（單日 → backend 走 per_day_market，
--   同一天全市場 payload 磁碟快取、所有股票共用）
-- payload 結構同 raw_ohlcv_monthly（rows 只有那一天，假日為空陣列）。
-- 設計理念（rule 1 / 3）：URL 只用 IMMUTABLE building blocks（custom.date_to_iso）；http 走 custom.http_get_content。
-- 設計理念（rule 9）：一個 (stk_code, trade_date) 事件一個 payload。
SELECT
    stk_code,
    trade_date,
    custom.http_get_content(
        (
            'http://host.docker.internal:5002/api/ohlcv?stk_code='
            || stk_code
            || '&from='
            || custom.date_to_iso(trade_date)
            || '&to='
            || custom.date_to_iso(trade_date)
        )::TEXT
    ) AS ohlcv
FROM {{ schema }}.ohlcv_current_day_list;
