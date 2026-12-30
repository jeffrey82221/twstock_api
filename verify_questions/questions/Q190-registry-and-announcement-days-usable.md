---
id: Q190
title: 公司登記和重大訊息的資料，哪些公司、哪些日子可以拿來做事件回測？
strategy: 事件
status: passing
stocks: []
window: {}
pop_tables: [openfun_company, openfun_company_version, openfun_material_info_day, openfun_material_info, listed_company_factory, material_info, taiwan_vix_estimate]
crawl: []                    # 唯讀：只用已載入的列
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T：事件回測開始之前。

**決策規則**：只用查得到登記、公告清單確認完整的公司與日子。其他一律當成資料不足，不當成「沒有事件」。

## 決策 SQL
```sql
SELECT coverage_status, late_night_incomplete, count(*) AS days, min(spoke_date) AS first_day, max(spoke_date) AS last_day FROM pop.openfun_material_info_day GROUP BY 1, 2 ORDER BY 1, 2
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 availability — 每家現行公司都抓到登記，查不到的只有 KY 公司或存託憑證
```sql
SELECT c.stk_code, b.company_name, c.is_loaded, c.found FROM pop.openfun_company c JOIN pop.company_basic_info_list b USING (stk_code) WHERE NOT c.is_loaded OR (NOT c.found AND b.short_name !~* 'KY' AND b.stk_code !~ '^91')
```

### C2 accuracy — 四家公司的統一編號，和智慧財產局專利統計公布的相同
```sql
-- 出處：經濟部智慧財產局本國法人專利申請統計（tipo.gov.tw f1744868141529.pdf 等），讀取於 2026-12-31
WITH golden(stk_code, tax_id) AS (VALUES ('2330', '22099131'), ('2454', '84149961'), ('2317', '04541302'), ('2412', '96979933'))
SELECT g.stk_code, g.tax_id, c.tax_id AS db FROM golden g LEFT JOIN pop.openfun_company c USING (stk_code) WHERE c.tax_id IS DISTINCT FROM g.tax_id
```

可比對列數：
```sql
SELECT count(*) AS comparable FROM pop.openfun_company WHERE stk_code IN ('2330', '2454', '2317', '2412') AND tax_id IS NOT NULL
```

### C3 reasonableness — 2015 年以前上市櫃的公司，十多年來至少有 5 個登記版本
```sql
SELECT c.stk_code, b.listing_date, c.version_count FROM pop.openfun_company c JOIN pop.company_basic_info_list b USING (stk_code) WHERE c.found AND b.short_name !~* 'KY' AND b.listing_date < DATE '2015-01-01' AND c.version_count < 5
```

### C4 point-in-time — 登記版本的可用日不早於核准日，也不早於偵測到的那一天，而且逐版往後
```sql
SELECT stk_code, version_no, approval_date, detected_at, available_date FROM (SELECT *, lag(available_date) OVER (PARTITION BY stk_code ORDER BY version_no) AS earlier FROM pop.openfun_company_version) v WHERE available_date < approval_date OR available_date < detected_at::date OR available_date < earlier
```

### C5 availability — 查得到登記的公司都有版本，版本數和主檔一致
```sql
SELECT c.stk_code, c.version_count, v.n FROM pop.openfun_company c LEFT JOIN (SELECT stk_code, count(*) AS n FROM pop.openfun_company_version GROUP BY 1) v USING (stk_code) WHERE c.found AND c.version_count IS DISTINCT FROM v.n
```

### C6 point-in-time — 每日公告清單只含當天發言的公告，也沒有還沒過完的日子
```sql
SELECT d.spoke_date, count(i.stk_code) AS wrong_day FROM pop.openfun_material_info_day d LEFT JOIN pop.openfun_material_info i ON i.spoke_date = d.spoke_date AND i.announced_at::date <> d.spoke_date WHERE d.is_loaded GROUP BY 1 HAVING count(i.stk_code) > 0 OR d.spoke_date >= (now() AT TIME ZONE 'Asia/Taipei')::date
```

### C7 precision — 每日清單的則數和缺內文的則數，逐日等於實際的公告列數，一則都不差
```sql
SELECT d.spoke_date, d.item_count, i.n, d.no_detail_count, i.bare FROM pop.openfun_material_info_day d LEFT JOIN (SELECT spoke_date, count(*) AS n, count(*) FILTER (WHERE NOT has_detail) AS bare FROM pop.openfun_material_info GROUP BY 1) i USING (spoke_date) WHERE d.is_loaded AND (d.item_count <> coalesce(i.n, 0) OR d.no_detail_count <> coalesce(i.bare, 0))
```

### C8 reasonableness — 工廠的核准日都不晚於資料月底，99% 以上先核准設立再登記
```sql
SELECT count(*) AS n, count(*) FILTER (WHERE establishment_approval_date > registration_approval_date) AS reversed, count(*) FILTER (WHERE greatest(establishment_approval_date, registration_approval_date) > data_month_end) AS future FROM pop.listed_company_factory HAVING count(*) FILTER (WHERE establishment_approval_date > registration_approval_date) > 0.01 * count(*) OR count(*) FILTER (WHERE greatest(establishment_approval_date, registration_approval_date) > data_month_end) > 0
```

### C9 timeliness — 重大訊息每一列的資料日就是發言日，沒有拿舊資料充當當天
```sql
SELECT stk_code, as_of, data_date, spoke_date FROM pop.material_info WHERE data_date IS DISTINCT FROM as_of OR spoke_date IS DISTINCT FROM as_of
```

### C10 point-in-time — 台灣 VIX 估計值要到下一個日曆日以後才能用，沒有估計值就沒有可用日
```sql
SELECT trade_date, available_date, vix_estimate FROM pop.taiwan_vix_estimate WHERE available_date <= trade_date OR (vix_estimate IS NOT NULL AND available_date IS NULL)
```

## 已知限制
- 每日公告清單的準確性還沒有檢查：唯一的權威來源是公開資訊觀測站，依規則不為了覆蓋率去抓。
- C8 有 23 座工廠先登記後核准設立，都是民國 90 年以前的老廠，是當年補辦的紀錄。

## 歷次結果

| 日期 | 結果 | 紀錄 | 說明 |
| --- | --- | --- | --- |
| 2026-12-31 | 10／10 PASS | [run](../runs/2026-12-31_Q190_r161.md) | 第 161 輪：新題第一次執行 |
