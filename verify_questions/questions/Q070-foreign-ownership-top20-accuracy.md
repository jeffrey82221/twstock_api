---
id: Q070
title: 3711、1590、6415、2923 的外資持股比率三個月內變動超過 2 個百分點嗎？持股數與比率對得上 TWSE「外資持股比率前二十名」、資料日不晚於取樣日嗎？
strategy: flow               # §5.1 籌碼
status: passing
stocks: ["3711", "1590", "6415", "2923"]
window: {since: 2026-09-05, until: 2026-11-05}
pop_tables: [foreign_ownership, raw_foreign_ownership]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: foreign_ownership_monthly_list
    filters: {stk_code: ["3711", "1590", "6415", "2923"]}
    order_by: ["month_start_date"]
    since: 2026-09-05
    until: yesterday         # 今天的取樣日不補（I037）
    budget: 16               # 09-05、10-05、11-05 × 4 檔（MI_QFIIS 日檔跨股共用，約 3 次）  # 2026-12-21 第 142 輪：重建缺口 16 列，原 12
issues: []
last_run: 2026-12-31
---

## 決策情境
決策時點 T = 2026-12-05。比較取樣日 2026-11-05 與 2026-09-05 的全體外資及陸資持股比率：上升 > 2 個百分點 → 列入外資加碼觀察；下降 > 2 個百分點 → 降低權重；其餘不動作。

邊界案例：
- 2026-09-05 是週六：MI_QFIIS 回「表頭、0 列」，adapter 回溯到 09-04（`data_date` = 09-04）。
- 2923 鼎固-KY 外資持股 99.5% 貼近上限 100%；1590、6415 是 KY 股（外國公司在台上市）；3711 是大型權值股。
- 四檔都是上市（MI_QFIIS 路徑）；上櫃走 TPEx，不在本題。

## 決策 SQL
```sql
WITH f AS (
  SELECT stk_code, as_of, foreign_investment_ratio_pct AS r FROM pop.foreign_ownership
  WHERE stk_code IN ('3711','1590','6415','2923') AND as_of IN (DATE '2026-09-05', DATE '2026-11-05')
)
SELECT b.stk_code, a.r AS ratio_0905, b.r AS ratio_1105, round(b.r - a.r, 2) AS delta_pp,
       CASE WHEN b.r - a.r > 2 THEN '列入外資加碼觀察' WHEN b.r - a.r < -2 THEN '降低權重' ELSE '不動作' END AS signal
FROM f b LEFT JOIN f a ON a.stk_code = b.stk_code AND a.as_of = DATE '2026-09-05'
WHERE b.as_of = DATE '2026-11-05'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 全體外資持股數與持股比率 = TWSE「外資及陸資持股比率前二十名彙總表」（MI_QFIIS_sort_20）
golden 取自 `www.twse.com.tw/rwd/zh/fund/MI_QFIIS_sort_20?date=<日期>&response=json`（2026-12-05 12:39 取得），和管線用的 `MI_QFIIS`（`selectType=ALLBUT0999` 全市場個股）是不同 endpoint 的彙總表（README §7.1 accuracy 第 1 類）。抓得到 adapter 欄位錯置、千分位解析、回溯到錯的日子；抓不到 TWSE 兩張表同時錯。09-05 是週六，golden 用 09-04 那一份。
```sql
WITH golden(stk_code, as_of, shares, ratio) AS (VALUES
  ('2923', DATE '2026-09-05', 1731831358, 99.51), ('2923', DATE '2026-10-05', 1731580619, 99.49), ('2923', DATE '2026-11-05', 1732491036, 99.55),
  ('6415', DATE '2026-09-05',  317470972, 81.62), ('6415', DATE '2026-10-05',  315893620, 81.21), ('6415', DATE '2026-11-05',  312685264, 80.39),
  ('1590', DATE '2026-09-05',  161583028, 80.79), ('1590', DATE '2026-10-05',  160057892, 80.02), ('1590', DATE '2026-11-05',  157014690, 78.50),
  ('3711', DATE '2026-09-05', 3433537184, 76.80), ('3711', DATE '2026-10-05', 3493902129, 78.15), ('3711', DATE '2026-11-05', 3412069550, 76.02)
)
SELECT g.stk_code, g.as_of, f.data_date, f.foreign_investment_shares, g.shares, f.foreign_investment_ratio_pct, g.ratio
FROM golden g LEFT JOIN pop.foreign_ownership f ON f.stk_code = g.stk_code AND f.as_of = g.as_of
WHERE f.stk_code IS NULL OR f.foreign_investment_shares IS DISTINCT FROM g.shares
   OR f.foreign_investment_ratio_pct IS DISTINCT FROM g.ratio
```
可比對列數（預期 12）：
```sql
SELECT count(*) FROM pop.foreign_ownership
WHERE stk_code IN ('3711','1590','6415','2923') AND as_of IN (DATE '2026-09-05', DATE '2026-10-05', DATE '2026-11-05')
  AND foreign_investment_shares IS NOT NULL
```

### C2 point-in-time — 資料日不晚於取樣日，也不早於取樣日 7 天以上（四檔窗口內）
晚於取樣日是前視；早太多代表回溯過頭（舊版回溯沒有上限，db/poc/README 2026-11-23 修正後最多 31 天，非交易日最多連 4–5 天）。
```sql
SELECT stk_code, as_of, data_date FROM pop.foreign_ownership
WHERE stk_code IN ('3711','1590','6415','2923') AND as_of BETWEEN DATE '2026-09-05' AND DATE '2026-11-05'
  AND (data_date IS NULL OR data_date > as_of OR data_date < as_of - 7)
```

### C3 internal — 尚可投資股數＋持有股數 = 發行股數；持股比率 = 持有 ÷ 發行，誤差 0.01 個百分點（四檔窗口內）
同一列內的三個股數與比率互相對得起來（internal）。TWSE 比率是截斷到 2 位（2923 99.5514 → 99.55），所以誤差用 0.01。
```sql
SELECT stk_code, as_of, issued_shares, foreign_investment_available_shares, foreign_investment_shares, foreign_investment_ratio_pct,
       round(100.0 * foreign_investment_shares / issued_shares, 4) AS ratio_calc
FROM pop.foreign_ownership
WHERE stk_code IN ('3711','1590','6415','2923') AND as_of BETWEEN DATE '2026-09-05' AND DATE '2026-11-05'
  AND (foreign_investment_available_shares + foreign_investment_shares <> issued_shares
       OR abs(100.0 * foreign_investment_shares / issued_shares - foreign_investment_ratio_pct) > 0.01)
```

### C4 reasonableness — 持股比率在 0 ～ 法令上限之間（全表，有值的列）
```sql
SELECT stk_code, as_of, foreign_investment_ratio_pct, foreign_investment_limit_ratio_pct FROM pop.foreign_ownership
WHERE foreign_investment_ratio_pct < 0 OR foreign_investment_ratio_pct > foreign_investment_limit_ratio_pct
```

## 已知限制
- golden 只能用「前二十名」裡的股票，偏向外資持股高的 KY 股與少數權值股；外資持股低的股票對不到。
- 取樣日是今天時（每月 5 日當天）會碰到 I037，crawl 用 `until: yesterday` 避開。
- 前二十名是名次表，股票掉出前二十名的日子就沒有 golden；換日期時要重抓。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題：SQL 都可執行；資料還沒爬，C1 可比對 0（INCONCLUSIVE），C2–C4 0 違規 |
| 2026-12-05 | PASS 4／4 | [run](../runs/2026-12-05_Q070.md) | 第一次執行；C1 12／12 對上 TWSE 前二十名；1590 −2.29pp → 降低權重 |
| 2026-12-21 | PASS 4／4 | [r142](../runs/2026-12-21_Q070_r142.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 16 列；budget `foreign_ownership_monthly_list` 12→16 |
| 2026-12-31 | 3／4 PASS，C4 FAIL | [run](../runs/2026-12-31_Q070_r162.md) | 第 162 輪：擴大抽樣後 20 列 → I083 |
| 2026-12-31 | 4／4 PASS | [run](../runs/2026-12-31_Q070_r163.md) | 第 163 輪：I083 重載後通過 |
