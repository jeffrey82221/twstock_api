-- sec_financial
-- 上游：raw_sec_financial
-- 欄位 align SecUpdateFinancial（items[] 攤平，每個數字的每個版本一列）
-- 主鍵：(cik, metric, unit, period_start, period_end, accession_number)；period_start 在時點數字（資產負債表）為 NULL。
-- PIT：決策日 T 只取 available_date <= T，再取每個 (cik, metric, unit, period_start, period_end) 中 available_at 最大的一列。
--   period_end 是會計期間，不可當成可得日；重編、股票分割（EPS）會在之後的申報出現新版本。
-- 期間：看 period_type，跨公司比較用 calendar_period。is_derived = true 是累計數相減推算的單季，不是申報值。
-- 效能：每列只讀 item，不讀 sec_financial->>…（理由同 us_macro_daily）。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    cik,
    item->>'metric' AS metric,
    item->>'period_type' AS period_type,
    custom.parse_iso_date(item->>'period_start') AS period_start,
    custom.parse_iso_date(item->>'period_end') AS period_end,
    item->>'calendar_period' AS calendar_period,
    custom.parse_iso_date(item->>'fiscal_year_start') AS fiscal_year_start,
    (item->>'fiscal_quarter')::INT AS fiscal_quarter,
    (item->>'value')::NUMERIC AS value,
    item->>'unit' AS unit,
    item->>'concept' AS concept,
    item->'alternatives' AS alternatives,
    (item->>'is_derived')::BOOLEAN AS is_derived,
    item->>'derivation' AS derivation,
    item->>'derived_from_accession' AS derived_from_accession,
    (item->>'may_not_be_comparable')::BOOLEAN AS may_not_be_comparable,
    item->>'change_type' AS change_type,
    (item->>'previous_value')::NUMERIC AS previous_value,
    item->>'accession_number' AS accession_number,
    item->>'form' AS form,
    custom.parse_iso_date(item->>'filing_date') AS filing_date,
    custom.parse_iso_date(item->>'available_at') + make_time(
        substring(item->>'available_at' FROM 12 FOR 2)::INT,
        substring(item->>'available_at' FROM 15 FOR 2)::INT,
        substring(item->>'available_at' FROM 18 FOR 2)::INT
    ) AS available_at,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    item->>'available_basis' AS available_basis,
    obtained_date
FROM {{ schema }}.raw_sec_financial
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sec_financial->'items', '[]'::jsonb)) AS item
