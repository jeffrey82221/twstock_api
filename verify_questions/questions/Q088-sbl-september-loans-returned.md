---
id: Q088
title: 2330、2317、2454 在 2026 年 9 月借出的股票，到 11-05 已還回超過一半嗎？還券明細的借券成交日、方式、費率對得上 TWSE 歷史借券成交明細、還券張數不超過借出張數、每月都有取樣嗎？
strategy: flow               # §5.1 籌碼
status: passing
stocks: ["2330", "2317", "2454"]
window: {since: 2026-09-01, until: 2026-11-05}
pop_tables: [sbl_history, raw_sbl_history]
crawl:
  - seed: sbl_history_monthly_list
    filters: {stk_code: ["2330", "2317", "2454"]}
    order_by: ["month_start_date"]
    since: 2026-09-01        # 取樣日 09-05、10-05、11-05（完成還券日落在 08-05 ～ 11-05）
    until: 2026-11-01
    budget: 9                # TWSE t13sa870；出題時已在庫（Q009、Q048）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-11-05（最近一個取樣日）。`sbl_history` 是已完成還券的合約（t13sa870），每列帶原本的借券成交日；把「借券成交日在 2026-09」的還券張數加總，除以 TWSE 公布的 9 月借券成交總張數，就是 9 月借出的部位到 T 已還回的比例。> 50% → 9 月的借券部位多半已回補，不再當成空方壓力（不動作）；≤ 50% → 借券部位還在外面，降低權重。

邊界案例：
- 同一筆借券可以分多次還；還券明細的張數是每次還的張數，所以只能驗「還券合計 ≤ 借出」，不能要求相等。
- 費率異動（t13sa710 `費率異動` 欄標 `**`）：2330 2026-09-02 有 2 筆（786、200 張，0.25%）；出題時還券明細也記 0.25%（兩頁都看不出這是異動前還是異動後的費率）。
- 只有議借：三檔 9 月 1–4 日的借券都是議借，定價、競價沒有出現。

## 決策 SQL
```sql
WITH lent(stk_code, lots) AS (VALUES ('2330', 225509), ('2317', 73067), ('2454', 19541)),
r AS (
  SELECT stk_code, sum(quantity_lots) AS returned FROM pop.sbl_history
  WHERE stk_code IN ('2330','2317','2454') AND transaction_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30'
    AND completion_date <= DATE '2026-11-05' AND as_of <= DATE '2026-11-05'
  GROUP BY 1
)
SELECT l.stk_code, l.lots AS lent_sep, r.returned, round(100.0 * r.returned / l.lots, 1) AS returned_pct,
       CASE WHEN r.returned IS NULL THEN '資料不足' WHEN r.returned > 0.5 * l.lots THEN '不動作' ELSE '降低權重' END AS signal
FROM lent l LEFT JOIN r USING (stk_code)
ORDER BY 1
```
9 月借出總張數取自 t13sa710 的 `notes`（成交總張數：2330 225,509、2317 73,067、2454 19,541 張），2026-12-05 取得。

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 2026-09-01 ～ 04 借出、已還券的合約：借券成交日＋方式＋費率在 TWSE 歷史借券成交明細找得到，且還券張數合計不超過該組借出張數
golden 取自 `www.twse.com.tw/SBL/t13sa710?response=json&startDate=20260901&endDate=20260930&stockNo=<代號>`（歷史借券成交明細，2026-12-05 取得），依（成交日、交易方式、費率）加總成交張數；管線走 `SBL/t13sa870`（已完成還券明細，`app/twse_sbl_source.py`），同一個借券系統的另一個查詢介面（README §7.1 accuracy 第 1 類）。抓得到 adapter 的借券日錯位、費率欄位錯置（例：拿到還券時的異動費率）、張數單位；抓不到 TWSE 兩個介面同時錯。
```sql
WITH golden(stk_code, d, typ, fee, lent) AS (VALUES
('2330', DATE '2026-09-01', '議借', 0.01, 33), ('2330', DATE '2026-09-01', '議借', 0.22, 143), ('2330', DATE '2026-09-01', '議借', 0.62, 22), ('2330', DATE '2026-09-02', '議借', 0.18, 26), ('2330', DATE '2026-09-02', '議借', 0.01, 18), ('2330', DATE '2026-09-02', '議借', 0.25, 1557), ('2330', DATE '2026-09-03', '議借', 1.5, 3900), ('2330', DATE '2026-09-03', '議借', 0.01, 420), ('2330', DATE '2026-09-03', '議借', 0.2, 165), ('2330', DATE '2026-09-03', '議借', 0.05, 310), ('2330', DATE '2026-09-03', '議借', 0.37, 969), ('2330', DATE '2026-09-03', '議借', 0.41, 2269), ('2330', DATE '2026-09-04', '議借', 0.41, 341), ('2330', DATE '2026-09-04', '議借', 1.0, 650), ('2330', DATE '2026-09-04', '議借', 0.62, 1250), ('2330', DATE '2026-09-04', '議借', 0.2, 13), ('2330', DATE '2026-09-04', '議借', 0.25, 42),
('2317', DATE '2026-09-01', '議借', 0.35, 77), ('2317', DATE '2026-09-02', '議借', 0.35, 10566), ('2317', DATE '2026-09-02', '議借', 0.25, 4200), ('2317', DATE '2026-09-03', '議借', 0.25, 400), ('2317', DATE '2026-09-03', '議借', 0.03, 6), ('2317', DATE '2026-09-03', '議借', 0.01, 2265), ('2317', DATE '2026-09-04', '議借', 0.35, 597), ('2317', DATE '2026-09-04', '議借', 0.25, 2000), ('2317', DATE '2026-09-04', '議借', 0.41, 901), ('2317', DATE '2026-09-04', '議借', 0.03, 902),
('2454', DATE '2026-09-01', '議借', 0.2, 61), ('2454', DATE '2026-09-01', '議借', 0.25, 34), ('2454', DATE '2026-09-02', '議借', 0.35, 105), ('2454', DATE '2026-09-02', '議借', 0.57, 4), ('2454', DATE '2026-09-02', '議借', 0.4, 119), ('2454', DATE '2026-09-02', '議借', 0.25, 347), ('2454', DATE '2026-09-02', '議借', 0.2, 164), ('2454', DATE '2026-09-02', '議借', 0.22, 11), ('2454', DATE '2026-09-02', '議借', 0.38, 44), ('2454', DATE '2026-09-03', '議借', 0.2, 70), ('2454', DATE '2026-09-03', '議借', 0.22, 42), ('2454', DATE '2026-09-03', '議借', 0.25, 1000), ('2454', DATE '2026-09-03', '議借', 0.01, 225), ('2454', DATE '2026-09-03', '議借', 0.35, 56), ('2454', DATE '2026-09-04', '議借', 0.41, 132), ('2454', DATE '2026-09-04', '議借', 0.25, 1466), ('2454', DATE '2026-09-04', '議借', 0.15, 6), ('2454', DATE '2026-09-04', '議借', 0.35, 96)
), r AS (
  SELECT stk_code, transaction_date AS d, transaction_type AS typ, fee_rate_pct AS fee, sum(quantity_lots) AS returned
  FROM pop.sbl_history
  WHERE stk_code IN ('2330','2317','2454') AND transaction_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-04'
  GROUP BY 1, 2, 3, 4
)
SELECT r.*, g.lent FROM r LEFT JOIN golden g USING (stk_code, d, typ, fee)
WHERE g.lent IS NULL OR r.returned > g.lent
```
可比對列數（還券明細的合約列，出題時 61）：
```sql
SELECT count(*) FROM pop.sbl_history
WHERE stk_code IN ('2330','2317','2454') AND transaction_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-04'
```

### C2 consistency — 整個 9 月：借券成交日在 9 月的還券張數合計 ≤ TWSE 公布的 9 月借券成交總張數（三檔）
C1 只驗 4 天；這句用月合計守住其他 26 天的張數單位與重複（同一筆還券在兩個取樣日各出現一次會讓合計超過借出）。
```sql
WITH lent(stk_code, lots) AS (VALUES ('2330', 225509), ('2317', 73067), ('2454', 19541))
SELECT l.stk_code, l.lots, sum(s.quantity_lots) AS returned
FROM lent l JOIN pop.sbl_history s ON s.stk_code = l.stk_code
 AND s.transaction_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30'
GROUP BY 1, 2 HAVING sum(s.quantity_lots) > l.lots
```
可比對列數（預期 3）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.sbl_history
WHERE stk_code IN ('2330','2317','2454') AND transaction_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30'
```

### C3 completeness — 三檔的 2026-09-05、10-05、11-05 都有 found=true 的 raw 列（缺一個取樣日，那個月完成的還券就整段不見，比例會偏低）
```sql
SELECT s.stk_code, a.as_of FROM unnest(ARRAY['2330','2317','2454']) AS s(stk_code)
CROSS JOIN (VALUES (DATE '2026-09-05'), (DATE '2026-10-05'), (DATE '2026-11-05')) AS a(as_of)
WHERE NOT EXISTS (SELECT 1 FROM pop.raw_sbl_history r
                  WHERE r.stk_code = s.stk_code AND r.as_of = a.as_of AND r.sbl_history->>'found' = 'true')
```

### C4 point-in-time — 每列：借券成交日 ≤ 完成還券日 ≤ as_of，且完成還券日 > as_of − 1 個月（三檔，9 月借出的合約）
完成還券日晚於 as_of 代表取樣時還沒發生的還券被放進來（前視）；落在視窗外代表 I017 的視窗重疊復發。
```sql
SELECT stk_code, as_of, transaction_date, completion_date FROM pop.sbl_history
WHERE stk_code IN ('2330','2317','2454') AND transaction_date BETWEEN DATE '2026-09-01' AND DATE '2026-09-30'
  AND (completion_date < transaction_date OR completion_date > as_of OR completion_date <= (as_of - INTERVAL '1 month')::date)
```

## 已知限制
- 只看到已還的部分：還券明細沒有「未還餘額」，比例的分母靠 golden（t13sa710 月合計）寫死。
- C1 只驗 9 月 1–4 日（三檔 45 組 golden）；其他日期只由 C2 的月合計守住。
- 部分還券讓 C1 只能驗「≤」；若 adapter 少抓了某些還券列，C1、C2 都看不出來，要靠 C3 的取樣完整性。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；沒有 WARN；資料出題時已在庫（dry-run pending 0），C1 可比對 61、0 違規，C2–C4 0 違規；決策 2330 29.2% 降低權重、2317 86.2%、2454 66.6% 不動作 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q088.md) | 第一次執行（資料出題時已在庫，dry-run 0）；C1 61 列對上 t13sa710；2330 已還 29.2% 降低權重，2317 86.2%、2454 66.6% 不動作 |
| 2026-12-21 | PASS 4／4 | [r145](../runs/2026-12-21_Q088_r145.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
