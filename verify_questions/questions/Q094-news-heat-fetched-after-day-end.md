---
id: Q094
title: 鴻海、聯發科、長榮在 2026-11-05（週四）的新聞則數，是否比前 5 個月「平日」取樣日的平均高 50% 以上？新聞是在取樣日結束後才抓的嗎（沒有凍結成半天的則數）？每則新聞的日期就是取樣日、同一天同一連結只出現一次嗎？
strategy: event              # §5.1 事件／新聞熱度
status: passing
stocks: ["2317", "2454", "2603"]
window: {since: 2026-06-05, until: 2026-11-05}
pop_tables: [finmind_news, raw_finmind_news]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: finmind_news_monthly_list
    filters: {stk_code: ["2317", "2454", "2603"]}
    order_by: ["month_start_date"]
    since: 2026-06-05
    until: 2026-11-05        # 不含 2026-12-05：今天（週六）還沒結束，抓了會凍結成半天的則數（C1 要抓的就是這件事）
    budget: 18               # FinMind；6 個取樣日 × 3 檔（≤ 20）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-11-05（取樣日，週四；只用 as_of ≤ T、而且取樣日已結束才抓的列）。某檔 11-05 的新聞則數（link 去重）≥ 前 5 個月平日（週一～週五）取樣日平均的 1.5 倍，而且基準平均 ≥ 5 則 → 「新聞熱度升溫」，列入事件觀察；否則不動作。

**品質目的**：`finmind_news_monthly_list` 每月 5 日取樣，adapter 只抓「取樣日當天」的新聞（`app/finmind_news_source.py` `get_news`：`data_date = as_of`）。取樣日當天還沒結束就抓，則數會是半天的值，而且 raw 被 IMMV 凍結、不會自己重抓（I037「同類但未修」的方案 B：月取樣 seed 的上限是 `CURRENT_DATE`）。這題用 `job_control.fetch_record.first_at`（I035）檢查**實際抓取時間**，不靠卡片的 `until`；Q061 只驗 2330、以 `until: yesterday` 避開，沒有斷言守住別人提早抓。

邊界案例：
- 2026-12-05（今天）是週六、也是下一個取樣日：卡片故意不抓；誰在今天抓了，C1 會報。
- 週末取樣日新聞少：2330 的 2026-04-05（週日）只有 2 則、2026-09-05（週六）14 則（第 54 輪 Q061 的資料），所以基準只取平日；2026-06-05（週五）～ 10-05（週一）中 07-05（週日）、09-05（週六）不算基準。
- 同一則新聞被多個來源轉載會有不同 link，不算重複；同一 link 在同一取樣日出現兩次才是重複（[I018](../issues/I018-finmind-news-duplicates-single-day.md) 的失效模式）。

## 決策 SQL
```sql
WITH n AS (
  SELECT stk_code, as_of, count(DISTINCT link) AS n_news
  FROM pop.finmind_news
  WHERE stk_code IN ('2317','2454','2603') AND as_of BETWEEN DATE '2026-06-05' AND DATE '2026-11-05'
  GROUP BY 1, 2
), base AS (
  SELECT stk_code, avg(n_news) AS base_avg, count(*) AS n_base_days
  FROM n WHERE as_of < DATE '2026-11-05' AND extract(isodow FROM as_of) <= 5
  GROUP BY 1
)
SELECT s.stk_code, t.n_news AS n_1105, round(b.base_avg, 1) AS base_avg, b.n_base_days,
       CASE WHEN t.n_news IS NULL OR b.base_avg IS NULL THEN '資料不足'
            WHEN b.base_avg < 5 THEN '基準太小，不判斷'
            WHEN t.n_news >= 1.5 * b.base_avg THEN '新聞熱度升溫（列入事件觀察）'
            ELSE '不動作' END AS signal
FROM unnest(ARRAY['2317','2454','2603']) AS s(stk_code)
LEFT JOIN n t ON t.stk_code = s.stk_code AND t.as_of = DATE '2026-11-05'
LEFT JOIN base b ON b.stk_code = s.stk_code
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每一列新聞 raw 第一次被抓的時間（台北）晚於取樣日當天結束（全表；當天抓的則數是半天的值，I037 方案 B 的同類）
```sql
SELECT r.stk_code, r.as_of, (f.first_at AT TIME ZONE 'Asia/Taipei') AS first_fetch_taipei
FROM pop.raw_finmind_news r
JOIN job_control.fetch_record f
  ON f.url LIKE '%/api/company/' || r.stk_code || '/news/finmind?as_of=' || r.as_of::text
WHERE (f.first_at AT TIME ZONE 'Asia/Taipei')::date <= r.as_of
```

可比對列數（有抓取紀錄的 raw 列，必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM pop.raw_finmind_news r
JOIN job_control.fetch_record f
  ON f.url LIKE '%/api/company/' || r.stk_code || '/news/finmind?as_of=' || r.as_of::text
```

### C2 point-in-time — 每則新聞的日期 = 取樣日 = 回應的 data_date（全表；adapter 只抓取樣日當天，日期不同代表抓錯天或混入未來的新聞）
```sql
SELECT stk_code, as_of, data_date, news_date, link
FROM pop.finmind_news
WHERE news_date IS DISTINCT FROM as_of OR data_date IS DISTINCT FROM as_of
```

### C3 uniqueness — 同一檔、同一取樣日，同一個連結只出現一次（全表；[I018](../issues/I018-finmind-news-duplicates-single-day.md) 復發報警）
```sql
SELECT stk_code, as_of, link, count(*) AS n
FROM pop.finmind_news
GROUP BY 1, 2, 3 HAVING count(*) > 1
```

### C4 availability — 三檔 6 個取樣日（2026-06-05 ～ 11-05）都有新聞 raw 列；不是 found=true 的列，最近一次 HTTP 狀態必須是 404（adapter 的「沒有新聞」），不是 5xx 或其他錯誤（同 Q061 C1；第 95 輪第一次執行時 2603 2026-08-05 是 404，原版只接受 found=true 而 FAIL，依已知限制改寫）
```sql
WITH e AS (
  SELECT s.stk_code, d::date AS as_of
  FROM unnest(ARRAY['2317','2454','2603']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2026-06-05', DATE '2026-11-05', INTERVAL '1 month') AS d
)
SELECT e.stk_code, e.as_of, r.finmind_news->>'found' AS found,
       (SELECT h.status_code FROM job_control.http_log h
         WHERE h.url LIKE '%/' || e.stk_code || '/news/finmind?as_of=' || e.as_of::text || '%'
         ORDER BY h.started_at DESC LIMIT 1) AS last_status
FROM e LEFT JOIN pop.raw_finmind_news r ON r.stk_code = e.stk_code AND r.as_of = e.as_of
WHERE r.stk_code IS NULL
   OR ((r.finmind_news->>'found') IS DISTINCT FROM 'true'
       AND (SELECT h.status_code FROM job_control.http_log h
             WHERE h.url LIKE '%/' || e.stk_code || '/news/finmind?as_of=' || e.as_of::text || '%'
             ORDER BY h.started_at DESC LIMIT 1) IS DISTINCT FROM 404)
```

## 已知限制
- 沒有準確性斷言：新聞則數沒有管線外的權威來源（FinMind 本身就是彙整來源）。錯值防線是 C2（日期對不上就是抓錯天）與 C3（重複連結會灌水則數）。
- C1 只看第一次抓取；同一 URL 之後重抓（`n_fetches` > 1）而內容變了，raw 仍是第一次的版本（IMMV 凍結）。
- 某檔在某取樣日沒有新聞時 adapter 回 404、raw 是 NULL：C4 接受 404（第 95 輪 2603 2026-08-05（週三），12-05 重打 API 仍是 404 `no FinMind news`）。沒有管線外的來源確認 FinMind 真的沒收錄；決策的基準平均因此少一天（2603 只有 2 個平日）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題（第 91 輪）：SQL 都可執行、沒有 WARN；三檔還沒爬：C4 FAIL 18、決策資料不足；C1 可比對 12（2330，Q061 爬的）0 違規，負對照把門檻放寬成「取樣日後 30 天內抓」會抓到 1 列（2026-11-05，12-05 抓）；C2 全表 366 則 0 違規、C3 0 違規；dry-run FinMind 18 |
| 2026-12-05 | PASS 4／4（C4 改寫後） | [run](../runs/2026-12-05_Q094_r95.md) | 第一次執行（第 95 輪）：補爬新聞 18 列（FinMind 18 次）；C1 可比對 29、C2、C3 0 違規；C4 原版 FAIL 1（2603 2026-08-05 是 404 沒有新聞），依已知限制改成接受 404 後 PASS；三檔都不動作 |
| 2026-12-21 | PASS 4／4 | [r141](../runs/2026-12-21_Q094_r141.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 18 列 |
