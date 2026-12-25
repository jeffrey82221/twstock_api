-- raw_factory_registry
-- 上游：factory_registry_snapshot_list（每份快照一列）
-- 對應 endpoint: GET /api/factory-registry/listed-factories?available_date={available_date}
-- JSON：companies[] = 快照當天的上市櫃公司與工廠數（0 = 沒有登記工廠、null = 沒有可比對的統編）；factories[] = 工廠明細。
--   「公司沒有工廠」看 companies[].factory_count，不要用 listed_company_factory 沒有列來推論。
-- 只讀已存的快照，不打上游；NULL 代表 API 失敗或本機沒有這份快照。
SELECT
    available_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/factory-registry/listed-factories?available_date=' || custom.date_to_iso(available_date)::TEXT)::TEXT
    ) AS factory_registry
FROM {{ schema }}.factory_registry_snapshot_list
