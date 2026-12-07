---
id: I034
title: 個股母體只有現行上市櫃公司（存活者偏差），公司屬性（產業別、名稱、實收資本額）也只有現在的值，套到歷史會有事後視角
severity: S2                 # 目前的題目多是「現在」的決策或指定個股；歷史橫斷面（例：某年的產業分布、因子回測）會被系統性美化
dimension: 完整性／時點正確性            # 2026-12-03 時點正確性從及時性拆出（使用者決定 3A）
layer: L0（OpenAPI 只有現行上市櫃）＋L3（母體與屬性沒有有效區間）
status: closed               # 2026-12-02 使用者選 A＋C；2026-12-03 指令 5 修完（431bfb0、3e373e1、2fc01a2，見「修復紀錄」「重爬與驗證」）；2026-12-06 第 105 輪補改 status（LEDGER 12-03 已記 closed，這行漏改）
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

## 使用者決定（2026-12-02）

A＋C。先實測各 endpoint 拿不拿得到已下市股票，再定補爬範圍與預算。

## 方案 A 實測（2026-12-02）

### 已下市名單（上游）

| 來源 | 取法 | 內容 | 筆數 |
| --- | --- | --- | ---: |
| TWSE 終止上市 | `GET https://openapi.twse.com.tw/v1/company/suspendListingCsvAndHtml`（或 `www.twse.com.tw/rwd/zh/company/suspendListing?response=json`） | 代號、名稱、終止日（民國），2001 起 | 266（不在現行清單 263） |
| TPEx 終止上櫃 | `POST https://www.tpex.org.tw/www/zh-tw/company/deListed`，`date=ALL&response=json&paging-offset=0&paging-size=2000`（不帶 paging 只回 10 筆） | 代號、名稱、終止日、終止原因，1992 起 | 583（不在現行清單 441；其餘多是轉上市，原因「第12條之2」） |

- 2017-05-05 之後終止、不在現行清單：134 家（上市 67、上櫃 67），2010 起 225 家。
- 兩份名單都**沒有上市日、產業別**。上市日可用每月取樣日檔（BWIBBU、MI_QFIIS、TPEx qfii）第一次出現的日期推。
- **代號會重複使用**：2301（光寶科）在 TWSE 2001 年的終止名單，現在仍上市。母體的鍵要是「代號＋上市區間」，不能只用代號。

### 各 endpoint（`verify_questions/delisted_probe.py`；6 檔：2325 矽品、2448 晶電、3682 亞太電、2888 新光金、5820 日盛金、4130 健亞，各取一個仍上市的日期）

| endpoint | 已下市股的結果 | 上游有沒有 | 判定 |
| --- | --- | --- | --- |
| `ohlcv` | 6／6 found=false，0.0 秒 | TWSE `STOCK_DAY` 有（2325 2017-05 20 天；第一次測回 502，2330 也一樣，稍後重試成功）、TPEx `tradingStock` 有（5820 2022-05 21 天） | **app 擋**（`_resolve_market` 查 `load_basic_table()`） |
| `company-valuation` | 6／6 404：上市 `no_shares`、上櫃 `stock_id_not_listed` | BWIBBU 有（2325 2017-05-05 PER 16.25）、TPEx `peQryDate` 有（5820） | **app 擋**（股數取自現行基本資料；改用當天 MI_QFIIS，同 I033） |
| `institutional-net-buy-sell` | 6／6 found=false，0.0 秒 | T86 有（2325）、TPEx `insti/dailyTrade` 有（5820） | **app 擋** |
| `sbl-history` | 6／6 404，0.0 秒 | TWSE `t13sa870` 有（2325 2017-05）；TPEx 未測 | **app 擋** |
| `foreign-ownership` | 上市 4／4 OK；上櫃 2／2 found=false | TPEx qfii 日檔有（5820 在 2022-07-05 檔） | 上市可用；上櫃 **app 擋**（市場別由基本資料決定） |
| `financial-analysis` | 6／6 404 `stock_id_not_listed` | MOPS t51sb02 未單獨確認 | **app 擋**；上游可能也沒有（見下） |
| `revenue`（FinMind） | 6／6 found=true | — | 可用，但 2325 最新月停在 2012/12（as_of 2017-05），FinMind 對部分下市股不完整 |
| `financials`（FinMind） | 6／6 found=true，近四季正常 | — | 可用 |
| `dividend`、`dividend/history`（FinMind） | 6／6 found=true；歷史事件 2325、2448、5820 為 0 | — | 不完整：有配息的公司也回 0 筆 |
| `news/finmind` | 2888、5820 有；其餘 404 或早於 2019 | — | 可用（2019 起） |
| `revenue/twse`、`product-revenue`、`quarterly-financials` | 幾乎全部 found=false／not_found（3682 季報有） | **MOPS 沒有**：2017-04 的 `t21sc03_106_4_0.html` 沒有 2325、2311、2448（2330 有）；`t05st03` 回「該 2325 公開發行公司不繼續公開發行！」 | **L0**：MOPS 會把終止公開發行的公司從歷史彙總表移除 |
| `basic`、`business-items` | 6／6 found=false | OpenAPI 只有現行公司；MOPS `t05st03` 沒有 | **L0**：名稱用終止名單；產業別要另找（TWSE `MI_INDEX` 依產業別分類的當日行情，未測） |
| `financials/yfinance`、`dividend/yfinance` | 2325 兩個都卡到 240 秒 timeout | Yahoo 回 404 `Quote not found`（1.5 秒） | **L0**＋app bug：Yahoo 沒有，但 app 沒有快速失敗 |

### 結論

- 市場資料（日 K、估值、法人、借券、外資持股）上游都還有，擋在 app：幾乎每個 adapter 都先查 `load_basic_table()`（現行 TWSE＋TPEx 公司清單），查不到就不打上游。修法是一個「含已下市公司」的市場別查詢（現行清單 → 終止名單），估值的股數改用當天 MI_QFIIS。
- MOPS 系列（月營收彙總、季報、財務分析、產品營收、基本資料）上游已經沒有已下市公司，屬 L0，補不回來。財報類只能靠 FinMind，而 FinMind 也不完整（2325 營收停在 2012、多檔股利 0 筆）。
- Yahoo 沒有已下市股；另外 app 在這種情況會卡 240 秒，應該快速回 found=false（不屬 I034，另記）。
- 所以 A 能修的是**市場資料的存活者偏差**（估值、日 K、法人、借券、外資）；財報類的存活者偏差只能部分改善（FinMind）並揭露。

### 方案 A 的實作範圍（建議，待使用者確認）

1. `app`：新增已下市名單 adapter（TWSE＋TPEx，一天快取一次）與 `/api/companies/delisted`；市場別查詢改成先查現行清單、再查終止名單（終止日之前才算上市）；`company-valuation` 的股數改用當天 MI_QFIIS／TPEx qfii。
2. `db/poc`：新增 `delisted_company_list`（代號、名稱、市場、終止日、推得的上市日）；`company_list` 的下游 seed 改成以「上市日 ≤ 取樣日 < 終止日」產生列。
3. 補爬範圍（2017-05 起，134 家，最多 6,514 個公司月）：估值、外資、法人用的是每日全市場日檔（取樣日多半已快取），上游成本低；日 K 與借券是逐檔逐月，約 6,500 次，TWSE／TPEx 節流下要數小時，建議分批。
4. 驗收：`delisted_probe.py` 的 GATE 全部消失；`pit_audit.py` K4 的「本系統已爬母體當時已上市」接近 TWSE 當日上市家數。

### 方案 C（已生效）

README §13.5 出題清單已規定：歷史橫斷面或回測題，已知限制要寫出 K4 存活者偏差（`pit_audit.py`）。A 完成前，財報類題目仍適用；A 完成後，市場資料類題目改成要求母體包含已下市公司。

## db/poc 規則檢查（方案 A，2026-12-03）

| 規則 | 檢查結果 |
| --- | --- |
| 1、3 | 只動 `_list`；非 `_list` 的 view 沒有改。`delisted_company_list` 用 `custom.parse_iso_date` 轉日期 |
| 2 | `delisted_company_list` 是 DAG 根節點 seed（不引用 `{{ schema }}`），只打一個不帶參數的 URL `/api/companies/delisted`，與 `listed_company_list` 同一個例外；5 個月取樣 seed 讀已物化的 `pop.delisted_company_list`，不呼叫 `http_get_content` |
| 6、7 | `delisted_company_list.stk_code` 唯一（endpoint 依代號合併），與 `company_basic_info_list` 不重疊（endpoint 排除現行上市櫃），所以 5 個 seed 的 `(stk_code, 日期)` 仍唯一 |
| 13 | 邊界寫在產生器：`generate_series(2017-05 取樣日, LEAST(原上限, delisting_date - 1), 1 month)`，沒有 WHERE；終止日早於 2017-05 的公司自然產生 0 列。起點對齊使用者決定的補爬範圍，不是資料源下限（上游沒有上市日，上市前的列會 found=false，已量測） |
| 14、15、20、21 | 時間維度、資料源都不變：已下市公司走原本的 seed 與 raw，同一個上游 |
| 16 | `_list` 是 hidden view，不是 IMMV；`UNION ALL` 與 `company_list` 同寫法 |
| 18 | 5 個 seed 欄位規格不變（`ohlcv_monthly_list` 的 `listing_date` 對已下市公司是 NULL）；`pop_update_mat_views` 的動作是 `replace_hidden_view`，已爬資料保留（更新前後列數相同：估值 1,798、日 K 1,341、借券 406、法人 605、外資 274），不重建 IMMV |
| 22 | 沒有包在函式裡的巢狀 JSON 路徑 |

## 修復紀錄（2026-12-03，方案 A＋C）

- **app**（L1，重啟 uvicorn）：
  - 新增 `app/delisted_source.py`：TWSE OpenAPI `suspendListingCsvAndHtml` 與 TPEx `company/deListed`（POST、帶 `paging-size`）合併成已下市名單，只收不在現行清單的代號；同一代號先上櫃、轉上市、再下市時保留 `market_history`；兩邊都成功、而且 TPEx 沒有被截斷（`totalCount`）才快取 24 小時。
  - 新增 `/api/companies/delisted`（排除 `-DR`；任一市場筆數低於下限回 503）。
  - 日 K、估值、法人、借券、外資持股的 adapter：現行清單查不到時改查已下市名單，取樣日早於終止日才算上市，市場別依當天（`delisted_on`）。現行公司的行為不變。
  - 估值：已下市公司沒有現行實收資本額，股數改用當天的 MI_QFIIS／TPEx qfii 發行股數（同 I033）。
- **db/poc**（L3）：新增 `delisted_company_list`；`company_valuation_monthly_list`、`ohlcv_monthly_list`、`institutional_monthly_list`、`sbl_history_monthly_list`、`foreign_ownership_monthly_list` 加一段 `UNION ALL`，為已下市公司產生 2017-05 起到終止日前的列。`poc_rebuild_views` → `pop_check_definitions`（drift 只有這 6 張）→ 先建 `delisted_company_list`、再 `replace_hidden_view` 5 張 → drift 0。
- **稽核**：`pit_audit.py` K4 多兩欄：母體當時已上市（含已下市）、當天有估值的上市股。
- **測試**：`tests/source/test_delisted_source.py`（名單解析與合併、轉上市的市場別、截斷或一邊失敗不快取、5 個 adapter 的退回查詢、估值用當天股數）、`tests/endpoint` 2 個 `/api/companies/delisted` 測試；`tests/source`、`tests/endpoint` 加 autouse fixture，讓既有測試的已下市名單為空、不打網路。
- **方案 C**：README §13.5 的揭露規則（2026-12-02 已補）；財報類（MOPS、FinMind）題目仍要揭露存活者偏差。
- 實作時順手發現、不在本 issue 範圍（未開 issue，使用者 2026-12-03 對 yfinance 卡住選不處理）：
  - yfinance 對已下市股會卡 240 秒。
  - 現行上市、但以前是上櫃的公司（轉上市），歷史日期仍用現行市場別查——轉上市前的列會拿不到資料。`market_history` 已經有資料可以修，但會改變現行公司的行為，另議。

## 重爬與驗證（2026-12-03）

使用者決定：補爬 2017-05 起、一口氣跑完。腳本依序跑 `delisted_company_list`（1 次 HTTP，653 家）→ 外資 → 估值 → 法人 → 日 K → 借券，每批 50 列、批間停 10 秒。

1. **補爬結果**（124 家 2017-05 以後下市：上市 58、上櫃 66）：

   | seed | 已下市列數 | 有資料 | 沒資料的原因 |
   | --- | ---: | ---: | --- |
   | `foreign_ownership_monthly_list` | 6,255 | 6,035（96.5%） | 上市前或停止交易（found=false） |
   | `company_valuation_monthly_list` | 6,255 | 5,818（93.0%） | 437 列都是 404 `stock_id_not_listed`：當天不在 BWIBBU／peQryDate（例：6131 2018-09 停止交易、整月沒有成交） |
   | `institutional_monthly_list` | 6,255 | 4,211 有當日明細 | T86／TPEx 只列當天有法人交易的股票（例：6289 2021-07-05 不在 T86 的 13,227 列中），L0 |
   | `ohlcv_monthly_list` | 6,271 | 5,872 個月有日 K（121 家、118,681 個交易日） | 上市前、停止交易 |
   | `sbl_history_monthly_list` | 6,255 | 2,065（85 家、21,907 筆還券） | 4,150 列 404：t13sa870 只列有還券的股票，小型股多半沒有；40 列仍是 502（見下） |

2. **上游失敗與重試**：
   - Docker Desktop 從容器連 host 的轉發偶爾卡住 15 秒（`Connection timed out after 15000 ms`）：同時從 host 打 app 280 次都不慢，從容器打則每 150 秒約 3 次失敗，所以不是 app 被卡住。失敗的批整批 rollback，腳本 20 秒後重試；全程 86 次，沒有留下半套資料。
   - 借券第一輪有 5,136 列被 TWSE 回 502 凍結成 NULL（75 分鐘 10,348 次失敗請求，限流）。`retry_failed.py raw_sbl_history --apply --batch 10 --pause 5` 慢速重爬：5,786 列重新插入、0 次 502；178 列在刪除後重插時遇到 Docker 連線逾時，另以 `crawl_insert_filtered` 補回（pending 0）。剩 40 列的 raw 是 NULL、但 `sbl_history` 當初拿到的回應不同（I011 情況），`crawl_delete_rows` rollback；依 §10.5 要 `refresh_immv` 兩張表、重打全部約 6,600 次借券請求，會再觸發 TWSE 限流，為 0.6% 的列不做，記為已知限制。
   - `ohlcv_monthly_list` 已下市列的 `listing_date` 原本是 NULL，被 `crawl_insert_filtered` 的 `IS NOT NULL` 條件全部排除（pending 0）；改填補爬起點 2017-05-01（`3e373e1`）。
3. **驗收**：
   - `delisted_probe.py`：日 K、估值、法人、借券、外資 5 個 endpoint 在 6 檔樣本全部 OK（修前全部 GATE）；剩下的 GATE 是基本資料、營業項目、財務分析（MOPS 已移除，L0）與無資料的快取命中。
   - `pit_audit.py` K4：每年 5 月取樣日「已下市股當天有估值」= 母體中的已下市家數（2017-05 58／58、2020-05 37／37、2023-05 12／12）；母體已下市家數比 TWSE「之後下市」多 1–4 家，是先上櫃後轉上市的公司（`market` 取最後一段）。K1／K2／K3b／K5 仍為 0。
   - 已爬的現行公司列數在 seed 更新前後不變（估值 1,798、日 K 1,341、借券 406、法人 605、外資 274）。
4. **復發報警**：`pit_audit.py` K4 的「其中已下市」與「已下市股當天有估值」；`tests/source/test_delisted_source.py`、`tests/sql` 的兩個 seed 測試；`delisted_probe.py`（手動）。

## 已知限制

- 2017-05 以前只有現行公司（使用者決定的補爬範圍）。
- 借券 40 列（已下市股）被 TWSE 限流時的 502 凍結成 NULL，因 raw／正規化 IMMV 回應不同無法單列重爬（見上）；要補時對 `raw_sbl_history`、`sbl_history` 依序 `refresh_immv`，並分時段跑。
- 上游沒有上市日：上市日晚於 2017-05 的已下市公司，上市前的列是 found=false（外資 220 列、估值 437 列中的一部分）。
- 財報類（MOPS 月營收彙總、季報、財務分析、產品營收、基本資料）上游已移除下市公司，FinMind 對部分下市股不完整（2325 營收停在 2012）——財報類橫斷面仍有存活者偏差，依方案 C 揭露。
- 產業別、名稱只有現值（方案 B 未做）；已下市公司沒有產業別。
- 先上櫃、轉上市、再下市的公司，`delisted_company_list.market` 是最後一段（上市）；adapter 依日期用 `market_history`，但 K4 的家數會把它們算成上市。

