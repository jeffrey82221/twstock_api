---
id: I053
title: TAIFEX 日表漏了 85 個週六交易日：taifex_derivatives_day_list 只產生週一到週五，1998 ～ 2000 年隔週六交易（62 天）與 2006 ～ 2018 年補行上班日（23 天）都沒有列
severity: S3                 # 完整性：全表 1.2% 的交易日、都在 2019 年以前；日漲跌、連續序列在這些日子前後算錯（2000-11-20 看起來 −10.5%）
dimension: 完整性
layer: L3（db/poc/taifex_derivatives_day_list.sql 的產生器邊界）
status: closed
pop_tables: [taifex_derivatives_daily]
seeds: [taifex_derivatives_day_list]
found_by: [Q118（第 133 輪）]
---

## 症狀（附可重現的 SQL）

[Q118](../questions/Q118-taifex-whole-table-quality.md) 第 133 輪：C8 FAIL 8（8 個週六交易日都沒有列）、C6 FAIL 2（1999-02-22 +11.8%、2000-11-20 −10.5%：前一個交易日其實是週六）。

```sql
SELECT count(*) FROM pop.taifex_derivatives_daily WHERE EXTRACT(ISODOW FROM trade_date) >= 6   -- 0
```

## 證據

- adapter 讀 TAIFEX `futDataDown` 月檔（2026-12-21，第 128 輪回補時已快取）：週末有 TX 交易的日子 85 天：1998 年 11、1999 年 25、2000 年 26（隔週六）、2006 年 1、2007 年 4、2009 年 3、2010 年 1、2012 年 3、2013 年 2、2014 年 1、2016 年 3、2017 年 3、2018 年 2（補行上班日，最後一次 2018-12-22）。2001 年起不再隔週六交易；2019 年起補行上班日不交易。
- 2000-11-18（週六）近月 200012 收盤 5,130；11-20 收盤 4,771 → −7.0%（跌停），不是相對 11-17 5,330 的 −10.5%。
- `db/poc/taifex_derivatives_day_list.sql`：`WHERE EXTRACT(ISODOW FROM d) < 6`。

## 根因

**L3**：日期產生器假設交易日都是平日。TAIFEX 與證交所在 2000 年以前隔週六交易、2018 年以前補行上班日也交易。

## 同類掃描

- `ohlcv_current_day_list` 也用 `ISODOW < 6`，但只產生當月（2026-12），2019 年起沒有週六交易日，目前不受影響；已知限制寫進 `db/poc/README.md`。
- 其他日 K、法人、借券、估值是月表（上游按月回傳，週六交易日自然在內）或每月 5 日取樣，不受影響。

## 修復方案

- **方案 A（建議）**：產生器改成「平日，或在 85 個週末交易日清單裡」（清單寫在 SQL，是常數，不違反 rule 1／3）；規格相容（欄位、主鍵不變），依 rule 18 就地改。部署只替換 hidden view（seed 資料保留），再補爬 85 列。2019 年起沒有週末交易日；若交易所再開週六盤，Q118 C2 ／日 K 對照會看到。
- 方案 B（不建議）：產生每一天（含週末）。多 4,000 多列永遠是 NULL 的週末列，違反 rule 13「邊界寫進產生器，不要多產生」。

## db/poc 規則檢查

見 [fixes/I053.md](../fixes/I053.md)（rule 1、3、13、18 等逐條；就地改）。

## 修復紀錄

方案 A（`54d4315`，[fixes/I053.md](../fixes/I053.md)）：`taifex_derivatives_day_list` 產生器加 85 個週末交易日常數清單；`replace_hidden_view`（seed 資料保留）。CI run 50666829770 8／8。

## 重爬與驗證

- hidden 7,414 → 7,499 列；補爬 85 列，85 天都有 TX、23 天（2006 年起）有 TXO。
- 第 134 輪 Q118 **8／8**（C6 修前 FAIL 2、C8 修前 FAIL 8）。

## 修復驗證失敗
