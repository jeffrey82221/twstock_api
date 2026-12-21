---
id: Q095
title: 台泥、統一、中鋼、統一超 2026 年 9 月營收年增有超過 10% 嗎？FinMind 的 8、9 月營收與 9 月年增率，對得上公開資訊觀測站的上市公司月營收彙總表嗎？每月 1 日取樣看到的營收月都已過公告期限嗎？
strategy: growth             # §5.1 成長
status: passing
stocks: ["1101", "1216", "2002", "2912"]
window: {since: 2026-10-01, until: 2026-11-01}
pop_tables: [monthly_revenue]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: financial_month_list
    filters: {stk_code: ["1101", "1216", "2002", "2912"]}
    order_by: ["month_start_date"]
    since: 2026-10-01
    until: 2026-11-01
    budget: 8                # FinMind；2 個取樣日 × 4 檔（≤ 20）
issues: []
last_run: 2026-12-05
---

## 決策情境
決策時點 T = 2026-11-01（FinMind 路徑每月 1 日取樣，看到的是上上個月 = 2026/09）。9 月營收年增率 > 10% → 列入成長觀察；否則不動作。

**品質目的**：`monthly_revenue` 來自 FinMind（`raw_monthly_revenue` → `/api/company/{id}/revenue`），之前的準確性只有 Q043（2330、2317 對新聞轉載的公司公告）。這題改用**官方彙總表**：公開資訊觀測站「上市公司月營業收入彙總表」（`mopsov.twse.com.tw/nas/t21/sii/t21sc03_115_9_0.html`，靜態頁，2026-12-05 下載），和 FinMind 是兩個獨立管線；挑之前沒驗過的傳產、食品、鋼鐵、零售 4 檔。

邊界案例：
- 彙總表單位是**仟元**，FinMind／adapter 是元：比對前 × 1000（Q013 C5：月營收必須是 1,000 元的整數倍）。
- 8 月營收取自 9 月彙總表的「上月營收」欄（公司 9 月申報時一併列出的上月數字）；若公司事後更正 8 月營收，這欄會是更正後的值，FinMind 若保留舊值會不一致（推測，目前沒有更正的證據）。
- 中鋼 9 月年增 27.13%，是 4 檔裡唯一超過 10% 的；統一、統一超 9 月月增為負（−2.05%、−0.24%），但年增為正。

## 決策 SQL
```sql
SELECT s.stk_code, m.as_of, m.latest_month_label, m.latest_month_value, m.latest_month_yoy_pct,
       CASE WHEN m.latest_month_yoy_pct IS NULL THEN '資料不足'
            WHEN m.latest_month_yoy_pct > 10 THEN '列入成長觀察' ELSE '不動作' END AS signal
FROM unnest(ARRAY['1101','1216','2002','2912']) AS s(stk_code)
LEFT JOIN pop.monthly_revenue m ON m.stk_code = s.stk_code AND m.as_of = DATE '2026-11-01'
ORDER BY 1
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — FinMind 2026/08、2026/09 單月營收 = 公開資訊觀測站上市公司月營收彙總表（仟元 × 1000，完全相等）
```sql
-- golden：https://mopsov.twse.com.tw/nas/t21/sii/t21sc03_115_9_0.html（2026-12-05 下載，cp950）
-- 欄位：當月營收、上月營收、去年當月營收、上月比較增減(%)、去年同月增減(%)…；9 月取「當月營收」，8 月取「上月營收」
WITH g(stk_code, label, value_k) AS (VALUES
  ('1101', '2026/09', 14321556), ('1216', '2026/09', 61805124), ('2002', '2026/09', 31001054), ('2912', '2026/09', 31448583),
  ('1101', '2026/08', 13515534), ('1216', '2026/08', 63101242), ('2002', '2026/08', 27948400), ('2912', '2026/08', 31526751)
)
SELECT g.stk_code, g.label, m.as_of, m.latest_month_value, g.value_k::bigint * 1000 AS golden
FROM g JOIN pop.monthly_revenue m ON m.stk_code = g.stk_code AND m.latest_month_label = g.label
WHERE m.latest_month_value IS DISTINCT FROM g.value_k::bigint * 1000
```

可比對列數：
```sql
WITH g(stk_code, label) AS (VALUES
  ('1101', '2026/09'), ('1216', '2026/09'), ('2002', '2026/09'), ('2912', '2026/09'),
  ('1101', '2026/08'), ('1216', '2026/08'), ('2002', '2026/08'), ('2912', '2026/08'))
SELECT count(*) FROM g JOIN pop.monthly_revenue m ON m.stk_code = g.stk_code AND m.latest_month_label = g.label
```

### C2 accuracy — 2026/09 的年增率 = 彙總表「去年同月增減(%)」（誤差 0.01，彙總表到小數 2 位）
```sql
WITH g(stk_code, yoy) AS (VALUES ('1101', 7.62), ('1216', 5.80), ('2002', 27.13), ('2912', 7.81))
SELECT g.stk_code, m.as_of, m.latest_month_yoy_pct, g.yoy
FROM g JOIN pop.monthly_revenue m ON m.stk_code = g.stk_code AND m.latest_month_label = '2026/09'
WHERE m.latest_month_yoy_pct IS NULL OR abs(m.latest_month_yoy_pct - g.yoy) > 0.01
```

### C3 point-in-time — 取樣日看到的營收月，公告期限（次月 10 日）不晚於取樣日（全表；[Q013](Q013-monthly-revenue-two-sources.md) C4 只驗 3 檔）
```sql
SELECT stk_code, as_of, latest_month_label,
       (to_date(latest_month_label, 'YYYY/MM') + INTERVAL '1 month 9 days')::date AS deadline
FROM pop.monthly_revenue
WHERE latest_month_label IS NOT NULL
  AND (to_date(latest_month_label, 'YYYY/MM') + INTERVAL '1 month 9 days')::date > as_of
```

### C4 completeness — 4 檔在 2026-10-01、11-01 都有營收與年增率，營收月分別是 2026/08、2026/09
```sql
WITH e(as_of, label) AS (VALUES (DATE '2026-10-01', '2026/08'), (DATE '2026-11-01', '2026/09'))
SELECT s.stk_code, e.as_of, m.latest_month_label, m.latest_month_value, m.latest_month_yoy_pct
FROM unnest(ARRAY['1101','1216','2002','2912']) AS s(stk_code)
CROSS JOIN e
LEFT JOIN pop.monthly_revenue m ON m.stk_code = s.stk_code AND m.as_of = e.as_of
WHERE m.latest_month_value IS NULL OR m.latest_month_yoy_pct IS NULL OR m.latest_month_label IS DISTINCT FROM e.label
```

## 已知限制
- golden 只有 4 檔 × 2 個月；8 月取 9 月彙總表的「上月營收」，不是 8 月彙總表本身。
- 彙總表的增減 % 是**截斷**到小數 2 位（2912 7.8184 → 7.81），不是四捨五入：C2 的誤差 0.01 剛好涵蓋，不能再收緊。
- 只驗上市（`sii`）；上櫃彙總表是 `t21sc03` 的 `otc` 路徑，見 Q083（上櫃月營收對公司公告）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-05 | 試跑（d） | — | 出題（第 92 輪）：SQL 都可執行、沒有 WARN；`monthly_revenue` 清空後 0 列：C1 可比對 0（INCONCLUSIVE），C2、C3 是 0 列的空檢查（PASS 不算數，執行後才有列），C4 FAIL 8；dry-run FinMind 8；golden t21sc03_115_9 2026-12-05 下載 |
| 2026-12-05 | PASS 4／4（C1 改寫後） | [run](../runs/2026-12-05_Q095_r97.md) | 第一次執行（第 97 輪）：補爬月營收 8 列（FinMind 8 次）；C1 原版 ERROR（`value_k * 1000` int4 溢位，試跑時 0 列沒算到），改 `::bigint` 後 8／8 完全相等；C2 差 < 0.01（彙總表截斷）；2002 列入成長觀察 |
| 2026-12-21 | PASS 4／4 | [r143](../runs/2026-12-21_Q095_r143.md) | 重建缺口集中重跑（使用者 2026-12-21 決定）：補 8 列 |
