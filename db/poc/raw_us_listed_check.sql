-- raw_us_listed_check
-- 上游：us_listed_check_list（每個讀到清單的日子一列）
-- 對應 endpoint: GET /api/us-listed/checks/{obtained_date}（即時讀 SEC，只接受今天）
-- JSON：當天的統計，加 securities[]（整份清單）。2027-01-02 那一列是舊格式，整份清單在 changes[]。
-- 這份回應無法重新取得：不可刪列。重建這張表或下游之前，先用 pop_maintenance.pin_seed_responses 放回已存的回應；
--   沒有放回時 endpoint 對過去的日期回 503，重建會失敗而保留舊表。
SELECT
    obtained_date,
    custom.http_get_content(
        ('http://host.docker.internal:5002/api/us-listed/checks/' || custom.date_to_iso(obtained_date)::TEXT)::TEXT
    ) AS us_listed_check
FROM {{ schema }}.us_listed_check_list
