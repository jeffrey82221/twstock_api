---
id: Q075
title: 2025-06-05 當天，新光金、京城銀、三商壽（之後都因併購下市）的股價淨值比低於 1 嗎？下市日期對得上、下市前每個月都有估值、下市後沒有估值嗎？
strategy: valuation          # §5.1 估值
status: passing
stocks: ["2888", "2809", "2867"]
window: {since: 2025-01-05, until: 2026-08-31}
pop_tables: [company_valuation, delisted_company_list]
crawl:                       # 下市股不在 company_basic_info_list，母體來自 delisted_company_list（SETUP 根節點已補）
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2888", "2809", "2867"]}
    order_by: ["valuation_date"]
    since: 2025-01-05
    budget: 36               # 2888 7 個月＋2809 9 個月＋2867 20 個月（TWSE BWIBBU 日檔跨股共用，約 20 次）
issues: []
last_run: 2026-12-05
---

## 決策情境
回測情境：決策時點 T = 2025-06-05，當天的金融股橫斷面裡 PBR < 1 → 列入價值股名單。三檔在 T 都還在上市，之後才因併購下市；**橫斷面如果漏掉它們，就是倖存者偏差**（I034，README §13.3 第 5 條）。

邊界案例：
- 2888 新光金：最後交易日 2025-07-11，07-14 起停止買賣，2025-07-24 與台新金合併後下市。2025-07-05 是最後一個取樣日（在最後交易日前）。
- 2809 京城銀：最後交易日 2025-09-17，2025-10-01 股份轉換成永豐金子公司後下市。
- 2867 三商壽：最後交易日 2026-08-19，2026-09-01 股份轉換成玉山金子公司後下市。
- 停止買賣期間（最後交易日到下市日）沒有收盤價：取樣日如果落在這段期間，估值會回溯到最後交易日或沒有值。三檔的取樣日都沒有落在這段期間。

## 決策 SQL
```sql
SELECT stk_code, as_of, data_date, close_price, pbr,
       CASE WHEN pbr < 1 THEN '列入價值股名單' ELSE '不動作' END AS signal
FROM pop.company_valuation
WHERE stk_code IN ('2888','2809','2867') AND as_of = DATE '2025-06-05'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 下市日期 = 證交所公告的終止上市日
golden（2026-12-05 取得）：2888 2025-07-24（新光金與台新金合併基準日，最後交易日 07-11；風傳媒、經濟日報 money.udn.com/money/story/5613/9219627）、2809 2025-10-01（證交所公告，最後交易日 09-17；工商時報 ctee.com.tw/news/20250626701340-430201、中時 wantrich.chinatimes.com/news/20250904900389-420101）、2867 2026-09-01（證交所核准，最後交易日 08-19；經濟日報 money.udn.com/money/story/5607/9656417）。管線的下市清單來自 `/api/companies/delisted`，golden 來自新聞轉載的證交所公告（README §7.1 accuracy 第 1 類：主檔）。下市日錯了，seed 的上界（`delisting_date - 1`）就錯：太早會漏掉下市前的估值，太晚會在停止買賣後產生沒有收盤價的列。
```sql
WITH golden(stk_code, delisting_date) AS (VALUES ('2888', DATE '2025-07-24'), ('2809', DATE '2025-10-01'), ('2867', DATE '2026-09-01'))
SELECT g.stk_code, d.delisting_date, g.delisting_date AS announced
FROM golden g LEFT JOIN pop.delisted_company_list d ON d.stk_code = g.stk_code
WHERE d.delisting_date IS DISTINCT FROM g.delisting_date
```
可比對列數（預期 3）：
```sql
SELECT count(*) FROM pop.delisted_company_list WHERE stk_code IN ('2888','2809','2867')
```

### C2 completeness — 2025-01-05 起到最後交易日前的每個取樣日（每月 5 日），三檔都有 PBR（倖存者偏差防線）
期待集合從最後交易日推，不從 DB 的下市日推，所以 C1 錯時 C2 也不會跟著錯。
```sql
WITH last_trade(stk_code, d) AS (VALUES ('2888', DATE '2025-07-11'), ('2809', DATE '2025-09-17'), ('2867', DATE '2026-08-19')),
e AS (
  SELECT l.stk_code, g::date AS as_of FROM last_trade l
  CROSS JOIN LATERAL generate_series(DATE '2025-01-05', l.d, INTERVAL '1 month') AS g
)
SELECT e.stk_code, e.as_of FROM e
LEFT JOIN pop.company_valuation v ON v.stk_code = e.stk_code AND v.as_of = e.as_of
WHERE v.pbr IS NULL
```

### C3 point-in-time — 下市日當天與之後沒有估值列；資料日不晚於取樣日、也不晚於最後交易日（三檔）
```sql
WITH last_trade(stk_code, d) AS (VALUES ('2888', DATE '2025-07-11'), ('2809', DATE '2025-09-17'), ('2867', DATE '2026-08-19'))
SELECT v.stk_code, v.as_of, v.data_date, d.delisting_date
FROM pop.company_valuation v
JOIN pop.delisted_company_list d ON d.stk_code = v.stk_code
JOIN last_trade l ON l.stk_code = v.stk_code
WHERE v.as_of >= d.delisting_date OR v.data_date > v.as_of OR v.data_date > l.d
```

## 已知限制
- 只驗三檔金融股的併購下市；營運不善下市（全額交割後下市）的股票可能在下市前就沒有成交，C2 的期待集合要另外推。
- 最後交易日是 golden（新聞），寫死在 C2、C3；換股票時要重查。
- 決策只看三檔，不是完整的金融股橫斷面；完整橫斷面的倖存者偏差防線見 Q046（全市場母體）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | PASS 3／3 | [run](../runs/2026-12-05_Q075.md) | 第一次執行（出題時 C1 已一致）；36 個取樣日都有 PBR；三檔 PBR 0.83／0.99／0.81 都列入價值股名單，抽查 TWSE 個股介面一致 |
| 2026-12-21 | PASS 3／3 | [r140](../runs/2026-12-21_Q075_r140.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 36 列 |
