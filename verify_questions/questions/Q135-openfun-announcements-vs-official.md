---
id: Q135
title: 要用歐噴公告歷史庫（2013 年起）做事件研究，它和 MOPS 官方逐日頁差多少？哪些日子不能把「查不到」當成「沒有公告」？
strategy: event              # §5.1 事件
status: passing
stocks: ["全部上市櫃"]
window: {since: 2013-01-01, until: 2026-12-23}
pop_tables: [openfun_material_info, openfun_material_info_day, material_info, raw_market_material_info, delisted_company_list]
crawl:
  - seed: openfun_material_info_day_list
    filters: {spoke_date: ["2013-03-07", "2015-11-06", "2017-05-02", "2019-06-13", "2021-05-21", "2022-11-10", "2023-08-26", "2024-03-13", "2025-05-09", "2026-08-12", "2026-11-12", "2026-12-18"]}
    order_by: ["spoke_date"]
    since: 2013-01-01
    until: 2026-12-23
    budget: 12
  - seed: market_material_info_day_list
    filters: {spoke_date: ["2013-03-07", "2015-11-06", "2017-05-02", "2019-06-13", "2021-05-21", "2022-11-10", "2023-08-26", "2024-03-13", "2025-05-09", "2026-08-12", "2026-11-12", "2026-12-18"]}
    order_by: ["spoke_date"]
    since: 2013-01-01
    until: 2026-12-23
    budget: 12               # 每列打 MOPS 一次；先用 tools/mopsov_prefetch.py 下載
  - seed: delisted_company_list
    filters: {}
    order_by: ["delisting_date"]
    budget: 1
issues: [I063]
last_run: 2026-12-29
---

## 決策情境
決策時點 T = 事件研究取樣之前：某個發言日的歐噴資料能不能直接用？
`no_gap_found` 且官方有對照 → 可用；`gap_confirmed`／`gap_suspected` → 那天改用官方版（`material_info`）補；沒有載入 → 資料不足。

**品質目的**：歐噴是第二手資料，不能拿它自己的 API 檢查自己，所以每條都對官方逐日頁。
官方頁沒有「當天是不是上市櫃」，`market` 是現在的值：以現在的 `sii`／`otc` 當分母會把公司還在興櫃時的公告算成缺漏。
這裡的分母用「歐噴收過這家公司更早或同一天的公告」來近似；用 TWSE／TPEx 當日行情表當分母的完整數字在 `db/poc/README.md` 的 `openfun_material_info`。

## 決策 SQL
```sql
SELECT o.spoke_date, o.item_count, o.excluded_count, o.no_detail_count, o.coverage_status, o.coverage_gaps::TEXT AS gaps,
       count(m.stk_code) FILTER (WHERE m.market IN ('sii', 'otc')) AS official_now_listed,
       CASE WHEN NOT o.is_loaded THEN '資料不足'
            WHEN o.coverage_status <> 'no_gap_found' THEN '這天改用官方版補'
            ELSE '可用' END AS decision
FROM pop.openfun_material_info_day o
LEFT JOIN pop.material_info m ON m.as_of = o.spoke_date
GROUP BY o.spoke_date, o.is_loaded, o.item_count, o.excluded_count, o.no_detail_count, o.coverage_status, o.coverage_gaps::TEXT
ORDER BY o.spoke_date
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每一天都有載入，摘要的則數 = 攤平後的列數，沒有全文的則數也一致
```sql
SELECT d.spoke_date, d.is_loaded, d.item_count, count(i.stk_code) AS flattened
FROM pop.openfun_material_info_day d
LEFT JOIN pop.openfun_material_info i ON i.as_of = d.spoke_date
GROUP BY d.spoke_date, d.is_loaded, d.item_count, d.no_detail_count
HAVING NOT d.is_loaded OR d.item_count <> count(i.stk_code)
    OR d.no_detail_count <> count(i.stk_code) FILTER (WHERE NOT i.has_detail)
```

### C2 uniqueness — 主鍵（公司、發言日、發言時間、序號）不重複；更正公告是另一列
```sql
SELECT stk_code, spoke_date, spoke_time, seq_no, count(*) FROM pop.openfun_material_info
GROUP BY 1, 2, 3, 4 HAVING count(*) > 1
```

### C3 validity — 必要欄位齊全；2026-07-27 起（歐噴市場別多為空白）每一列都由官方名單判定為當天已上市櫃；沒有全文的列有標記，而且全文、條款、事實發生日都是 NULL
```sql
SELECT stk_code, announced_at, has_detail, listing_basis FROM pop.openfun_material_info
WHERE stk_code IS NULL OR announced_at IS NULL OR seq_no IS NULL OR subject = '' OR has_detail IS NULL
   OR listing_basis NOT IN ('official_list', 'openfun_market') OR listing_basis IS NULL
   OR (as_of >= DATE '2026-07-27' AND listing_basis <> 'official_list')
   OR has_detail <> (description IS NOT NULL)
   OR (NOT has_detail AND (clause IS NOT NULL OR event_date IS NOT NULL))
```

### C4 cross-source — 沒有標記缺漏的日子，官方的公告 99% 以上歐噴都有（逐日）
分母：現在是上市櫃、而且歐噴在這天或更早收過公告的公司（排除還在興櫃的時期）。
小日子一則就超過 1%，所以門檻是「缺漏超過 1% 而且超過 2 則」。
```sql
WITH first_seen AS (SELECT stk_code, min(as_of) AS since FROM pop.openfun_material_info GROUP BY stk_code)
SELECT m.as_of, count(*) AS official, count(*) FILTER (WHERE o.stk_code IS NULL) AS missing
FROM pop.material_info m
JOIN first_seen f ON f.stk_code = m.stk_code AND f.since <= m.as_of
JOIN pop.openfun_material_info_day d ON d.spoke_date = m.as_of AND d.coverage_status = 'no_gap_found'
LEFT JOIN pop.openfun_material_info o
  ON (o.stk_code, o.as_of, o.spoke_time, o.seq_no) = (m.stk_code, m.as_of, m.spoke_time, m.seq_no)
WHERE m.market IN ('sii', 'otc')
GROUP BY m.as_of
HAVING count(*) FILTER (WHERE o.stk_code IS NULL) > greatest(2, 0.01 * count(*))
```
可比對列數：
```sql
SELECT count(*) FROM pop.material_info m JOIN pop.openfun_material_info o
  ON (o.stk_code, o.as_of, o.spoke_time, o.seq_no) = (m.stk_code, m.as_of, m.spoke_time, m.seq_no)
```

### C5 accuracy — 歐噴有全文的公告官方全都有，而且主旨、事實發生日、條款相同；沒有全文的公告不在官方的比例 ≤ 2%（主旨忽略空白與換行；只比兩邊都有載入的日子）
沒有全文的公告可能是公司重複發布、官方已不列出的（I063），所以另外算比例，不逐則要求。
```sql
WITH x AS (
  SELECT o.stk_code, o.announced_at, o.seq_no, o.has_detail, m.stk_code IS NULL AS not_in_official,
         regexp_replace(o.subject, '\s', '', 'g') <> regexp_replace(m.subject, '\s', '', 'g') AS subject_differs,
         o.has_detail AND (o.event_date IS DISTINCT FROM m.event_date OR o.clause IS DISTINCT FROM m.clause) AS fields_differ
  FROM pop.openfun_material_info o
  JOIN pop.raw_market_material_info r ON r.spoke_date = o.as_of AND r.material_info IS NOT NULL
  LEFT JOIN pop.material_info m
    ON (o.stk_code, o.as_of, o.spoke_time, o.seq_no) = (m.stk_code, m.as_of, m.spoke_time, m.seq_no)
), share AS (
  SELECT avg(not_in_official::int) AS missing FROM x WHERE NOT has_detail
)
SELECT x.stk_code, x.announced_at, x.seq_no, x.has_detail, x.not_in_official FROM x, share
WHERE (x.not_in_official AND (x.has_detail OR share.missing > 0.02))
   OR (NOT x.not_in_official AND (x.subject_differs OR x.fields_differ))
```

### C6 accuracy — 全文與官方相同的比例 ≥ 99.5%（忽略空白）
```sql
SELECT count(*) AS compared, count(*) FILTER (WHERE differs) AS different
FROM (SELECT regexp_replace(o.description, '\s', '', 'g') <> regexp_replace(m.description, '\s', '', 'g') AS differs
      FROM pop.openfun_material_info o JOIN pop.material_info m
        ON (o.stk_code, o.as_of, o.spoke_time, o.seq_no) = (m.stk_code, m.as_of, m.spoke_time, m.seq_no)
      WHERE o.has_detail) AS t
HAVING count(*) FILTER (WHERE differs) > 0.005 * count(*)
```

### C7 completeness — 官方比對確認漏抓的日子都有標記，而且缺漏的公告 90% 以上落在標記的時段內
分母：現在是上市櫃、歐噴在這天或更早收過公告的公司。標記的時段不一定全空（2026-11-12 15:10 以後是部分缺漏）。
```sql
WITH first_seen AS (SELECT stk_code, min(as_of) AS since FROM pop.openfun_material_info GROUP BY stk_code)
SELECT d.spoke_date, d.coverage_status, count(*) AS missing,
       count(*) FILTER (WHERE m.spoke_time >= d.coverage_gaps->0->>'from' AND m.spoke_time < d.coverage_gaps->0->>'to') AS inside
FROM pop.openfun_material_info_day d
JOIN pop.material_info m ON m.as_of = d.spoke_date AND m.market IN ('sii', 'otc')
JOIN first_seen f ON f.stk_code = m.stk_code AND f.since <= m.as_of
LEFT JOIN pop.openfun_material_info o
  ON (o.stk_code, o.as_of, o.spoke_time, o.seq_no) = (m.stk_code, m.as_of, m.spoke_time, m.seq_no)
WHERE d.spoke_date IN (DATE '2022-11-10', DATE '2026-11-12') AND o.stk_code IS NULL
GROUP BY d.spoke_date, d.coverage_status, d.coverage_gaps
HAVING d.coverage_status <> 'gap_confirmed'
    OR count(*) FILTER (WHERE m.spoke_time >= d.coverage_gaps->0->>'from' AND m.spoke_time < d.coverage_gaps->0->>'to') < 0.9 * count(*)
```

### C8 cross-source — 2026-07-27 起沒有混入興櫃或公開發行公司；官方現在歸類為 `pub` 的，公告當時要還沒終止上市櫃
```sql
SELECT o.stk_code, o.announced_at, m.market, d.delisting_date FROM pop.openfun_material_info o
JOIN pop.material_info m
  ON (o.stk_code, o.as_of, o.spoke_time, o.seq_no) = (m.stk_code, m.as_of, m.spoke_time, m.seq_no)
LEFT JOIN pop.delisted_company_list d ON d.stk_code = o.stk_code
WHERE o.as_of >= DATE '2026-07-27' AND m.market NOT IN ('sii', 'otc')
  AND (d.delisting_date IS NULL OR d.delisting_date <= o.as_of)
```

## 已知限制
- C4 的分母是近似：公司上市櫃後第一次發言之前的缺漏不會被算進來。
- 2013–2025 年下市的 161 家公司在歐噴完全沒有資料；這題只比兩邊都收的公司，不衡量存活者偏誤。
- 23:50 之後的公告自 2022-07 起幾乎都沒有（`late_night_incomplete`），每年約 20 則重大訊息，不足以讓 C4 失敗。
- 沒有抽查到的日子只有 `find_gaps` 的自動偵測；它找的是連續空白，零星漏抓找不到。

- 沒有全文的公告（`has_detail = false`）可能不在官方紀錄裡：2024-11-01 鑽石投資（6901）有 7 則重複發布，MOPS 兩個查詢介面都只剩第 1 則（[I063](../issues/I063-openfun-keeps-withdrawn-announcements.md)）。計算公告數時要排除或另外核對。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-26 | 試跑 | — | 出題（未部署共享 DB）：獨立拋棄式 Postgres（port 5435）以分支 SQL 建 89 個 pop 物件，經分支 API（port 5005）爬 85 天；C1–C8 全部 0 違規，C4 可比對 33,513。負對照：2026-11-12 的標記改短成 15:10 時，C7 會 FAIL（204 則缺漏只涵蓋 157 則） |
| 2026-12-29 | 8／8 PASS | [run](../runs/2026-12-29_Q135_r150.md) | 第 150 輪第一次正式執行 |
| 2026-12-29 | 8／8 PASS | [run](../runs/2026-12-29_Q135_r152.md) | 第 152 輪：PR #120 合併後回歸，[I063](../issues/I063-openfun-keeps-withdrawn-announcements.md) 關閉。 |
