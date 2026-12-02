---
id: I033
title: 大盤估值（market_valuation_summary）用「現在」的上市清單與實收資本額算歷史市值權重：已下市股票被排除（2017 年 54／896 家），其餘以今天的股數加權
severity: S1                 # 值看起來正常；Q006 的大盤本益比百分位以它為準
dimension: 時點正確性／準確性            # 2026-12-03 時點正確性從及時性拆出（使用者決定 3A）
layer: L1（adapter 用現行 basic 表）＋L0（OpenAPI 只有現行上市公司）
status: closed
pop_tables: [raw_market_valuation_summary, market_valuation_summary]
seeds: [market_valuation_date_list]
found_by: [pit_audit.py K4（2026-12-01）]
---

## 症狀（附可重現的 SQL）

```sql
SELECT valuation_date,
       market_valuation_summary->'summary'->>'total_rows' AS twse_listed,
       market_valuation_summary->'summary'->>'excluded_no_shares' AS no_shares
FROM pop.raw_market_valuation_summary WHERE extract(month FROM valuation_date) = 5 ORDER BY 1
```

| 日期 | TWSE 當日上市（BWIBBU 列數） | 因「沒有股數」被排除 |
| --- | ---: | ---: |
| 2017-05-05 | 896 | 54（6.0%） |
| 2020-05-05 | 942 | 35 |
| 2023-05-05 | 974 | 11 |
| 2026-05-05 | 1,072 | 2 |

排除家數隨時間單調下降：越早的日期，之後下市、不在現行清單的公司越多。

## 證據

- `app/valuation_source.py` `aggregate_market_summary` → `build_constituent_row(code, row, basic.get(code))`：股數 = `paid_in_capital / 10`，`basic` 來自 `load_basic_table()`（TWSE／TPEx OpenAPI 的**現行**上市櫃公司）。BWIBBU 當天有、現行清單沒有的股票 → `no_shares` 排除。
- 留下的股票也用**今天**的實收資本額加權。對照 `foreign_ownership.issued_shares`（當時的發行股數）：

| 代號 | 當時（as_of） | 當時發行股數 | 現在 paid_in_capital ÷ 10 | 差 |
| --- | --- | ---: | ---: | ---: |
| 2314 | 2022-05-05 | 238,028,320 | 108,596,422 | −54%（減資） |
| 2430 | 2016-11-05 | 167,463,073 | 116,800,000 | −30% |
| 1103 | 2004-02-11 | 699,639,050 | 832,874,553 | +19% |
| 6488 | 2025-09-05 | 478,113,725 | 528,113,725 | +10% |

## 根因

- **L1**：大盤加總需要「當時」的股數與「當時」的成分股，adapter 用的是現在的 basic 表（事後視角）。
- **L0**：TWSE／TPEx OpenAPI 只有現行上市公司；已下市公司的股數要另找來源。

## 同類掃描

- `company_valuation` 的 `estimated_shares`／`market_cap` 也是 `paid_in_capital ÷ 10`（同一個函式），個股的 PER／PBR／殖利率是 TWSE 公布值、不受影響，但市值欄位有同樣的事後視角。
- 其他用到 `company_basic_info_list` 屬性的地方見 [I034](I034-population-survivorship-and-current-attributes.md)。

## 修復方案

- 股數改用當時的發行股數：BWIBBU 沒有股數；候選 TWSE `MI_QFIIS`（外資持股表，逐日、全市場、有「發行股數」，`foreign_ownership_source` 已在用）。同一天抓一次全市場 MI_QFIIS，當天沒有的股票才退回 basic 表並記數。
- 這樣已下市股票也有股數（MI_QFIIS 當天有列），排除家數應降到接近 0。
- 影響列數：`market_valuation_summary` 115 列（每列 1 次 MI_QFIIS，TWSE 預算內分批）；`company_valuation` 1,798 列的市值欄位（可延後）。
- 復發報警：`pit_audit.py` K4 的「之後下市」欄應接近 0；[Q006](../questions/Q006-market-per-percentile.md) 加一條斷言：大盤估值排除家數 ÷ 上市家數 < 1%。
- 修好前：[Q006](../questions/Q006-market-per-percentile.md) 的已知限制寫明 2017–2020 的大盤本益比少了 4–6% 的（之後下市）公司。

## db/poc 規則檢查

只改 L1，不動 SQL。

## 修復紀錄（2026-12-02，指令 5）

- `app/valuation_source.py`：`get_market_valuation_summary` 先取當天（`data_date`）的 TWSE MI_QFIIS（`foreign_ownership_source._fetch_day`，全市場、磁碟快取），`aggregate_market_summary(..., shares_on_date=...)` 以當天的發行股數計市值權重；MI_QFIIS 沒有的股票才退回現行 `paid_in_capital / 10`。MI_QFIIS 失敗時回 `found=false, reason=upstream_error`（不退回現行股數，否則錯的權重會被凍結）。
- 新欄位：`shares_from_date`、`shares_from_current_basic`（退回現行股數的家數）、`not_in_current_list`（當天有交易、但不在現行清單＝之後下市，存活者偏差的量測）。`calculation_method` 改成說明股數來源（另立 `_MARKET_CALCULATION_METHOD`，個股估值的說明不變）。
- `verify_questions/pit_audit.py` K4 改讀 `not_in_current_list`（下市家數），另列「大盤估值排除」欄（修後應為 0）。
- 測試：`tests/source/test_valuation_source.py` 加 3 個（用當天股數且保留下市股、MI_QFIIS 沒有時退回並計數、MI_QFIIS 失敗回 upstream_error）。85 passed。
- 與方案的差異：`company_valuation` 個股的 `estimated_shares`／`market_cap` 仍是現行股數（方案寫「可延後」）。個股的 PER／PBR／殖利率是 TWSE 公布值，不受影響；要修時同一個做法（上市 MI_QFIIS、上櫃 TPEx qfii），但 1,798 列要重爬。
- MI_QFIIS 的「發行股數」是普通股：有特別股的公司（金控）以 TWSE 隱含 EPS（分母含特別股，I020）× 普通股估淨利，大盤淨利會略低，量級很小。

## db/poc 規則檢查

只改 L1，不動 SQL。

## 重爬與驗證

1. 重啟 API：`/api/market-valuation-summary?date=2017-05-05` → 896 列、成分股 889、`excluded_no_shares` **0**（修前 54）、`shares_from_date` 889、`not_in_current_list` 54；大盤 PER 14.53 → 14.63、PBR 1.649 → 1.669、殖利率 4.38% → 4.24%。
2. 以 3 秒間隔預熱 115 個交易日的 MI_QFIIS（0 失敗）。
3. `crawl_delete_rows market_valuation_date_list`（115 列、pin 115、兩張 IMMV 1:1）→ deleted 115，0 次 HTTP → 每批 12 重爬，115／115。
4. 結果：115 列 `excluded_no_shares` 全部 0、`shares_from_current_basic` 全部 0；`not_in_current_list` 2017-05 54、2021-05 25、2026-11 0。
5. 斷言：[Q006](../questions/Q006-market-per-percentile.md) 新增 C6（缺股數而排除 < 1%），6／6 PASS（[run](../runs/2026-12-02_Q006.md)）；決策 PER 百分位 73.8 → 75.4、殖利率 9.8 → 11.5，結論不變。Q023、Q038 的「估算總市值月變動 ÷ 加權指數月變動 0.97–1.03」（12、60 組）、Q047、Q062 全部 PASS。
6. 復發報警：Q006 C6；`pit_audit.py` K4 的「大盤估值排除」欄。

## 提交與 CI

- `3bade7a`（PR #85）：8／8 通過。
