---
id: I041
title: MOPS 財務分析頁（t51sb02）的 EPS、純益率和同一家公司的損益表對不上：5347 世界 2025 年 EPS 4.22（損益表 4.30）、純益率 16.27%（季報加權 15.99%）
severity: S3                 # 年度 EPS 偏差 1.9%，會改變以 EPS 為門檻的決策；目前只在 1／6 家看到
dimension: 準確性
layer: L0（上游 MOPS t51sb02 原頁就是這個值；adapter 照抄，2026-12-05 直接 POST 原頁確認）
status: diagnosed            # 2026-12-05 第 77 輪指令 7 執行 Q084 時發現並診斷（指令 4）；不改程式；根因在 MOPS 端，待查
pop_tables: [financial_analysis]
seeds: [financial_analysis_year_list]
found_by: [Q084（第 77 輪執行，C1、C2）, Q087（第 80 輪範圍掃描：3／3 一致）]
---

## 症狀（附可重現的 SQL）

```sql
WITH q AS (
  SELECT stk_code, sum(eps) AS eps4, sum(revenue_millions * net_margin_pct) / sum(revenue_millions) AS nm_q
  FROM (SELECT DISTINCT stk_code, fiscal_year, quarter, eps, revenue_millions, net_margin_pct
        FROM pop.mops_quarterly_financials WHERE fiscal_year = 2025) d
  GROUP BY 1 HAVING count(*) = 4
)
SELECT f.stk_code, f.eps, q.eps4, f.net_profit_margin, round(q.nm_q, 2) AS nm_q
FROM pop.financial_analysis f JOIN q USING (stk_code)
WHERE f.year = 2025 AND (abs(f.eps - q.eps4) > 0.01 OR abs(f.net_profit_margin - q.nm_q) > 0.2)
-- 2026-12-05：6 家可比（2330、2412、2603、3105、5347、6488），只有 5347：eps 4.22 vs 4.30、純益率 16.27 vs 15.99
```

## 證據

- 公司公布（中時 wantrich.chinatimes.com/news/20260203900222-420101、工商時報 ctee.com.tw/news/20260203700781-430201）：2025 年營收 485.91 億、歸屬母公司淨利 79.07 億、EPS 4.30。
- 季報（t163sb06，`mops_quarterly_financials`）：四季 EPS 1.31＋1.11＋0.93＋0.95 = 4.30；四季稅後淨利（營收 × 稅後純益率）合計約 77.71 億，加權純益率 15.99%。
- 財務分析頁（t51sb02）：直接 POST `mopsov.twse.com.tw/mops/web/t51sb02`（TYPEK=otc、year=114）原頁 5347 一列：純益率 16.27、每股盈餘 4.22；和 `pop.financial_analysis`、raw 完全相同，adapter 沒有錯位（同一列其他公司 6488 15.29 和公司公布一致）。
- 數字關係：16.27% × 485.91 億 ≈ 79.06 億（＝歸屬母公司淨利）；4.22 ÷ 4.30 ≈ 77.7 ÷ 79.07（＝合併淨利 ÷ 歸屬母公司淨利）。看起來財務分析頁的**純益率用歸屬母公司淨利、EPS 用合併淨利（含非控制權益）**，兩個分子和損益表的口徑剛好相反。5347 持有 VSMC（新加坡合資廠）60%，非控制權益分攤虧損約 1.4 億，是 6 家裡唯一非控制權益占比明顯的公司。

## 根因

- **L0（待查）**：MOPS 財務分析頁的計算口徑。證期局的財務分析公式：純益率 = 稅後損益 ÷ 銷貨淨額、每股盈餘 = （歸屬於母公司業主之損益 − 特別股股利）÷ 加權平均已發行股數。5347 的頁面值和公式對不上（2412 的純益率 17.16% 是合併淨利口徑、5347 卻像歸屬母公司口徑），可能是公司申報的財務分析資料本身填錯，或 MOPS 對有非控制權益的公司另有算法。本機無法再往下查；要確認需比對 5347 2025 年報的「財務分析」表。
- adapter（`app/mops_financial_analysis.py`）照欄位順序解析，21 欄對位正確（同列 6488、3105 都對）。

影響：以 `financial_analysis.eps` 為門檻的決策（Q012、Q076、Q084）在非控制權益大的公司會偏差；`net_profit_margin` 和季報不一致時，跨表一致性斷言（Q076 C2、Q084 C2）會 FAIL。目前只看到 1 家（9 家可比；第 80 輪 Q087 的 3 家非控制權益大集團都一致，「非控制權益」不是充分條件），全市場範圍要等季報補齊後掃描。

## 同類掃描

| 欄位 | 可比家數 | 不一致 |
| --- | ---: | ---: |
| `financial_analysis.eps` vs 季報四季 EPS 加總 | 9 | 1（5347） |
| `financial_analysis.net_profit_margin` vs 季報營收加權 | 9 | 1（5347） |
| `financial_analysis.roe`、`roa` | 未查（沒有獨立的分子） | — |

第 80 輪 Q087 專挑子公司多、非控制權益大的 1216 統一、1402 遠東新、2002 中鋼（2025 年）：EPS 3.45／1.55／−0.29 和季報四季加總完全相同；純益率 4.64／6.66 相同，2002 −1.26 vs 季報加權 −1.11（差 0.15，在 0.2 門檻內，虧損年營收加權的捨入較大）。**「MOPS 對非控制權益大的公司系統性用錯口徑」的假設不成立**；I041 目前只有 5347 一家，比較像 5347 自己在財務分析申報（或 MOPS 對它的計算）的個案。方案 C 的掃描結論傾向方案 B；全市場掃描要等季報補齊。

## 修復方案

- **方案 A（L1，建議）**：`financial_analysis` 新增 `eps_income_statement`（取年報損益表的基本 EPS，t163sb04 全年累計，季報 adapter 已在抓），決策與 golden 比對改用它；原 `eps` 保留上游原值。rule 18：新欄位用 `_v2` 或重建（目前 6 列）。
- **方案 B（只揭露）**：不改程式，在 API 文件與 Q012、Q076、Q084 的已知限制寫明「t51sb02 的 EPS 對非控制權益大的公司可能不是公告 EPS」；Q084 C1 的 5347 golden 保留 FAIL 作提醒（同 I026 方案 C 的處理）。
- **方案 C（查證後決定）**：先對全市場跑同類掃描（季報補齊後），看不一致的家數與非控制權益的關係，再決定 A 或 B。

## db/poc 規則檢查

方案 A 要動 `db/poc/financial_analysis.sql`（新增欄位，rule 18）；方案 B、C 不動 SQL。

## 修復紀錄

（未修）

## 重爬與驗證

（未修）
