---
id: Q123
title: 2330、3533、8069 的 2024 年第三季財報，市場從重大訊息得知的時間比 pop 用的法定期限（11-14）早幾天？公告裡的前三季累計 EPS 和季報表三季合計一致嗎？
strategy: event              # §5.1 事件 × 成長
status: passing
stocks: ["2330", "3533", "8069"]
window: {since: 2024-11-01, until: 2024-11-14}
pop_tables: [material_info, mops_quarterly_financials]
crawl:
  - seed: market_material_info_day_list
    filters: {}
    order_by: ["spoke_date"]
    since: 2024-11-01
    until: 2024-11-14
    budget: 14
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2330", "3533", "8069"]}
    order_by: ["quarter_end"]
    since: 2024-03-31
    until: 2024-09-30
    budget: 9                # 3 季 × 3 檔
issues: []
last_run: 2026-12-29
---

## 決策情境
決策時點 T = 財報公告當天收盤後。季報表的 `available_date` 是法定期限（Q3 = 11-14，安全界，永遠不會偏早）；重大訊息有實際公告時間。公告早於期限 → 事件研究的第 0 日改用 `announced_at` 的下一個交易日；期限前找不到公告 → 維持用 `available_date`。

**品質目的**：重大訊息說明欄是公司自己填的文字，季報表是 MOPS 彙總報表（t163sb04），兩者是不同的申報，EPS 可以互相驗證；同時確認 `available_date` 沒有早於實際公告（早了就是前視偏差）。

## 決策 SQL
```sql
WITH expected AS (SELECT unnest(ARRAY['2330', '3533', '8069']) AS stk_code),
filing AS (
  SELECT stk_code, min(announced_at) AS announced_at
  FROM pop.material_info
  WHERE as_of BETWEEN DATE '2024-11-01' AND DATE '2024-11-14'
    AND description ~ '基本每股盈餘' AND description ~ '113/01/01\s*[~～-]\s*113/09/30'
  GROUP BY stk_code),
q AS (
  SELECT stk_code, max(available_date) AS available_date
  FROM pop.mops_quarterly_financials WHERE fiscal_year = 2024 AND quarter = 3 GROUP BY stk_code)
SELECT e.stk_code, f.announced_at, q.available_date, q.available_date - f.announced_at::DATE AS days_earlier,
       CASE WHEN f.announced_at IS NULL OR q.available_date IS NULL THEN '資料不足'
            WHEN f.announced_at::DATE < q.available_date THEN '第 0 日改用公告時間'
            ELSE '維持法定期限' END AS decision
FROM expected e LEFT JOIN filing f USING (stk_code) LEFT JOIN q USING (stk_code)
ORDER BY e.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 三檔在 11-01 ～ 11-14 都有第三季財報公告，也都有 2024 Q1～Q3 季報
```sql
SELECT s.stk_code,
       (SELECT count(*) FROM pop.material_info m
        WHERE m.stk_code = s.stk_code AND m.as_of BETWEEN DATE '2024-11-01' AND DATE '2024-11-14'
          AND m.description ~ '基本每股盈餘' AND m.description ~ '113/01/01\s*[~～-]\s*113/09/30') AS filings,
       (SELECT count(DISTINCT quarter) FROM pop.mops_quarterly_financials q
        WHERE q.stk_code = s.stk_code AND q.fiscal_year = 2024 AND q.quarter <= 3 AND q.eps IS NOT NULL) AS quarters
FROM unnest(ARRAY['2330', '3533', '8069']) AS s(stk_code)
WHERE NOT EXISTS (SELECT 1 FROM pop.material_info m
        WHERE m.stk_code = s.stk_code AND m.as_of BETWEEN DATE '2024-11-01' AND DATE '2024-11-14'
          AND m.description ~ '基本每股盈餘' AND m.description ~ '113/01/01\s*[~～-]\s*113/09/30')
   OR (SELECT count(DISTINCT quarter) FROM pop.mops_quarterly_financials q
        WHERE q.stk_code = s.stk_code AND q.fiscal_year = 2024 AND q.quarter <= 3 AND q.eps IS NOT NULL) <> 3
```

### C2 cross-source — 公告文字裡的前三季累計基本 EPS = 季報表 Q1＋Q2＋Q3 單季 EPS（誤差 0.03 元）
門檻：三個單季值各自四捨五入到 0.01，合計最多差 0.015，加上累計值本身的捨入與加權股數變動，取 0.03。
```sql
WITH a AS (
  SELECT stk_code, spoke_time,
         substring(description FROM '基本每股盈餘[^:：]*[:：]\s*(-?[0-9.]+)')::NUMERIC AS eps_announced
  FROM pop.material_info
  WHERE stk_code IN ('2330', '3533', '8069') AND as_of BETWEEN DATE '2024-11-01' AND DATE '2024-11-14'
    AND description ~ '基本每股盈餘' AND description ~ '113/01/01\s*[~～-]\s*113/09/30'),
q AS (
  SELECT stk_code, sum(eps) AS eps_sum FROM (
    SELECT DISTINCT stk_code, quarter, eps FROM pop.mops_quarterly_financials
    WHERE fiscal_year = 2024 AND quarter <= 3) AS d
  GROUP BY stk_code HAVING count(*) = 3)
SELECT stk_code, spoke_time, eps_announced, eps_sum
FROM a JOIN q USING (stk_code)
WHERE eps_announced IS NULL OR abs(eps_announced - eps_sum) > 0.03
```
可比對列數（預期至少 3；3533 的原公告與更正公告各一列）：
```sql
SELECT count(*) FROM pop.material_info m
WHERE m.stk_code IN ('2330', '3533', '8069') AND m.as_of BETWEEN DATE '2024-11-01' AND DATE '2024-11-14'
  AND m.description ~ '基本每股盈餘' AND m.description ~ '113/01/01\s*[~～-]\s*113/09/30'
  AND EXISTS (SELECT 1 FROM pop.mops_quarterly_financials q
              WHERE q.stk_code = m.stk_code AND q.fiscal_year = 2024 AND q.quarter = 3 AND q.eps IS NOT NULL)
```

### C3 point-in-time — 季報表的可用日不早於財報的實際公告日（早於就是前視偏差）
```sql
SELECT q.stk_code, q.available_date, min(m.announced_at) AS announced_at
FROM pop.mops_quarterly_financials q
JOIN pop.material_info m ON m.stk_code = q.stk_code
WHERE q.fiscal_year = 2024 AND q.quarter = 3 AND q.stk_code IN ('2330', '3533', '8069')
  AND m.as_of BETWEEN DATE '2024-11-01' AND DATE '2024-11-14'
  AND m.description ~ '基本每股盈餘' AND m.description ~ '113/01/01\s*[~～-]\s*113/09/30'
GROUP BY q.stk_code, q.available_date
HAVING q.available_date < min(m.announced_at)::DATE
```

## 已知限制
- 比對只到「公告文字」與「彙總報表」，不是查核報告原文。
- 說明欄是自由文字，公司不照範本填寫時正規表示式會抓不到；抓不到會在 C1 出現，不會被當成一致。
- 期限前沒有發重大訊息的公司不在本題範圍，不能推論它沒有公告財報。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-24 | 試跑 | — | 出題（未部署共享 DB）：獨立拋棄式 Postgres（pg_ivm，port 55432）以分支 SQL 建 76 個 pop 物件，經分支 API（port 5003）實際爬取；C1–C3 全部 0 違規，C2 可比對 4（2330 30.80、3533 56.90 兩則、8069 4.67）；公告比法定期限早 2、3、8 天 |
| 2026-12-29 | 3／3 PASS | [run](../runs/2026-12-29_Q123_r150.md) | 第 150 輪第一次正式執行 |
