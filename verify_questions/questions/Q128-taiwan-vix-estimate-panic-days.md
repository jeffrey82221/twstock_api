---
id: Q128
title: 2020 年 3 月和 2026 年 11 月，臺指 VIX 試算值哪幾天超過 40（市場恐慌）？試算值和市場引用的公布值差多少、換月日有沒有不合理的跳動、每一天是不是到隔天才看得到？
strategy: market             # §5.1 市場
status: passing
stocks: []
window: {since: 2020-03-02, until: 2026-11-30}
pop_tables: [raw_taiwan_vix_estimate, taiwan_vix_estimate, taifex_derivatives_daily]
crawl:
  - seed: taiwan_vix_estimate_day_list      # 上游 taifex_derivatives_day_list 要先有這些日子
    filters: {}
    order_by: ["trade_date"]
    since: 2020-03-02
    until: 2020-03-31
    budget: 22
  - seed: taiwan_vix_estimate_day_list
    filters: {}
    order_by: ["trade_date"]
    since: 2026-11-02
    until: 2026-11-30
    budget: 21
issues: []
last_run: 2026-12-29
---

## 決策情境
決策時點 T：只能用 `available_date <= T` 的列，也就是最早在交易日的隔天開盤前使用。試算值 > 40 → 「市場恐慌」，列入逆勢分批觀察；沒有試算值 → 「資料不足」；其餘「正常」。

**這是本服務的試算值，不是期交所官方 TAIWAN VIX**，不能拿來當官方指數引用，或和官方值接成同一條序列。

## 決策 SQL
```sql
SELECT trade_date, available_date, vix_estimate, not_computable_reason, strikes_truncated,
       CASE WHEN vix_estimate IS NULL THEN '資料不足' WHEN vix_estimate > 40 THEN '市場恐慌' ELSE '正常' END AS signal
FROM pop.taiwan_vix_estimate
WHERE data_date IS NOT NULL
  AND (trade_date BETWEEN DATE '2020-03-02' AND DATE '2020-03-31' OR trade_date BETWEEN DATE '2026-11-02' AND DATE '2026-11-30')
ORDER BY trade_date
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 期交所日表有行情的日子都有一列，而且不是試算值就是原因（兩者只有一個）
```sql
SELECT s.trade_date, v.vix_estimate, v.not_computable_reason
FROM pop.taiwan_vix_estimate_day_list s
JOIN pop.taifex_derivatives_daily t ON t.trade_date = s.trade_date AND t.tx_close IS NOT NULL
LEFT JOIN pop.taiwan_vix_estimate v ON v.trade_date = s.trade_date
WHERE (v.vix_estimate IS NULL) = (v.not_computable_reason IS NULL)
```

### C2 validity — 標示為試算值；數字在合理範圍（5 ～ 150），0 不是合法值
```sql
SELECT trade_date, is_official, method, vix_estimate FROM pop.taiwan_vix_estimate
WHERE data_date IS NOT NULL
  AND (is_official IS DISTINCT FROM FALSE OR method NOT LIKE '%非期交所官方%' OR vix_estimate <= 5 OR vix_estimate > 150)
```

### C3 timeliness — 可得日是交易日的隔天，不是當天
```sql
SELECT trade_date, data_date, available_date FROM pop.taiwan_vix_estimate
WHERE data_date IS NOT NULL AND (data_date <> trade_date OR available_date <> data_date + 1)
```

### C4 accuracy — 和市場引用的公布值差不超過 1.5 點
golden：期貨商日報與文章引用的 TAIWAN VIX 收盤值（2026-12-26 讀取，多數是搜尋摘要，**不是期交所原檔**）。
```sql
WITH g(trade_date, published) AS (VALUES
  (DATE '2020-03-18', 47.85), (DATE '2020-03-19', 51.14), (DATE '2020-03-20', 51.66), (DATE '2020-03-26', 44.00),
  (DATE '2020-03-30', 44.59), (DATE '2026-11-02', 31.30), (DATE '2026-11-06', 46.52), (DATE '2026-11-13', 37.84))
SELECT g.trade_date, g.published, v.vix_estimate, v.vix_estimate - g.published AS diff
FROM g LEFT JOIN pop.taiwan_vix_estimate v USING (trade_date)
WHERE v.vix_estimate IS NULL OR abs(v.vix_estimate - g.published) > 1.5
```

### C5 consistency — 計算依據前後一致：換月後的近月就是換月前的次近月，剩餘天數等於到期日減交易日
```sql
WITH d AS (
  SELECT *, lag(near_contract_month) OVER w AS prev_near, lag(next_contract_month) OVER w AS prev_next, lag(trade_date) OVER w AS prev_date
  FROM pop.taiwan_vix_estimate WHERE vix_estimate IS NOT NULL WINDOW w AS (ORDER BY trade_date))
SELECT trade_date, prev_near, prev_next, near_contract_month, near_days, near_final_settlement_date
FROM d
WHERE near_days <> near_final_settlement_date - data_date OR next_days <> next_final_settlement_date - data_date
   OR next_days <= near_days
   OR (trade_date - prev_date <= 14 AND near_contract_month NOT IN (prev_near, prev_next))
```

### C6 reasonableness — 遠期價格和期交所日表的近月收盤價相差不超過 5%（兩張表各自取得行情；期貨整天鎖在同一價格的日子不比，另外列出）
期貨有成交，但開＝高＝低＝收：價格整天沒有動，多半是漲跌停鎖住，收盤價沒有反映完當天的漲跌，不能當比對基準。
```sql
SELECT v.trade_date, v.near_contract_month, v.near_forward, t.tx_contract_month, t.tx_close
FROM pop.taiwan_vix_estimate v JOIN pop.taifex_derivatives_daily t USING (trade_date)
WHERE v.vix_estimate IS NOT NULL AND abs(v.near_forward / t.tx_close - 1) > 0.05
  AND (t.tx_volume > 0 AND t.tx_open = t.tx_close AND t.tx_high = t.tx_close AND t.tx_low = t.tx_close) IS NOT TRUE
```
可比對列數（`locked_days` 是沒有比的日子和當天的差距，每次都會印在結果裡）：
```sql
SELECT count(*) FILTER (WHERE d.locked IS NOT TRUE) AS comparable, count(*) FILTER (WHERE d.locked) AS locked_count,
       string_agg(d.trade_date || ' ' || round(d.gap_pct, 2) || '%', '、' ORDER BY d.trade_date) FILTER (WHERE d.locked) AS locked_days
FROM (
  SELECT v.trade_date, (v.near_forward / t.tx_close - 1) * 100 AS gap_pct,
         t.tx_volume > 0 AND t.tx_open = t.tx_close AND t.tx_high = t.tx_close AND t.tx_low = t.tx_close AS locked
  FROM pop.taiwan_vix_estimate v JOIN pop.taifex_derivatives_daily t USING (trade_date)
  WHERE v.vix_estimate IS NOT NULL AND t.tx_close IS NOT NULL
) d
```

## 已知限制
- C4 的 golden 是轉載值，不是期交所原檔；官網擋程式，付費資料（新版半年 3,000 元）還沒購買。
- 急跌時掛牌履約價不夠（`strikes_truncated = true`），試算值偏低；2008-10-24、10-27 市場跌破所有掛牌履約價，完全算不出來。**這些剛好是最恐慌的時候**，長期統計要揭露，不能當成平靜。
- C6 不比期貨整天鎖在同一價格的日子。2026-12-27 全部歷史中，有試算值的有 2008-10-16、2025-04-07、2025-04-10 三天；只有 2008-10-16 相差超過 5%：
  期貨開高低收都是 4,978（跌 3.49%；[行政院公告](https://www.ey.gov.tw/Page/9277F759E41CCD91/79645459-ef34-46a5-95db-72b05e0013b4)當時跌幅限制由 7% 縮為 3.5%），選擇權推得的遠期價格是 4,709.01（−5.40%）。沒有查到期交所當天的公告。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-29 | 6／6 PASS | [run](../runs/2026-12-29_Q128_r150.md) | 第 150 輪第一次正式執行 |
