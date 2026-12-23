---
id: Q123
title: 2330、3533、8069 的 2026 年度財報，市場從重大訊息得知的時間比 pop 用的法定期限（2027-03-31）早幾天？公告裡的全年累計 EPS 和季報表四季合計一致嗎？
strategy: event              # §5.1 事件 × 成長
status: draft                # 要累積到 2027-03-31；見「何時能跑」
stocks: ["2330", "3533", "8069"]
window: {since: 2027-01-01, until: 2027-03-31}
pop_tables: [market_material_info_day_list, material_info, mops_quarterly_financials]
crawl:
  - seed: market_material_info_day_list
    filters: {}
    order_by: ["spoke_date"]
    since: 2027-01-01
    until: 2027-03-31
    budget: 200              # 90 天 × 2 個市場；讀 API 的收錄目錄，不連官方網站
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2330", "3533", "8069"]}
    order_by: ["quarter_end"]
    since: 2026-03-31
    until: 2026-12-31
    budget: 12               # 4 季 × 3 檔
issues: []
last_run: null
---

## 何時能跑
重大訊息只有開始累積之後的資料，原本的 2024 年第三季沒有收錄，所以改用下一份還沒公告的財報（2026 年度）。需要**在 2027-01-01 以前開始每日收錄，並收到 2027-03-31**，最早 2027-04-01 才能跑。較晚才開始累積時，改成 2027 年第一季（窗口 2027-04-01 ～ 05-15），不要把 C0 拿掉。

## 決策情境
決策時點 T = 財報公告當天收盤後。季報表的 `available_date` 是法定期限（年報 = 隔年 3 月 31 日，安全界，永遠不會偏早）；重大訊息有實際公告時間。公告早於期限 → 事件研究的第 0 日改用 `announced_at` 的下一個交易日；期限前找不到公告 → 維持用 `available_date`。

**品質目的**：重大訊息說明欄是公司自己填的文字，季報表是 MOPS 彙總報表（t163sb04／t163sb06），兩者是不同的申報，EPS 可以互相驗證；同時確認 `available_date` 沒有早於實際公告（早了就是前視偏差）。

## 決策 SQL
```sql
WITH expected AS (SELECT unnest(ARRAY['2330', '3533', '8069']) AS stk_code),
filing AS (
  SELECT stk_code, min(announced_at) AS announced_at
  FROM pop.material_info
  WHERE as_of BETWEEN DATE '2027-01-01' AND DATE '2027-03-31'
    AND description ~ '基本每股盈餘' AND description ~ '115/01/01\s*[~～-]\s*115/12/31'
  GROUP BY stk_code),
q AS (
  SELECT stk_code, max(available_date) AS available_date
  FROM pop.mops_quarterly_financials WHERE fiscal_year = 2026 AND quarter = 4 GROUP BY stk_code)
SELECT e.stk_code, f.announced_at, q.available_date, q.available_date - f.announced_at::DATE AS days_earlier,
       CASE WHEN f.announced_at IS NULL OR q.available_date IS NULL THEN '資料不足'
            WHEN f.announced_at::DATE < q.available_date THEN '第 0 日改用公告時間'
            ELSE '維持法定期限' END AS decision
FROM expected e LEFT JOIN filing f USING (stk_code) LEFT JOIN q USING (stk_code)
ORDER BY e.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C0 completeness — 窗口內兩個市場每天都有收錄（漏抓的日子可能正好是公告日）
```sql
SELECT m.market, d::DATE AS missing_date
FROM generate_series(DATE '2027-01-01', DATE '2027-03-31', INTERVAL '1 day') AS d
CROSS JOIN (VALUES ('sii'), ('otc')) AS m(market)
WHERE NOT EXISTS (SELECT 1 FROM pop.market_material_info_day_list l
                  WHERE l.market = m.market AND l.spoke_date = d::DATE)
```

### C1 completeness — 三檔在 2027-01-01 ～ 03-31 都有年度財報公告，也都有 2026 Q1～Q4 季報
```sql
SELECT s.stk_code,
       (SELECT count(*) FROM pop.material_info m
        WHERE m.stk_code = s.stk_code AND m.as_of BETWEEN DATE '2027-01-01' AND DATE '2027-03-31'
          AND m.description ~ '基本每股盈餘' AND m.description ~ '115/01/01\s*[~～-]\s*115/12/31') AS filings,
       (SELECT count(DISTINCT quarter) FROM pop.mops_quarterly_financials q
        WHERE q.stk_code = s.stk_code AND q.fiscal_year = 2026 AND q.quarter <= 4 AND q.eps IS NOT NULL) AS quarters
FROM unnest(ARRAY['2330', '3533', '8069']) AS s(stk_code)
WHERE NOT EXISTS (SELECT 1 FROM pop.material_info m
        WHERE m.stk_code = s.stk_code AND m.as_of BETWEEN DATE '2027-01-01' AND DATE '2027-03-31'
          AND m.description ~ '基本每股盈餘' AND m.description ~ '115/01/01\s*[~～-]\s*115/12/31')
   OR (SELECT count(DISTINCT quarter) FROM pop.mops_quarterly_financials q
        WHERE q.stk_code = s.stk_code AND q.fiscal_year = 2026 AND q.quarter <= 4 AND q.eps IS NOT NULL) <> 4
```

### C2 cross-source — 公告文字裡的全年累計基本 EPS = 季報表四季單季 EPS 合計（誤差 0.03 元）
門檻：四個單季值各自四捨五入到 0.01，合計最多差 0.02，加上累計值本身的捨入 0.005，取 0.03。
```sql
WITH a AS (
  SELECT stk_code, spoke_time,
         substring(description FROM '基本每股盈餘[^:：]*[:：]\s*(-?[0-9.]+)')::NUMERIC AS eps_announced
  FROM pop.material_info
  WHERE stk_code IN ('2330', '3533', '8069') AND as_of BETWEEN DATE '2027-01-01' AND DATE '2027-03-31'
    AND description ~ '基本每股盈餘' AND description ~ '115/01/01\s*[~～-]\s*115/12/31'),
q AS (
  SELECT stk_code, sum(eps) AS eps_sum FROM (
    SELECT DISTINCT stk_code, quarter, eps FROM pop.mops_quarterly_financials
    WHERE fiscal_year = 2026 AND quarter <= 4) AS d
  GROUP BY stk_code HAVING count(*) = 4)
SELECT stk_code, spoke_time, eps_announced, eps_sum
FROM a JOIN q USING (stk_code)
WHERE eps_announced IS NULL OR abs(eps_announced - eps_sum) > 0.03
```
可比對列數（預期至少 3）：
```sql
SELECT count(*) FROM pop.material_info m
WHERE m.stk_code IN ('2330', '3533', '8069') AND m.as_of BETWEEN DATE '2027-01-01' AND DATE '2027-03-31'
  AND m.description ~ '基本每股盈餘' AND m.description ~ '115/01/01\s*[~～-]\s*115/12/31'
  AND EXISTS (SELECT 1 FROM pop.mops_quarterly_financials q
              WHERE q.stk_code = m.stk_code AND q.fiscal_year = 2026 AND q.quarter = 4 AND q.eps IS NOT NULL)
```

### C3 point-in-time — 季報表的可用日不早於財報的實際公告日（早於就是前視偏差）
```sql
SELECT q.stk_code, q.available_date, min(m.announced_at) AS announced_at
FROM pop.mops_quarterly_financials q
JOIN pop.material_info m ON m.stk_code = q.stk_code
WHERE q.fiscal_year = 2026 AND q.quarter = 4 AND q.stk_code IN ('2330', '3533', '8069')
  AND m.as_of BETWEEN DATE '2027-01-01' AND DATE '2027-03-31'
  AND m.description ~ '基本每股盈餘' AND m.description ~ '115/01/01\s*[~～-]\s*115/12/31'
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
