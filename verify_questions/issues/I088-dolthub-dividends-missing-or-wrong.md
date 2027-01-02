---
id: I088
title: 美股歷史日線的股利有漏、有重複、有金額錯，除息日當天多數沒有標示，含息報酬因此不準
severity: S1
dimension: 完整性、唯一性、一致性、準確性
layer: L0（DoltHub 股利檔）＋L1（`app/us_history_source.py` 的 `dividend_gaps` 只抓得到一部分）
status: closed
pop_tables: [us_history_daily, us_history_security]
seeds: [us_history_update_list]
found_by: [Q200（第 166 輪）]
---

## 症狀（附可重現的 SQL）

Q200 五項 **FAIL**，SQL 見題目卡。

| 問題 | 筆數 | 例子 |
| --- | ---: | --- |
| 漏掉，除息日當天的狀態是 `ok` | 52 | HD 2021-12-01 |
| 金額差超過 10% | 5 | AAPL 2020-08-07 |
| 多出來 | 4 | F 2019-03-28 |
| 12 天內重複 | 20 | ABBV 2019-10-14 |

漏掉的集中在 2021～2024 年。全部漏 72 筆，其中 64 筆在前後 10 個交易日內有 `dividend_gap`，但那是推估日，只看當天會以為正常。重複的 20 筆是查全部 781 家得到的，其他三項只有和 Yahoo 重疊的 229 檔可以比。

## 證據

- 公司公告和 Yahoo 相同、和 DoltHub 不同：[Home Depot](https://prnewswire.com/news-releases/the-home-depot-declares-third-quarter-dividend-of-1-65-808819216.html)（漏掉）、[Ford](https://www.automotiveworld.com/news-releases/ford-reports-fourth-quarter-full-year-24-financial-results-25-guidance-declares-regular-supplemental-stock-dividends)（少了特別股利）、[Qualcomm](https://www.qualcomm.com/news/releases/2018/10/qualcomm-announces-quarterly-cash-dividend)（變成兩倍）。
- QCOM 的兩倍是我們加出來的：上游在休市日 12-05 和 12-06 各列一次，程式把兩筆加在一起。
- AAPL 2020-08-07 的金額是 4:1 分割後的，當天的股價還沒分割。

## 影響

- 漏掉或少算，含息報酬偏低；重複，含息報酬偏高。
- 兩個來源都有的 1,876 個「公司 × 年度」全部標示正常，其中 14 個的年報酬差超過 0.5 個百分點。

## 修復方案（採用 A，已部署）

- **A（建議）**：12 天內金額相同的股利只留一筆；分割前的股利還原成當時的金額；有 Yahoo 資料的公司用它補正並標示來源；其餘可疑的季配息缺口標成 `dividend_gap`。
- **B**：只加標示，不改值。

修好要重新計算 `us_history_daily` 全部 781 家，並抽查沒有 Yahoo 對照的公司，避免只對這 229 檔有效。

## 結案（2027-01-02，第 167 輪）

- [PR #159](https://github.com/jeffrey82221/twstock_api/pull/159)：228 家用 `us_stock_daily` 核對並修正；其餘 553 家只修檔案自己看得出來的錯。原值留在 `dividend_listed`，依據在 `dividend_basis`。
- 781 家全部重新載入：125 筆股利、85 家公司改變，價格、成交量、分割都沒有變。
- Q200 8／8。C1～C3 用 Yahoo 對照，而修正也用了 Yahoo，不算獨立驗證；獨立的是公司公告（C6、C8）。
- **SEC 年度合計：一次性比對，程式沒有收進 repo，不能重跑。** 結果：494 家、2,918 個公司年度，修正前 2,619 個相符，修正後 2,669 個；由錯變對 50、由對變錯 0。口徑：
  - 資料：SEC XBRL frames 的 `CommonStockDividendsPerShareDeclared` 與 `CommonStockDividendsPerShareCashPaid`，2018～2025 年。
  - 對應：在交易的用代號找 CIK，其他用公司名稱，而且只能對到一家。
  - 相符：`dividend` 在申報期間的合計和任一欄差不到 2%。除息日和宣告、付款日可能跨年，所以期間可以整段移動 0、±30、±60 天。
  - 排除：價格沒有涵蓋整個年度的，以及年度中或之後 800 天內有分割的（101 個公司年度）。
  - 限制：只核對合計，不能證明每一筆的日期；移動期間會讓「相符」偏寬。
- **仍有的限制**：553 家的股利沒有逐筆核對，標成 `listed`；推估的缺漏標 `dividend_gap`，不補值。
