-- openfun_material_info_day
-- 上游：raw_openfun_material_info
-- 欄位 align OpenFunMarketMaterialInfoResponse 的單日摘要（每天一列）
-- 主鍵：spoke_date
-- 用途：判斷「那天沒有公告」能不能相信。openfun_material_info 查不到某公司時，先看這張表：
--   沒有列 = 還沒爬；is_loaded=false = 上游失敗；coverage_status 不是 no_gap_found = 有漏抓的時段（coverage_gaps）；
--   late_night_incomplete = 23:50 之後的公告幾乎都沒有收錄。
SELECT
    spoke_date,
    material_info IS NOT NULL AS is_loaded,
    (material_info->>'count')::INT AS item_count,
    (material_info->>'no_detail_count')::INT AS no_detail_count,
    (material_info->>'excluded_count')::INT AS excluded_count,
    (material_info->>'all_types_count')::INT AS all_types_count,
    material_info->>'coverage_status' AS coverage_status,
    material_info->'coverage_gaps' AS coverage_gaps,
    (material_info->>'late_night_incomplete')::BOOLEAN AS late_night_incomplete
FROM {{ schema }}.raw_openfun_material_info
