---
id: Q136
title: 2020 年 3 月暴跌期間（以 3-20、3-24 為例），哪些上市櫃公司公告決定買回庫藏股？依公告時間，最早哪一天能反應？
strategy: event              # §5.1 事件 × 關鍵字查詢
status: passing
stocks: ["全部上市櫃"]
window: {since: 2020-03-20, until: 2020-03-24}
pop_tables: [openfun_material_info, openfun_material_info_day, material_info]
crawl:
  - seed: openfun_material_info_day_list
    filters: {spoke_date: ["2020-03-20", "2020-03-24"]}
    order_by: ["spoke_date"]
    since: 2020-03-20
    until: 2020-03-24
    budget: 2
  - seed: market_material_info_day_list
    filters: {spoke_date: ["2020-03-20", "2020-03-24"]}
    order_by: ["spoke_date"]
    since: 2020-03-20
    until: 2020-03-24
    budget: 2
issues: []
last_run: 2026-12-30
---

## 決策情境
決策時點 T = 公告的 `announced_at`。買回庫藏股的董事會決議多在收盤後公告：`after_close` → 事件第 0 日是下一個交易日；`before_open`、`trading_hours` → 當天。
事件母體用主旨關鍵字（買回＋股份／庫藏股，加上「決議」），執行情形、期間屆滿、註銷不是新的決定，不算。

**品質目的**：這是歐噴歷史庫的主要用途（關鍵字找事件）。確認找到的事件和官方全文找到的一樣、公開時間正確，而且日子完整。

**不可直接拿來回測**：2025 年底以前下市的公司不在歐噴裡，它們當時買回股份的事件查不到（官方版查得到）。

## 決策 SQL
```sql
SELECT o.stk_code, o.company_name, o.announced_at, o.session, o.correction_type, left(o.subject, 40) AS subject,
       CASE WHEN d.coverage_status <> 'no_gap_found' THEN '當天有缺漏，先用官方版補'
            WHEN o.correction_type IS NOT NULL THEN '更正或補充，不是新事件'
            WHEN o.session = 'after_close' THEN '第 0 日 = 下一個交易日'
            ELSE '第 0 日 = 當天' END AS event_day_rule
FROM pop.openfun_material_info o
JOIN pop.openfun_material_info_day d ON d.spoke_date = o.as_of
WHERE o.as_of IN (DATE '2020-03-20', DATE '2020-03-24')
  AND o.subject ~ '買回' AND o.subject ~ '決議' AND o.subject !~ '執行|屆滿|註銷|完畢'
ORDER BY o.announced_at, o.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 兩天都有載入，而且沒有發現漏抓的時段
```sql
SELECT g.d, o.is_loaded, o.coverage_status
FROM (VALUES (DATE '2020-03-20'), (DATE '2020-03-24')) AS g(d)
LEFT JOIN pop.openfun_material_info_day o ON o.spoke_date = g.d
WHERE o.is_loaded IS NOT TRUE OR o.coverage_status <> 'no_gap_found'
```

### C2 cross-source — 用同一組關鍵字查官方版，兩邊找到的事件相同（官方多出來的只能是歐噴沒收錄過的公司）
```sql
WITH o AS (SELECT stk_code, announced_at, seq_no FROM pop.openfun_material_info
           WHERE as_of IN (DATE '2020-03-20', DATE '2020-03-24')
             AND subject ~ '買回' AND subject ~ '決議' AND subject !~ '執行|屆滿|註銷|完畢'),
m AS (SELECT stk_code, announced_at, seq_no FROM pop.material_info
      WHERE as_of IN (DATE '2020-03-20', DATE '2020-03-24') AND market IN ('sii', 'otc')
        AND subject ~ '買回' AND subject ~ '決議' AND subject !~ '執行|屆滿|註銷|完畢'
        AND stk_code IN (SELECT stk_code FROM pop.openfun_material_info WHERE as_of <= DATE '2020-03-24'))
SELECT 'only_openfun' AS side, * FROM (SELECT * FROM o EXCEPT SELECT * FROM m) AS a
UNION ALL SELECT 'only_official', * FROM (SELECT * FROM m EXCEPT SELECT * FROM o) AS b
```
可比對列數：
```sql
SELECT count(*) FROM pop.openfun_material_info
WHERE as_of IN (DATE '2020-03-20', DATE '2020-03-24')
  AND subject ~ '買回' AND subject ~ '決議' AND subject !~ '執行|屆滿|註銷|完畢'
```

### C3 point-in-time — `session` 與發言時間一致，發言日期 = 抓取日；事實發生日沒有被當成公開日
```sql
SELECT stk_code, announced_at, session, event_date FROM pop.openfun_material_info
WHERE as_of IN (DATE '2020-03-20', DATE '2020-03-24')
  AND (spoke_date <> as_of OR announced_at::DATE <> as_of
       OR session <> CASE WHEN announced_at::TIME < TIME '09:00' THEN 'before_open'
                          WHEN announced_at::TIME <= TIME '13:30' THEN 'trading_hours' ELSE 'after_close' END)
```

### C4 completeness — 事件都有全文（買回數量與價格區間寫在說明裡）
```sql
SELECT stk_code, announced_at FROM pop.openfun_material_info
WHERE as_of IN (DATE '2020-03-20', DATE '2020-03-24') AND NOT has_detail
  AND subject ~ '買回' AND subject ~ '決議' AND subject !~ '執行|屆滿|註銷|完畢'
```

## 已知限制
- 主旨是自由文字：只寫「庫藏股」而沒有「買回」「決議」的公告不會被選到；兩邊用同一組關鍵字，C2 看不出這種遺漏。
- 休市日的公告順延到下一個交易日，交易日曆要另外接。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-26 | 試跑 | — | 出題（未部署共享 DB）：獨立拋棄式 Postgres（port 5435）以分支 SQL 建 89 個 pop 物件，經分支 API（port 5005）爬 85 天；C1–C4 全部 0 違規，C2 可比對 51 |
| 2026-12-29 | 4／4 PASS | [run](../runs/2026-12-29_Q136_r150.md) | 第 150 輪第一次正式執行 |
| 2026-12-29 | 4／4 PASS | [run](../runs/2026-12-29_Q136_r152.md) | 第 152 輪：PR #121 部署後回歸。 |
| 2026-12-30 | 4／4 PASS | 部署後回歸，I065～I073 |
