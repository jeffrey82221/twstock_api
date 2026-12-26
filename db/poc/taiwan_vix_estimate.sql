-- taiwan_vix_estimate：臺指 VIX 試算值，非期交所官方 TAIWAN VIX
-- 上游：raw_taiwan_vix_estimate
-- 欄位 align TaiwanVixEstimateResponse（near / next 攤平成一列）
-- 主鍵：(trade_date)
-- 設計理念（rule 13）：不做 WHERE 過濾，國定假日 raw 為 NULL → 全欄 NULL。算不出來的交易日 vix_estimate 為 NULL、
--   not_computable_reason 有原因；兩者用 data_date 分開（假日的 data_date 是 NULL）。
-- PIT：available_date＝交易日的次一日曆日，查詢以 available_date ≤ T 篩選；trade_date 是事件日。
SELECT
    trade_date,
    trade_date AS as_of,  -- seed 日期（rule 7，I004）；是事件日，不是可得日
    custom.parse_iso_date(taiwan_vix_estimate->>'data_date') AS data_date,
    custom.parse_iso_date(taiwan_vix_estimate->>'available_date') AS available_date,
    (taiwan_vix_estimate->>'vix_estimate')::NUMERIC AS vix_estimate,
    (taiwan_vix_estimate->>'reason') AS not_computable_reason,
    (taiwan_vix_estimate->>'strikes_truncated')::BOOLEAN AS strikes_truncated,  -- true＝掛牌履約價不夠，試算值偏低
    (taiwan_vix_estimate->>'is_official')::BOOLEAN AS is_official,  -- 固定 false
    (taiwan_vix_estimate->>'method') AS method,
    -- 近月的計算依據
    (taiwan_vix_estimate->'near'->>'contract_month') AS near_contract_month,
    custom.parse_iso_date((taiwan_vix_estimate->'near')->>'final_settlement_date') AS near_final_settlement_date,
    (taiwan_vix_estimate->'near'->>'days')::NUMERIC AS near_days,
    (taiwan_vix_estimate->'near'->>'strikes')::NUMERIC AS near_strikes,
    (taiwan_vix_estimate->'near'->>'forward')::NUMERIC AS near_forward,
    (taiwan_vix_estimate->'near'->>'forward_source') AS near_forward_source,
    (taiwan_vix_estimate->'near'->>'edge_ratio')::NUMERIC AS near_edge_ratio,
    (taiwan_vix_estimate->'near'->>'volatility')::NUMERIC AS near_volatility_estimate,
    -- 次近月的計算依據
    (taiwan_vix_estimate->'next'->>'contract_month') AS next_contract_month,
    custom.parse_iso_date((taiwan_vix_estimate->'next')->>'final_settlement_date') AS next_final_settlement_date,
    (taiwan_vix_estimate->'next'->>'days')::NUMERIC AS next_days,
    (taiwan_vix_estimate->'next'->>'strikes')::NUMERIC AS next_strikes,
    (taiwan_vix_estimate->'next'->>'forward')::NUMERIC AS next_forward,
    (taiwan_vix_estimate->'next'->>'forward_source') AS next_forward_source,
    (taiwan_vix_estimate->'next'->>'edge_ratio')::NUMERIC AS next_edge_ratio,
    (taiwan_vix_estimate->'next'->>'volatility')::NUMERIC AS next_volatility_estimate,
    -- 假設與來源
    (taiwan_vix_estimate->>'rate')::NUMERIC AS risk_free_rate,
    (taiwan_vix_estimate->>'price_basis') AS price_basis,
    (taiwan_vix_estimate->'sources'->>'txo') AS txo_source,
    (taiwan_vix_estimate->'sources'->>'tx') AS tx_source
FROM {{ schema }}.raw_taiwan_vix_estimate
