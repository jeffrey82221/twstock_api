---
id: I050
title: 個股估值的股數用現行實收資本額 ÷ 10：面額不是 10 元的 39 家差 2 ～ 25 倍（2327 國巨* 市值 1,981 億 vs 7,922 億），歷史列也套上之後的增減資（6488 多 10 ～ 21%）
severity: S1                 # 市值錯 2 ～ 25 倍，市值分組、市值加權直接翻轉（2327 大型權值股判成中小型股）
dimension: 準確性             # 股數、市值錯值；半股（精確性）是同一個根因
layer: L1（app/valuation_source.py 的面額 10 元慣例）
status: closed               # 2026-12-21 第 132 輪修復同步：found_by Q113、Q115 全過
pop_tables: [company_valuation]
seeds: [company_valuation_monthly_list]
found_by: [Q113（第 129 輪）, Q115（第 130 輪）]
---

## 症狀（附可重現的 SQL）

[Q113](../questions/Q113-valuation-shares-non10-par.md) 第 129 輪（2026-12-21）：C1、C2、C3 各 FAIL 4。

```sql
SELECT DISTINCT stk_code, data_date, close_price, estimated_shares, market_cap
FROM pop.company_valuation WHERE as_of = DATE '2026-12-05' ORDER BY stk_code
```

| 股票 | 面額 | API 估計股數 | MI_QFIIS 發行股數（12-04） | 倍數 | API 市值（億） | 收盤 × 發行股數（億） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2327 國巨* | 2.5 | 515,782,115.5 | 2,063,128,462 | 1/4 | 1,981 | 7,922 |
| 6415 矽力*-KY | 2.5 | 97,590,732.2 | 388,948,107 | 1/4 | 329 | 1,311 |
| 8070 長華* | 1 | 72,564,845.5 | 725,648,455 | 1/10 | 34 | 342 |
| 6531 愛普* | 5 | 88,995,693.5 | 178,012,724 | 1/2 | 492 | 984 |

決策（市值 ≥ 5,000 億 = 大型權值股）：2327 真實市值 7,922 億，用 API 市值判成「中小型股」。

## 證據

- `app/valuation_source.py` `build_constituent_row`：`shares = paid_in_capital / PAR_VALUE(10)`；模組註解寫明「面額非 10 元的股票會偏差」，從沒有量過。
- 面額（出題時 2026-12-20 下載）：證交所 OpenAPI `t187ap03_L` 上市 1,102 家裡 22 家不是 10 元；櫃買中心 `mopsfin_t187ap03_O` 上櫃 903 家裡 17 家（含 0.5 元的 5314 世紀*、0.4 元的 6548 長科*）。合計 39 家，股數偏差 2 ～ 25 倍。
- 第二個根因（同一行程式）：`paid_in_capital` 是**現行**實收資本額，歷史列套上之後的增減資。`pop.company_valuation` 與 `pop.foreign_ownership`（同一天的 MI_QFIIS／TPEx qfii 發行股數）可對到的 114 列裡 60 列差 > 1%：6488 環球晶 36 列多 10.5% ～ 21.1%（2024 上半年現金增資前的月份）、2317 鴻海 24 列多 1.3% ～ 1.5%；兩檔面額都是 10 元。
- 大盤彙總（`get_market_valuation_summary`）在 [I033](I033-market-valuation-uses-current-shares.md) 已改用當天的 MI_QFIIS 發行股數，已下市公司的單股估值在 [I034](I034-population-survivorship-and-current-attributes.md) 也已改用當天發行股數；只有現行公司的單股估值還在用 ÷ 10。

```sql
SELECT v.stk_code, count(*) AS rows, round(min(v.estimated_shares / f.issued_shares), 4) AS rmin,
       round(max(v.estimated_shares / f.issued_shares), 4) AS rmax
FROM (SELECT DISTINCT stk_code, data_date, estimated_shares FROM pop.company_valuation) v
JOIN (SELECT DISTINCT stk_code, data_date, issued_shares FROM pop.foreign_ownership) f USING (stk_code, data_date)
WHERE f.issued_shares > 0 AND abs(v.estimated_shares / f.issued_shares - 1) > 0.01
GROUP BY 1
```

## 根因

**L1**：單股估值用 `現行 paid_in_capital ÷ 10` 當股數。面額不是 10 元時差一個面額倍數；股本有變動時把現在的股本套到過去（look-ahead，與 I033 同類）。

## 同類掃描

| 位置 | 用 ÷ 10？ | 狀態 |
| --- | --- | --- |
| `get_market_valuation_summary`（大盤彙總） | 只在當天 MI_QFIIS 沒有該股時退回（`shares_from_current_basic` 計數） | I033 已修；退回時同樣受面額影響，但正常為 0 |
| `get_company_valuation` 已下市公司 | 否，用當天發行股數 | I034 已修 |
| `get_company_valuation` 現行公司 | **是** | 本 issue |
| 其他 adapter（`grep -n "PAR_VALUE\|/ 10" app/*.py`） | 只有 `valuation_source.py` | — |
| `app/main.py` 大盤彙總 endpoint 說明 | 文件仍寫「估流通股數 = paid_in_capital / 10」，與 I033 後的程式不符 | 一起改 |

## 修復方案

- **方案 A（建議，README §7.4「資料要盡量真實」）**：單股估值的股數改用 data_date 當天交易所公布的發行股數（上市 TWSE MI_QFIIS、上櫃 TPEx qfii；與 I033、I034 同一個來源與函式 `fetch_issued_shares_day`）。當天日檔沒有該股、或早於股數資料起點（上市 2004-02-11、上櫃 2007-05-02）才退回 ÷ 10，`calculation_method` 寫明是哪一種。MI_QFIIS／TPEx qfii 上游失敗時回 502（同 I033，不凍結錯值）。修完重爬 `company_valuation_monthly_list` 全表（158 列）。
- 方案 B（不建議）：從 `t187ap03_L`／`mopsfin_t187ap03_O` 取面額，股數 = 實收資本額 ÷ 面額。修得了面額，修不了歷史列的 look-ahead；外幣面額 DR 與無面額股另需規則。

## db/poc 規則檢查

不動 SQL（欄位、主鍵不變），不適用。

## 修復紀錄

方案 A（`f1a0175`，[fixes/I050.md](../fixes/I050.md)）：`get_company_valuation` 的股數改用 data_date 當天的發行股數（上市 MI_QFIIS、上櫃 TPEx qfii），日檔沒有該股或早於股數起點才退回 ÷ 10，`calculation_method` 寫明；說明文件（大盤彙總的 ÷ 10 說明一起）改正。2026-12-21 02:34:40 ～ 02:38:46 持有 fix 鎖上線（uvicorn pid 2673）。CI run 50664557102 8／8。

## 重爬與驗證

- `company_valuation_monthly_list` 14 檔現行公司 158 列刪除（pinned 158）、逐檔同一組日期重爬 158 列；158 列都是 `issued shares on data_date`。股數變動 > 1%：面額非 10 元 8 檔（×2 ～ ×25）、6488 36 列（×0.83 ～ 0.91，增資前）、2882 12 列（×0.905，實收資本額含特別股）、1101 12 列、2317 24 列。
- 第 132 輪 Q113 **7／7**（新增 C6 全表對 `foreign_ownership` 發行股數 114 列 0 違規、C7 股數起點後沒有退回 ÷ 10）、Q115 **4／4**；2327 改判「大型權值股」，Q115 四檔改判「中型股以上」。回歸 Q006、Q023、Q038 全過。

## 修復驗證失敗
