-- raw_taiwan_vix_estimate（試算值，非期交所官方 TAIWAN VIX）
-- 上游：taiwan_vix_estimate_day_list（每個平日一筆 trade_date）
-- 對應 endpoint: GET /api/taiwan-vix-estimate?date={trade_date}&max_lookback_days=0
-- 上游資料源：期交所 OpenAPI（最新一日）、FinMind（其他日期）的 TXO 與 TX 每日行情；算法見 app/taiwan_vix_estimate.py
-- max_lookback_days=0：國定假日回 404 → NULL，不會把前一交易日的值重複算成另一天。
SELECT
    trade_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/taiwan-vix-estimate?date=' || custom.date_to_iso(trade_date)::TEXT
            || '&max_lookback_days=0')::TEXT
    ) AS taiwan_vix_estimate
FROM {{ schema }}.taiwan_vix_estimate_day_list
