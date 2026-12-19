---
id: I042
title: 上櫃日 K 少了掛牌首日：TPEx tradingStock 把首日日期標成「115/09/03*」，adapter 解析不了星號，那一列被默默丟掉
severity: S2                 # 缺值，不是錯值；但缺的是新股／換代號首日（漲跌最大的一天），首日報酬、IPO 回測會整個算不出來或改用次日
dimension: 完整性
layer: L1（app/ohlcv_source.py `_parse_roc_slash` 不接受日期後的註記符號；`_normalize_tpex_trading_stock_rows` 解析失敗就 continue）
status: closed               # 第 78 輪診斷；修復 agent 15:15 上線（c1626b6、51dce2d，fixes/I042.md）；第 83 輪驗證 agent 重跑 Q085 6／6 PASS 後關單
pop_tables: [ohlcv_daily, raw_ohlcv_monthly]
seeds: [ohlcv_monthly_list]
found_by: [Q085（第 78 輪執行，C1、C4）]
---

## 症狀（附可重現的 SQL）

3718 中光電投控上櫃日是 2026-09-03（`ohlcv_monthly_list.listing_date` 也是 09-03），但日 K 從 09-04 開始：

```sql
SELECT min(trade_date) FROM pop.ohlcv_daily WHERE stk_code = '3718';           -- 2026-09-04
SELECT listing_date FROM pop.ohlcv_monthly_list WHERE stk_code = '3718';        -- 2026-09-03
```

`raw_ohlcv_monthly` 的 JSON 裡也沒有 09-03，所以不是 IMMV 的問題，是 adapter 回應就少了這一列。

## 證據

- 上游原頁（2026-12-05 直接 GET）：`tpex.org.tw/www/zh-tw/afterTrading/tradingStock?code=3718&date=2026/09/01&id=&response=json` 的第一列是 `["115/09/03*","3,493","283,977","85.00","86.00","77.20","78.30","-5.20","3,852"]`，日期後面有 `*`。
- 另一檔新上櫃股 7869 宏于電機（上櫃日 2026-11-26）同樣是 `"115/11/26*"`，所以不是換代號特有，是 **TPEx 對掛牌首日的標記**。
- 一般月份沒有星號：5347、8069 的 2025 年 12 個月逐月查過，日期欄都是純 `YYY/MM/DD`。
- 上市沒有這個問題：TWSE STOCK_DAY 7710 東擎（上市日 2026-10-27）首日日期是 `"115/10/27"`，註記放在另一欄。
- `_parse_roc_slash`（134 行）：`yyy, mm, dd = roc.strip().split("/")` → `int("03*")` 拋例外 → 回 None；`_normalize_tpex_trading_stock_rows`（385 行）`if not d: continue`。
- 防線沒觸發：`if rows and not out` 只在**全部**列都解析失敗時才記錄 `_record_unparsed` 並拋錯；只丟一列時無聲無息。
- 已結束的月份會進檔案快取（`_cache_write`），丟列的結果被快取住，重爬不會自己好。

## 根因

- **L1**：日期解析只接受純 `YYY/MM/DD`，上游在日期欄加註記符號時整列被丟掉；部分丟列沒有任何紀錄。
- dailyQuotes（7 天內的路徑）是全市場日檔，日期在查詢參數裡，不受影響；Q085 的 golden 就是從這裡拿的。

影響範圍：所有上櫃新股（IPO、創新板轉上櫃、換代號）的首日日 K。目前 DB 只有 3718 一檔的上櫃月有爬（`raw_ohlcv_monthly` 與 `company_basic_info_list.listing_date` 同月的列只有 1 列），但只要往後補爬新股，每檔都會缺首日。

## 同類掃描

| 解析點 | 位置 | 有無同樣問題 |
| --- | --- | --- |
| TWSE STOCK_DAY 日期 | `ohlcv_source.py` 215 行，同一個 `_parse_roc_slash` | 目前沒有（TWSE 首日不加星號），但函式本身同樣脆弱 |
| TWSE STOCK_DAY 漲跌 `X0.00` | `_parse_num` | 首日漲跌 `X0.00` 解析成 None（不丟列，只缺 change；首日沒有參考價，None 合理） |
| 其他 adapter 的民國日期解析 | 未查 | 修復時一併 grep |

## 修復方案

- **方案 A（建議）**：`_parse_roc_slash` 先去掉日期後的非數字字元（`re.match(r"\s*(\d{2,3})/(\d{1,2})/(\d{1,2})", roc)`），並把 `*` 記成列上的旗標（例：`"first_day": true`）或直接忽略；同時把「部分列解析失敗」也記錄進 `_record_unparsed`（解析出的列數 < 原始列數就記），不再只看全失敗。新增測試：`["115/09/03*", ...]` 解析成 2026-09-03。修好後要清掉 `tpex_trading_stock/3718` 的 2026-09 快取，刪 `raw_ohlcv_monthly` 3718 2026-09 列後重爬（rule 18，TPEx 1 次）。
- **方案 B**：只在 `_normalize_tpex_trading_stock_rows` 裡 `r[0].rstrip("*")`；改動最小，但其他註記符號出現時會再犯，部分丟列仍然沒有紀錄。
- 不建議：首日改從 dailyQuotes 補（多一條路徑，月檔仍然少一列）。

## db/poc 規則檢查

方案 A、B 都不動 SQL。

## 修復紀錄

修復 agent 依方案 A 修改（詳見 [`fixes/I042.md`](../fixes/I042.md)），commit `c1626b6`（程式＋測試）、`51dce2d`（上線紀錄），CI 都全部通過：

- `app/ohlcv_source.py` `_parse_roc_slash` 改用 regex，日期後的註記符號（`*`、`＊`）忽略；`115/13/01`、`115/09/031` 仍回 None。
- TWSE STOCK_DAY、TPEx tradingStock 解析列數少於原始列數時記 source error（log `N raw rows but only M parsed`），而且該月不寫磁碟快取。
- 新增 `tests/source/test_ohlcv_tpex_first_day.py` 14 個（拿掉修改有 7 個 FAIL）；`pytest -q` 648 passed。

## 重爬與驗證

- 修復 agent（持有 fix 鎖 15:15–15:17）：重啟 API；刪掉殘缺的磁碟快取 `tpex_trading_stock/3718/20260901`；`crawl_delete_rows` 3718 2026-09 deleted 1（`ohlcv_daily` 17 → 0），`crawl_insert_filtered` inserted 1（TPEx 1 次）→ `ohlcv_daily` 3718 2026-09-03 ～ 09-30 共 18 列，首日和 TPEx 原頁逐欄相同。
- 驗證 agent（第 83 輪修復同步）：重跑 Q085 **6／6 PASS**（[run](../runs/2026-12-05_Q085_r83.md)）：C1 2／2（原 FAIL）、C4 3718 首日參考價 78.30 + 5.20 = 83.50 接上 5371 最後收盤（原 INCONCLUSIVE）。
- 復發防線：Q085 新增 C6（全表：上市／上櫃月的日 K 第一筆就是上市日），目前涵蓋 3718、7710，0 違規；之後任何新股、換代號補爬都會被掃到。
- 同類但未修：`app/twse_sbl_source.py` `_parse_roc_date`、`app/foreign_ownership_source.py` `_parse_date` 同樣不接受註記，目前沒有證據上游會加註記；出現同類缺列時另開 issue。
