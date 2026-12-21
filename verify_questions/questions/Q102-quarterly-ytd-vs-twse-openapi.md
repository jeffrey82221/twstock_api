---
id: Q102
title: 台塑、中鋼、聯電、統一、台達電 2026Q3 單季 EPS 比 Q2 加速還是轉弱？季報三季加總的 EPS 與營收等於證交所 OpenAPI「上市公司每季財報摘要」（t187ap14_L）的前三季累計嗎？三季都在、可用日 = 法定期限、每季一列、EPS 與純益率同號嗎？
strategy: growth             # §5.1 成長
status: passing
stocks: ["1301", "2002", "2303", "1216", "2308"]
window: {since: 2026-01-01, until: 2026-09-30}
pop_tables: [mops_quarterly_financials]
crawl:                       # 母體由 crawl_card.py 自動補（§8.1）
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["1301", "2002", "2303", "1216", "2308"]}
    order_by: ["quarter_end"]
    since: 2026-01-01
    budget: 15               # 3 季 × 5 檔（MOPS t163sb06／04 全市場頁有磁碟快取，實際上游約 6 次；上限 60）
issues: [I061]
last_run: 2026-12-20
---

## 決策情境
決策時點 T = 2026-12-05（Q3 法定期限 11-14 已過）。2026Q3 單季 EPS 比 Q2 高 20% 以上 → 「獲利加速」，列入觀察；低 20% 以上 → 「獲利轉弱」；Q2 單季 EPS 絕對值 < 0.1 元時基期太小，不判斷。C1 FAIL 時結論不可信。

**品質目的**：季報的 accuracy 過去都對公司新聞稿、法說會（[Q034](Q034-tsmc-quarterly-accuracy.md)、[Q037](Q037-foxconn-ytd-eps-accuracy.md)、[Q039](Q039-mediatek-q3-accuracy.md)、[Q063](Q063-otc-quarterly-accuracy.md)、[Q081](Q081-cht-q3-three-pipelines.md)），一次只能驗 1–2 家，而且要找得到轉載。證交所 OpenAPI `t187ap14_L` 一次給全部上市公司「最新一季的年初至今」基本 EPS、營業收入（千元）、營業利益、稅後淨利，是交易所的另一個介面（README §7.1 accuracy 第 1 類），管線的季報走 MOPS `ajax_t163sb06`／`ajax_t163sb04`（`app/mops_quarterly_financials.py`），沒有用到它。

單季值是 MOPS 年初至今累計相減而來（[I001](../issues/I001-mops-quarterly-financials-ytd.md)：Q2 = 上半年 − Q1、Q3 = 前三季 − 上半年），所以 Q1＋Q2＋Q3 會剛好還原成前三季累計：比對失敗代表缺一季、某一季抓到別的期別（[I019](../issues/I019-financial-q3-frozen-as-previous-quarter.md) 的失效模式），或單位錯。

邊界案例（t187ap14_L 出表日期 115/12/19，2026-12-20 下載）：
- 1301 台塑前三季**營業利益 −26.3 億元、稅後淨利 +196.6 億元**（業外收益 221.7 億）：營益率為負、EPS 為正，C5 的同號規則要用純益率，不能用營益率。
- 2002 中鋼前三季 EPS 只有 0.05 元：單季 EPS 可能在 ±0.05 內正負交錯，決策的基期門檻 0.1 就是為它設的。
- 2308 台達電前三季營收 5,396.7 億元，量級最大；1216 統一是食品業（不同的會計科目版型）。

## 決策 SQL
```sql
WITH s(stk_code) AS (VALUES ('1301'), ('2002'), ('2303'), ('1216'), ('2308')),
q AS (
  SELECT DISTINCT stk_code, quarter, eps FROM pop.mops_quarterly_financials
  WHERE stk_code IN ('1301','2002','2303','1216','2308') AND fiscal_year = 2026 AND quarter IN (2, 3)
    AND available_date <= DATE '2026-12-05'
)
SELECT s.stk_code, p.eps AS eps_q2, c.eps AS eps_q3,
       CASE WHEN p.eps IS NOT NULL AND abs(p.eps) >= 0.1 THEN round(100 * (c.eps / p.eps - 1), 1) END AS qoq_pct,
       CASE WHEN c.eps IS NULL OR p.eps IS NULL THEN '資料不足'
            WHEN abs(p.eps) < 0.1 THEN '不判斷（基期太小）'
            WHEN c.eps >= p.eps + 0.2 * abs(p.eps) THEN '獲利加速'
            WHEN c.eps <= p.eps - 0.2 * abs(p.eps) THEN '獲利轉弱'
            ELSE '不判斷' END AS signal
FROM s LEFT JOIN q c ON c.stk_code = s.stk_code AND c.quarter = 3
       LEFT JOIN q p ON p.stk_code = s.stk_code AND p.quarter = 2
ORDER BY s.stk_code
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 accuracy — 2026 Q1＋Q2＋Q3 的 EPS 合計、營收合計 = 證交所 OpenAPI t187ap14_L 前三季累計（EPS 誤差 0.005 元；營收誤差 0.5 百萬元）
golden：`https://openapi.twse.com.tw/v1/opendata/t187ap14_L`（出表日期 1151219、年度 115、季別 3，2026-12-20 下載）。營業收入單位是千元，換成百萬元；DB 的 `revenue_millions` 是 MOPS t163sb06 的百萬元，容許值取較粗那邊的半個單位（0.5 百萬元，README §7.2）。EPS 兩邊都是 2 位小數，三季相減再加總會還原成累計值，容許 0.005。
```sql
WITH golden(stk_code, eps_ytd, revenue_thousand) AS (VALUES
  ('1301', 3.09, 133543722::bigint), ('2002', 0.05, 256671858::bigint), ('2303', 6.00, 204009681::bigint),
  ('1216', 3.70, 537005013::bigint), ('2308', 26.64, 539667536::bigint)
), m AS (
  SELECT stk_code, sum(eps) AS eps_sum, sum(revenue_millions) AS rev_sum, count(*) AS n
  FROM (SELECT DISTINCT stk_code, quarter, eps, revenue_millions FROM pop.mops_quarterly_financials
        WHERE stk_code IN ('1301','2002','2303','1216','2308') AND fiscal_year = 2026 AND quarter IN (1, 2, 3)) x
  GROUP BY stk_code
)
SELECT g.stk_code, m.n, m.eps_sum, g.eps_ytd, m.rev_sum, round(g.revenue_thousand / 1000.0, 3) AS golden_rev_millions
FROM golden g JOIN m USING (stk_code)
WHERE m.n <> 3 OR m.eps_sum IS NULL OR abs(m.eps_sum - g.eps_ytd) > 0.005
   OR m.rev_sum IS NULL OR abs(m.rev_sum - g.revenue_thousand / 1000.0) > 0.5
```
可比對列數（預期 5 家）：
```sql
SELECT count(DISTINCT stk_code) FROM pop.mops_quarterly_financials
WHERE stk_code IN ('1301','2002','2303','1216','2308') AND fiscal_year = 2026 AND quarter IN (1, 2, 3) AND eps IS NOT NULL
```

### C2 completeness — 5 檔 × 2026 Q1–Q3 每一季都有列，而且 EPS、營收、純益率有值
從期待集合出發（README §7.2），缺列也會回報。
```sql
SELECT s.stk_code, q.quarter, m.eps, m.revenue_millions, m.net_margin_pct
FROM unnest(ARRAY['1301','2002','2303','1216','2308']) AS s(stk_code)
CROSS JOIN unnest(ARRAY[1, 2, 3]) AS q(quarter)
LEFT JOIN (SELECT DISTINCT stk_code, quarter, eps, revenue_millions, net_margin_pct FROM pop.mops_quarterly_financials
           WHERE fiscal_year = 2026) m ON m.stk_code = s.stk_code AND m.quarter = q.quarter
WHERE m.eps IS NULL OR m.revenue_millions IS NULL OR m.net_margin_pct IS NULL
```

### C3 point-in-time — 每一列的可用日 = 一般公司的法定期限（Q1 05-15、Q2 08-14、Q3 11-14），而且不晚於取樣日
五檔都不是金融業（`app/pit.py` 的一般公司規則）。可用日早於期限是前視，晚於取樣日是看到還沒公告的資料（README §13.3 第 1 條）。
```sql
SELECT stk_code, quarter, as_of, available_date
FROM pop.mops_quarterly_financials
WHERE stk_code IN ('1301','2002','2303','1216','2308') AND fiscal_year = 2026
  AND (available_date IS DISTINCT FROM make_date(2026, CASE quarter::int WHEN 1 THEN 5 WHEN 2 THEN 8 ELSE 11 END,
                                                       CASE quarter::int WHEN 1 THEN 15 ELSE 14 END)
       OR available_date > as_of)
```

### C4 uniqueness — 全表：同一家公司的同一季只出現一次（實體鍵 stk_code、fiscal_year、quarter）
不同取樣日抓到同一季，四季加總、TTM 都會多算一季（I019）。全表規則，2026-12-20 重建後只會有本題與之後補爬的列。
```sql
SELECT stk_code, fiscal_year, quarter, array_agg(as_of ORDER BY as_of) AS as_ofs
FROM pop.mops_quarterly_financials WHERE fiscal_year IS NOT NULL
GROUP BY 1, 2, 3 HAVING count(*) > 1
```

### C5 reasonableness — 全表：單季 EPS 與純益率同號（|EPS| ≥ 0.05 且 |純益率| ≥ 1 才比，同 Q050 C3）
EPS 和純益率來自兩個 MOPS 頁面（t163sb04 損益表、t163sb06 營益分析），單季值又各自相減；兩者明顯異號代表其中一頁抓錯公司、期別或正負號。用純益率不用營益率：1301 前三季營業利益為負、稅後淨利為正。門檻理由（2026-12-21 [I061](../issues/I061-eps-vs-consolidated-margin-sign-nci.md) 改）：EPS 只算歸屬母公司、純益率是合併（含非控制權益），兩者接近 0 時可以真實異號——MOPS 原頁 3105 2025Q1 合併虧 63.3 百萬、母公司賺 15.6 百萬（EPS 0.04、純益率 −1.77%）；2002 2025Q4 單季合併賺 886.8 百萬、母公司虧 210.2 百萬（EPS −0.02、純益率 1.17%）。
```sql
SELECT stk_code, fiscal_year, quarter, eps, net_margin_pct, operating_margin_pct
FROM pop.mops_quarterly_financials
WHERE eps IS NOT NULL AND net_margin_pct IS NOT NULL
  AND sign(eps) <> sign(net_margin_pct) AND abs(eps) >= 0.05 AND abs(net_margin_pct) >= 1
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM pop.mops_quarterly_financials
WHERE eps IS NOT NULL AND net_margin_pct IS NOT NULL AND abs(eps) >= 0.05 AND abs(net_margin_pct) >= 1
```

## 已知限制
- C5 的門檻會漏掉「接近 0 的真錯誤」（例：抓錯公司但兩家都微利）；那類錯由 C1（對證交所 OpenAPI）抓。EPS 與母公司淨利率的直接比對要管線多存 t163sb04 的歸屬母公司淨利（I061 方案 B，未做）。
- t187ap14_L 只給「最新一季」：2027-05 Q1 公告後，golden 換成 2027Q1，本題的 C1 要改用存下來的值（寫在 SQL 的 VALUES）。
- t187ap14_L 和 MOPS 都由公司申報的同一份財報產生；兩個介面一致只代表管線沒有抓錯、算錯，抓不到公司自己申報錯（README §7.1 accuracy 第 1 類的限制）。
- 營收 golden 是千元、DB 是百萬元，C1 的 0.5 百萬元容差在 2002 的量級（2,566 億）是 0.0002%，抓不到很小的錯。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
| 2026-12-20 | 試跑（d） | — | 出題（第 107 輪）：SQL 都可執行、沒有 WARN §5.2；季報還沒爬：C1 可比對 0（INCONCLUSIVE）、C2 FAIL 15、C3–C5 0 違規（全表目前 0 列，條件成立的列數 0，執行時要再數）；dry-run 母體 4＋1，季報 seed 要等母體補完才算得出；golden t187ap14_L 出表 1151219，2026-12-20 下載 |
| 2026-12-20 | 5／5 PASS | [r109](../runs/2026-12-20_Q102_r109.md) | 第一次執行（第 109 輪）：補爬 18 列；C1 可比對 5；C4、C5 全表 72 列；1301、2002、2303 獲利轉弱，抽查 2303 Q2 3.39 元與法說會報導相同（業外投資收益 300.5 億） |
| 2026-12-21 | FAIL 4／5 | [r147](../runs/2026-12-21_Q102_r147.md) | 第 147 輪批次收尾的全 passing 唯讀掃描發現全表斷言 FAIL，重跑確認；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
| 2026-12-21 | PASS 5／5 | [r148](../runs/2026-12-21_Q102_r148.md) | 修復同步（§11.0 第 6 條）：I060、I061 修後（`4e64afd`）重跑；重建缺口集中重跑（使用者 2026-12-21 決定）：補 0 列 |
