---
id: Q122
title: 開始累積重大訊息後的第一週，上市、上櫃各有哪些公告在收盤後才發布、最早只能在下一個交易日反應？這 7 天（含週末）是不是兩個市場每天都有收錄，更正公告沒有蓋掉原公告？
strategy: event              # §5.1 事件
status: draft                # 要先連續累積 7 天；見「何時能跑」
stocks: ["2330", "3533", "8069"]
window: {since: 2026-12-24, until: 2026-12-30}   # 部署時改成實際開始累積的 7 天；斷言自己從資料算起點
pop_tables: [market_material_info_day_list, raw_market_material_info, material_info]
crawl:
  - seed: market_material_info_day_list
    filters: {}
    order_by: ["spoke_date"]
    budget: 16               # 7 天 × 2 個市場，外加少量第 2 份快照；讀 API 的收錄目錄，不連官方網站
issues: []
last_run: null
---

## 何時能跑
OpenAPI 只給前一日，沒有歷史可以補。排程開始後**連續累積滿 7 個發言日期**（第 8 天早上收錄後）才能跑。天數不夠或中間漏抓時 C1 會回傳違規列，這是正確結果，不要縮短窗口。

## 決策情境
決策時點 T = 公告的 `announced_at`（發言日期＋發言時間）。`session = 'after_close'` → 當天已經不能成交，事件研究的第 0 日用下一個交易日；`before_open`、`trading_hours` → 第 0 日用當天。把收盤後的公告算成當天反應，等於用了還不知道的消息。

**品質目的**：`material_info` 是新表，這題是第一次驗：
1. 完整性：連續 7 天兩個市場都有收錄。沒有收錄和沒有公告必須分得開。
2. 時點：發言日期 = 收錄日，抓取時間晚於公告時間。
3. 更正：更正公告和原公告都在。

## 決策 SQL
```sql
WITH days AS (
  SELECT (min(spoke_date) + n) AS as_of FROM pop.market_material_info_day_list CROSS JOIN generate_series(0, 6) AS n GROUP BY n
), expected AS (
  SELECT s.stk_code, s.market, d.as_of
  FROM (VALUES ('2330', 'sii'), ('3533', 'sii'), ('8069', 'otc')) AS s(stk_code, market) CROSS JOIN days d
)
SELECT e.stk_code, e.as_of, m.announced_at, m.session, m.correction_type, left(m.subject, 40) AS subject,
       CASE WHEN NOT EXISTS (SELECT 1 FROM pop.raw_market_material_info r
                             WHERE r.market = e.market AND r.spoke_date = e.as_of AND r.material_info IS NOT NULL) THEN '沒有收錄'
            WHEN m.stk_code IS NULL THEN '當天沒有公告'
            WHEN m.session = 'after_close' THEN '第 0 日 = 下一個交易日'
            ELSE '第 0 日 = 當天（休市日順延）' END AS event_day_rule
FROM expected e
LEFT JOIN pop.material_info m ON m.as_of = e.as_of AND m.stk_code = e.stk_code
ORDER BY e.stk_code, e.as_of, m.announced_at
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 從開始累積那天起連續 7 天（含週末），兩個市場每天都有收錄
```sql
SELECT m.market, s.start_date + n AS missing_date
FROM (SELECT coalesce(min(spoke_date), CURRENT_DATE) AS start_date FROM pop.market_material_info_day_list) AS s
CROSS JOIN generate_series(0, 6) AS n
CROSS JOIN (VALUES ('sii'), ('otc')) AS m(market)
WHERE NOT EXISTS (SELECT 1 FROM pop.market_material_info_day_list l
                  WHERE l.market = m.market AND l.spoke_date = s.start_date + n)
```

### C2 internal — 全表：每份快照都讀得到，則數 = 攤平後的列數，而且不是 0
```sql
SELECT r.market, r.spoke_date, r.snapshot_no, r.material_info->>'count' AS raw_count, count(m.stk_code) AS flattened
FROM pop.raw_market_material_info r
LEFT JOIN pop.material_info m ON m.market = r.market AND m.as_of = r.spoke_date AND m.snapshot_no = r.snapshot_no
GROUP BY r.market, r.spoke_date, r.snapshot_no, r.material_info
HAVING r.material_info IS NULL OR count(m.stk_code) = 0
    OR (r.material_info->>'count')::INT <> count(m.stk_code)
```

### C3 point-in-time — 全表：發言日期 = 收錄日，抓取時間晚於公告時間，時段標記與時鐘一致
```sql
SELECT stk_code, as_of, spoke_date, announced_at, fetched_at, session
FROM pop.material_info
WHERE spoke_date IS DISTINCT FROM as_of
   OR announced_at IS NULL OR fetched_at IS NULL OR fetched_at <= announced_at
   OR fetched_at > (now() AT TIME ZONE 'Asia/Taipei')
   OR session IS DISTINCT FROM CASE WHEN spoke_time < '09:00:00' THEN 'before_open'
                                    WHEN spoke_time <= '13:30:00' THEN 'trading_hours'
                                    ELSE 'after_close' END
```

### C4 uniqueness — 全表：同一則公告只有一列（重跑收錄或多份快照沒有造成重複）
```sql
SELECT market, stk_code, spoke_date, spoke_time, announcement_id, count(*) AS n
FROM pop.material_info
GROUP BY market, stk_code, spoke_date, spoke_time, announcement_id
HAVING count(*) > 1
```

### C5 internal — 全表：快照編號連續，後來的快照沒有取代前一份
```sql
SELECT market, spoke_date, max(snapshot_no) AS last_no, count(*) AS n
FROM pop.market_material_info_day_list
GROUP BY market, spoke_date
HAVING max(snapshot_no) <> count(*) OR min(snapshot_no) <> 1
```

### C6 validity — 全表：代號、主旨、說明不是空的，市場別在範圍內
```sql
SELECT stk_code, as_of, spoke_time, market
FROM pop.material_info
WHERE coalesce(stk_code, '') = '' OR coalesce(subject, '') = '' OR coalesce(description, '') = ''
   OR market IS NULL OR market NOT IN ('sii', 'otc')
```

## 跑的時候要補的人工比對
從 MOPS 網站「歷史重大訊息」（https://mops.twse.com.tw/mops/#/web/t05st01 ，用瀏覽器查）查上面三檔在窗口內的公告時間與主旨，寫成 golden 表並加一條 accuracy 斷言（雙向比對，多一則或少一則都算違規）。窗口內要至少有一則更正公告和它的原公告；沒有就換一檔有更正的公司。沒補 golden 之前，這題不能標 `passing`。

## 已知限制
- `session` 只看時鐘（09:00–13:30），不知道休市日；「下一個交易日」要用 `ohlcv_daily` 的交易日曆算。
- 只有上市與上櫃，興櫃與公開發行不在範圍。
- `correction_type` 由主旨文字判斷，主旨沒寫「更正」「補充」的修改抓不到。
- 某市場整天沒有公告時 OpenAPI 會回什麼還沒有觀察到。空回應沒有日期，會被當成沒有收錄，C1 會違規；真的遇到時先看 `attempts.jsonl` 再判斷，不要直接放寬 C1。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
