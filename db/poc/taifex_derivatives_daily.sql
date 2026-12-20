-- taifex_derivatives_daily
-- 上游：raw_taifex_derivatives
-- 欄位 align MarketDerivativesSummaryResponse（futures / options / institutional 攤成每日一列寬表）
-- 主鍵：(trade_date)
-- 設計理念（rule 13）：不做 WHERE 過濾，保留 raw 母體所有 rows（國定假日 raw 為 NULL → 全欄 NULL）。
-- 型別安全：數值一律 `->>` 再 ::NUMERIC（jsonb null → SQL NULL）；日期走 custom.parse_iso_date（rule 22：巢狀路徑在函式內時第一步加括號）。
-- 三大法人逐身份別的完整明細（交易口數、契約金額、多空口數）保留在 pop.raw_taifex_derivatives 的 JSON；
--   本表只攤平擇時常用的未平倉欄位。`institutional_status` = ok / outside_window（TAIFEX 只提供交易日前三年）/ missing。
SELECT
    trade_date,
    trade_date AS as_of,  -- seed 日期（rule 7，I004）
    custom.parse_iso_date(taifex_derivatives->>'data_date') AS data_date,
    -- 臺股期貨 TX 近月（一般時段）
    (taifex_derivatives->'futures'->>'contract_month') AS tx_contract_month,
    (taifex_derivatives->'futures'->>'open')::NUMERIC AS tx_open,
    (taifex_derivatives->'futures'->>'high')::NUMERIC AS tx_high,
    (taifex_derivatives->'futures'->>'low')::NUMERIC AS tx_low,
    (taifex_derivatives->'futures'->>'close')::NUMERIC AS tx_close,
    (taifex_derivatives->'futures'->>'change')::NUMERIC AS tx_change,
    (taifex_derivatives->'futures'->>'settlement_price')::NUMERIC AS tx_settlement_price,
    (taifex_derivatives->'futures'->>'volume')::NUMERIC AS tx_volume,
    (taifex_derivatives->'futures'->>'open_interest')::NUMERIC AS tx_open_interest,
    (taifex_derivatives->'futures'->'after_hours'->>'close')::NUMERIC AS tx_after_hours_close,
    (taifex_derivatives->'futures'->'after_hours'->>'volume')::NUMERIC AS tx_after_hours_volume,
    -- TX 全部單月契約
    (taifex_derivatives->'futures'->>'total_volume')::NUMERIC AS tx_total_volume,
    (taifex_derivatives->'futures'->>'total_open_interest')::NUMERIC AS tx_total_open_interest,
    -- 臺指選擇權 TXO：TAIFEX Put/Call 比公布值（pcRatioDown）
    (taifex_derivatives->'options'->>'put_volume')::NUMERIC AS txo_put_volume,
    (taifex_derivatives->'options'->>'call_volume')::NUMERIC AS txo_call_volume,
    (taifex_derivatives->'options'->>'put_open_interest')::NUMERIC AS txo_put_open_interest,
    (taifex_derivatives->'options'->>'call_open_interest')::NUMERIC AS txo_call_open_interest,
    (taifex_derivatives->'options'->>'put_call_volume_ratio_pct')::NUMERIC AS txo_pc_volume_ratio_pct,
    (taifex_derivatives->'options'->>'put_call_oi_ratio_pct')::NUMERIC AS txo_pc_oi_ratio_pct,
    -- TXO 逐履約價行情加總（optDataDown）與本服務計算的 PCR（未平倉不含當日最後結算的契約）
    (taifex_derivatives->'options'->>'quotes_put_volume')::NUMERIC AS txo_quotes_put_volume,
    (taifex_derivatives->'options'->>'quotes_call_volume')::NUMERIC AS txo_quotes_call_volume,
    (taifex_derivatives->'options'->>'quotes_put_open_interest')::NUMERIC AS txo_quotes_put_open_interest,
    (taifex_derivatives->'options'->>'quotes_call_open_interest')::NUMERIC AS txo_quotes_call_open_interest,
    (taifex_derivatives->'options'->>'pcr_volume')::NUMERIC AS txo_pcr_volume,
    (taifex_derivatives->'options'->>'pcr_oi')::NUMERIC AS txo_pcr_oi,
    -- 三大法人
    (taifex_derivatives->>'institutional_status') AS institutional_status,
    (taifex_derivatives->'institutional'->'futures_by_identity'->'foreign'->>'net_open_interest')::NUMERIC AS foreign_tx_net_oi,
    (taifex_derivatives->'institutional'->'futures_by_identity'->'foreign'->>'long_open_interest')::NUMERIC AS foreign_tx_long_oi,
    (taifex_derivatives->'institutional'->'futures_by_identity'->'foreign'->>'short_open_interest')::NUMERIC AS foreign_tx_short_oi,
    (taifex_derivatives->'institutional'->'futures_by_identity'->'investment_trust'->>'net_open_interest')::NUMERIC AS trust_tx_net_oi,
    (taifex_derivatives->'institutional'->'futures_by_identity'->'dealer'->>'net_open_interest')::NUMERIC AS dealer_tx_net_oi,
    (taifex_derivatives->'institutional'->'options_by_identity'->'CALL'->'foreign'->>'net_open_interest')::NUMERIC AS foreign_txo_call_net_oi,
    (taifex_derivatives->'institutional'->'options_by_identity'->'PUT'->'foreign'->>'net_open_interest')::NUMERIC AS foreign_txo_put_net_oi,
    (taifex_derivatives->'institutional'->'options_by_identity'->'CALL'->'dealer'->>'net_open_interest')::NUMERIC AS dealer_txo_call_net_oi,
    (taifex_derivatives->'institutional'->'options_by_identity'->'PUT'->'dealer'->>'net_open_interest')::NUMERIC AS dealer_txo_put_net_oi
FROM {{ schema }}.raw_taifex_derivatives
