---
id: I088
title: 美股歷史日線的股利有漏、有重複、有金額錯，除息日當天多數沒有標示，含息報酬因此不準
severity: S1
dimension: 完整性、唯一性、一致性、準確性
layer: L0（DoltHub 股利檔）＋L1（`app/us_history_source.py` 的 `dividend_gaps` 只抓得到一部分）
status: diagnosed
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

## 修復方案（待修復 agent）

- **A（建議）**：12 天內金額相同的股利只留一筆；分割前的股利還原成當時的金額；有 Yahoo 資料的公司用它補正並標示來源；其餘可疑的季配息缺口標成 `dividend_gap`。
- **B**：只加標示，不改值。

修好要重新計算 `us_history_daily` 全部 781 家，並抽查沒有 Yahoo 對照的公司，避免只對這 229 檔有效。
