---
id: I034
title: 個股母體只有現行上市櫃公司（存活者偏差），公司屬性（產業別、名稱、實收資本額）也只有現在的值，套到歷史會有事後視角
severity: S2                 # 目前的題目多是「現在」的決策或指定個股；歷史橫斷面（例：某年的產業分布、因子回測）會被系統性美化
dimension: 完整性／及時性（PIT）
layer: L0（OpenAPI 只有現行上市櫃）＋L3（母體與屬性沒有有效區間）
status: diagnosed
pop_tables: [company_list, company_basic_info_list, company_business_items, chain_info_list]
seeds: [listed_company_list, company_list, company_basic_info_list]
found_by: [pit_audit.py K4（2026-12-01）]
---

## 症狀

- `pit_audit.py` K4：2017-05-05 TWSE 有 896 家上市，其中 54 家（6.0%）不在現行清單（之後下市）。這些公司不在 `company_basic_info_list`，所以也不在任何個股 seed（README §8.1 依賴鏈），歷史任一時點的個股橫斷面都只看得到「活下來的」公司。
- `company_basic_info_list` 每家公司一列：產業代碼、簡稱、實收資本額、上市日都是**現在**的值。[Q046](../questions/Q046-basic-info-listing-isin.md) 的「上市半導體業中掛牌未滿 5 年的占比」以現在的產業別回答現在的問題，沒有問題；但「2018 年的半導體業」用現在的產業別就會把之後才轉入的公司算進去。

## 證據

- `db/poc/listed_company_list.sql`（I028）讀 `/api/companies/listed`＝TWSE `t187ap03_L`＋TPEx `mopsfin_t187ap03_O`：兩個都是「目前」上市櫃公司清單。
- K4 每年 5 月的「之後下市」家數：2017 54、2020 35、2023 11、2026 2（[I033](I033-market-valuation-uses-current-shares.md) 的同一組數字）。

## 根因

- **L0**：OpenAPI 只提供現行公司；已下市公司要從 TWSE「終止上市公司」名單（`www.twse.com.tw/zh/listed/delisted`）或 ISIN 歷史取得。
- **L3**：母體與屬性沒有有效區間（`valid_from`／`valid_to`），只能代表今天。

## 同類掃描

- `chain_info_list`（產業鏈歸類）、`company_business_items`（經濟部營業項目）同樣只有現在的版本。
- 時間序列表（日 K、估值、營收）本身是逐期快照，沒有這個問題；問題在「用哪些公司」與「公司屬於哪一類」。

## 修復方案（建議，修復前由使用者決定範圍）

- A. 母體加入已下市公司：新增 `delisted_company_list`（TWSE／TPEx 終止上市櫃清單，含終止日），`company_list` 取聯集；下游 seed 以「上市日 ≤ 取樣日 < 終止日」產生列。
- B. 屬性加有效區間：`company_basic_info_list` 的產業別、名稱改成 `(stk_code, valid_from, valid_to, attr)` 的歷史表（來源：ISIN 歷史、公司更名公告）；成本高。
- C. 只寫進題目規範：README §13 規定歷史橫斷面題目必須在已知限制寫明存活者偏差的大小（引用 `pit_audit.py` K4），不改資料。
- 復發報警：`pit_audit.py` K4。

## db/poc 規則檢查

A／B 動 SQL 時依 §10.1 逐條填寫。

## 修復紀錄

## 重爬與驗證
