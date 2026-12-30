---
id: I067
title: 美股配息：AT&T 分拆前每次多算 32%，另有 12 次漏列、5 筆金額錯、2 筆其實沒配 → 含息報酬與殖利率錯
severity: S1                 # 看起來正常的錯值，會直接影響含息報酬排序
dimension: 準確性
layer: L0（Yahoo 漏列、金額錯、分拆只套在股價）＋L1（`app/us_price_source.py` 還原股利時一律乘上分拆比率）
status: closed
pop_tables: [us_stock_daily]
seeds: [us_stock_update_list]
found_by: [Q153（第 154 輪，第一次執行）]
---

## 症狀（附可重現的 SQL）

[Q153](../questions/Q153-us-dividends-complete-and-as-paid.md) C1 **FAIL 20**、C2 **FAIL 7**、C3 **FAIL 1**。決策用的近四季配息：

```sql
SELECT symbol, trade_date, dividend FROM pop.us_stock_daily WHERE symbol = 'T' AND dividend > 0 AND trade_date BETWEEN '2020-01-01' AND '2020-12-31' ORDER BY trade_date
```

AT&T 的 10-K 寫 2020 年共 $2.08（每次 $0.52），資料庫的合計多 32%。

## 證據

- **AT&T**：上游把 2022-04-11 分拆（比率 1.324）只套在股價。1984 年到 2022 年 1 月的 151 次配息，資料庫的值都是實際金額的 1.324 倍；除回去以後都是整齊金額，也和 2008～2020 年 10-K 的每股股利相符。
- **金額錯**：AVGO 2018-03-21、2018-06-19 和 MGA 2012-08-29 是申報金額的兩倍；LOW 1998-07-15、HOG 1994-05-18 也和申報不符。
- **漏列**：ALV、APTV（2）、ETN（2）、JCI（2）、MGA、QQQ、TEL、TTC、LOGI。
- **其實沒有配息**：BELFA 2000-07-12 是 B 股才有的股利；LOGI 2014-09-12 是 2013-09-12 那次記錯年份。

## 根因

- 程式假設上游對股價和股利用同一個調整倍數，AT&T 不是。
- 上游自己漏列或記錯，管線沒有和第二來源比對過配息。先前只逐筆比對過 Verizon。

## 同類掃描

- SEC 的 `CommonStockDividendsPerShareDeclared`／`CashPaid` 對 117 家公司、1,486 個會計年度：差異都查過。扣掉只標單季、每股基準不同、換股後申報主體不同的，剩下的就是本 issue 列的。
- 231 檔的配息節奏全部掃描。只有 AT&T 有套錯分拆比率的情形。
- 確定漏列但找不到除息日：LECO 1998-06、09、12 與 1999-03，KMT 2001-11。

## 修復方案（A）

- **A（採用，建議）**：程式判斷股利有沒有套用分拆；其餘 19 筆寫進 `app/us_price_events.csv`，附依據。`review` 指令新增 `cash_late`，提醒該季沒有配息的公司。
- **B（不採用）**：配息全部改用 SEC 資料。SEC 沒有除息日，2009 年以前沒有結構化資料。

## 重爬與驗證

修復見 [PR #126](https://github.com/jeffrey82221/twstock_api/pull/126)。上線後重新下載 14 檔，重跑 Q153、Q147、Q148。

**2026-12-30 部署**（`ca2980e`，5002 跑 `871da80`）：重新下載 14 檔（沒有被限流），只有股利與含息還原欄位改變；股價、成交量、分割和既有交易日的估值都沒有變。Q153 5／5、Q147 9／9、Q148 9／9 → **closed**。
