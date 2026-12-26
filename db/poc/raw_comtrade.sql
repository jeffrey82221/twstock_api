-- raw_comtrade
-- 上游：comtrade_change_list（每個期間在每個取得日一列）
-- 對應 endpoint: GET /api/comtrade/changes/{frequency}/{period}?obtained_date={obtained_date}
-- 只讀 API 主機上已保存的資料，不打聯合國；NULL 代表 API 失敗或本機沒有這份異動。
-- 使用限制：UN Comtrade 只允許內部使用，不得對外散布（Source: UN Comtrade）。
SELECT
    frequency,
    period,
    obtained_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/comtrade/changes/' || frequency || '/' || period
            || '?obtained_date=' || custom.date_to_iso(obtained_date)::TEXT)::TEXT
    ) AS comtrade
FROM {{ schema }}.comtrade_change_list
