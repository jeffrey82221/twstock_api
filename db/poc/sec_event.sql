-- sec_event
-- 上游：raw_sec_filing
-- 欄位 align SecUpdateFiling（8-K 的 items[] 再攤平，每份申報的每個 Item 代碼一列；其他表格沒有代碼，攤平 0 列）
-- 主鍵：(cik, accession_number, item_code)
-- 事件種類由 SEC 的 Item 代碼決定，不靠關鍵字。2004-08-23 起代碼改制：之前是 1–12 的整數（item_scheme = 'before_2004'），
--   同一個數字的意思不同（舊 5 是其他事件，新 5.0x 是公司治理），跨制度比較要用 item_name。重大契約（1.01）只有新制才有。
-- 合約內容摘要在 sec_agreement（只有 1.01）。
-- PIT：available_date 是申報公開的台北日期（同 sec_filing）；event_date 是公司填的事件日，不是公開日。
-- 設計理念（rule 13）：不做 WHERE。設計理念（rule 16）：CROSS JOIN LATERAL + COALESCE；raw 為 NULL 時攤平 0 列。
SELECT
    cik,
    item->>'accession_number' AS accession_number,
    code AS item_code,
    CASE code
        WHEN '1.01' THEN '簽訂重大契約'
        WHEN '1.02' THEN '終止重大契約'
        WHEN '1.03' THEN '破產或接管'
        WHEN '1.04' THEN '礦場安全'
        WHEN '1.05' THEN '重大資安事件'
        WHEN '2.01' THEN '完成收購或處分資產'
        WHEN '2.02' THEN '營運結果與財務狀況'
        WHEN '2.03' THEN '新增直接財務義務'
        WHEN '2.04' THEN '觸發提前清償等事件'
        WHEN '2.05' THEN '退出或處分活動的成本'
        WHEN '2.06' THEN '重大減損'
        WHEN '3.01' THEN '下市或不符上市標準通知'
        WHEN '3.02' THEN '未註冊的股權銷售'
        WHEN '3.03' THEN '證券持有人權利重大修改'
        WHEN '4.01' THEN '更換簽證會計師'
        WHEN '4.02' THEN '先前財報不可再信賴'
        WHEN '5.01' THEN '控制權變動'
        WHEN '5.02' THEN '董事或主管異動與薪酬'
        WHEN '5.03' THEN '章程或會計年度變更'
        WHEN '5.04' THEN '員工福利計畫暫停交易'
        WHEN '5.05' THEN '道德準則修改或豁免'
        WHEN '5.06' THEN '空殼公司狀態變更'
        WHEN '5.07' THEN '股東會表決結果'
        WHEN '5.08' THEN '股東提名董事'
        WHEN '7.01' THEN '公平揭露（Reg FD）'
        WHEN '8.01' THEN '其他事件'
        WHEN '9.01' THEN '財務報表與附件'
        WHEN '1' THEN '控制權變動'
        WHEN '2' THEN '收購或處分資產'
        WHEN '3' THEN '破產或接管'
        WHEN '4' THEN '更換簽證會計師'
        WHEN '5' THEN '其他事件'
        WHEN '6' THEN '董事辭任'
        WHEN '7' THEN '財務報表與附件'
        WHEN '8' THEN '會計年度變更'
        WHEN '9' THEN '公平揭露（Reg FD）'
        WHEN '10' THEN '道德準則修改或豁免'
        WHEN '11' THEN '員工福利計畫暫停交易'
        WHEN '12' THEN '營運結果與財務狀況'
    END AS item_name,
    CASE WHEN code LIKE '%.%' THEN 'since_2004' ELSE 'before_2004' END AS item_scheme,
    item->>'form' AS form,
    custom.parse_iso_date(item->>'filing_date') AS filing_date,
    custom.parse_iso_date(item->>'report_date') AS event_date,
    custom.parse_iso_date(item->>'available_at') + make_time(
        substring(item->>'available_at' FROM 12 FOR 2)::INT,
        substring(item->>'available_at' FROM 15 FOR 2)::INT,
        substring(item->>'available_at' FROM 18 FOR 2)::INT
    ) AS available_at,
    custom.parse_iso_date(item->>'available_date') AS available_date,
    item->>'available_basis' AS available_basis,
    item->>'url' AS url,
    obtained_date
FROM {{ schema }}.raw_sec_filing
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sec_filing->'items', '[]'::jsonb)) AS item
CROSS JOIN LATERAL jsonb_array_elements_text(COALESCE(item->'items', '[]'::jsonb)) AS code
