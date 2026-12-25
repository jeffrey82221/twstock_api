-- listed_company_factory
-- 上游：raw_factory_registry
-- 欄位 align FactoryItem（factories[] 攤平，每份快照的每間工廠一列）
-- 主鍵：(available_date, stk_code, factory_id)
-- PIT：市場能用的時間是 available_date（本系統取得名錄的日期）。establishment_approval_date、registration_approval_date
--   是主管機關核准日，不是公開日，不可拿來當「當時已知」。決策查詢只取 available_date <= T 的最新一份快照，不要跨快照加總。
-- 效能：每列只讀 item，不讀 factory_registry->>…。pop 會把 raw 內嵌進來，每列再讀一次就要重新解析整包約 2 MB 的 JSON
--   （實測 2,873 列要 135 秒）；所以 endpoint 把 data_month 放進每個 item。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    item->>'stock_id' AS stk_code,
    available_date,
    item->>'data_month' AS data_month,
    custom.month_end(custom.parse_iso_date((item->>'data_month') || '-01')) AS data_month_end,
    item->>'factory_id' AS factory_id,
    item->>'factory_name' AS factory_name,
    item->>'tax_id' AS tax_id,
    item->>'address' AS address,
    item->>'township' AS township,
    item->>'organization_type' AS organization_type,
    item->>'status' AS status,
    item->'industries' AS industries,
    item->'products' AS products,
    custom.parse_iso_date(item->>'establishment_approval_date') AS establishment_approval_date,
    custom.parse_iso_date(item->>'registration_approval_date') AS registration_approval_date
FROM {{ schema }}.raw_factory_registry
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(factory_registry->'factories', '[]'::jsonb)) AS item
