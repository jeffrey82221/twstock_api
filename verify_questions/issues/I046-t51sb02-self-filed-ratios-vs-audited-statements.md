---
id: I046
title: MOPS 財務分析頁（t51sb02）的比率是公司自填、未經查核：114 年 1,971 家中 263 家至少一個比率和查核過的財報重算差 > 1%（ROE 176 家、純益率 88、稅前純益占股本 71、負債比 15、流動比 14、EPS 16）；有單位錯（6870 負債比 0.47 vs 47.39）、正負號相反、改用母公司口徑
severity: S1                 # 準確性：有值但錯。Q003（ROE ≥ 15%、負債比 ≤ 50% 篩選）、Q052（ROE 趨勢）、Q057（隱含 ROE）直接拿這些欄位做決策；ROE 差 > 1% 占 9.0%
dimension: 準確性
layer: L0（上游 t51sb02 原頁就是公司填的值；adapter 照抄）＋ L1（`financial_analysis` 只有自填值，沒有可對照的查核值）
status: closed               # 2026-12-07 開（fa_ratio_scan.py，I041 延伸）；同日使用者決定方案 A、修復 agent 3b501de 上線；第 106 輪修復同步 Q084 6／6（含 C5、C6 復發防線）後關閉
pop_tables: [financial_analysis]
seeds: [financial_analysis_year_list]
found_by: [fa_ratio_scan.py（2026-12-07，114 年全市場）, I041（EPS 與純益率的同類問題）]
---

## 症狀（附可重現的 SQL）

`financial_analysis` 的 21 個比率全部來自 t51sb02，是公司在 MOPS「財務分析資料」自行申報的值，不是 MOPS 從財報算的，也沒有經會計師查核。和同一家公司查核過的財報（t163sb04 綜合損益表、t163sb05 資產負債表）重算，有一部分對不上：

```sql
-- pop 裡的例子（financial_analysis 目前只有少數公司；全市場數字見下方掃描）
SELECT stk_code, year, debt_ratio, current_ratio, roe, net_profit_margin, eps
FROM pop.financial_analysis
WHERE year = 2025
ORDER BY stk_code;
```

## 證據（2026-12-07，`verify_questions/fa_ratio_scan.py`，114 年＝2025，上市＋上櫃）

8 次 MOPS（t51sb02、t163sb04、t163sb05 本年與上年 × sii／otc；2 次 502 等 20 秒重試成功）。重算公式照證券發行人財務報告編製準則的財務分析公式（合併口徑）；「一致」＝差 ≤ 0.02 個百分點（EPS ≤ 0.005 元）。

| 欄位 | 重算公式（合併口徑） | 比得到 | 一致 | 差 ≤ 1% | 差 > 1% | 比例 | 其中：母公司口徑 | 單位錯 | 正負號相反 | 其他 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| debt_ratio | 負債總額 ÷ 資產總額 | 1962 | 1931 | 16 | 15 | 0.8% | 0 | 1 | 0 | 14 |
| current_ratio | 流動資產 ÷ 流動負債（一般業） | 1919 | 1883 | 22 | 14 | 0.7% | 0 | 2 | 0 | 12 |
| roe | 本期淨利 ÷ 平均權益總額 | 1961 | 1746 | 39 | 176 | 9.0% | 74 | 3 | 2 | 97 |
| pretax_profit_to_capital_ratio | 稅前淨利 ÷ 股本 | 1962 | 1857 | 34 | 71 | 3.6% | 0 | 5 | 1 | 65 |
| net_profit_margin | 本期淨利 ÷ 營業收入（一般業） | 1921 | 1825 | 8 | 88 | 4.6% | 54 | 2 | 3 | 29 |
| eps | 損益表基本每股盈餘 | 1962 | 1936 | 10 | 16 | 0.8% | 0 | 1 | 1 | 14 |

**至少一個比率差 > 1% 的公司：263／1,971（13.3%）**；依差的欄數：1 欄 172、2 欄 74、3 欄 11、4 欄 3、5 欄 3。

典型的列：

| 欄位 | 代號 | 名稱 | 財務分析（自填） | 財報重算 | 判定 |
| --- | --- | --- | ---: | ---: | --- |
| debt_ratio | 6870 | 騰雲 | 0.47 | 47.39 | 單位錯（÷100）；同公司流動比 3.02 vs 302.46 也是 |
| current_ratio | 3021 | 鴻名 | 1.72 | 171.73 | 單位錯（倍數填成百分比的 1／100） |
| pretax_profit_to_capital_ratio | 5223 | 安力-KY | −145.00 | −1.46 | 單位錯（×100） |
| pretax_profit_to_capital_ratio | 3540 | 曜越 | −8.40 | 8.40 | 正負號相反 |
| net_profit_margin | 1599 | 宏佳騰 | 4.32 | −4.32 | 正負號相反 |
| net_profit_margin | 6901 | 鑽石投資 | −109.46 | 109.46 | 正負號相反 |
| roe | 1219 | 福壽 | 3.39 | −0.01 | 用母公司淨利 ÷ 母公司權益（合併淨利是虧損） |
| eps | 7780 | 大研生醫* | 5.06 | 0.51 | 面額換算成 10 元（I041） |

判定的意思：

- **母公司口徑**：自填值 = 母公司淨利 ÷ 母公司權益（或營收）。公式規定用合併口徑（稅後損益、權益總額），這類是口徑不一，數字本身可以從財報重現。
- **單位錯、正負號相反**：明確的填錯，22 列。
- **其他**：用兩種口徑都重現不了。多數是填錯，但也可能是我們的重算和公司不同：上年權益被追溯重編（我們用上年 Q4 原申報值）、股本含預收股款、特殊行業樣板的欄位對應。所以「其他」只代表「和查核過的財報不一致」，不全是公司的錯。

## 根因

L0：t51sb02 的 21 個比率由公司自填，MOPS 不驗算，沒有查核。L1：`financial_analysis` 只存自填值，使用者無從得知哪一列和財報不一致；Q003、Q052、Q057 直接用 `roe`、`debt_ratio` 篩選。

和 I041 同一個根因（自填值），I041 處理 EPS 與純益率，本 issue 處理其餘可以從財報重算的比率。

## 同類掃描

- 可以從財報彙總（t163sb04、t163sb05）重算、本次已比：`debt_ratio`、`current_ratio`、`roe`、`pretax_profit_to_capital_ratio`、`net_profit_margin`、`eps`。
- 需要更細的科目，彙總頁沒有，**這次比不了**：`quick_ratio`（存貨、預付款）、`interest_coverage`（利息費用）、`roa`（利息費用 ×（1 − 稅率））、`ar_turnover`、`avg_collection_days`、`inventory_turnover`、`avg_sales_days`（平均應收、存貨、銷貨成本）、`fixed_asset_turnover`、`total_asset_turnover`、`lt_fund_to_ppe_ratio`、三個現金流量比率。這些也是自填，可信度應視同上表。
- 其他年度沒比（只比 114 年）。

## 使用者決定（2026-12-07）

使用者（PM）：「Yes do option A for I041 and I046 together.」並把「資料要盡量真實」寫成常設規則（README §7.4）。照下方方案 A 修，和 I041 同一個修復。

## 修復方案（改哪些檔、要不要新增 _v2 SQL、影響多少既有列、預估重打 API 次數）

依使用者原則「資料要盡量真實」（2026-12-07，README §7.4）：

- **方案 A（建議；2026-12-07 使用者選定）**：比率的主欄用查核過的財報重算，自填值原樣保留。
  1. 新增全市場資產負債表彙總 adapter（t163sb05，一個市場一年一頁，Q4；和 `mops_quarterly_financials` 的 t163sb04 一樣走全市場快取）。
  2. `financial_analysis` 新增重算欄：`debt_ratio_statement`、`current_ratio_statement`、`roe_statement`、`pretax_profit_to_capital_ratio_statement`（命名由修復 agent 依既有慣例定，和 I041 的 `eps_income_statement`、`net_profit_margin_income_statement` 一致）。公式照證券發行人財務報告編製準則（合併口徑）；ROE 的平均權益用本年與上年 Q4。比不了的科目（上面「這次比不了」那些）不做。
  3. 原有 21 欄不改值，欄位說明（API 文件、`db/poc/financial_analysis.sql` 註解）標明「公司自填、未經查核」，並說明重算欄的公式。
  4. 新增一個旗標或欄位列出「自填值和重算值差 > 1% 的欄位」，讓使用者從資料本身看得到不一致，不必看文件。
  5. MOPS 預算：每個年度 4 頁（t163sb05 本年與上年 × 2 市場），有快取。
  6. 驗證 agent 部署後：Q003、Q052、Q057 的決策 SQL 改用重算欄；Q019、Q076、Q084 加「自填 vs 重算」的一致性斷言（差 > 1% 的列只列出、不算 FAIL，比例設門檻）。
- **方案 B（只揭露）**：不改程式，API 文件與題卡寫「t51sb02 比率是自填」。使用者原則下不建議：揭露沒辦法指出哪一列不能信。

## db/poc 規則檢查

方案 A 動 `db/poc/financial_analysis.sql`（新增欄位，rule 18：附加新欄或重建；目前 23 列）與新增 raw／pop 表（資產負債表彙總，rule 7 主鍵、rule 13 不過濾）。修復 agent 照 db/poc/README.md 逐條對照。

## 修復紀錄

修復 agent `3b501de`（程式）、`d1c4ad7`（上線紀錄），I041 與 I046 同一個修復，細節見 [fixes/I046.md](../fixes/I046.md)（[fixes/I041.md](../fixes/I041.md) 指向它）：
- 新增 `app/mops_annual_statements.py`：MOPS 年報彙總表 t163sb04（綜合損益表）、t163sb05（資產負債表），Q4，全市場一頁、磁碟快取；依證券發行人財務報告編製準則（合併口徑）重算負債比、流動比、ROE（平均權益）、稅前純益占股本、純益率（一般業）、基本 EPS，四捨五入到 2 位。
- `/api/v1/fundamentals/financial-analysis`：t51sb02 自填值原樣回傳；並列 `<欄位>_audited`、`audited_status`、`audited_mismatch_fields`（EPS 差 > 0.005 元、比率差 > max(0.02 點, 1%)）、`eps_matches_audited`、`audited_inputs`（可追溯的金額）。查核財報下載失敗回 502（不快取、重試），不產生查核欄空白的列。
- `db/poc/financial_analysis.sql` 附加 9 欄（rule 18 就地附加，理由：既有列本來就要全部重算；另開 `_v2` 會讓舊表只提供未經查核的值）。
- 測試：source／endpoint／pipeline 450 passed、sql 230 passed；重現測試用真實 114 年 MOPS 列（3711 稀釋 EPS、6870 比率小 100 倍、2882 金融業樣板）。全市場驗算：新模組的不一致家數和 `fa_ratio_scan.py` 一致。CI run 47833717885 success。

## 重爬與驗證

- 上線（修復 agent，持 fix 鎖）：重啟 API；暖快取 23 次 endpoint（MOPS 14 頁，0 次 502）；`pop_update_mat_views` 重建 `financial_analysis`；`raw_financial_analysis` 照同一組步驟重建（舊 raw JSON 沒有查核欄，不重建的話之後 `crawl_delete_rows` 會 rollback），0 次 MOPS。23 列全部 `audited_status = ok`、5 列標出不一致（5347 2025 EPS 4.22 → 4.30、ROE 12.36 → 10.21；1402、3105 ROE；2002 純益率；1101 2021 純益率與稅前純益占股本）。
- 第 106 輪修復同步（驗證 agent）：[Q084](../questions/Q084-otc-annual-ratios-eps-margin.md) 改用查核欄並加 C5、C6 復發防線 → **6／6 PASS**（[run](../runs/2026-12-07_Q084_r106.md)，failing → passing；C1 5347 `eps_audited` 4.30 = 公布值）；[Q087](../questions/Q087-nci-companies-t51sb02-consistency.md) **4／4 PASS**（[run](../runs/2026-12-07_Q087_r106.md)）。Q003、Q076 決策與斷言改查核欄後唯讀 4／4；Q012、Q019、Q052、Q057 的決策或斷言改查核欄（Q052 C2 原本的 5347 違規消失），其他 FAIL 是清空後未補爬，留給清空前重跑。
- 復發防線：Q084 C5（查核 EPS = 季報路徑 Q4 年初至今 EPS，全表）、C6（全表 `audited_status = 'ok'`）。
- 已知限制（寫進 README §13.3 與題卡）：速動比率、ROA、週轉率、現金流量比率等彙總表重算不了，仍只有自填值。
