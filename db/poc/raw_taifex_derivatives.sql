-- raw_taifex_derivatives
-- 上游：taifex_derivatives_day_list（每個平日一筆 trade_date）
-- 對應 endpoint: GET /api/market-derivatives-summary?date={trade_date}&max_lookback_days=0
-- 上游資料源：TAIFEX futDataDown（TX）、optDataDown（TXO）、pcRatioDown、futContractsDateDown（TXF）、callsAndPutsDateDown（TXO）
-- max_lookback_days=0：只取該日本身；國定假日回 404 → NULL（不回溯，避免同一交易日被兩個 trade_date 重複取到）。
SELECT
    trade_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/market-derivatives-summary?date=' || custom.date_to_iso(trade_date)::TEXT
            || '&max_lookback_days=0')::TEXT
    ) AS taifex_derivatives
FROM {{ schema }}.taifex_derivatives_day_list
