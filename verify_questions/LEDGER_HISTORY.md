# Ledger 歷史

> LEDGER.md 只保留最近兩輪的盤點發現；更早的依時間由新到舊附在這裡（README §6.4）。

## 前次盤點發現（2026-12-30 第 159 輪，出題，`snapshots/2026-12-30_2201.json`）

- **主題**：資料的來歷。2026-12-30 部署時混進 10 列測試用的假股價，沒有任何斷言發現。
- **I074（S1）**：測試檔單獨執行時會寫進真實的本機資料夾。資料已清除，[PR #139](https://github.com/jeffrey82221/twstock_api/pull/139) 從程式本身防止。
- **出題**：Q171，6 項斷言全部通過。把當時的 10 列混進現在的表再執行（唯讀，用 CTE），C1～C4 都會 FAIL。
- **盤點（指令 1）**：24 小時 912 次請求、0 次 5xx，沒有新的全空欄位或重複。
- **PIT 稽核（指令 9）**：exit 0。
- **待修 issue（依 §7.4）**：[I074](issues/I074-tests-write-into-real-stores.md)，等使用者同意合併與部署。
- **已知限制**：名稱、交易所、日期都仿真的假資料，Q171 抓不到。NBIS 的公司名稱上游沒有提供。
- **下一輪**：修復同步 I074；其他沒有第二來源的欄位。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-30 第 158 輪，出題，沿用 `snapshots/2026-12-30_0046.json`）

- **主題**：用另一個發布單位的數字互相核對，並檢查「數字對、標籤錯」的情況。
- **發現 I073（S1）**：Amazon 的滾動 12 個月標成會計年度，1,232 列單季與時點資料有 898 列的會計季錯。以前的斷言只看金額，所以抓不到。
- **I072（S2）**：重建衍生表的失敗保護（第 157 輪留下的限制）。
- **出題**：Q169（美股會計年度與會計季）、Q170（獨立來源互相核對），共 16 項斷言，13 項通過。Q169 C1、C2 → I073；C4 → I068（已合併、待部署，用現在的程式重算是 0 列）。
- **核對結果**：美國進口 1,616 個「月 × 貨品」，Comtrade 與普查局只有 4 個差超過 3%；1,895 家公司的登記資本額與公開資訊觀測站都在 15% 內；統一編號全部相同。
- **斷言缺口**：第一版的 Q169、Q170 用變異測試量，沒有多抓到任何錯值；依漏掉的清單補了 5 項精確規則後，`sec_financial` 與 `openfun_company_version` 的抓到率由 84%（86／102）升到 96%（98／102）。還抓不到的是登記地址、登記機關、同義科目清單與「規模可疑」旗標。`company_basic_info_list`（29／40）與 `us_trade_hs4_monthly`（30／30）沒有變化。
- **待修 issue（依 §7.4）**：
  1. I067（S1）、I066（S2）、I070（S2）、I068（S3）、I071（S3）、I065（S4）、I069（S4）：都已合併，2026-12-30 部署。
  2. [I073](issues/I073-trailing-twelve-months-labelled-annual.md)（S1，PR #135）、[I072](issues/I072-rebuild-drops-table-before-answers.md)（S2，PR #134）：等使用者同意合併與部署。
- **PIT 稽核（指令 9）**：exit 0。
- **快照**：`snapshot.py` 需要 I070 的新表，部署前無法執行；本輪沒有寫入資料庫，沿用第 157 輪的快照。
- **沒做成**：期交所法人部位的第二來源。期交所網站會擋程式，不繞過；官方 OpenAPI 只給最新一天，要逐日累積。
- **查過、不是錯**：99 家 KY 公司沒有經濟部公司登記；78 家的設立日期兩邊不同（台灣分公司或前身的日期）；18 份 10-K／10-Q 的報告期末日是申報人填錯。
- **下一輪**：修復同步 I065～I073；其他沒有第二來源的欄位。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-30 第 157 輪，出題，`snapshots/2026-12-30_0046.json`）

- **主題**：別人用這個 repo 從零建庫時，資料是不是直接就可靠。做法是真的建一次：全新容器、pg_cron 爬取，並讓約四分之一的請求回 502。
- **發現 I070（S2）**：上游失敗的列永久存成空值。原寫法 24 列中 9 列；修正後 98 次失敗、0 列空值。
- **出題**：Q164（入庫流程）、Q165（SEC）、Q166（登記、公告、新聞）、Q167（美股與貿易）、Q168（必填欄位不可為空），共 37 項斷言，35 項通過；Q166 C6、Q167 C6 FAIL → I071（S3）。
- **斷言缺口**：精確性、合理性、及時性的覆蓋見 `DATA_QUALITY_DIMENSIONS.md` 的表。在 8 張缺口最大的表上做變異測試：抓到率 67%（166／246）→ 89%（220／246），其中「值變成空的」52% → 93%，主要靠 Q168。只補維度的 Q165～Q167 在這 8 張表沒有多抓到錯值；它們抓到的是真實的 I071。還抓不到的主要是地址、登記機關等說明文字，和沒有第二來源的日期。
- **待修 issue（依 §7.4）**：
  1. I067（S1）、I066（S2）、I068（S3）、I065（S4）、I069（S4）：都已合併，2026-12-30 部署。
  2. [I070](issues/I070-upstream-failure-stored-as-null.md)（S2）、[I071](issues/I071-html-escapes-and-float-noise.md)（S3）：PR #132，等使用者同意合併與部署。
- **PIT 稽核（指令 9）**：exit 0。
- **查過、不是錯**：公告偏少的 149 個平日全部是休市日；Comtrade 4 碼貨品在 2007 年等跳動數十倍是 HS 改版；1995～2003 年 33 份 8-K 的事件日晚於申報日，是申報人填錯。
- **下一輪**：修復同步 I065～I071；重建 IMMV 時的失敗也要能自動重試；期交所法人部位找第二來源。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-29 第 156 輪，出題，`snapshots/2026-12-29_2259.json`）

- **主題**：變異測試（`mutation_test.py`）。每次把一欄約 1% 的值改錯，看有沒有斷言變成 FAIL。全程唯讀，用 CTE 取代原表。
- **結果（1,970 個測試，補題前 → 補題後）**：抓到 1,341（68%）→ 1,444（73%）。數字欄 605（82%）→ 668（91%）：差一成 79% → 84%，單位錯千倍 83% → 95%，正負號相反 84% → 93%。日期差七天 78% → 82%。變成空值 55% → 56%，很多欄位本來就可以留空。
- **出題**：Q161～Q163 共 25 項斷言，24 項通過；Q163 C5 FAIL → I069。
- **還抓不到的數字錯**：
  - 沒有第二來源：期交所法人選擇權淨部位、投信與自營商期貨淨部位（差一成、正負號）；美股最高價與成交量（差一成）；財報比率 ROA、現金流量比率等（差一成）。
  - 幾乎全是 0：`foreign_dealers_net_buy_sell`、`dividend_yfinance.stock_dividend` 等，改倍數等於沒改。
  - 識別碼與說明計數：`finnhub_news.article_id` 等，不影響決策。
- **待修 issue（依 §7.4）**：
  1. [I067](issues/I067-us-dividends-inflated-missing-or-doubled.md)（S1）：PR #126 已合併，2026-12-30 部署。
  2. [I066](issues/I066-sec-sign-errors-and-revenue-before-eliminations.md)（S2）：PR #124 已合併，2026-12-30 部署。
  3. [I068](issues/I068-sec-fiscal-quarter-off-by-days.md)（S3）：PR #128 已合併，2026-12-30 部署。
  4. [I065](issues/I065-stale-valuation-basis-after-correction.md)（S4）：PR #123 已合併，2026-12-30 部署。
  5. [I069](issues/I069-sec-agreement-heading-remnants.md)（S4）：PR #130，等使用者同意合併與部署。
- **盤點（指令 1）**：沿用第 155 輪（同一天，資料沒有變）。
- **PIT 稽核（指令 9）**：exit 0。
- **查過、不是錯**：封面股數和稀釋股數差很多的申報，都在分割、上市或合併前後；2454 利息保障倍數 2–7 萬。
- **下一輪**：修復同步 I065～I068；期交所法人部位找第二來源（官網下載檔抽樣）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-29 第 155 輪，出題，`snapshots/2026-12-29_2259.json`）

- **主題**：使用者指出斷言覆蓋不夠。維度矩陣只算「表 × 維度」，一張 38 欄的表檢查一欄就算覆蓋；這輪改看每個欄位（`column_coverage.py`）。
- **欄位覆蓋率**：53 張內容表、762 欄，有斷言的從 526 欄（69%）增加到 758 欄（99%）。剩 4 欄是說明文字、摘要或原始替代值：`company_valuation.reason`、`finnhub_news.summary`、`sec_financial.alternatives`、`us_stock_daily.available_basis`。
- **出題**：Q154～Q160 共 59 項斷言，57 項通過；Q158 C1、C2 FAIL → I068。
- **待修 issue（依 §7.4）**：
  1. [I067](issues/I067-us-dividends-inflated-missing-or-doubled.md)（S1）：PR #126 已合併，2026-12-30 部署。
  2. [I066](issues/I066-sec-sign-errors-and-revenue-before-eliminations.md)（S2）：PR #124 已合併，2026-12-30 部署。
  3. [I068](issues/I068-sec-fiscal-quarter-off-by-days.md)（S3）：修正在 PR #128，等使用者同意合併與部署。
  4. [I065](issues/I065-stale-valuation-basis-after-correction.md)（S4）：PR #123 已合併，2026-12-30 部署。
- **盤點（指令 1）**：raw 平均 usable 97.5%，沒有新的全空欄位，實體重複無變化，5xx 0 次。
- **PIT 稽核（指令 9）**：exit 0；K5 無。
- **上游原始資料的錯（不修，題卡已註明）**：期交所 2001-03-07、2007-03-12 的近月漲跌；公司登記 2108 第 6 版、5403 第 3 版、6291 第 6 版各有一席持股超過已發行股數 48 倍以上。
- **限制**：欄位覆蓋率只看斷言有沒有用到這個欄位，不代表檢查得夠嚴；準確性、精確性、及時性的表覆蓋仍低。
- **下一輪**：修復同步 I065、I066、I067；故意放入錯值，測哪些斷言抓不到。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-29 第 154 輪，出題，`snapshots/2026-12-29_1240.json`）

- **待修 issue（依 §7.4）**：
  1. [I067](issues/I067-us-dividends-inflated-missing-or-doubled.md)（S1，準確性）：美股配息多算、漏列、金額錯。修正在 PR #126，等使用者同意合併與部署。
  2. [I066](issues/I066-sec-sign-errors-and-revenue-before-eliminations.md)（S2，一致性）：PR #124 使用者已同意，CI 通過後合併，2026-12-30 部署。
  3. [I065](issues/I065-stale-valuation-basis-after-correction.md)（S4，合理性）：PR #123 已合併，2026-12-30 部署。
- **盤點（指令 1）**：raw 平均 usable 97.5%，沒有新的全空欄位，實體重複無變化，5xx 0 次。
- **PIT 稽核（指令 9）**：exit 0；K5 無。
- **出題**：Q153（美股配息）2／5，C1～C3 FAIL → I067。
- **探查後排除的誤報**：SEC 只標單季股利、HIMX 每股與每 ADS 的差別、換股後申報主體不同（JCI 2016 年以前）、2009 與 2020 年前後真的停發的公司。
- **沒查明**：LECO 四次、KMT 一次漏列的除息日；1994 年以前的節奏異常。
- **下一輪**：修復同步 I065、I066、I067；準確性的缺口仍在 OpenFun 的表。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-29 第 153 輪，出題，`snapshots/2026-12-29_0832.json`）

- **待修 issue（依 §7.4）**：
  1. [I066](issues/I066-sec-sign-errors-and-revenue-before-eliminations.md)（S2，一致性）：SEC 申報的正負號填反、營收口徑錯。修正在 PR #124，等使用者同意合併與部署。
  2. [I065](issues/I065-stale-valuation-basis-after-correction.md)（S4，合理性）：PR #123 已合併，使用者同意 2026-12-30 或之後部署。
- **盤點（指令 1）**：raw 平均 usable 97.5%，沒有新的全空欄位，實體重複無變化，5xx 0 次。
- **PIT 稽核（指令 9）**：exit 0；K5 無。
- **出題**：Q152（SEC 正負號與營收口徑、公司登記資本額）4／8，C2～C5 FAIL → I066。
- **探查後排除的誤報**：同一期有台幣和美元兩種單位、Snap-on 的金融收入、付特別股股利後獲利變虧損（HPE、ARRY）。
- **沒查明**：6968 第 19 版的設立日晚於核准日；7812、6969 的章定資本額推測是股數。
- **下一輪**：修復同步 I065、I066；準確性的缺口仍在 `us_stock_*` 與 OpenFun 的表。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-29 第 152 輪，部署後修復同步＋出題，`snapshots/2026-12-29_0146.json`）

- **待修 issue（依 §7.4）**：[I065](issues/I065-stale-valuation-basis-after-correction.md)（S4，合理性）：ETN 2013-09-07 的舊估值基礎沒有被取代，每日估值不受影響。修正在 PR #123，等使用者同意合併與部署。
- **部署**：PR #118～#121 於 2026-12-29 上線。估值和本機股價檔逐列比對 769,765 列，0 差異。
- **盤點（指令 1）**：raw 平均 usable 97.5%，沒有新的全空欄位，實體重複無變化，5xx 0 次。
- **PIT 稽核（指令 9）**：exit 0；K5 無。
- **修復同步**：Q143 5／5 → I062 closed；Q135 8／8 → I063 closed；Q150 C1、C3、C4 PASS → I064 closed，C2 剩 2 列改由 I065 追蹤。Q136、Q138、Q147、Q148 回歸全部 PASS。
- **出題**：Q151（13 個來源的時效、跨來源核對、跳動幅度、精度）8／8。
- **Q147 變慢的原因**：C1 的執行計畫會做兩層平行雜湊彙總，偶爾卡住；依暫存檔推論，沒有取得堆疊。改成只彙總一次後，同時跑 8 次都約 7 秒。C5 在有修訂列後會逐列掃全表，改成先彙總再比對。
- **下一輪**：準確性、合理性的缺口最大，都是新來源的表。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-29 第 150～151 輪，draft 整批驗證＋出題，`snapshots/2026-12-29_0056.json`）

- **待修 issue（依 §7.4）**：[I064](issues/I064-sec-scale-errors-in-valuation.md)（S2，合理性）：SEC 申報的營收 0 與一千倍單位錯誤，讓 ETN、GPC、BE、MPWR 的估值算錯或空白，修正在 PR #121。[I063](issues/I063-openfun-keeps-withdrawn-announcements.md)（S3）與 [I062](issues/I062-listed-population-keeps-delisted-company.md)（S4）的修正在 PR #120。三個都等使用者同意合併；I062、I064 還要部署。
- **盤點（指令 1）**：raw 平均 usable 97.5%，沒有新的全空欄位，實體重複無變化，5xx 0 次。第 151 輪接著跑，沿用同一份快照。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **第 150 輪**：剩下的 23 張 draft 全部正式執行並轉 passing。Q135 C5 原版 FAIL 7 → I063，改成有全文與沒有全文分開檢查。Q130 C7、Q132 C7 還沒有修訂版可比對。
- **第 151 輪**：Q149（27 張新表的主鍵、20 張 raw 表的可取得性）7／7。Q150（極端估值倍數）C1–C4 FAIL → I064；TMUS 2014、NBIS 2026、VSAT 2020 查證是真實變化。
- **下一輪**：及時性、一致性、準確性的缺口仍大，都是新來源的表還沒有這些維度的斷言。
- **待查**：Q147 C1 曾有 3 次跑超過 2 分鐘，沒有再發生。
- **部署後要重跑**：PR #118 → Q147、Q148；PR #121 → Q150、Q136、Q138、Q148；PR #120 → Q143、Q135。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-29 第 149 輪，輪替＋draft 掃描，`snapshots/2026-12-29_0034.json`）

- **待修 issue（依 §7.4）**：[I062](issues/I062-listed-population-keeps-delisted-company.md)（S4，完整性）：公司下市後仍留在 `listed_company_list`，2314 的公司登記是 NULL；建議方案 A。未結 issue 1。
- **盤點（指令 1）**：raw 平均 usable 97.5%（43 個有列的 raw 欄位；第 148 輪是 20 個、95.5%，上升主要來自新增的來源，不是舊表變好）。沒有新的全空欄位，實體重複無變化；24 小時內 API 請求 840 次、5xx 0 次。
- **PIT 稽核（指令 9）**：exit 0；K1、K2 0，K3b 0，K5 無。
- **輪替**：Q122 6／6 PASS（補 7 列，C2 可比對 13）→ passing。`material_info` 加進維度矩陣。
- **draft 唯讀掃描（其餘 24 張）**：21 張沒有 FAIL。Q123 還沒補爬。Q139 C5 缺 1 份 2026-12-28 的 8-K 沒有全文搜尋：更新 SEC 申報清單後要接著跑 `tools/sec_update.py mentions` 並補 `sec_text_update_list`。Q143 C1 → I062。
- **待查**：Q147 C1 有 3 次跑超過 2 分鐘（平常約 5 秒），執行計畫相同，之後重測都沒有再發生，原因未查明。再發生時先看是否同時有平行掃描，並記下 `pg_stat_activity`。
- **離線測試**：2,409 passed、0 failed。
- **題卡數量**：還有 23 張 draft，本輪不出新題。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-21 第 148 輪，修復同步（批次收尾），`snapshots/2026-12-21_0913.json`）

- **第 147 輪的提交**：CI run 50705340067：只有 `test-live-sql` 失敗（runner 連 TWSE／TPEx 逾時，上游）。I060、I061 修復 `4e64afd`（`app/service.py`、測試、Q102 題卡）隨本輪 push。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步**：[I060](issues/I060-finmind-dividend-component-sum-float-noise.md) 修後重跑 Q068 **4／4** → closed；[I061](issues/I061-eps-vs-consolidated-margin-sign-nci.md) 修後重跑 Q102 **5／5**（C5 可比對 169）→ closed。未結 issue 0。
- **批次總結（第 139 ～ 148 輪，使用者 2026-12-21 決定的重跑節奏例外）**：重建後還沒重新確認的 87 題 passing 全部重新確認；重跑補 906 列種子（run 檔「補 N 列」加總），另修 I057、I058 時補 99 列；開／修／關 5 個 issue（I057 S3、I058 S4、I059 S3、I060 S4、I061 S4），批次結束時未結 0。
- **Q071 題卡**：`issues` 欄補上 I059（關單時漏寫）。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-21 第 147 輪，重建缺口集中重跑收尾，`snapshots/2026-12-21_0900.json`）

- **第 146 輪的提交**：CI run 50704130528：只有 `test-live-sql` 失敗（runner 連 TWSE／TPEx 45 秒 0 bytes，上游；`verify_questions/` 以外沒有變動）。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。`dividend.stock_ex_dividend_date` 7.4% → 5.6%：新補的是只配現金的事件（除權日本來就空）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **重跑（10 題，補 137 列）**：Q051 4／4、Q052 5／5、Q053 6／6（補 7）、Q054 6／6、Q057 4／4（補 130：2022-05 起每月估值）、Q058 4／4、Q023 4／4、Q038 3／3、Q032 5／5、Q056 4／4（唯讀，保留 `crawl: []`）。
- **佇列完成**：重建後還沒重新確認的 87 題 passing **全部重新確認**（第 139 ～ 147 輪）。
- **批次收尾的全 passing 唯讀掃描**（118 題）：兩個全表斷言 FAIL，都是重建與本批補爬讓全表變大後才進來的列：
  - [I060](issues/I060-finmind-dividend-component-sum-float-noise.md)（S4 精確性 L1）：Q068 C3：FinMind 現金股利是盈餘配息＋公積配息兩個 float 相加，3045 2024-07-08 = 3.6251＋0.6749 = 4.300000000000001（I040 同類）。Q068 → failing。
  - [I061](issues/I061-eps-vs-consolidated-margin-sign-nci.md)（S4 合理性 L7）：Q102 C5：EPS 只算母公司、純益率含非控制權益。MOPS t163sb04 原頁：3105 2025Q1 合併 −63.3 百萬、母公司 +15.6 百萬；2002 2025Q4 單季合併 +886.8 百萬、母公司 −210.2 百萬。資料正確、斷言前提錯（Q050 C3 早有門檻）。Q102 → failing。
  - INCONCLUSIVE：Q065 C3（第 141 輪已記錄）、Q096 C2（歷史表與當月表沒有重疊日，可比對 0；第 143 輪已是同樣結果）。
- **LEDGER 修正**：I057 ～ I059 三列之前誤寫到「問題」表尾，本輪移回「Issues」表。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-21 第 146 輪，重建缺口集中重跑（`crawl: []` 題），`snapshots/2026-12-21_0854.json`）

- **第 145 輪的提交**：CI run 50703299359：`test-upstream` 只有 `test_institutional_contracts` 失敗（TPEx dailyTrade Cloudflare 525），新加的 yfinance 營收列契約**通過**；`test-live-sql` 1 個（`raw_institutional_net_buy_sell` 45 秒 0 bytes）。都是 runner 連上游。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **`crawl: []` 題改成自足（§10.7 第 6 條）**：剩下 21 題都是清空前出的題，寫 crawl 時假設資料已在庫。逐題讀決策與斷言 SQL，寫出從空資料庫也能跑的 crawl 區塊（seed、股票、`since`／`until`、budget）；Q022（決策本身是已爬母體的覆蓋率）、Q056（全表題，補齊要對 900 多家各打一次經濟部）保留 `crawl: []` 並寫明理由。
- **重跑（11 題，補 52 列）**：Q014 6／6（補 45：FinMind 母體 3、除息事件、yfinance 股利）、Q021 5／5、Q033 4／4、Q034 5／5、Q037 4／4、Q039 4／4、Q050 4／4、Q036 5／5（補 4）、Q044 4／4（補 3）、Q055 5／5、Q022 4／4（唯讀）。資料多已由本批其他題補進，新寫的 crawl 乾跑大多 0 列。
- **佇列**：87 題已重新確認 **77 題**；剩 10 題（Q051、Q052、Q053、Q054、Q057、Q058、Q023、Q038、Q032、Q056），crawl 區塊已寫好，下一輪跑。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-21 第 145 輪，修復同步＋重建缺口集中重跑，`snapshots/2026-12-21_0846.json`）

- **第 144 輪的提交**：CI run 50702360856：只有 `test-live-sql` 失敗（runner 連 TWSE 45 秒 0 bytes，上游）。I059 修復 `3c27fb7`（`app/yfinance_source.py`、測試）隨本輪 push。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。`dividend.stock_ex_dividend_date` 10.2% → 7.8%：新補的除息事件只有現金股利（沒有配股，除權日本來就空）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步**：[I059](issues/I059-yfinance-revenue-label-renamed.md) 修後重跑 Q071 **3／3**（C3 可比對 3）→ **closed**。
- **重跑（10 題，補 29 列）**：Q077 5／5、Q083 4／4、Q086 4／4、Q088 4／4、Q089 5／5、Q090 4／4、Q091 4／4、Q092 5／5、Q093 4／4、Q098 4／4。
- **佇列**：87 題已重新確認 **66 題**；剩 21 題，全部是 `crawl: []`（清空前出的題，假設資料已在庫），要逐題依 §10.7 第 6 條寫自足的 crawl 區塊再跑。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-21 第 144 輪，重建缺口集中重跑＋指令 4，`snapshots/2026-12-21_0835.json`）

- **第 143 輪的提交**：CI run 50701289764：`test-source` **已恢復通過**（I056 測試補 stub）；`test-live-sql`（`company_valuation`、`delisted_company_list` 45 秒 0 bytes）、`test-upstream`（`test_institutional_contracts` ReadTimeout）仍是 runner 連 TWSE／TPEx 的上游逾時。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。`institutional_net_buy_sell` 各欄非空率 99.3% → 98.1%：3 列全 NULL 是 2867、2884、2905 的 2025-11-05 停牌日（[Q082](questions/Q082-trading-halt-cross-table.md) C4 規定停牌日法人列存在但全欄 NULL）。`financial_analysis` 存貨週轉率等下降：新補金控（不適用，I009 類）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **重跑（11 題，補 26 列）**：Q011 6／6、Q019 5／5、Q046 5／5、Q047 4／4、Q048 4／4、Q062 4／4、Q066 5／5、Q074 4／4、**Q031 4／4（同輪第一次 C2 FAIL 15）**、**Q071 2／3（C3 INCONCLUSIVE）**。
  - Q031：crawl 沒有 `company_finmind_list`（清空前已在庫），依 §10.7 第 6 條補上後 4／4（dividend budget 4 → 15）。卡片不自足，不是資料缺陷。
  - **Q071 C3 INCONCLUSIVE → 找到缺陷**：yfinance 季財報 14 列營收 TTM、營業利益率全部 NULL（12-05 時可比對 3）。
- **新 issue（指令 4）**：[I059](issues/I059-yfinance-revenue-label-renamed.md)（S3，完整性，L1）：Yahoo 把台股 `quarterly_financials` 的營收列從 `Total Revenue` 改名成 `Operating Revenue`（2330、2454、2882、1101、6488 全部），值與 MOPS 單季營收完全一致；adapter 只找舊名、找不到就跳過。同類掃描：年度版 `raw_yearly_financials_yfinance` 同 endpoint（目前 0 列）；其他三個標籤與股利不受影響。
- **修復佇列**：I059 方案 A，本輪修、第 145 輪修復同步。
- **佇列**：87 題已重新確認 58 題；剩 29 題（9 題有 crawl、20 題 `crawl: []`）。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-21 第 143 輪，修復同步＋重建缺口集中重跑，`snapshots/2026-12-21_0826.json`）

- **第 142 輪的提交**：CI run 50700057214 失敗三個 job：
  - `test-source`：**本 PR 的測試缺陷**——第 138 輪新增的 `test_otc_halted_day_walks_back_to_last_listed_day` 回溯後會取資料日的發行股數（I050），沒有 stub `fo._fetch_tpex_day`，本機打得到 TPEx 所以通過，CI runner 拿到 Cloudflare 522。已補 stub 並斷言股數用回溯後的資料日（`8deeff1`）。
  - `test-upstream`（TPEx OpenAPI 525）、`test-live-sql`（TWSE 45 秒 0 bytes）：上游；`verify_questions/` 以外沒有程式改動（見第 142 輪）。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。`ohlcv_daily_current.change` 非空率 99.4% → 96.5%：7 列 NULL 全是除權息日（4735、1437、6160、2345、3701、4749、2330 12-10；I043 設計，與歷史表相同）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步**：[I058](issues/I058-first-week-cards-bound-to-moving-seed-window.md) 修後重跑 Q097 4／4、Q099 4／4、Q100 3／3、Q096 3／4（C2 INCONCLUSIVE：月中沒有月表 ↔ 當月表重疊日，同 Q065 C3）→ **closed**。
- **重跑（12 題，補 66 列）**：Q081 5／5、Q076 4／4、Q085 6／6、Q060 4／4、Q072 3／3、Q080 3／3、Q082 5／5、Q095 4／4、Q035 6／6、Q063 4／4、Q073 5／5、**Q067 6／6（同輪第一次 C2 FAIL 3）**。
  - Q067：crawl 寫死 11508 ～ 11510（出題 12-05），C2 及時性跟著今天走（12-21 應有 2026-11）；11511 在 seed 裡只是沒爬 → 依 §10.7 第 6 條改成 `since` 滾動（`ym >= 11508`、`report_month >= 2026-08-01`），決策 SQL 仍只用 2026-08 ～ 10。卡片問題，不是資料缺陷。
- **佇列**：87 題已重新確認 47 題；剩 40 題（約 15 題有待補列、25 題乾跑 0 列，其中約 20 題 `crawl: []` 要先改成自足）。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-21 第 142 輪，重建缺口集中重跑＋指令 4，`snapshots/2026-12-21_0815.json`）

- **佇列更正**：第 139 ～ 141 輪寫的「81 題」是第 139 輪重跑之後才算的；本批開始時 §10.7 第 9 條的佇列是 **87 題**（58 題有待補列＋29 題乾跑 0 列，其中 22 題 `crawl: []`）。到本輪前已重新確認 23 題。
- **第 141 輪的提交**：CI run 50698958635 `test-live-sql` 失敗，與第 140 輪（50697312152，重跑 3 次都失敗）相同：`raw_institutional_net_buy_sell`、`raw_ohlcv_current_day`（另 `company_valuation`）`Operation timed out after 45001 milliseconds with 0 bytes received`。證據：最後一次綠燈 `e1ab558`（23:44Z）到紅燈 `c81ce96`、`9f9bb3c` 之間，`verify_questions/` 以外**沒有任何檔案改動**；本機打 TWSE T86、BWIBBU_d 都 200、0.1 ～ 0.3 秒。判定為 GitHub runner 連 TWSE 的上游問題，之後再重跑。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。`dividend.stock_ex_dividend_date` 非空率 25% → 10.2%：新補的除息事件多為只有現金股利（沒有配股，除權日本來就空）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **重跑（10 題，補 113 列）**：Q070 4／4（補 16，budget 12 → 16）、Q012 5／5（補 15）、Q017 5／5（補 15，budget 1 → 2）、Q087 4／4（補 15）、Q043 4／4、Q061 4／4（補 13，budget 12 → 13）、Q084 6／6（補 10）；**Q097 2／4（C2、C3 FAIL）**、**Q099 3／4（C4 FAIL）**、**Q100 1／3（C2、C3 FAIL）**。
- **新 issue（指令 4）**：[I058](issues/I058-first-week-cards-bound-to-moving-seed-window.md)（S4，完整性，L7）：12 月第一週的當月日 K 題目把出題當週的 seed 窗口寫成永久條件（11-30 在當月表；`ohlcv_current_day_list` 現在從 12-01 起，重建前的列已清空、補不回來）；Q097 C2 把沒爬的日子當成前一交易日（2886 12-04 的漲跌 −0.55 = 47.45 − 12-03 收盤 48.0，正確）；Q099、Q100 沒爬 11 月月表。同類掃描：Q096 C3 同型。
- **修復佇列**：I058 方案 A，本輪修、第 143 輪修復同步（含 Q096）。
- **佇列**：87 題已重新確認 30 題（另 Q097、Q099、Q100 等 I058）；剩 54 題。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-21 第 141 輪，重建缺口集中重跑，`snapshots/2026-12-21_0805.json`）

- **第 140 輪的提交**：CI run 50697312152 `test-live-sql` 兩次失敗：`raw_institutional_net_buy_sell`、`company_valuation`（第一次另有 `raw_ohlcv_current_day`、`institutional_net_buy_sell`）都是 `Operation timed out after 45001 milliseconds with 0 bytes received`（GitHub runner 連 TWSE 沒有回應）；同時從本機打 TWSE T86、BWIBBU_d 都 200、0.1 ～ 0.3 秒。本輪提交的改動只有題目卡與紀錄，判定為上游暫時性，第三次重跑。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。`company_valuation.per`、`eps_ttm` 非空率 97.3% → 95.7%：新補的 1101 2025-12 ～ 2026-11 PER 為 NULL——台泥 2025Q3 EPS −1.35、2025Q4 −0.32（MOPS），近四季虧損時 TWSE BWIBBU 不公布本益比（2026-12-04 回到 70.57，與 TWSE 官網一致）；2867 同理。L0，不開 issue。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **重跑（8 題，補 158 列）**：Q013 5／5（補 24，budget 18 → 21）、Q068 4／4（補 34，兩個 seed 加 budget）、Q045 5／5、Q042 4／4、Q078 3／3（補 21）、Q094 4／4（補 18）、**Q065 5／6（C3 INCONCLUSIVE）**、**Q020 5／5（同輪第一次 C1 FAIL 12）**。
  - Q065 C3（月表 ↔ 當月表重疊日量價相同）可比對 0：`ohlcv_current_day_list` 在 12-21 從 12-01 起，與只到 11 月的月表沒有重疊日（I021 設計），重建前的重疊列已清空；月初第一週重跑才可比對。不是 FAIL。
  - Q020：crawl 的 `company_finmind_list` 只補 2454（清空前 6488、3045 已在庫），FinMind 沒有那兩檔的除息事件 → 依 §10.7 第 6 條改成三檔自足，補齊後 5／5。是卡片不自足，不是資料缺陷。
- **佇列**：81 題已重新確認 25 題；剩 56 題。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-21 第 140 輪，修復同步＋重建缺口集中重跑，`snapshots/2026-12-21_0750.json`）

- **第 139 輪的提交**：CI run 50696394577 **通過**。I057 修復 `852eb10`（只改題目卡）隨本輪 push。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。非空率下降兩處都查證為設計：`foreign_ownership.china_investment_limit_ratio_pct` 等 83.3% → 76.7%（第 139 輪補了上櫃 5483、3105、3264；TPEx qfii 沒有陸資上限與異動日，`app/main.py` 與 db/poc/README 已寫明，L0）；`mops_quarterly_financials` 營收 NULL 全是金控 2882、2886、2891（金融業不在 t163sb06，db/poc/README I009 已寫明）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步**：[I057](issues/I057-current-month-sample-joins-monthly-ohlcv-only.md) 修後重跑 Q024 5／5、Q049 4／4、Q018 4／4、Q028 4／4 → **closed**。
- **重跑（7 題，補 210 列）**：Q025 5／5（補 52，budget 39 → 43）、Q064 5／5（補 47，39 → 42）、Q027 6／6（補 39，36 → 39）、Q075 3／3（補 36）、Q079 3／3（補 36）、Q040 4／4、Q059 4／4（缺口已由前面的題目補齊）。
- **佇列**：§10.7 第 9 條 81 題，已重新確認 17 題（第 139 輪 6 題含 Q024、Q049 修後、本輪 11 題，含 Q018、Q028）；剩 64 題（41 題有待補列、23 題乾跑 0 列要先把 crawl 改成自足）。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-21 第 139 輪，重建缺口集中重跑＋指令 4，`snapshots/2026-12-21_0738.json`）

- **節奏例外（使用者 2026-12-21 決定）**：本批（第 139 輪起）集中重跑「重建後還沒重新確認」的 passing 題目，**取代 README §10.7 第 8、9 條每 3 輪一題的節奏**；依缺口大小排序，每輪多題，補爬時 budget 不夠就改卡片並記在歷次結果。
- **佇列重新盤點**：第 137 輪的「59 題有待補列」**低估了**。§10.7 第 9 條的佇列（passing 且最後一次執行早於 2026-12-20 清空日）是 **81 題**：58 題 crawl 乾跑有待補列（1,204 列），另 23 題 crawl 乾跑 0 列——其中 22 題是 `crawl: []`（清空前出的題，假設資料已在庫），乾跑看不到缺口。唯讀跑全部 passing 題的斷言，約 70 題目前有 FAIL，絕大多數是重建缺口；這些題重跑時依 §10.7 第 6 條把 crawl 區塊改成自足。
- **第 138 輪的提交**：CI run 50672601419 **通過**（第一次 `test-live-sql` 因產業價值鏈 180 秒內未載入失敗，重跑通過；上游暫時性）。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。`mops_quarterly_financials` 營收與各項利益率非空率 84.3% → 67.5%：Q010 補了 38 列金控季報，金控的綜合損益表沒有「營業收入」（觀察，下一輪查證是否為設計）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **重跑（6 題，補 346 列）**：Q026 6／6（補 78）、Q016 6／6（補 30）、Q015 6／6（補 26）、Q030 5／5（補 62）；**Q024 4／5（C1 FAIL 3）**、**Q049 3／4（C4 FAIL 5）**。budget 不夠的改卡片：Q026 兩個 seed 36 → 39、Q024 估值 36 → 39、Q049 兩個 seed 10 → 39／36。
- **新 issue（指令 4）**：[I057](issues/I057-current-month-sample-joins-monthly-ohlcv-only.md)（S3，完整性，L7）：當月取樣日（2026-12-05）只 JOIN `ohlcv_daily`；I021 起當月日 K 在 `ohlcv_daily_current`，只有 Q011 改成 UNION。同類掃描 24 題讀 `ohlcv_daily` 的卡片：另有 Q018 C1 FAIL 4、Q028 C1 FAIL 3。
- **修復佇列**：I057 方案 A（沿用 I021 使用者決定的 UNION 約定），本輪修、第 140 輪修復同步。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-21 第 138 輪輪替＋指令 2＋7，`snapshots/2026-12-21_0348.json`）

- **第 137 輪的提交**：CI run 50671260844 **通過**（第一次 `test-live-sql` 因 TPEx 下市清單 Cloudflare 520 失敗，重跑通過；上游暫時性）。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步**：沒有 deployed 的 fixes（I055 已在第 137 輪 closed）。
- **輪替**：Q010 重建後重跑 **7／7**，補 319 列重建缺口（11 秒，日檔快取命中）。
- **出題（指令 2）**：Q010 補爬後 `retry_failed.py` 乾跑看到 2 列上櫃估值 404 → [Q121](questions/Q121-valuation-halted-day-cross-market.md)（上市 ↔ 上櫃停牌日估值一致性，全表 2 條）。第一次執行 **C1 FAIL 2**。
- **新 issue（指令 4）**：[I056](issues/I056-otc-halted-day-valuation-not-backtracked.md)（S3，完整性，L1）：TPEx peQryDate 不列停止買賣的股票，endpoint 回 404 不回溯；上市停牌日會回溯。同類掃描：上市 0 列，其他上櫃 adapter 不受影響。
- **重建缺口（第 137 輪掃描）**：116 題 passing 裡 59 題窗口內還有待補列（本輪 Q010 補掉 319 列）。
- **修復**：I056 同輪修好（`7663cf4`）、同輪修復同步 Q121 2／2 → closed；本批開的 7 個 issue 全部 closed、0 open。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建；重建後重跑節奏（每 3 輪 1 題）是否加快。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。

## 前次盤點發現（2026-12-21 第 137 輪修復同步＋重建缺口，`snapshots/2026-12-21_0339.json`）

- **第 136 輪與修復的提交**：第 136 輪 CI run 50670257751 通過；I055 修復 `1892475`、`eab4b7d`，CI run 50670552066 通過。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步**：I055 deployed → Q120 **4／4** → closed。
- **Q041**（I055 回歸＋補重建缺口）：budget 10 → 15，補 15 列後 **4／4**，PER／PBR／殖利率 15／15 = TWSE。
- **同類掃描（budget 不足以補重建缺口）**：所有 passing 卡片乾跑，**116 題裡 59 題窗口內還有待補列**（各 seed 合計 1,580 列，含重疊）。這是 README §10.7 第 8、9 條的重建後重新排隊（使用者決定每 3 輪重跑一題），不開 issue；代表「passing」裡約一半還沒在重建後的資料上驗證過。
- **issue**：全部 55 個 closed、0 open。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建；重建後重跑節奏（每 3 輪 1 題）是否加快，見上面的 59 題。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 138 輪輪替重跑下一題清空前的 passing；收尾（PR 標題、結果與 Review 重點）。

## 前次盤點發現（2026-12-21 第 136 輪修復同步＋指令 2＋7，`snapshots/2026-12-21_0329.json`）

- **第 135 輪與修復的提交**：第 135 輪 CI run 50668763526 通過；I054 修復 `3c3e677`、`9561f55`，CI run 50669261360 通過。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步**：I054 deployed → Q119 **4／4** → closed。
- **出題（指令 2）**：[Q120](questions/Q120-otc-valuation-report-period.md)（上櫃估值財報基準季，全表 4 條＋TPEx golden）。第一次執行 **C1 FAIL 57、C3 FAIL 3**。
- **新 issue（指令 4）**：[I055](issues/I055-otc-valuation-drops-tpex-report-period.md)（S3，完整性，L1）：TPEx peQryDate 2025-01-02 起多了第 8 欄「財報年/季」，adapter 固定 None。同類掃描：其他 TPEx adapter 與第 136 輪的 STOCK_DAY_ALL、TPEx 月營收比對都相符。
- **全表探查（未成題）**：5314 殖利率 154.99% 是 TPEx 公布值（L0）；`ohlcv_daily_current` 12-18 = TWSE STOCK_DAY_ALL；6488 月營收 = TPEx OpenAPI。
- **重建後缺口**：上櫃 4 檔 2025-01 起估值取樣月、Q041 的 2454 等月份還沒補（Q041 C1、C2 是缺列，不是錯值）。
- **修復佇列**：I055（S3），方案 A 建議。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：I055 修復同步重跑 Q120；Q041 補重建後缺口。

## 前次盤點發現（2026-12-21 第 135 輪輪替＋指令 2＋7，`snapshots/2026-12-21_0317.json`）

- **第 134 輪的提交**：CI run 50667560769 **通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%；24 小時 5xx 136 次（都在 2026-12-20 11 時，已重打成功）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步**：沒有 deployed 的 fixes。
- **輪替**：Q009 重建後重跑；卡片 budget 6 補不完重建後缺的 18 個取樣月（C3 第一次 FAIL 12），budget 改 18 補齊後 **6／6**。
- **出題（指令 2）**：[Q119](questions/Q119-raw-derived-consistency-availability.md)（全庫 4 條）：API 網址最後一次不是 5xx、十二組 raw ↔ 正規化表一致、TAIFEX ↔ 證交所交易日雙向一致。第一次執行 **C2 FAIL 2**，其他 PASS。
- **新 issue（指令 4）**：[I054](issues/I054-raw-derived-diverge-on-transient-5xx.md)（S3，一致性，L3＋工具）：正規化 IMMV 把 raw 的 poc view 展開，插入時各自打 API；2317、6488 2023-03-31 季報 raw 拿到 502、正規化表拿到 200。`retry_failed.py` 只看 raw，反方向永遠找不到。同類掃描：全庫只有這 2 列。
- **全表探查（未成題）**：`ohlcv_daily` 2325 2018-04-09 成交金額 ÷ 量低於最低價，TWSE STOCK_DAY 原始值相同（L0，上游如此）；`monthly_revenue_twse` 與 TWSE OpenAPI 一致。
- **修復佇列**：I054（S3），方案 A 建議。
- **提案（之後再議）**：I052 方案 B（最後結算價）、I054 方案 B（正規化表改從 raw 的 pop 表取，一次插入只打一次 API）。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：指令 5 修 I054；第 136 輪修復同步重跑 Q119。

## 前次盤點發現（2026-12-21 第 134 輪修復同步，`snapshots/2026-12-21_0307.json`）

- **第 133 輪與修復的提交**：`9f59bea`（第 133 輪，CI run 50666149216）CI 通過；修復 `54d4315`、fixes `797e3c5`，CI run 50666829770 **8／8 通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%；24 小時 5xx 136 次（都在 2026-12-20 11 時，第 120 輪 TWSE 428）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：I052、I053 deployed → Q118 **8／8** → 兩個都 closed。
- **issue**：全部 53 個 closed、0 open。
- **全表探查（為下一輪出題）**：`market_valuation_summary` 116 列沒有份數回退；`company_basic_info_list` 1,995 家各欄完整、上市日不早於設立日；`sbl_history` 5,913 列借券天數 = 完成日 − 交易日 + 1、完成收盤價 = 日 K 收盤；`ohlcv_daily` 2,989 列 OHLC 次序、成交金額 ÷ 量落在高低之間（2325 2018-04-09 一列 VWAP 稍高，待查）；`monthly_revenue_twse` 2026/11 與 TWSE OpenAPI t187ap05_L 7 家完全相符。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 135 輪輪替重跑 Q009；再出新題補其他表的空格（跨來源、golden）。

## 前次盤點發現（2026-12-21 第 133 輪指令 2＋7，`snapshots/2026-12-21_0253.json`）

- **第 132 輪的提交**：`3bd475c`，CI run 50665158409 **8／8 通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%；24 小時 5xx 136 次（都在 2026-12-20 11 時，第 120 輪 TWSE 428，今天 11 時後離開窗口）。另外看到 `raw_mops_quarterly_financials` 2 列 NULL（12-19 兩次 502 被凍結），之後用 `retry_failed.py` 補。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **出題（指令 2）**：可跑的 draft 0 題 → 出 [Q118](questions/Q118-taifex-whole-table-quality.md)：`taifex_derivatives_daily` 全表 8 條斷言，補維度矩陣的唯一性、及時性、精確性、合理性四個空格。
- **挑題**：Q118 第一次執行，**C4 FAIL 217、C6 FAIL 2、C8 FAIL 8**；C1、C2、C3、C5、C7 全表 PASS。
- **新 issue（指令 4）**：[I052](issues/I052-taifex-settlement-price-zero.md)（S2，有效性，L1）：TAIFEX 在最後結算日把到期契約的結算價寫 0，adapter 存成價格（217 天，決策把 12-16 判成「尾盤價差異常」）；[I053](issues/I053-taifex-day-list-skips-saturday-sessions.md)（S3，完整性，L3）：day_list 只產生平日，漏 85 個週六交易日。同類掃描：`ohlcv_current_day_list` 同寫法但只產生當月（目前不受影響）。
- **修復佇列（給修復 agent，§7.4）**：I052（S2）、I053（S3），都有建議方案；README §7.4「資料要盡量真實」適用。
- **提案（之後再議，不是本批）**：I052 方案 B，最後結算日填 TAIFEX 最後結算價（新增資料集）。
- **使用者決定（未處理）**：pg_cron 排程使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：指令 5 修 I052、I053，第 134 輪修復同步重跑 Q118。

## 前次盤點發現（2026-12-21 第 132 輪，修復同步，`snapshots/2026-12-21_0243.json`）

- **第 131 輪與修復的提交**：第 131 輪 CI run 50663516077 8／8；修復 `f1a0175`（程式）＋`60c6d35`（fixes 檔）CI run 50664557102 **8／8**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%；24 小時 5xx 136 次（`/api/market-valuation-summary`）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：[I050](issues/I050-company-valuation-shares-par-value-convention.md)、[I051](issues/I051-basic-info-html-character-references.md) deployed → 跑 found_by：[Q113](questions/Q113-valuation-shares-non10-par.md) **7／7**（新增 C6 全表估計股數 = 外資持股表發行股數 114 列、C7 股數起點後沒有退回 ÷ 10，復發防線）、[Q115](questions/Q115-otc-valuation-shares-non10-par.md) **4／4**、[Q114](questions/Q114-basic-info-names-vs-gcis.md) **5／5** → **I050（S1）、I051（S3）closed**。決策改變：2327 改判大型權值股；5904、5314、6548、8932 改判中型股以上。
- **修復時的副作用（已量）**：股數改用當天發行股數後，面額 10 元的 6488（增資前 36 列 −10% ～ −17%）、2882（12 列 −9.5%，實收資本額含特別股）、1101、2317 的歷史市值也變了；讀 `estimated_shares`／`market_cap` 的其他題（Q006、Q023、Q038）全過。
- **出題（指令 2）**：可跑的 draft 0 題 → 下一輪起出新題（使用者指定：補維度矩陣的空格、跨來源、golden、全表斷言）。
- **清空前的 passing 重跑**：第 129 輪起被使用者指定的題與修復同步佔用，Q009 順延。
- **修復佇列（給修復 agent，§7.4）**：沒有。
- **使用者決定（未處理）**：pg_cron 排程（FinMind 股利重抓、TAIFEX 每日）使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 133 輪出新題（指令 2）並執行。

## 前次盤點發現（2026-12-21 第 131 輪指令 7，`snapshots/2026-12-21_0228.json`）

- **第 130 輪的提交**：CI run 50662968989 **8／8 通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%；24 小時 5xx 136 次（`/api/market-valuation-summary`）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：使用者指定 [Q114](questions/Q114-basic-info-names-vs-gcis.md)，補爬 0，**C1 FAIL 1、C2 FAIL 43**：3714 董事長「某&#21452;某」vs 經濟部商工登記「某双某」；全表 43 家的董事長、總經理、全名、地址含 HTML 數字字元參照；C3（全表 1,995 家統一編號檢查碼）、C4、C5 PASS。
- **新 issue（指令 4）**：[I051](issues/I051-basic-info-html-character-references.md)（S3，有效性，L1）：`load_basic_table` 沒有解碼。同類掃描 `pop` 全部 180 個文字／JSON 欄位：只有 `company_basic_info_list` 與它的 raw。方案 A 建議：adapter 解碼、重爬 43 家。
- **另外看到（L0，不開 issue）**：櫃買中心 `mopsfin_t187ap03_O` 的 `Address` 903 家全是英文（上市是中文）；寫進 Q114 已知限制。
- **出題（指令 2）**：可跑的 draft 0 題；I050、I051 修完、關單後出題（使用者指定的順序）。
- **修復佇列（給修復 agent，§7.4）**：I050（S1，準確性）、I051（S3，有效性）。README §7.4「資料要盡量真實」適用。
- **使用者決定（未處理）**：pg_cron 排程（FinMind 股利重抓、TAIFEX 每日）使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：指令 5 修 I050、I051（部署、重爬），第 132 輪修復同步重跑 Q113、Q115、Q114。

## 前次盤點發現（2026-12-21 第 130 輪指令 7，`snapshots/2026-12-21_0224.json`）

- **第 129 輪的提交**：`dca6479`，CI run 50662504042 **8／8 通過**；新 PR #89。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%；24 小時 5xx 136 次（`/api/market-valuation-summary`）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：使用者指定 [Q115](questions/Q115-otc-valuation-shares-non10-par.md)（Q113 的上櫃版），補爬 4 列，**C1、C2 各 FAIL 4**：5904、5314、6548、8932 股數是 GCIS 已發行股數的 1/10、1/20、1/25、1/4，真實市值 217 ～ 743 億都判成「小型股」。
- **issue（指令 4）**：同一個根因，併入 [I050](issues/I050-company-valuation-shares-par-value-convention.md)（found_by 加 Q115）。
- **出題（指令 2）**：可跑的 draft 1 題（Q114），使用者指定先跑完再出題。
- **修復佇列（給修復 agent，§7.4）**：I050（S1，準確性）。
- **使用者決定（未處理）**：pg_cron 排程（FinMind 股利重抓、TAIFEX 每日）使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 131 輪 Q114（基本資料 HTML 字元參照）。

## 前次盤點發現（2026-12-21 第 129 輪指令 7，`snapshots/2026-12-21_0218.json`）

- **分支**：PR #87 已合併（`de7d910`）；本輪起在新分支 `enhance/dq-20261221-r129`、新 PR。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.5%；24 小時 5xx 136 次（都是 `/api/market-valuation-summary`，第 120 輪 TWSE 428 仍在窗口）。
- **PIT 稽核（指令 9）**：exit 0；K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：使用者 review PR #87（第 120 ～ 128 輪多半在重確認 passing，覆蓋與未結負擔的圖是平的）後指定：第 129 ～ 131 輪先跑已知會 FAIL 的 draft。本輪 [Q113](questions/Q113-valuation-shares-non10-par.md)（3 的倍數，Q009 順延），補爬 4 列，**C1、C2、C3 各 FAIL 4**：面額不是 10 元的 4 檔股數是 MI_QFIIS 的 1/4 ～ 1/10，2327 國巨* 市值 1,981 億 vs 7,922 億（應為大型權值股）。
- **新 issue（指令 4）**：[I050](issues/I050-company-valuation-shares-par-value-convention.md)（S1，準確性，L1）：單股估值用現行實收資本額 ÷ 10；同類掃描另查出歷史列的 look-ahead（6488 36 列多 10.5% ～ 21.1%、2317 24 列多 1.3% ～ 1.5%）。方案 A 建議：改用當天的發行股數（與 I033、I034 同一個函式）。
- **出題（指令 2）**：可跑的 draft 2 題（Q114、Q115），使用者指定先跑完再出題。
- **修復佇列（給修復 agent，§7.4）**：I050（S1，準確性）。README §7.4「資料要盡量真實」適用，不是使用者決定。
- **使用者決定（未處理）**：pg_cron 排程（FinMind 股利重抓、TAIFEX 每日）使用者決定先不建。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 130 輪 Q115（I050 的上櫃版）。

## 前次盤點發現（2026-12-20 第 128 輪指令 7，`snapshots/2026-12-20_2356.json`）

- **第 127 輪的提交**：`f08c2e9`，CI run 50646654382 **8／8 通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.4%；24 小時 5xx 138 次（第 120 輪 TWSE 428 仍在窗口）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：使用者指定 [Q117](questions/Q117-taifex-history-golden-dates.md)，補爬 5 列，**7／7 PASS**：1998 ～ 2026 七個關鍵交易日的台指期行情、盤後量、P/C 比、外資未平倉都對得上 TAIFEX 網頁；optDataDown 與 pcRatioDown 全表（727 個交易日）一致；TXO 上市前選擇權欄位全空、法人欄位只在三年窗口內。三次大跌日只有 2020-03-19 賣權堆高（138%），2008-10-08、2015-08-24 的 P/C 比 37%、50%。
- **出題（指令 2）**：可跑的 draft 3 題（Q113、Q114、Q115），不出題。
- **TAIFEX 全歷史回補（完成）**：2026-12-20 23:57 ～ 12-21 00:24 持有 `verify` 鎖，1998-07-21 ～ 2023-12-19 共 6,626 個平日、306 個月，由近到遠、10 列一批，約 25 分鐘（約 3.4 列／秒）。第一次跑到 240 列時碰到 `Connection timed out after 15011 ms`：API 日誌沒有收到那個請求（停在 2023-01-19），是 Docker 容器到主機的連線偶發卡住，不是 API 慢；該批 rollback、沒有半套資料。回補腳本加上失敗重試後續跑，共重試 14 次（12 次連線 15 秒、2 次讀取 45 秒），都在第一次重試成功。結果：`taifex_derivatives_daily` **7,414 列（1998-07-21 ～ 2026-12-18 全部平日，0 列待補）**，6,967 個交易日有資料、447 個平日國定假日 NULL、6,129 天有 TXO（2001-12-24 起）、726 天有三大法人；`raw_taifex_derivatives` 11 MB。
- **修復佇列（給修復 agent，§7.4）**：沒有。
- **使用者決定（未處理）**：FinMind 股利歷史重抓的 pg_cron 排程（SETUP (9)）；**TAIFEX 每日排程**（同 SETUP (9)）：三大法人只留三年，沒有排程時每天掉出一天，要手動補爬才不會缺。
- **回補後重跑 Q116、Q117（唯讀）**：Q116 7／7。Q117 C4（全表 optDataDown 對 pcRatioDown）從 727 天變 6,129 天後 **FAIL 16**：都是結算日，TAIFEX 公布的未平倉含當天結算的契約（2009 ～ 2011 的 12 個雙月月選結算日、2013 年 4 個 W5 週選結算日），其餘 916 個結算日不含（adapter 的規則）；兩種都不符的 0 天。**L7（來源現實）**，不開 issue：C4 列出這 16 天、要等於含結算的值，重跑 7／7；`db/poc/README.md` 補例外說明。`txo_pcr_oi`（本服務算的 P/C 比）在這 16 天與公布值不同，公布值 `txo_pc_oi_ratio_pct` 不受影響。
- **觀察（不開 issue）**：資料庫容器呼叫主機 API 的連線偶爾 15 秒連不上（本批 TAIFEX 補爬 2 次、每次在新月份的第一列）；`custom.http_get_content` 失敗時整批 INSERT rollback，不會留下錯值。若要排程化，排程端要能重試。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 129 輪重跑 Q009（3 的倍數）；之後 draft Q113、Q114、Q115。

## 前次盤點發現（2026-12-20 第 127 輪指令 7，`snapshots/2026-12-20_2352.json`）

- **第 126 輪的提交**：`07cf5dd`，CI run 50578329295 **8／8 通過**。
- **合併 main（PR #88 TAIFEX）**：`85cd37e`（merge commit，沒有衝突），CI run 50644905799 第一次 7／8（`test-live-sql` `poc.raw_institutional_net_buy_sell` 45 秒逾時，上游），rerun **8／8**。
- **部署（持有 `fix` 鎖 23:40:36 ～ 23:43:12）**：從主目錄重啟 uvicorn（5002），`/api/market-derivatives-summary?date=2024-12-02` 回 P/C 未平倉比 106.64、TX 收盤 22,827。只對 3 個 TAIFEX 物件 `CREATE OR REPLACE VIEW poc.*` 與 `update_mat_views(names=[...])`，沒有跑 `create_views()`、沒有 DROP。`taifex_derivatives_daily` 第一次建不起來 → **[I049](issues/I049-pop-inline-breaks-on-comment-schema-ref.md)**（S1，L4）：SQL 註解寫了 `pop.raw_taifex_derivatives`，pop 內嵌上游子查詢時被貼進註解。修法只有一個（註解拿掉 schema）＋新測試 `tests/sql/test_poc_comment_upstream_refs.py`，`a2ac2fb`，CI run 50645548746 **8／8**。部署後 `pop_definition_drift` 73 ok；hidden 28、poc 73、pop 73（= SETUP v0.0.12）；PIT exit 0、K5 無。
- **TAIFEX 補爬（持有 `verify` 鎖 23:43:49 ～ 23:52:27）**：三大法人窗口 2023-12-20 ～ 2026-12-18（TAIFEX 只留三年，每天掉出一天）**783 個平日全部進 pop**，由舊到新、一個月一批；第一批 21 列在 2024-05 碰到一次 `Connection timed out after 15012 ms`（該月交易 rollback），改 10 列一批續爬，沒有再失敗。共約 5.3 分鐘（冷快取一個月約 8 ～ 10 秒）。722 個交易日有資料、57 個平日國定假日為 NULL（設計），窗口內 `institutional_status` 全部 `ok`。
- **盤點（指令 1）**：raw 平均 usable 95.0% → 95.4%（`raw_taifex_derivatives` 783 列、722 有值）；24 小時 5xx 138 次（第 120 輪 TWSE 428 仍在窗口）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無（`taifex_derivatives_daily` 已在 `PIT_REGISTRY`）。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：使用者指定 [Q116](questions/Q116-taifex-txo-pcr-oi-dec2024.md)（新表第一次驗證），補爬 0（窗口補爬已涵蓋），**7／7 PASS**：2024-12 22 個交易日都在、optDataDown 加總與 pcRatioDown 公布值每天一致、三天對 TAIFEX 網頁、外資台指期未平倉對網頁。
- **出題（指令 2）**：可跑的 draft 4 題（Q113、Q114、Q115、Q117），不出題。
- **修復佇列（給修復 agent，§7.4）**：沒有（I049 已修）。
- **使用者決定（未處理）**：FinMind 股利歷史重抓的 pg_cron 排程（SETUP (9)）；**TAIFEX 每日排程**（同 SETUP (9)，三大法人窗口每天掉出一天，沒有排程要靠手動補爬）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 128 輪 Q117（使用者指定）；之後全歷史回補（1998-07 ～ 2023-12）。

## 前次盤點發現（2026-12-20 第 126 輪指令 7，`snapshots/2026-12-20_1154.json`）

- **第 125 輪的提交**：`41b794e`，CI run 50577774967 **8／8 通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.0%；`mops_quarterly_financials` +12（第 125 輪 Q112）。24 小時 5xx 138 次（第 120 輪 TWSE 428 仍在窗口）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：第 126 輪是 3 的倍數 → 重建前的 passing 裡 ID 最小、還沒重跑的 [Q008](questions/Q008-product-revenue-concentration.md)。第一次 `product_revenue` 這五檔 0 列：重建後 `product_revenue_filer_scope_list`（申報清單的上游）是空的，卡片沒寫這個 seed（重建前已有列）→ C3 INCONCLUSIVE，其餘是空集合上的 PASS。**卡片設計（L7）**：補上 `product_revenue_filer_scope_list {ym: 11508～11510, market: sii}` 後 **6／6 PASS**，C3 可比對 15，決策數字同重建前（1519 變壓器 78.27% 集中）。
- **重建後重跑的提醒**：重建前的卡片可能依賴「當時已有列」的上游 seed；空集合上的 PASS 要看 `product_revenue` 等下游有沒有列，不能只看斷言結果。
- **出題（指令 2）**：可跑的 draft 2 題（Q113、Q114）→ 出 [Q115](questions/Q115-otc-valuation-shares-non10-par.md)（Q113 的上櫃版）：櫃買中心 `mopsfin_t187ap03_O` 17 家面額不是 10 元；出題時 API 的估計股數是 GCIS 已發行股數（= 櫃買中心 `IssueShares`）的 1/10（5904 寶雅*）、1/20（5314 世紀*）、1/25（6548 長科*）、1/4（8932 智通*），四檔真實市值都超過 100 億，API 都判成小型股。第 125 輪沒有補 draft（我把它延到本輪，違反指令 2 一輪），本輪補上。
- **修復佇列（給修復 agent，§7.4）**：沒有（Q113、Q114、Q115 是 draft，正式執行後開 issue：Q113＋Q115 同一個根因 `app/valuation_source.py` 面額 10 元慣例；Q114 是 HTML 字元參照沒解碼）。
- **使用者決定（未處理）**：FinMind 股利歷史重抓的 pg_cron 排程（SETUP (9)）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：本批（第 120–126 輪）到此結束。下一批第 127 輪最舊的 draft Q113；第 129 輪重跑 Q009（3 的倍數）。

## 前次盤點發現（2026-12-20 第 125 輪指令 7，`snapshots/2026-12-20_1149.json`）

- **第 124 輪的提交**：`d36a2cb`，CI run 50577414893 **8／8 通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 95.0%（同第 124 輪）；`mops_quarterly_financials` +6（第 124 輪 Q111）。24 小時 5xx 138 次（第 120 輪 TWSE 428 仍在窗口）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：最舊的 draft [Q112](questions/Q112-otc-quarterly-margins-vs-t187ap06o.md)（第 121 輪出題），補爬 12 列。第一次 C1 FAIL 1：8299 群聯毛利率 61.989 vs golden 62.180，櫃買中心綜合損益表的「營業毛利」未扣未實現銷貨利益 368,383 千元，MOPS 營益分析用「營業毛利淨額」（61.991）→ **卡片設計（L7）**，更正 golden 與口徑說明後 **5／5 PASS**。1240 的生物資產利益兩邊口徑相同。1240、5483、6488、8299 業外撐盈餘；8299 三季 EPS 加總 325.49 等於櫃買中心前三季基本每股盈餘。
- **出題（指令 2）**：可跑的 draft 2 題（Q113、Q114）；本輪不出題的理由：第 126 輪是本批最後一輪（重跑 Q008），Q113、Q114 留給下一批正式執行（兩題試跑都已確定會 FAIL、要開 issue）。
- **修復佇列（給修復 agent，§7.4）**：沒有（Q113、Q114 還是 draft，正式執行後才開 issue）。
- **使用者決定（未處理）**：FinMind 股利歷史重抓的 pg_cron 排程（SETUP (9)）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 126 輪重跑 Q008（3 的倍數）；之後 draft Q113、Q114。

## 前次盤點發現（2026-12-20 第 124 輪指令 7，`snapshots/2026-12-20_1141.json`）

- **第 123 輪的提交**：`003055a`，CI run 50576571155 第一次 7／8：`test-upstream` 的 `test_tpex_revenue_contract` 在 runner 上 DNS 解析失敗（`Name or service not known`，上游），rerun 後 **8／8 通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 97.8% → 95.0%：第 123 輪 Q007 補進 `raw_quarterly_financials_yfinance` 10 列（第一次有列），其中 5 列是 08-31 取樣點的 found=false（`eps_not_reported_on_yahoo` 3、`outside_yahoo_window` 2，I016 修後的設計，Q007 C2 只看 found=true），usable 50%。`mops_quarterly_financials` 營收與利益率非空率 83.7% → 82.2%：Q007 補進 2882（MOPS 營益分析沒有金融業）與 7769 上市前那一季，L7。24 小時 5xx 138 次（第 120 輪 TWSE 428 仍在窗口）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：最舊的 draft [Q111](questions/Q111-quarterly-margins-vs-t187ap06.md)（第 119 輪出題），補爬 6 列，**5／5 PASS**：上市季報三季加權的毛利率、營業利益率、稅前、稅後純益率與證交所 `t187ap06_L_ci` 前三季累計都在 0.01 個百分點內。2330、2454 業外撐盈餘。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q112、Q113）→ 出 [Q114](questions/Q114-basic-info-names-vs-gcis.md)（有效性、準確性）：證交所 `t187ap03_L`（75 個欄位值）與櫃買中心 `mopsfin_t187ap03_O`（59 個）對 Big5 以外的罕用字輸出 HTML 字元參照（`&#21452;`），管線原樣存進 `company_basic_info_list`：全表 1,995 家裡 43 家的董事長、總經理、名稱或地址含字元參照（例：3714 富采董事長「某&#21452;某」，經濟部商工登記 GCIS 是「某双某」）。試跑 C1 FAIL 1、C2 FAIL 43；全表統一編號檢查碼都對。正式執行時開 issue（解碼是正規化問題，不是上游要改）。
- **工具注意**：`server.select` 預設最多回 1,000 列（`DB_MAX_ROWS`），全表比對要給 `limit`；出題時第一次比對被截斷，改用 `limit=10000` 重算（卡片只用重算後的數字）。
- **修復佇列（給修復 agent，§7.4）**：沒有。
- **使用者決定（未處理）**：FinMind 股利歷史重抓的 pg_cron 排程（SETUP (9)）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 125 輪最舊的 draft Q112；第 126 輪重跑 Q008（3 的倍數）。

## 前次盤點發現（2026-12-20 第 123 輪指令 7，`snapshots/2026-12-20_1136.json`）

- **第 122 輪的提交**：`a8b8587`，CI run 50576197506 **8／8 通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 97.8%；實體重複無變化。剖析報 `company_valuation.per`、`eps_ttm` 非空率 100% → 93.0%：第 122 輪 Q110 補進 1101 台泥 2026 年 12 個月，近四季虧損時 BWIBBU 的本益比就是「-」（L7，Q110 C4 已對過）。24 小時 5xx 138 次（第 120 輪 TWSE 428 仍在窗口）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：第 123 輪是 3 的倍數 → 重建前的 passing 裡 ID 最小、還沒重跑的 [Q007](questions/Q007-quarterly-eps-yfinance-vs-mops.md)，**5／5 PASS**；補爬 MOPS 12、yfinance 10 列，決策數字與第 105 輪完全相同（2330、2882、6488 列入成長股觀察）。2330 TTM EPS 98.26 與 BWIBBU 本益比隱含 EPS 相同。
- **出題（指令 2）**：可跑的 draft 3 題（Q111、Q112、Q113），不出題。
- **修復佇列（給修復 agent，§7.4）**：沒有（Q113 正式執行後預期開 issue）。
- **使用者決定（未處理）**：FinMind 股利歷史重抓的 pg_cron 排程（SETUP (9)）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 124 輪最舊的 draft Q111；第 125 輪 Q112；第 126 輪重跑 Q008（3 的倍數）。Q113 排在 Q112 之後。

## 前次盤點發現（2026-12-20 第 122 輪指令 7，`snapshots/2026-12-20_1129.json`）

- **新 PR**：[#87](https://github.com/jeffrey82221/twstock_api/pull/87)（`enhance/dq-20261220-r120` → `main`），第 120 輪起都推到這裡，PR #86 不再更新。第 121 輪 `2e37668`（含第 120 輪 `bd6f958`）CI run 50575327518 第一次 7／8：`test-live-sql` 的 `poc.company_valuation` 45 秒逾時（上游），rerun 後 **8／8 通過**；`bd6f958` 單獨那次 run 也是同類逾時（`poc.raw_foreign_ownership`），已由含它的下一次 run 涵蓋。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 96.0% → 97.8%（`raw_market_valuation_summary` 70.7% → 100%，第 121 輪 retry）；24 小時 5xx 138 次（第 120 輪 TWSE 428 的 136 次還在窗口內）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：最舊的 draft [Q110](questions/Q110-valuation-report-period-pit.md)（第 118 輪出題），補爬 36 列（BWIBBU_d 日檔已快取，0.4 秒），**5／5 PASS**：估值的財報年／季在 2026 每個取樣日都已公布、期限後換季、不倒退，05-05／06-05 的 10 列對得上 BWIBBU_d。2317、2330、2882 估值修正；抽查 2330 用 MOPS 近四季 EPS（98.26）重算 PER 23.0，與 BWIBBU 相同。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q111、Q112）→ 出 [Q113](questions/Q113-valuation-shares-non10-par.md)（準確性、精確性）：個股估值 `estimated_shares = paid_in_capital / 10`，面額不是 10 元的 22 家上市公司股數會錯。出題時直接呼叫 API：2327 國巨*、6415 估計股數是 MI_QFIIS 發行股數的 1/4，8070 是 1/10，6531 是 1/2，還有半股（515,782,115.5）；2327 真實市值 7,922 億、API 1,981 億。正式執行時預期 C1、C2 FAIL → 開 issue（程式註解已寫「面額非 10 元會偏差」，但沒人驗過；個股 `market_cap` 目前沒有問題卡用在決策，大盤彙總已用 MI_QFIIS）。
- **修復佇列（給修復 agent，§7.4）**：沒有。
- **使用者決定（未處理）**：FinMind 股利歷史重抓的 pg_cron 排程（SETUP (9)）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 123 輪重跑 Q007（3 的倍數）；之後 draft Q111、Q112、Q113。

## 前次盤點發現（2026-12-20 第 121 輪指令 7，`snapshots/2026-12-20_1117.json`）

- **PR 與分支**：PR #86 已由使用者 squash 合併（`5ece911`，2026-12-20 11:09，head 是第 119 輪 `fe1bc40`）。第 120 輪 `7622e4e` 推上時重建了已刪的 `enhance/dq-20261220`（沒有 CI，workflow 只在 pull_request 觸發），`pr_report.py` 也改了已合併 PR #86 的報告段。處理：從 `origin/main` 開新分支 `enhance/dq-20261220-r120`，cherry-pick 第 120 輪成 `bd6f958`（`verify_questions/` 樹與 `7622e4e` 相同），刪掉重建的舊分支；PR #86 內文從 GitHub 編輯紀錄還原成第 119 輪版本。第 120–126 輪開新 PR。
- **盤點（指令 1）**：raw 平均 usable 97.7% → 96.0%：第 120 輪 `raw_market_valuation_summary` 116 列裡 34 列被 TWSE 428 凍結（本輪 retry 後補齊）；24 小時 5xx 138 次（Q006 補爬 136 次，TWSE 428）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **第 120 輪的 retry**：單次呼叫 2018-06-05 已回 200 → `retry_failed.py raw_market_valuation_summary --apply --batch 2 --pause 5` 34 列全部成功，[Q006](questions/Q006-market-per-percentile.md) 唯讀重跑 **6／6**（[r121](runs/2026-12-20_Q006_r121.md)），`last_run` 改 2026-12-20。
- **挑題**：最舊的 draft [Q109](questions/Q109-market-valuation-delisted-cross-section.md)（第 116 輪出題），補爬 0（三個估值日 Q006 已補），**5／5 PASS**：之後下市 54／35／11、母體 896／942／974、缺價 7／6／4 都對得上證交所原始檔，歷史估值母體沒有存活者偏差。2023-05-05 PER 12.36 → 歷史低檔（大盤 PER 沒有獨立來源，報導只到「約 10 倍」的量級）。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q110、Q111）→ 出 [Q112](questions/Q112-otc-quarterly-margins-vs-t187ap06o.md)：上櫃季報利益率與營收對櫃買中心 OpenAPI `mopsfin_t187ap06_O_ci`（Q111 的上櫃版）；1240 茂生農經的毛利含生物資產利益，是口徑邊界。
- **修復佇列（給修復 agent，§7.4）**：沒有。
- **使用者決定（未處理）**：FinMind 股利歷史重抓的 pg_cron 排程（SETUP (9)）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 122 輪最舊的 draft Q110；第 123 輪重跑 Q007（3 的倍數）。

## 前次盤點發現（2026-12-20 第 120 輪指令 7，`snapshots/2026-12-20_1105.json`）

- **第 119 輪的提交**：`fe1bc40`，CI run 50573396923 **8／8 通過**（watch 途中 GitHub API 回 502，重看一次即可）。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 97.7%；24 小時 5xx 2 次（盤點時；之後 Q006 補爬又多 68 次，見下）。剖析報 `dividend.stock_ex_dividend_date` 33.3% → 25.0%：Q108 補進 5 個只有現金股利的上櫃事件（L7）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：第 120 輪是 3 的倍數 → 重建前的 passing 裡 ID 最小、還沒重跑的 [Q006](questions/Q006-market-per-percentile.md)（Q005 使用者保留，跳過），**INCONCLUSIVE（C2、C5）**：
  - 卡片 budget 110 → 120（`until: yesterday`，今天 116 列）。
  - 116 列裡 34 列（2017-05 ～ 2020-07）API 回 502，log 是 `source=TWSE status=428`（BWIBBU_d、MI_QFIIS 被 Anti-DDoS 擋，同第 99 輪）；`retry_failed.py --batch 2 --pause 5` 也全部失敗。上游暫時性（L0），不開 issue，`last_run` 不更新。
  - 被擋的列不在近 5 年窗口，決策不受影響：PER 19.45、百分位 57.4，不降低持股。
- **出題（指令 2）**：可跑的 draft 3 題（Q109、Q110、Q111），不出題。
- **修復佇列（給修復 agent，§7.4）**：沒有。
- **待重試**：Q006 的 34 列（`retry_failed.py raw_market_valuation_summary --apply`），等 TWSE 解除封鎖後在之後的輪次重試再重跑。Q109 也打同一個端點（只有 3 列），先跑它時要放慢。
- **使用者決定（未處理）**：FinMind 股利歷史重抓的 pg_cron 排程（SETUP (9)）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 121 輪最舊的 draft Q109（3 列，若 TWSE 仍擋就改 Q110）；第 123 輪重跑 Q007（3 的倍數）。

## 前次盤點發現（2026-12-20 第 119 輪指令 7，`snapshots/2026-12-20_1058.json`）

- **第 118 輪的提交**：`a31ca49`，CI run 50572551753 第一次 6／8：`test-upstream` 的 `test_tpex_revenue_contract` 連 TPEx 時 DNS 解析失敗（Name or service not known），`test-live-sql` 的 `poc.listed_company_list` 45 秒逾時，都是 runner 對上游（指令 8 第 5 步），`gh run rerun --failed` 後 **8／8 通過**。
- **第 118 輪的更正**：`runs/2026-12-20_Q107_r118.md` 的斷言表多了一欄「第一次」，`quality_summary.py` 把它讀成最新結果（一致性、完整性各多 1 個 ✗，§4 誤算成 487／6）；本輪改回標準欄位（更正前的 FAIL 寫在說明），重算後 489／4。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 97.7%；實體重複無變化；24 小時 5xx 2 次（同前）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：最舊的 draft [Q108](questions/Q108-otc-recent-ex-events-exdailyq.md)（第 113 輪出題，上櫃基準日 12-23／12-25 前），**5／5 PASS**：補爬 11 列。出題時 8299、6021、6548、5278 的 12 月除息不在 `/dividend/history`，現在都在 → I047 在上櫃也修好、復發防線生效；7715 現金增資負對照通過（I048）。8299 群聯殖利率 4.05% → 高息事件；抽查 60.47 元、12-15 除息與工商時報報導相同。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q109、Q110）→ 出 [Q111](questions/Q111-quarterly-margins-vs-t187ap06.md)（準確性）：季報四個利益率（三季加權）對證交所 OpenAPI `t187ap06_L_ci`（綜合損益表），Q102 的 `t187ap14_L` 沒有毛利、稅前淨利。出題時 8 家最大差 0.006 個百分點（兩次四捨五入），容許 0.01。
- **修復佇列（給修復 agent，§7.4）**：沒有。
- **使用者決定（未處理）**：FinMind 股利歷史重抓的 pg_cron 排程（SETUP (9)）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 120 輪重跑 Q006（3 的倍數）；之後 draft Q109、Q110、Q111。

## 前次盤點發現（2026-12-20 第 118 輪指令 7，`snapshots/2026-12-20_1046.json`）

- **第 117 輪的提交**：`9471785`，CI run 50571509451 第一次 7／8：`test-live-sql` 的 `poc.company_valuation` 45 秒逾時（runner 打 TWSE，上游；指令 8 第 5 步），`gh run rerun --failed` 後 **8／8 通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 97.3% → 97.7%（第 117 輪 Q004 的法人、借券 raw 第一次有列）；實體重複無變化；24 小時 5xx 2 次（同前）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：最舊的 draft [Q107](questions/Q107-yearly-aggregates-vs-fmnptk.md)（第 112 輪出題），補爬 36 列。第一次跑 C2 FAIL 1、C3 FAIL 1，分流都是卡片設計（L7），不開 issue：
  - C2：2603 平均收盤 203.7449 vs FMNPTK 203.75。下載證交所 STOCK_DAY 2603 全年，243 天收盤與資料庫逐日相同；FMNPTK 是先四捨五入到 3 位再到 2 位（203.745 → 203.75），卡片改成同樣的兩段式。
  - C3：2884 玉山金 2025-11-05 證交所 STOCK_DAY 就是零成交、價格「--」（個股暫停交易一天，11-06 標 X），資料庫那列收盤 NULL、量 0 是對的；C3 改成「有收盤或零成交」才算有那一天。
  - 更正後 **5／5 PASS**；三檔都不動作。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q108、Q109）→ 出 [Q110](questions/Q110-valuation-report-period-pit.md)（時點正確性）：估值的財報年／季季末 14 天內不出現、期限後換季、不倒退，05-05／06-05 對 BWIBBU_d。出題時發現 2026-05-05 已有 81／1,072 檔是 115/1（第一季期限前就公布），所以前視只能擋到「季末 14 天內」。
- **修復佇列（給修復 agent，§7.4）**：沒有。
- **使用者決定（未處理）**：FinMind 股利歷史重抓的 pg_cron 排程（SETUP (9)）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 119 輪 Q108（C1、C2 要在上櫃事件基準日 12-23／12-25 前）；第 120 輪重跑 Q006（3 的倍數）。

## 前次盤點發現（2026-12-20 第 117 輪指令 7，`snapshots/2026-12-20_1036.json`）

- **第 116 輪的提交**：`365cf28`，CI run 50543219651 **8／8 通過**。第 116 輪之後依指示接著跑第 117–126 輪，同一個 PR #86。
- **盤點（指令 1）**：和 05:40 那份比沒有變化（中間沒有寫入）；raw 平均 usable 97.3%；24 小時 5xx 2 次（同前，MOPS 502）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：第 117 輪是 3 的倍數 → 重建前的 passing 裡 ID 最小、還沒重跑的 [Q004](questions/Q004-flow-foreign-institutional.md)，**5／5 PASS**；補爬法人 39、借券 39 列（外資持股已在庫），決策數字與第 96 輪完全相同。6488 籌碼面偏多；抽查 2026-07-03 外資持股 27.91% 與玩股網相同（12 月沒有報導）。
- **出題（指令 2）**：可跑的 draft 3 題（Q107、Q108、Q109），不出題。
- **修復佇列（給修復 agent，§7.4）**：沒有。
- **使用者決定（未處理）**：FinMind 股利歷史重抓的 pg_cron 排程（SETUP (9)），見第 115 輪與 Q105 已知限制。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 118 輪最舊的 draft Q107；第 119 輪 Q108（C1、C2 要在上櫃事件基準日 12-23／12-25 前）；第 120 輪重跑 Q006（3 的倍數；Q005 是使用者保留的 FAIL，跳過）。

## 前次盤點發現（2026-12-20 第 116 輪指令 7，`snapshots/2026-12-20_0540.json`）

- **第 115 輪的提交**：`f6de912`，CI run 50542657498 **8／8 通過**。
- **流程偏差**：本輪開始時漏跑指令 1（盤點）與指令 9（PIT 稽核），Q106 補爬後才補跑。和第 115 輪 05:32 那份相比只多這次補爬的 70 列（`ohlcv_current_day_list`、`raw_ohlcv_current_day`、`ohlcv_daily_current`），其間沒有其他寫入，結論不受影響；記在這裡，下一輪照順序做。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 97.1% → 97.3%（`raw_ohlcv_current_day` 第一次有列）；實體重複無變化；24 小時 5xx 2 次（同前，MOPS 502）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：沒有 deployed 的 fixes。
- **挑題**：最舊的 draft [Q106](questions/Q106-current-month-average-vs-stock-day-avg.md)（第 110 輪出題，C4 要在 12-21 收盤前），**5／5 PASS**：補爬 70 列 11.1 秒；12-18 的 7 個欄位對 STOCK_DAY_ALL、14 天收盤算的月均價對 STOCK_DAY_AVG_ALL 都對得上。3008 大立光收盤低於月均 4.66% → 弱於月均；2412 中華電 +3.32% → 強於月均。抽查找不到 3008 12-18 收盤的新聞報導，以證交所 OpenAPI（C1、C2）為準。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q107、Q108）→ 出 [Q109](questions/Q109-market-valuation-delisted-cross-section.md)（時點正確性，出題分數第一；§4.3 建議的「歷史橫斷面含已下市公司」）：2017、2020、2023 年 5 月 5 日大盤估值的母體家數、之後下市家數（存活者偏差）、缺價排除家數對證交所 BWIBBU_d 與 BWIBBU_ALL。出題時直接呼叫 API 三天都對得上；6141 柏承在管線的現行清單但不在今天的 BWIBBU_ALL，golden 扣掉。
- **矩陣空格**：只剩 `financial_yearly_yfinance` 的時點正確、準確、一致、精確、合理。年表的 seed 是每年 3/31 一列，2026-03-31 那列直接呼叫回 `found=false`、`reason: outside_yahoo_window`（Yahoo 只給最近約 5 季，2025Q1、Q2 已不在窗口），TTM 永遠 NULL，現在出題只會 INCONCLUSIVE；2027-04 以後的 seed 才有機會。不標 N/A（不是不適用，是暫時量不到）。
- **修復佇列（給修復 agent，§7.4）**：沒有。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 117 輪（3 的倍數）重建前的 passing 裡 ID 最小、還沒重跑的 Q004；之後 draft Q107、Q108（Q108 的 C1、C2 要在上櫃事件基準日前）、Q109。

## 前次盤點發現（2026-12-20 第 115 輪指令 7，`snapshots/2026-12-20_0532.json`）

- **前一輪與修復的 CI**：第 113 輪 `f3e49d5` run 50522475682 rerun（attempt 2）**8／8 通過**（第一次是上游 TWSE 45 秒逾時）；修復上線紀錄 `07777d7`、第 114 輪 `99de31f` 都 **8／8 通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 96.7% → 97.1%（`raw_mops_quarterly_financials` 97.5 → 98.4，第 114 輪 Q003 補爬）；實體重複無變化；24 小時 5xx 2 次（同前，MOPS 502）。剖析報 `mops_quarterly_financials` 營收與四個利潤率非空率 100% → 83.7%：Q003 補進 2882 國泰金 20 季，金控沒有營業收入、毛利率等營益分析欄（I009 已知，L7）；`dividend.stock_ex_dividend_date` 38.5% → 33.3%：3040、8070 只有現金股利（L7）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：`fixes/I047.md`、`fixes/I048.md` deployed → 執行 found_by [Q105](questions/Q105-recent-ex-events-history-record-date-lag.md)（含補爬，pending 0：修復 agent 已重爬），**5／5 PASS**（C1 2 → 0、C2 2 → 0、C3 可比對 3 → 5）；3040 遠見殖利率 15.28% → 高息事件。[I047](issues/I047-dividend-history-drops-events-before-record-date.md)、[I048](issues/I048-dividend-as-of-returns-rights-issue.md) 關單（I048 依直接呼叫與全表 0 元事件 0／15 列）。重爬紀錄補一列（修復 agent 02:26）。
- **使用者決定（不在本輪處理）**：`raw_dividend_history` 一家只抓一次，抓取之後才除息的事件要靠定期重抓；pg_cron 排程（db/poc SETUP (9)）是否設定由使用者決定，已寫進 Q105 已知限制。
- **出題（指令 2）**：可跑的 draft 3 題（Q106、Q107、Q108），不出題。
- **修復佇列（給修復 agent，§7.4）**：沒有。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 116 輪最舊的 draft Q106（C4 假設最新交易日 12-18，要在 12-21 收盤前）。

## 前次盤點發現（2026-12-20 第 114 輪指令 7，`snapshots/2026-12-20_0219.json`）

- **第 113 輪的提交**：`f3e49d5`，CI run 50522475682 第一次 7／8：`test-live-sql` 的 `poc.raw_institutional_net_buy_sell` 回「Operation timed out after 45001 milliseconds with 0 bytes received」（runner 打 TWSE 逾時，上游；指令 8 第 5 步），`gh run rerun --failed`。修復 agent：I047 `ae3e083`（CI run 50522626641 **8／8 通過**）、I048 `2f8f187`（CI run 50522727287 第一次 7／8：`test-live-sql` 的 `poc.raw_ohlcv_current_day` 同樣 45 秒逾時、與股利修改無關，rerun 後見 fixes 檔）；兩個都快轉併回共用分支，上線與重爬見 `fixes/I047.md`、`fixes/I048.md`。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 96.7%；實體重複無變化；24 小時 5xx 2 次（同第 109 輪，MOPS 502）。剖析報「`dividend.stock_ex_dividend_date` 非空率 50.0% → 38.5%」：第 113 輪 Q105 補進 3 個只有現金股利的事件，股票除權日本來就是 NULL，合法（L7）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **修復同步（§11.0 第 6 條）**：本輪開始時 fixes 還是 `fixing`，沒有 deployed。Q003 跑完後修復 agent 上線（02:26 ～ 02:27 持有 fix 鎖，uvicorn 重啟、3040、8070 股利歷史刪除重爬，FinMind 4 次），唯讀重跑 Q105 5／5，`fixes/I047.md`、`fixes/I048.md` 改成 deployed（`07777d7`）→ 第 115 輪修復同步。
- **挑題**：第 114 輪是 3 的倍數 → 重建前的 passing 裡 ID 最小、還沒重跑的 [Q003](questions/Q003-quality-roe-debt.md)，**4／4 PASS**。從空資料庫補爬 59 列（MOPS 上限 60 內）；C4 可比對 15 與第 106 輪相同。2330 維持品質股；抽查 2025 ROE 35.4% 與 2026-01-15 法說會相同，EPS 法說會 66.25 元、DB 自填與查核年報都是 66.26 元（未查核結算數與查核年報差 0.01，四季加總 66.24），不影響決策，不開 issue。
- **出題（指令 2）**：可跑的 draft 3 題（Q106、Q107、Q108），不出題。
- **修復佇列（給修復 agent，§7.4）**：沒有（I047、I048 deployed，等驗證 agent 關單）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 115 輪修復同步：I047 deployed 後跑 found_by 的 Q105（含補爬）；第 116 輪最舊的 draft Q106（要在 12-21 收盤前）。

## 前次盤點發現（2026-12-20 第 113 輪指令 7，`snapshots/2026-12-20_0211.json`）

- **第 112 輪的提交**：`e1be9fd` CI run 50521891562 **8／8 通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 96.7%；實體重複無變化；24 小時 5xx 2 次（同第 109 輪，MOPS 502）。剖析報「`dividend.cash_ex_dividend_date`、`cash_payment_date` 非空率 100% → 70%」：第 112 輪 Q104 補進 3 個只有股票股利的事件（2528 07-28、2548 07-22、2885 08-18），現金欄本來就是 NULL，合法（L7），剖析基線記下。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **挑題**：最舊的 draft [Q105](questions/Q105-recent-ex-events-history-record-date-lag.md)（第 109 輪出題，要在 12-23 前跑），**FAIL**（C1 2、C2 2；C3 可比對 3、C4、C5 PASS），draft → failing。3040、8070 的 12-17 除息不在股利歷史，事件母體沒有產生，決策裡殖利率最高的 3040（15.3%）變成「資料不足」。
- **開 issue、診斷（指令 4）**：
  - [I047](issues/I047-dividend-history-drops-events-before-record-date.md)（S2、完整性、L1，diagnosed）：`query_dividend_history` 向 FinMind 要到「今天」，FinMind 以除權息基準日過濾，除息日已過、基準日未到的事件不回；I012 只修了單筆端點。同類掃描庫裡 14 家：真的漏的只有 3040、8070。方案 A：end 改成今天 + 31 天、只留除息日 ≤ 今天；重爬 2 列，約 4 次 FinMind。沒有取捨，交給修復 agent。
  - [I048](issues/I048-dividend-as-of-returns-rights-issue.md)（S2、有效性、L1，diagnosed）：同類掃描發現 `/dividend?as_of=2026-12-20` 對 2414、2890 回現金增資除權（year「不適用」、0 元）當成最近一次股利；I024 的排除沒有套到 `_pick_dividend`。`pop.dividend` 0 列受影響（`raw_dividend` 只用真事件日查詢），影響直接呼叫 API 的人。方案 A：`_pick_dividend` 套同一個排除條件；不必重爬。
- **出題（指令 2）**：可跑的 draft 2 題（Q106、Q107）→ 補 1 題：[Q108](questions/Q108-otc-recent-ex-events-exdailyq.md)（股利，上櫃）用櫃買中心 `exDailyQ` 驗同一個失效模式在上櫃（出題時 8299 12-15、6021 與 6548 12-17、5278 12-18 都不在歷史），並當 I047 修後的復發防線；加 I024／I048 的負對照（全表沒有 0 元股利事件；7715、6596 12-10 現金增資除權不進母體）。8299 群聯殖利率 4.045% 剛好過門檻。試跑沒有 WARN。
- **修復佇列（給修復 agent，§7.4）**：I047（S2，決策欄位：Q105 決策 SQL 用 `pop.dividend`）→ I048（S2）。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 114 輪（3 的倍數）重跑 Q003；I047 若已 deployed，修復同步優先跑 Q105（§11.0 第 6 條）。Q106 要在 12-21 收盤前跑。

## 前次盤點發現（2026-12-20 第 112 輪指令 7，`snapshots/2026-12-20_0208.json`）

- **第 110、111 輪的提交**：`ad0bd39`（run 50521168895）、`994c547`（run 50521469122）CI 都 **8／8 通過**。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 96.7%（11 個有列的 json 欄位，新增 `raw_monthly_revenue_twse` 39 列全可用）；`raw_mops_quarterly_financials` 97.5%。實體重複無變化；24 小時 5xx 2 次（同第 109 輪，MOPS 502）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **挑題**：最舊的 draft [Q104](questions/Q104-stock-dividend-units-twt49u-detail.md)（第 108 輪出題），**5／5 PASS**，draft → passing。補爬 12 列（FinMind 10 次）。股票股利的單位第一次對交易所驗：`stock_dividend`（每股元）= TWT49UDetail 每千股配股 ÷ 100，5 個事件全對；用它重算的除權參考價 = TWT49U（含 2890、2880 同日除權息）。第 107 輪 Q101 已知限制的「股票股利單位未驗」補上。股利表把現金與股票在不同天除權息的公司存成兩個事件（2548 06-02 現金、07-22 股票），C5 全表 10 列成立。2548、2528 高配股列入觀察（觸發值就是 C1 的 golden）。
- **出題（指令 2）**：可跑的 draft 2 題（Q105、Q106）→ 補 1 題。grep `FMNPTK`、`年成交` 沒有題目用過：[Q107](questions/Q107-yearly-aggregates-vs-fmnptk.md)（技術）用證交所 OpenAPI 上市個股年成交資訊 `FMNPTK_ALL`（2025 年）驗歷史日 K 的全年最高最低與日期（準確）、全年量值筆數加總與平均收盤（一致；加總一次檢查 243 天），`FMTQIK` 逐月交易日數是完整性的期待集合；加全表唯一、全表開高低收大小關係。試跑沒有 WARN，dry-run 36（12 個月 × 3 檔，TWSE 上限 120 內）。
- **修復佇列（給修復 agent，§7.4）**：沒有未結 issue。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 113 輪 Q105（要在 12-23 前）；第 114 輪重跑 Q003；Q106 要在 12-21 收盤前跑。

## 前次盤點發現（2026-12-20 第 111 輪指令 7，`snapshots/2026-12-20_0205.json`）

- **第 109、110 輪的提交**：`924d171` CI rerun 後 **8／8 通過**（run 50520672118，第一次是 TPEx 520）；`ad0bd39` run 50521168895（本輪 commit 前還在跑）。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 96.4%（同第 110 輪）；實體重複無變化；24 小時 5xx 2 次（同第 109 輪，MOPS 502）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **挑題**：第 111 輪是 3 的倍數 → 重建前的 passing 裡 ID 最小、還沒重跑的 [Q002](questions/Q002-growth-revenue-momentum.md)，**7／7 PASS**。從空資料庫補爬 46 列（月營收 39，季報只有 2454 要補 7 列），卡片 budget 夠；C5 可比對 9 與第 90 輪相同。2330 近 3 個月營收 YoY 平均 59.3% → 列入成長觀察；抽查 11 月營收 5,619.07 億元、年增 63.5% 與 2026-12-10 報導相同。
- **出題（指令 2）**：可跑的 draft 3 題（Q104、Q105、Q106），不出題。
- **修復佇列（給修復 agent，§7.4）**：沒有未結 issue。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 112 輪最舊的 draft Q104；第 113 輪 Q105（要在 12-23 前）；第 114 輪重跑 Q003；Q106 要在 12-21 收盤前跑（C4 寫死 12-18）。

## 前次盤點發現（2026-12-20 第 110 輪指令 7，`snapshots/2026-12-20_0200.json`）

- **第 109 輪的提交**：`924d171`。CI run 50520672118 第一次 7／8：`test-upstream` 的 `test_institutional_contracts` 是 TPEx `insti/dailyTrade` 對 runner 回 **520**（Cloudflare，上游）；本輪只改 `verify_questions/` → 上游環境（指令 8 第 5 步），`gh run rerun --failed`。
- **母體回補（§10.7 第 3 步）完成**：`company_basic_info_list` 1,985 列（19.1 分鐘，7 次經濟部 15 秒逾時、等 30 秒重試成功）；加上卡片自動補的 6 檔 = 1,991（= `company_list` 上市櫃）。全市場題（Q022、Q046、Q056）重跑前不必再等。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 96.4%（10 個有列的 json 欄位）；`raw_mops_quarterly_financials` 96.5% → 97.2%（Q102 補的 15 列都可用；2 列是第 108 輪 MOPS 502 的回應）。實體重複無變化。24 小時 5xx 2 次（同第 109 輪，MOPS 502）。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **挑題**：最舊的 draft [Q103](questions/Q103-ase-spil-merger-ratio-half.md)（第 107 輪出題），**4／4 PASS**，draft → passing。補爬 11 列；2018 年合併下市的 2311、2325 與 3711 首日對 MI_INDEX 全對（C1 可比對 3），3711 首日開在換股比例推出的參考價 89.00 的跌停 80.10（C3）。2018-05-05 取樣日母體沒有產生已下市的 2311、2325（C4 的 PIT 防線在母體生成就成立）。回測：持有日月光換股 −9.78%（換股事件負面），矽品收現金 +0.39%。
- **出題（指令 2）**：可跑的 draft 2 題（Q104、Q105）→ 補 1 題。grep `STOCK_DAY_ALL`、`STOCK_DAY_AVG` 沒有題目用過：[Q106](questions/Q106-current-month-average-vs-stock-day-avg.md)（技術）用證交所 OpenAPI 上市個股日成交資訊 `STOCK_DAY_ALL` 驗當月日 K 12-18 的 7 個欄位，`STOCK_DAY_AVG_ALL` 的月平均價驗「當月日 K 算的 12 月收盤平均」（一個值同時檢查 14 天收盤，少一天多一天都會差）；覆蓋 `ohlcv_daily`（當月表）的準確、一致、完整、及時、唯一。試跑沒有 WARN，dry-run pending 70 = 14 個交易日 × 5 檔（`holidaySchedule` 12 月沒有休市日）。golden 只有最新一個交易日，C4 寫死 12-18，要在 12-21 收盤前跑。
- **修復佇列（給修復 agent，§7.4）**：沒有未結 issue。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 111 輪（3 的倍數）重建前的 passing 裡 ID 最小、還沒重跑的 Q002；之後 Q104、Q105（要在 12-23 前）、Q106（要在 12-21 收盤前）。

## 前次盤點發現（2026-12-20 第 109 輪指令 7，`snapshots/2026-12-20_0153.json`）

- **第 108 輪的提交**：`8a5cf8c`，CI run 50519900481 8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 96.3%（10 個有列的 json 欄位）；最低 `raw_company_info` 83.3%（興櫃、下市代號，同基線）、`raw_mops_quarterly_financials` 96.5%（第 108 輪 Q001 補爬 2022 起的季報，2 列是 MOPS 502 的回應，見下一條）。實體重複無變化。`company_basic_info_list` 背景回補 +1,643 列（約 1,620／1,991）。
- **可取得性**：24 小時 5xx 2 次，都是 `/api/company/{id}/quarterly-financials`（2317、6488 `as_of=2023-03-31`），API log 是 MOPS `ajax_t163sb04` 回 **502 Unreachable Server**（上游）；Q001 C2（可取得性）與 C1 都 PASS，crawl_card 重試後補到。上游偶發，不開 issue。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **挑題**：最舊的 draft，同為第 107 輪取 ID 小的 [Q102](questions/Q102-quarterly-ytd-vs-twse-openapi.md)，**5／5 PASS**，draft → passing。補爬 18 列（MOPS 有磁碟快取，0 次上游）。季報第一次對證交所 OpenAPI `t187ap14_L` 的前三季累計驗準確性，5 家 EPS、營收全對。決策 1301、2002、2303「獲利轉弱」；C1 只驗三季合計，抽查 2303 的季別切分：Q2 3.39 元、營收 687.33 億元、上半年 4.68 元與 2026-07-29 法說會報導相同（業外投資收益 300.5 億元，純益率 61.44% 合理）。
- **出題（指令 2）**：可跑的 draft 2 題（Q103、Q104）→ 補 1 題。`quality_summary.py --gaps` 的空格只剩 `financial_yearly_yfinance`（結構性，2027 才有值）；改看出題分數前三名（時點正確、準確、一致）沒用過的 golden：證交所 OpenAPI 的除權除息預告表 `TWT48U_ALL`、上市股票月成交 `FMSRFK_ALL`（Q042 用過）等。核對預告表時發現**股利歷史跟不上最近的除息事件**：
  - `app/service.py` `query_dividend_history` 向 FinMind 要「20 年前到今天」，FinMind `TaiwanStockDividend` 的 `date` 是除權息**基準日**（除息後約 5 個營業日）。[I012](issues/I012-finmind-dividend-window-drops-event.md) 只替 `/dividend?as_of=` 往後多抓 31 天，歷史端點沒有。
  - 實測（2026-12-20 週日，API 直接呼叫）：3040 遠見、8070 長華* 的 12-17 除息事件**不在** `/dividend/history`，`/dividend?as_of=2026-12-19` 抓得到（3.5、0.8 元）；12-08、12-10 除息的 6277、2330、6438 在（基準日已過）。
  - 影響：事件母體 `dividend_event_list` 從 `raw_dividend_history` 攤平，一家只抓一次，抓取前約一週內除息的事件會一直不在股利表。
  - 依流程寫成 [Q105](questions/Q105-recent-ex-events-history-record-date-lag.md)（股利；TWT49U 12 月 5 個除息事件，C1 完整、C2 及時：歷史最新事件跟得上 TWT49U、C3 準確、C4 時點、C5 全表唯一），試跑 C1 FAIL 5（還沒爬），沒有 WARN。正式執行時開 issue；要在基準日過之前（2026-12-23 前）跑，否則驗不到。
- **修復佇列（給修復 agent，§7.4）**：沒有未結 issue。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 110 輪跑最舊的 draft Q103（日月光、矽品合併）；第 111 輪重建前重跑 Q002；Q105 排在 Q104 之後（第 113 輪）。

## 前次盤點發現（2026-12-20 第 108 輪指令 7，`snapshots/2026-12-20_0136.json`）

- **第 107 輪的提交**：`6cc9c0a` 開 [PR #86](https://github.com/jeffrey82221/twstock_api/pull/86)（base main）。CI run 50518085307 第一次 7／8：`test-live-sql` 的 `delisted_company_list` 回 0 列，log 是 TPEx `company/deListed` 對 runner 回 **525**（`/api/companies/delisted` 503），本機同一 URL 200；本輪只改 `verify_questions/` → 上游環境（指令 8 第 5 步），`gh run rerun --failed` 後 **8／8 通過**。
- **環境**：本機 git 只追蹤 `main`（`remote.origin.fetch` 只有 main），`pr_report.py` 讀 `origin/enhance/dq-20261220` 會失敗；每次 push 後先 `git fetch origin enhance/dq-20261220:refs/remotes/origin/enhance/dq-20261220` 再跑（沒改 git 設定）。
- **母體回補（§10.7 第 3 步）**：`company_list` 完成，2,394 列、22.9 分鐘、11 次經濟部 15 秒逾時（等 30 秒重試都成功）；`company_basic_info_list` 背景回補中。
- **盤點（指令 1）**：沒有新的全空欄位；raw 平均 usable 94.4%（6 個有列的 json 欄位）；`raw_company_info` 83.3%（1,949／2,340，興櫃、下市代號，同基線）。`company_business_items` 實體重複 369 組、多 394 列（`company_list` 回補後，基線 261 組、多 263 列是清空前 1,057 家的數字；母體變成 2,394 家，比例相近，仍是上游清單重複，合法，剖析基線等回補完再更新）。24 小時 5xx 0。
- **PIT 稽核（指令 9）**：exit 0；K1、K2、K3b 0，K5 無。
- **挑題**：第 108 輪是 3 的倍數 → 重建前的 passing 裡 ID 最小的 [Q001](questions/Q001-valuation-per-percentile.md)（§10.7 第 8、9 條）。從空資料庫補爬 458 列，**6／6 PASS**；第一次 C1 FAIL 4（2023-11-05 三檔、2330 2023-12-05）是卡片 budget 不夠：今天的窗口是 38 個取樣日 × 3 檔 = 114，卡片寫 110，`order_by` 由新到舊，最舊的 4 列沒補到。budget 改成 114，日 K 107 → 111、MOPS 41 → 57 也一起改成自足（README §10.7 第 6 條）。C4 可比對 111、C6 69／36，**和第 88 輪（舊資料庫）完全相同**。三檔都不動作（2317 百分位 23.7，接近門檻 20）。
- **出題（指令 2）**：可跑的 draft 2 題（Q102、Q103）→ 補 1 題。grep `TWT49UDetail`、`stock_dividend`、`配股` 沒有重複：[Q104](questions/Q104-stock-dividend-units-twt49u-detail.md)（股利）用證交所除權息明細 `TWT49UDetail` 的「每千股無償配股」驗股利表的 `stock_dividend`（每股元），5 個 2026 年除權事件（含 2890、2880 同日除權息），補第 107 輪 Q101 留下的缺口（股票股利單位從沒驗過）；覆蓋 `dividend` 的準確、一致、完整、時點、有效。試跑時 C2 寫「可比對列數同 C1」沒有自己的查詢、空 PASS，已補（Q101 第 104 輪同一個坑）。
- **修復佇列（給修復 agent，§7.4）**：沒有未結 issue。
- **挑題時跳過**：Q005、Q029、Q069（使用者保留的 FAIL）。
- **下一輪**：第 109 輪跑最舊的 draft Q102（季報對 t187ap14_L）；第 111 輪重建前重跑 Q002。

## 前次盤點發現（2026-12-20 第 107 輪指令 7，**資料庫重建後的基準點**，`snapshots/2026-12-20_0127.json`）

- **為什麼重建**：PR #82（第 1–106 輪）在另一台機器上跑，合併後這台 Mac 只有 2026-09 的舊資料庫。使用者決定在這台重建一個新的（舊的另存為 container `postgres-db-sep2026`，不動、不刪），依 README §10.7（清空、沒有備份）從空資料庫開始。新的里程碑分支 `enhance/dq-20261220` 從 `origin/main`（`4427225`，PR #82 合併）切出，輪號接續第 106 輪。
- **環境（SETUP (3)(4)(5)(6)(8)）**：`db/setting.sql` 後 extension **http 1.7、pg_cron 1.6、pg_ivm 1.17**（`shared_preload_libraries = pg_cron`、`cron.database_name = app_db`）；poc 70、pop 70（seed 27＋IMMV 43）、hidden 27，`pop_definition_drift` 70／70 `ok`；API 在主目錄以 `caffeinate -s uvicorn` 背景執行，health 200；MCP `twstock-db` 註冊並 Connected。**pg_cron 排程沒有建立**（SETUP (9) 沒做，§8.3 第 7 條：不動排程，要不要開 cron 由使用者決定），所以資料只來自按需補爬。
- **image 來源（要記住）**：本機 `postgres_http_db` image（2026-08-31 build）只有 pg_ivm 1.15，低於 SETUP 寫的 1.17。Docker Desktop 的內建 proxy（`http.docker.internal:3128`）拉不到 `postgres:16`（`docker compose build --no-cache` 兩次 `DeadlineExceeded`，主機直接連 registry 正常），所以**沒有用 `db_start/Dockerfile` 重 build**：pg_ivm v1.17 是在既有 image 的 container 內編譯後 commit 成 `postgres_http_db:latest`，舊 image 保留為 `postgres_http_db:pgivm1.15-20260831`。`db_start/` 沒改；下次 Docker Hub 拉得到時，照 Dockerfile 重 build 一次讓 image 與 repo 一致。
- **根節點 seed（§10.7 第 2 步）**：`listed_company_list` 1,995、`delisted_company_list` 653、`chain_list` 47（`raw_chain_info` 47 列）、`chain_info_list` 6,951，全部 insert、`filters: {}`。母體（第 3 步）在背景回補：`company_list` → `company_basic_info_list`，row_cnt 20、每批間隔 2 秒，零星經濟部 15 秒逾時、等 30 秒重試；回補完成後的數字記在第 108 輪。
- **盤點（指令 1）**：重建基準，列數變化、usable% 都不是品質變化（§10.7 第 4 條）。snapshot 時 `company_list` 只回補到約 1,500 列，所以 `snapshot.py` 沒有標「清空」（沒有低於上一份的 10%）。raw 平均 usable 88.7%（3 個有列的 json 欄位）：`raw_company_info` basic／business_items 83.0%，和清空前基線的 82.3%（興櫃、下市代號）同一個原因。新的全空欄位 0；實體重複只有 `company_business_items` 274 組、多 276 列（基線「上游如此、合法」，清空前 261 組，回補還在進行，第 108 輪再比）。24 小時 API 請求 2,730 次、5xx 0。
- **PIT 稽核（指令 9）**：**exit 0**；所有表 K1、K2 0（表都是空的）、K3b 0、K5 無未登記。K3、K4 沒有列：`fetch_record` 與市場資料都從今天重新累計（§10.7 第 7 條）。
- **挑題**：沒有 deployed 的 fixes；failing 的 Q005、Q029、Q069 都是使用者保留的 FAIL（跳過）；第 107 輪不是 3 的倍數 → 最舊的 draft [Q101](questions/Q101-recent-ex-events-stock-dividend-reference.md)（第一次執行）。**5／5 PASS（draft → passing）**：第一次執行 C3 FAIL 1（2414 精技 11-06「權」不在股利表），查 FinMind 原始回應是**現金增資除權**（現增 20,000,000 股、認購價 46 元、現金與股票股利都是 0），依 [I024](issues/I024-dividend-rights-issue-as-event.md) 規則不是股利事件 → L7（出題前提錯），依 §7.3 第 2 條把 C3 改成三個除息事件、新增 C5（validity：增資除權不在股利表，I024 防線），不開 issue。6165 浪凡除息殖利率 10.44% → 列入觀察。股票股利的單位仍沒有驗過（股利表 0 列有股票股利），寫進已知限制。
- **出題（指令 2）**：可跑的 draft 0 → 本輪出 2 題（每輪上限）。先 grep（`t187ap14`、`日月光`、`3711`、`0.5` 換股）沒有重複：
  - [Q102](questions/Q102-quarterly-ytd-vs-twse-openapi.md)（成長）：季報三季加總的 EPS 與營收對**證交所 OpenAPI t187ap14_L** 的前三季累計（交易所的另一個介面，一次 5 家，不必找新聞轉載），加三季完整、可用日 = 法定期限、全表唯一、全表 EPS 與純益率同號；覆蓋 `mops_quarterly_financials` 的準確、完整、時點、唯一、合理。
  - [Q103](questions/Q103-ase-spil-merger-ratio-half.md)（事件）：2018-04 日月光（1 股換 0.5 股 3711）、矽品（現金 51.2 元）合併下市，補 Q085 已知限制的「換股比例不是 1 比 1」；3711 首日漲跌是 `X0.00`，改用比例推參考價（44.50 ÷ 0.5 = 89.00，首日最低 80.10 剛好跌停）。覆蓋 `ohlcv_daily` 的準確、完整、合理、時點，`company_valuation` 的完整、時點。
  - 維度矩陣的空格只剩 `financial_yearly_yfinance`（Yahoo 窗口外，2027 才有值），本批填不到；改補出題分數前三名（時點正確、準確、一致）中的準確與時點。
- **本機測試基準**：`pytest -q` 714 passed、91 skipped、1 failed：`tests/source/test_ttm_rounding.py::test_raw_newest_first_sum_has_float_noise`。原因是本機 `.venv` 是 Python 3.14，`sum()` 改用補償加總，`sum([3.33, 3.7, 3.45, 3.23])` 直接得到 6.21（測試寫死 3.11 的 `6.209999999999999`）；CI 用 3.11（`requirements-py311.txt`），不受影響。不是程式錯誤，不修（要改就由修復 agent 把測試改成不依賴 `sum()` 的行為）。
- **修復佇列（給修復 agent，§7.4）**：沒有未結 issue。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q029（C1、C2 保留 FAIL）。
- **重跑清空前的 passing（§10.7 第 8 條，重新起算）**：這次重建後 **98 題 passing 的 `last_run` 都早於清空日 2026-12-20**，全部視同沒有資料。照使用者 2026-12-05 的決定，輪號是 3 的倍數時插一題清空前的 passing（ID 由小到大）：第 108 輪 Q001、第 111 輪 Q002、第 114 輪 Q003。這段期間不跑指令 6 回歸。
- **下一輪**：第 108 輪是 3 的倍數 → 清空前重跑 Q001；母體回補完成後補記數字。

## 前次盤點發現（2026-12-07 第 106 輪指令 7，`snapshots/2026-12-07_2155.json`）

- **第 105 輪之後的提交**：驗證 agent `9917960`（I041 原因調查）、`a4846d2`（開 I046）的 `test-upstream` 失敗（TPEx ReadTimeout、job 初始化，上游／環境）；`26e0615`（使用者決定 I041＋I046 方案 A、README §7.4 常設規則）CI success；修復 agent `3b501de`（I046＋I041 程式）CI success（run 47833717885）、`d1c4ad7`（上線紀錄）。
- **前置條件**：Docker、API 在跑（修復 agent 上線後重啟的版本），兩個鎖都空閒；未追蹤的 `snapshots/2026-12-07_2007.json` 不是本輪產生，沒動。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.2%；24 小時 5xx 0 次。
- **PIT 稽核（指令 9）**：**exit 0**，全部表 K1、K2、K3b 都是 0。K3 的 `financial-analysis` 23 個 URL 都記成「上游改版」：是本 endpoint 回應多了查核欄（I046 上線），不是 MOPS 改版。
- **修復同步（I041＋I046）**：fixes 都是 `deployed`。[Q084](questions/Q084-otc-annual-ratios-eps-margin.md) 決策與 C1、C2、C4 改用查核欄（`eps_audited` 等），新增 C5（查核 EPS = 季報 Q4 年初至今，全表 23 列）、C6（全表 `audited_status = 'ok'`）→ **6／6 PASS**（failing → passing；5347 查核 EPS 4.30 = 公布值）；[Q087](questions/Q087-nci-companies-t51sb02-consistency.md) **4／4**（刻意比自填值，不改）。**I041、I046 關閉。**
- **其他用到財務分析的題卡（依 fixes/I046「給驗證 agent」）**：Q003、Q076 決策與斷言改查核欄，唯讀 4／4；Q012、Q019、Q052、Q057 的決策或斷言改查核欄（Q052 C2 原本 1 違規 = 5347 自填稀釋 EPS，改後 0 違規）。這四題其他 FAIL 是清空資料庫後還沒補爬（完整性、及時性），留給清空前重跑。
- **流程文件**：README §13.3 新增第 8 條「財務分析比率用查核欄」（自填 ≠ 查核是上游現實，看 `audited_mismatch_fields`，不寫成 FAIL；重算不了的比率在題卡已知限制寫明；每年 4 月跑 `fa_ratio_scan.py` 記到品質趨勢）。
- **出題（指令 2）**：本輪用在修復同步，沒有出題；可跑的 draft 1 題（Q101）。
- **修復佇列（給修復 agent，§7.4）**：沒有未結 issue。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）。
- **下一輪**：清空前重跑 Q008（第 105、106 輪都被修復同步用掉，順延）；之後跑 Q101 並出題。

## 前次盤點發現（2026-12-06 第 105 輪指令 7，`snapshots/2026-12-06_1818.json`）

- **第 104 輪的提交**：`469b14a` CI success；之後修復 agent 的 I045（`f6a6937`、`3501b29`、`5fc7c7e`）CI 全過，使用者的 `aa76659`（Q096、Q097 斷言改寫）CI 8／8 通過（run 47633002412）。
- **前置條件**：Docker Desktop 與 API 都沒在跑、兩個鎖都空閒 → 依 §2 啟動 `postgres-db`（既有 volume，資料還在）與 uvicorn（主目錄、工作目錄乾淨）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.2%。24 小時內 5xx 78 次，全部是 12-05 19 時的 `/api/market-valuation-summary` 502（第 99～100 輪 TWSE 428 凍結、已 retry），之後沒有新的上游錯誤。
- **PIT 稽核（指令 9）**：**exit 0**；`financial_quarterly_yfinance` K1 1 → 0（I045 修復生效），全部表 K1、K2、K3b 都是 0。
- **修復同步（I045）**：fixes `deployed`。依「給驗證 agent」第 1 條把 Q007 C4 改成金控規則（Q1／Q3 60 天），模擬修前那列（2882 as_of 11-14、Q3）會被新 C4 抓到；[Q007](questions/Q007-quarterly-eps-yfinance-vs-mops.md) **5／5 PASS**，**I045 關閉**。
- **修復同步（I044）**：fixes `deployed`，方案 A 要求的斷言改寫使用者已在 `aa76659` 完成（Q097 C1、Q096 C2 的上櫃成交量容差加當天鉅額交易股數；決策 SQL 改 anti-join）。本輪對 golden 做獨立核對：TPEx `tpex_daily_trading_block`（2026-12-06 下載）6 個鉅額交易值都相符。[Q097](questions/Q097-otc-current-month-ohlcv-vs-trading-stock.md) **4／4 PASS**（failing → passing）、[Q096](questions/Q096-current-month-ohlcv-vs-stock-day.md) **4／4 PASS**，**I044 關閉**。
- **I034 檔頭**：`status:` 停在 2026-12-02 的 `diagnosed`，但 12-03 已修完（LEDGER、DATA_QUALITY §4 都記 closed），本輪補成 `closed`。
- **出題（指令 2）**：本輪用在兩個修復同步，沒有出題；可跑的 draft 1 題（Q101）。
- **I041 方案 C 掃描（本輪之後，使用者選 C）**：`verify_questions/eps_source_scan.py` 對 114 年上市＋上櫃全市場比 t51sb02 與 t163sb04（4 次 MOPS）：1,962 家中 EPS 不一致 26 家（13 家只差 ±0.01），差 > max(0.05 元, 2%) 的 10 家，和非控制權益占比無關；損益表 EPS 與淨利 1,962 家都同號、財務分析有 1 家異號；3711 日月光投控公司公布 9.37 = 損益表（財務分析 8.89）。結論與建議（方案 A）寫在 issue。
- **I041 原因調查（12-07）**：逐家查 MOPS 個股損益表（t164sb04，有基本與稀釋 EPS）與個股財務分析（t05st22）：26 家不一致＝稀釋 EPS 6（含 3711、5347）、捨入 10、面額換算 1（7780）、合併淨利 1（2527）、填錯 8；t51sb02 的 EPS 是公司自填。
- **I046 開立（12-07）**：使用者要求資料盡量真實，延伸比對其餘自填比率：`verify_questions/fa_ratio_scan.py`（8 次 MOPS，2 次 502 重試成功）用 t163sb04、t163sb05 重算，263／1,971 家至少一個比率差 > 1%，ROE 9.0% 最高（74 家是母公司口徑）；明確填錯（單位、正負號）22 列。S1，Q003、Q052、Q057 用到。
- **修復佇列（給修復 agent，§7.4）**：[I046](issues/I046-t51sb02-self-filed-ratios-vs-audited-statements.md)（S1）＋[I041](issues/I041-t51sb02-eps-margin-mismatch-nci.md)（S3）：使用者 12-07 決定方案 A、一起修（同一個根因：t51sb02 自填）；常設規則「資料要盡量真實」寫進 README §7.4。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。
- **下一輪**：第 105 輪的清空前重跑（Q008）被修復同步用掉 → 第 106 輪先重跑 Q008（§11.0 修復同步優先的順延規則）；之後跑 Q101 並出題。

## 前次盤點發現（2026-12-05 第 104 輪指令 7，`snapshots/2026-12-05_2003.json`）

- **第 103 輪的提交**：`0dd3685` CI success；第 102 輪 `778c73f` CI success。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.2%。
- **PIT 稽核（指令 9）**：exit 1，仍是 `financial_quarterly_yfinance` K1 1（[I045](issues/I045-yfinance-holding-q3-deadline-45-days.md)，diagnosed）。
- **修復同步（I043）**：fixes 變成 `deployed`（`fd0c9ff`、`59107e9`，CI 全過）。修復 agent：MI_INDEX 方向欄非 `+`／`-`／空白 → NULL；MI_INDEX 磁碟快取存解析後結果，刪 11-30～12-04 五個日檔重抓（新舊只差 `change`，45 個股票日都是方向 `X`）；`ohlcv_daily_current` 已入庫的列沒受影響，0 列刪除；用 Q099 的 crawl 段補 15 列。驗證 agent 重跑 [Q099](questions/Q099-current-month-ex-day-change.md) **4／4 PASS**（C1 三個除權息日漲跌 NULL），draft → passing，**I043 關閉**（補修復紀錄、重爬與驗證）。README §10.2 第 3 步補「API 磁碟快取存解析後結果，改解析要刪快取」（修復 agent 建議）；契約寫成「方向 X（不比價）→ NULL」（12-04 的 8 列 `X` 有 3 列不是除權息）。
- **出題（指令 2）**：可跑的 draft 0 題，先 grep（6165／8467／2414／2543 沒有題目；Q068 已驗 2330／2412／2886 的事件新鮮度）後出 [Q101](questions/Q101-recent-ex-events-stock-dividend-reference.md)（股利，11 月除權息：一個月內的事件 FinMind 有沒有收、現金股利對 TWT49U、**股利表現金＋股票股利重算參考價 = TWT49U（含 2414 除權；全表目前 0 列有股票股利，單位沒驗過）**、公告早於除權息日）。試跑：C1、C2 INCONCLUSIVE（C2 第一版沒有可比對列數，0 列 join 會空 PASS，已補）、C3 FAIL 4、C4 全表 19 列 0 違規；dry-run FinMind 4＋4。
- **修復佇列（給修復 agent，§7.4）**：**I044**（diagnosed，建議方案 A，涉及查詢契約）、**I045**（diagnosed，方案 A）；I041 傾向方案 B，等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。
- **下一輪**：第 105 輪是 3 的倍數 → 清空前重跑 Q008；可跑的 draft 1 題（Q101），第 106 輪跑 Q101 並出題。

## 前次盤點發現（2026-12-05 第 103 輪指令 7，`snapshots/2026-12-05_1957.json`）

- **第 102 輪的提交**：`778c73f`（CI 見下一輪）；第 101 輪 `12fedbd` CI success。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.2%。
- **PIT 稽核（指令 9）**：**exit 1**：`financial_quarterly_yfinance` K1 1（最多早 15 天）。2882 國泰金 as_of 2026-11-14 看到 2026Q3；上市金控 Q1／Q3 期限是 60 天（11-29，I019），但 yfinance seed 與 `_yf_expected_quarter` 仍用 45 天。I019 當時把這項記在「未處理（同類，另記）」、等 I016 修好再處理；I016／I039 修好後 yfinance 有資料，第 102 輪 Q007 補爬 2882 才出現實際的 K1 列。開 **[I045](issues/I045-yfinance-holding-q3-deadline-45-days.md)**（S3，時點正確性，L3＋L1，diagnosed，方案 A：seed 與 adapter 套金控規則、刪列重爬、Q007 C4 同步）。Q007 卡片已知限制補一條。
- **修復同步**：I043 仍是 `fixing`（修復 agent 已提交 `fd0c9ff`）。
- **挑題**：最久未跑、可跑的 draft [Q100](questions/Q100-otc-current-month-ex-day-change.md)：補爬當月 15 列（dailyQuotes 快取，上游 0 次）；**3／3 PASS**：三檔上櫃除權息日漲跌都是 NULL、除權息前收盤 = exDailyQ；決策三檔都正確標成「週內有除權息日」。draft → passing。
- **出題（指令 2）**：可跑的 draft 0 題（Q099 等 I043）；本輪診斷 I045，出題延到第 104 輪（第 104 輪先出題）。
- **修復佇列（給修復 agent，§7.4）**：I043（fixing，已提交）、**I044**（diagnosed，建議方案 A）、**I045**（diagnosed，方案 A）；I041 傾向方案 B，等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）、Q099（等 I043）。
- **下一輪**：第 104 輪 → I043 deployed 就先修復同步（Q099）；出題 1～2 題。第 105 輪是 3 的倍數 → 清空前重跑 Q008。

## 前次盤點發現（2026-12-05 第 102 輪指令 7，`snapshots/2026-12-05_1956.json`）

- **第 101 輪的提交**：`12fedbd`（CI 見下一輪）；第 100 輪 `97cc20a` CI success。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.2%。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：I043 修復 agent 已提交 `fd0c9ff`（MI_INDEX 方向 `X` → NULL），fixes 狀態仍是 `fixing`，等 deployed 再跑 Q099。
- **清空前 passing 重跑（第六題，輪號 3 的倍數）**：[Q007](questions/Q007-quarterly-eps-yfinance-vs-mops.md) **5／5 PASS**。MOPS 季報 seed 沒有 since，補上 2024Q4–2026Q3 後只差 9 季（其餘之前的題目已補），yfinance 4 列；觀察名單 2330、2882、6488 同清空前。下一題（第 105 輪）Q008。
- **出題（指令 2）**：可跑的 draft 1 題（Q100；Q099 等 I043），本輪先做清空前重跑，出題延到第 103 輪。
- **修復佇列（給修復 agent，§7.4）**：I043（fixing，已提交）、**I044**（diagnosed，建議方案 A）；I041 傾向方案 B，等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）、Q099（等 I043）。
- **下一輪**：第 103 輪 → I043 deployed 就先修復同步（Q099）；否則最久未跑的 draft Q100，並出題。

## 前次盤點發現（2026-12-05 第 101 輪指令 7，`snapshots/2026-12-05_1952.json`）

- **第 100 輪的提交**：`97cc20a`（CI 見下一輪）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.2%（`raw_market_valuation_summary` retry 後 100%）。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：fixes 有 **I043 `fixing`**（修復 agent 進行中，還沒 deployed）。
- **挑題**：最久未跑的 draft [Q098](questions/Q098-otc-foreign-ownership-vs-tpex-openapi.md)（只打 TPEx）：補爬外資持股 3 列；**4／4 PASS**：4 檔 × 6 欄對 TPEx OpenAPI 排行表完全相等（含 8450 上限 49.99%、4804 禁止投資可投資 0）；C2 全表 375 列，負對照（拿掉禁止投資分支）4804 違規 1，分支有作用。draft → passing。
- **I043 同類掃描（指令 4）**：上櫃兩條路徑除權息日的漲跌欄是文字（tradingStock 3680 115/11/12 `除息`、dailyQuotes 4749 2026-12-04 `除息 `），`_parse_num` 轉成 NULL，`/api/ohlcv` 兩條路徑都回 null：符合契約，I043 只在上市當月（MI_INDEX）。I043 方案 A 的「同時查 TPEx」不用做，issue 已更新。
- **出題（指令 2）**：可跑的 draft 0 題（Q099 等 I043），出 [Q100](questions/Q100-otc-current-month-ex-day-change.md)（技術，上櫃當月除權息日守門：exDailyQ 9 個事件漲跌 NULL、除權息前收盤對 exDailyQ、完整）。試跑：SQL 都可執行、沒有 WARN；還沒爬：C1 INCONCLUSIVE、C2 FAIL 3、C3 FAIL 15；dry-run 15（dailyQuotes 已快取）。
- **修復佇列（給修復 agent，§7.4）**：I043（fixing）、**I044**（diagnosed，建議方案 A：揭露＋查詢改歷史表優先）；I041 傾向方案 B，等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）、Q099（等 I043）。
- **下一輪**：第 102 輪是 3 的倍數 → 清空前重跑 Q007（I043 若 deployed，修復同步優先）。

## 前次盤點發現（2026-12-05 第 100 輪指令 7，`snapshots/2026-12-05_1947.json`）

- **第 99 輪的提交**：`a261a12` CI success。
- **盤點（指令 1）**：raw 平均 usable 90.8%（盤點在 retry 之前；`raw_market_valuation_summary` 的 39 列 NULL 本輪 retry 後補上）。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **挑題**：最久未跑的 draft [Q097](questions/Q097-otc-current-month-ohlcv-vs-trading-stock.md)（只打 TPEx，避開 TWSE 封鎖）：補爬當月 15、月檔 2 列。C2–C4 PASS；**C1 FAIL 3**：開高低收 12／12 相等，成交量 3 列差 547,277／40,774／29,010 股，等於 TPEx 當天的鉅額交易（OpenAPI `tpex_daily_trading_block`：547,000／41,000／29,000）——dailyQuotes 含鉅額、單位股，tradingStock 不含、張。月底重疊日 11-30 上櫃 3 檔兩張表成交量也對不上（上市 6 檔完全相同）。開 **[I044](issues/I044-otc-volume-definition-differs-between-paths.md)**（S3，一致性，L1 契約，diagnosed；方案 A：揭露＋查詢改歷史表優先）。draft → failing；Q096 卡片已知限制補「C2 下次會 FAIL 3」。
- **補完 Q006**：只 curl 一次確認 TWSE 回 200 後，`retry_failed.py raw_market_valuation_summary --apply --batch 5 --pause 5`：39 列全部重爬成功；[Q006](questions/Q006-market-per-percentile.md) **6／6 PASS**（PER 百分位 75.4 不變），`last_run` 更新。
- **出題（指令 2）**：可跑的 draft 2 題（Q098、Q099），本輪處理 I044 與 Q006 補完，不出題；第 101 輪補。
- **修復佇列（給修復 agent，§7.4）**：**I043**（diagnosed，方案 A：MI_INDEX `X` → NULL）、**I044**（diagnosed，建議方案 A，涉及查詢契約，可能要使用者決定）；I041 傾向方案 B，等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）、Q099（等 I043，先跑會 FAIL）。
- **下一輪**：第 101 輪 → 最久未跑的 draft Q098（只打 TPEx）＋出題。第 102 輪是 3 的倍數 → 清空前重跑 Q007。

## 前次盤點發現（2026-12-05 第 99 輪指令 7，`snapshots/2026-12-05_1945.json`）

- **第 98 輪的提交**：`cfaf453` CI success；第 97 輪 `2ac853e` CI success。
- **盤點（指令 1）**：本輪補爬後才跑（開頭漏跑）；raw 平均 usable 90.8%：`raw_market_valuation_summary` 115 列有 39 列 NULL（見下）。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **清空前 passing 重跑（第五題，輪號 3 的倍數）**：[Q006](questions/Q006-market-per-percentile.md) **INCONCLUSIVE**。卡片原本 `crawl: []`，補上 `market_valuation_date_list` 2017-05-05 ～ yesterday（C1 上限對齊 `CURRENT_DATE − 1`）後一次補 102 列；每列打 TWSE 兩次（BWIBBU_d＋MI_QFIIS 股數），約 200 次，後段 MI_QFIIS 被 TWSE 回 **428 Anti-DDoS Flood Protection**，2017-05 ～ 2020-07 的 39 列 raw 凍結 NULL（adapter 照 I033 回 upstream_error，沒有退回現行股數）。C2、C5 各 39 列記 INCONCLUSIVE；C1、C3、C4、C6 PASS；PER 百分位 75.4 不變。`last_run` 不更新。README §8.3 補規則 8（預算按上游請求數算，這個 seed 一題 ≤ 60 列；封鎖期間不要再試探）。
- **出題（指令 2）**：可跑的 draft 2 題（Q097、Q098），先 grep 既有題目（第 98 輪的規則）後出 [Q099](questions/Q099-current-month-ex-day-change.md)（技術，當月日 K 的除權息日）：TWSE MI_INDEX 的漲跌拆成方向／價差兩欄，除權息日是 `X`／`0.00`；直接呼叫 `/api/ohlcv` 確認當月路徑把 1437 12-03、3701 12-04、2345 12-04 記成 0.0（歷史表 STOCK_DAY `X0.00` → NULL）。開 **[I043](issues/I043-current-month-ex-day-change-zero.md)**（S2，L1，diagnosed，方案 A：`X` → NULL、刪當月 raw 重爬；上櫃兩條路徑待查）。試跑：SQL 都可執行、沒有 WARN；還沒爬：C1、C2 INCONCLUSIVE、C3 FAIL 3、C4 FAIL 15；dry-run 15（MI_INDEX 已快取）。
- **修復佇列（給修復 agent，§7.4）**：**I043**（diagnosed，方案 A）；I041 傾向方案 B（只揭露），等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。
- **下一輪**：第 100 輪 → 先確認 TWSE 不再回 428（只 curl 一次），恢復就 `retry_failed.py raw_market_valuation_summary --apply --batch 5 --pause 3` 補 Q006 的 39 列、重跑 C2、C5；再跑最久未跑的 draft Q097。Q099 第一次執行要等 I043 修好，否則 C1 會 FAIL 3（先執行也可，記 FAIL 連到 I043）。

## 前次盤點發現（2026-12-05 第 98 輪指令 7，`snapshots/2026-12-05_1932.json`）

- **第 97 輪的提交**：`2ac853e`（CI 見下一輪）；第 96 輪 `1ff16f9` CI success。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 91.8%。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **挑題**：最久未跑的 draft [Q096](questions/Q096-current-month-ohlcv-vs-stock-day.md)：補爬當月日 K 13、月檔 3 列；**4／4 PASS**：上市當月日 K（MI_INDEX 路徑）對管線外 STOCK_DAY 12／12 完全相等；全表重疊日（11-30）6 檔兩張表完全相同；全表當月 30 根都在收盤後抓。draft → passing；2603 長榮短線轉強。
- **出題（指令 2）**：可跑的 draft 2 題（Q097、Q098），出了一題除息填息（日 K 除息前收盤、參考價 ⌊(前收 − 現金股利) × 100⌋ ÷ 100 對 TWT49U、除息日漲跌 NULL），試跑 C1、C2、C4 PASS、C3 缺 2317 股利（要先補 `company_finmind_list`）後，才發現 [Q092](questions/Q092-ex-dividend-gap-fill.md) 已問同一個填息決策（含除息前收盤對 TWT49U）、[Q051](questions/Q051-ex-dividend-day-reference.md) 已驗除息日漲跌 NULL 與參考價（±10%）：草稿刪掉、本輪不出題，README 指令 2 補「出題前先 grep 既有題目」。順帶確認：日 K `change` 全表 31 個 NULL 都是 STOCK_DAY 的 `X0.00`（除權息、減資等），TWT49U 參考價是**捨去**到 0.01（2317 240.828 → 240.82）。
- **修復佇列（給修復 agent，§7.4）**：沒有 diagnosed 的 issue 要修；I041 傾向方案 B（只揭露），等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。
- **下一輪**：第 99 輪是 3 的倍數 → 清空前重跑 Q006；可跑的 draft 仍是 2 題，第 99 輪要出題。

## 前次盤點發現（2026-12-05 第 97 輪指令 7，`snapshots/2026-12-05_1928.json`）

- **第 96 輪的提交**：`1ff16f9` CI success。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 91.8%。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **挑題**：最久未跑的 draft [Q095](questions/Q095-finmind-revenue-vs-mops-summary.md)：補爬月營收 8 列（FinMind 8 次）。**C1 原版 ERROR**：golden `value_k * 1000` 是 int4 相乘，超過 21 億溢位；草稿試跑時 golden join 不到列，乘法沒被算到。改成 `::bigint` 後 8／8 與 MOPS 彙總表完全相等（README 指令 2 補規則）。C2 年增率差 0.0035～0.0084：彙總表是**截斷**到 2 位，不是四捨五入，0.01 剛好涵蓋（寫進卡片已知限制）。draft → passing；2002 中鋼列入成長觀察。
- **出題（指令 2）**：可跑的 draft 2 題（Q096、Q097），出 [Q098](questions/Q098-otc-foreign-ownership-vs-tpex-openapi.md)（籌碼，上櫃 `foreign_ownership` 準確／一致／完整）：golden 是櫃買中心 OpenAPI `tpex_3insti_qfii`（管線打的是 `insti/qfii` 網頁，不同管道），4 檔各帶邊界：8450 上限 49.99%、4804 禁止投資（可投資 0、恆等式不成立，看備註）、8455 外資 87.78%、6488 對照。試跑：SQL 都可執行、沒有 WARN；C1 可比對 1（6488）0 違規、C2、C3 全表 372 列 0 違規（目前沒有禁止投資的列，分支要爬了 4804 才會用到）、C4 FAIL 3（還沒爬）；dry-run 3。
- **修復佇列（給修復 agent，§7.4）**：沒有 diagnosed 的 issue 要修；I041 傾向方案 B（只揭露），等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。
- **下一輪**：第 98 輪 → 最久未跑的 draft Q096。

## 前次盤點發現（2026-12-05 第 96 輪指令 7，`snapshots/2026-12-05_1925.json`）

- **第 95 輪的提交**：`80f84cb` CI success。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 91.8%（`raw_finmind_news` 30 列有 1 列 NULL：2603 2026-08-05 的 404，Q094 已知限制）。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **清空前 passing 重跑（第四題，輪號 3 的倍數）**：[Q004](questions/Q004-flow-foreign-institutional.md) **5／5 PASS**。三個 seed 都沒有 since／until，補上 2025-12-05 ～ 2026-12-05 後補爬法人 30、借券 27 列；清空前 I006、I007、I010 的修法在空資料庫重爬後仍成立。下一題（第 99 輪）Q006（Q005 C1 保留 FAIL，跳過）。
- **出題（指令 2）**：可跑的 draft 3 題（Q095、Q096、Q097），不用補。
- **修復佇列（給修復 agent，§7.4）**：沒有 diagnosed 的 issue 要修；I041 傾向方案 B（只揭露），等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。
- **流程**：§6.2 補「結果欄以最終結果開頭」（第 95 輪 Q094 C4 寫成 `FAIL → PASS` 被 quality_summary 算成 FAIL）。
- **下一輪**：第 97 輪 → 最久未跑的 draft Q095。

## 前次盤點發現（2026-12-05 第 95 輪指令 7，`snapshots/2026-12-05_1921.json`）

- **第 94 輪的提交**：`2f06696` → CI 8／8（run 47513998287）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.0%。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **挑題**：最久未跑的 draft [Q094](questions/Q094-news-heat-fetched-after-day-end.md)：補爬新聞 18 列；C1（全表新聞 raw 在取樣日結束後才抓）29 列 0 違規、C2、C3 PASS；**C4 原版 FAIL 1**：2603 2026-08-05（週三）FinMind 回 404（沒有新聞），卡片的已知限制預先寫了處理方式，改成同 Q061 C1 接受 404 後 PASS（draft → passing）。404 沒有管線外的來源確認。
- **出題（指令 2）**：可跑的 draft 2 題（Q095、Q096），出 [Q097](questions/Q097-otc-current-month-ohlcv-vs-trading-stock.md)（技術，上櫃 `ohlcv_daily_current` 準確／一致／完整／有效）：Q096 的上櫃版，當月日 K（TPEx dailyQuotes）對管線外下載的 tradingStock（3 檔 × 4 天，成交量是張、容差 500 股）；C2 把當月第一天的漲跌接回歷史表的前一交易日收盤（跨兩條路徑，全表）。預估補爬當月 15、月檔 2 列。
- **修復佇列（給修復 agent，§7.4）**：沒有 diagnosed 的 issue 要修；I041 傾向方案 B（只揭露），等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。
- **下一輪**：第 96 輪是 3 的倍數 → 清空前重跑 Q004。

## 前次盤點發現（2026-12-05 第 94 輪指令 7，`snapshots/2026-12-05_1917.json`）

- **前兩輪的提交**：第 92 輪 `3606e82` → CI 8／8（run 47513535202）；第 93 輪 `da6dba7` → CI 8／8（run 47513687353）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.0%。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **挑題**：最久未跑的 draft [Q093](questions/Q093-dealer-hedge-share-twt43u.md)：**4／4 PASS**（draft → passing），補爬法人 12 列；自營商三欄對 TWT43U 8／8 完全相等；四檔都是避險盤主導。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q094、Q095），出 [Q096](questions/Q096-current-month-ohlcv-vs-stock-day.md)（技術，`ohlcv_daily_current`／`ohlcv_daily` 準確／一致／完整／時點正確）：當月日 K（I021 的 MI_INDEX 日檔路徑）對管線外下載的 STOCK_DAY（3 檔 × 4 天）；db/poc/README 寫「月份結束後同一天兩張表值相同、UNION 去重」但沒有斷言守住，C2 對全表重疊日逐欄比對；C4 把 Q065 C1 的收盤後才抓擴成當月表全表。預估補爬當月 13、月檔 3 列。
- **修復佇列（給修復 agent，§7.4）**：沒有 diagnosed 的 issue 要修；I041 傾向方案 B（只揭露），等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。
- **下一輪**：第 95 輪跑 Q094；第 96 輪清空前重跑 Q004。

## 前次盤點發現（2026-12-05 第 93 輪指令 7，`snapshots/2026-12-05_1915.json`）

- **第 92 輪的提交**：`3606e82`（CI 見下一輪）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.0%。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **清空前 passing 重跑（第三題，輪號 3 的倍數）**：[Q003](questions/Q003-quality-roe-debt.md) **4／4 PASS**。和 Q002 一樣，卡片 crawl 沒有 `since`（會從 2012 年的舊年度吃 budget），補上 since／until 後補爬財務分析 14、季報 26 列（MOPS 40 次）。清空前的卡片普遍有這個問題（只補差額時不需要 since），之後重跑每題都要先檢查。下一題（第 96 輪）Q004。
- **出題（指令 2）**：可跑的 draft 3 題（Q093、Q094、Q095），不用補。
- **修復佇列（給修復 agent，§7.4）**：沒有 diagnosed 的 issue 要修；I041 傾向方案 B（只揭露），等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。

## 前次盤點發現（2026-12-05 第 92 輪指令 7，`snapshots/2026-12-05_1912.json`）

- **第 91 輪的提交**：`efe121b` → CI 8／8（run 47513286480）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.0%。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **挑題**：最久未跑的 draft [Q092](questions/Q092-ex-dividend-gap-fill.md)：**5／5 PASS**（draft → passing），補爬日 K 6 個月；2412、2886 填息，2603 未填息。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q093、Q094），出 [Q095](questions/Q095-finmind-revenue-vs-mops-summary.md)（成長，`monthly_revenue` 準確／時點正確／完整）：FinMind 月營收對公開資訊觀測站上市公司月營收彙總表（`t21sc03_115_9`，官方靜態頁，和 FinMind 獨立），4 檔沒驗過的傳產（台泥、統一、中鋼、統一超）；`monthly_revenue` 的準確性原本只有 Q043 一條（新聞轉載）。C3 把 Q013 C4 的 PIT 擴成全表。預估補爬 FinMind 8 次。`monthly_revenue` 清空後 0 列，試跑時 C2、C3 是空檢查，執行後才算數。
- **修復佇列（給修復 agent，§7.4）**：沒有 diagnosed 的 issue 要修；I041 傾向方案 B（只揭露），等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。
- **下一輪**：第 93 輪是 3 的倍數 → 清空前重跑 Q003。

## 前次盤點發現（2026-12-05 第 91 輪指令 7，`snapshots/2026-12-05_1908.json`）

- **前兩輪的提交**：第 89 輪 `5a42a50` → CI 8／8（run 47512710419）；第 90 輪 `1a5522e` → CI 8／8（run 47512901041）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.0%。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **挑題**：最久未跑的 draft [Q091](questions/Q091-otc-valuation-yield-vs-dividend.md)：**4／4 PASS**（draft → passing），補爬估值 2、FinMind 股利歷史 3、股利事件 7 列；5347 殖利率 3.55% 列入高殖利率名單。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q092、Q093），出 [Q094](questions/Q094-news-heat-fetched-after-day-end.md)（事件，`finmind_news` 完整／時點正確／唯一／可取得）：新聞 raw 的**實際抓取時間**要晚於取樣日結束（`job_control.fetch_record`，全表），把 I037「同類但未修」的方案 B 風險（月取樣上限 `CURRENT_DATE`，當天抓的新聞數是半天的值）變成斷言，不再只靠卡片的 `until: yesterday`。負對照：門檻放寬到 30 天會抓到 2330 2026-11-05（12-05 抓）。維度矩陣只剩結構性空格；`finmind_news` 斷言數全表次少（8 條）。預估補爬 FinMind 18 次。
- **修復佇列（給修復 agent，§7.4）**：沒有 diagnosed 的 issue 要修；I041 傾向方案 B（只揭露），等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。
- **下一輪**：第 92 輪跑 Q092；第 93 輪清空前重跑 Q003。

## 前次盤點發現（2026-12-05 第 90 輪指令 7，`snapshots/2026-12-05_1906.json`）

- **前兩輪的提交**：第 88 輪 `2a74be9` → CI 8／8（run 47512368134）；第 89 輪 `5a42a50`（CI 見下一輪）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.0%。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **清空前 passing 重跑（第二題，輪號 3 的倍數）**：[Q002](questions/Q002-growth-revenue-momentum.md) **7／7 PASS**。卡片 crawl 的月營收、季報 seed 都沒有 `since`，由舊到新排序時 budget 會先被 2010 年起的舊月份吃掉，補上 since 後補爬月營收 32、季報 3 列（MOPS 35 次）。2330 近 3 月 YoY 平均 55.9% → 列入成長觀察。下一題（第 93 輪）Q003。清空前的 passing 還有 55 題；照每 3 輪一題的速度要約 165 輪才跑完。
- **出題（指令 2）**：可跑的 draft 3 題（Q091、Q092、Q093），不用補。
- **修復佇列（給修復 agent，§7.4）**：沒有 diagnosed 的 issue 要修；I041 傾向方案 B（只揭露），等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。

## 前次盤點發現（2026-12-05 第 89 輪指令 7，`snapshots/2026-12-05_1902.json`）

- **第 88 輪的提交**：`2a74be9`（CI 結果見下一輪）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.0%。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **挑題**：最久未跑的 draft [Q090](questions/Q090-valuation-yield-vs-dividend-table.md)：**4／4 PASS**（draft → passing），補爬估值 2 列；2603 殖利率 6.18% 列入高殖利率名單。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q091、Q092）＜ 3，出 [Q093](questions/Q093-dealer-hedge-share-twt43u.md)（籌碼，`institutional_net_buy_sell` 準確／一致／時點正確／完整）：自營商自行買賣、避險、合計對 TWSE TWT43U（另一張報表，2 天 × 4 檔，2026-12-05 下載）；維度矩陣只剩 `financial_yearly_yfinance` 的結構性空格，改補出題分數最高的時點正確性與這張表較少的拆欄準確性。預估補爬 12 列（T86 約 3 次）。試跑時 C2 的第一版把 `market` 寫成 `'twse'`（實際是 `'上市'`）變成空檢查，README 指令 2 補「篩選值先 SELECT DISTINCT、數條件成立的列數」。
- **修復佇列（給修復 agent，§7.4）**：沒有 diagnosed 的 issue 要修；I041 傾向方案 B（只揭露），等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。
- **下一輪**：第 90 輪是 3 的倍數 → 清空前重跑 Q002。

## 前次盤點發現（2026-12-05 第 88 輪指令 7，`snapshots/2026-12-05_1901.json`）

- **第 87 輪的提交**：`607d02d` → CI 第一次 `test-upstream` FAIL（TPEx `Name or service not known`，runner DNS），rerun 變成 TWSE／MOPS 307、TPEx HTML 封鎖頁（本機同 URL 200），第二次 rerun 8／8 通過（run 47511356538）。其餘 7 個 check 每次都過；本次只改 `verify_questions/`。README 指令 8 第 5 步補「兩次都是上游環境類就先做下一輪、邊做邊 rerun」。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.0%；Q001 補爬帶進估值 110、日 K 2,161、外資持股 180、季報 41 列。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：沒有 deployed 未驗證的 fixes。
- **清空前 passing 重跑（第一題）**：[Q001](questions/Q001-valuation-per-percentile.md) **6／6 PASS**（last_run 2026-12-02 → 12-05）。卡片 crawl 補上 C6 要的 MOPS 季報 seed（清空前 pop 已有、卡片沒寫），budget 改成從空資料庫的數字；C6 的新規則（股本變動 ≤ 0.5% 才判，I036 後）第一次執行：可比對 69、不可判定 36。下一題（第 90 輪）是 Q002。
- **出題（指令 2）**：可跑的 draft 有 3 題（Q090、Q091、Q092），不用補。第 89 輪跑 Q090。
- **修復佇列（給修復 agent，§7.4）**：沒有 diagnosed 的 issue 要修；I041 傾向方案 B（只揭露），等使用者決定。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。

## 前次盤點發現（2026-12-05 第 87 輪指令 7，`snapshots/2026-12-05_1848.json`）

- **第 86 輪的提交**：`3465f84` → CI 全過（run 47511011553）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.0%（不變）。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：本輪 I040：重跑 [Q073](questions/Q073-finmind-ttm-eps-year-start.md) **5／5 PASS**，新增 C5（EPS TTM 最多 2 位，FinMind＋yfinance 季表、年表全表，11 個值 0 違規）；**[I040](issues/I040-ttm-float-sum-noise.md) closed**。第 84–87 輪把修復 agent 上線的 I037、I038、I039、I040 全部驗證關單，各加一條全表防線。
- **未結 issue 只剩 [I041](issues/I041-t51sb02-eps-margin-mismatch-nci.md)**（S3，L0，MOPS 財務分析頁 5347 的 EPS、純益率對不上損益表；傾向方案 B 只揭露，修復 agent 跳過）。要不要改成只揭露後關單，請使用者決定。
- **清空前 passing 重跑**：第 84 輪起因修復同步優先順延了 4 輪；deployed 的 fixes 已清空，**第 88 輪插入**（`last_run` 早於清空日的 passing 裡 ID 最小的 Q001），之後回到輪號 3 的倍數（90、93…）。
- **出題（指令 2）**：可跑的 draft 有 3 題（Q090、Q091、Q092），不用補。
- **修復佇列（給修復 agent，§7.4）**：沒有 diagnosed 的 issue 要修。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。

## 前次盤點發現（2026-12-05 第 86 輪指令 7，`snapshots/2026-12-05_1843.json`）

- **第 85 輪的提交**：`f0675ee` → CI 全過（run 47510590519）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 92.0%（不變）。
- **PIT 稽核（指令 9）**：exit 0。
- **修復同步**：本輪 I039（使用者決定方案 A）：重跑 [Q069](questions/Q069-yfinance-quarterly-net-income.md)，**C1 FAIL 5／5 → PASS**；新增 C7（yfinance 最新一季 EPS 對 MOPS 同季差 ≤ 0.01，全表）**FAIL 1／8**：2317 2026Q2 4.24 vs 4.28。這是 `epsActual` 不是公司公布值的已知限制（使用者看過對照後選 A），保留 FAIL 作監控、寫進問題卡；**[I039](issues/I039-yahoo-dropped-basic-eps-rows.md) closed**。Q069 狀態維持 failing，但唯一的 FAIL 是保留的，挑題時視同 passing（同 Q005）。**C7 的門檻（0.01）若要放寬，或要把它改成不計 FAIL 的揭露，請使用者決定。**
- **還有 deployed**：I040（Q073），下一輪處理；之後插清空前 passing 的重跑（從 Q001 起）。
- **出題（指令 2）**：可跑的 draft 有 3 題（Q090、Q091、Q092），不用補。
- **修復佇列（給修復 agent，§7.4）**：沒有待修的 diagnosed issue（I040 deployed 待驗證）；I041 傾向方案 B（只揭露，屬文件，修復 agent 跳過）。
- **挑題時跳過**：Q005（C1 保留 FAIL）、Q069（C7 保留 FAIL）、Q084（依賴 I041）。

## 前次盤點發現（2026-12-05 第 85 輪指令 7，`snapshots/2026-12-05_1838.json`）

- **第 84 輪的提交**：`7445965` → CI 全過。修復 agent 之後推了 I039 的上線紀錄（`e6d1796`、`f2ca9e2`，deployed），CI 全過。等 CI 的方法改了：`gh run list --commit` 回空陣列，改依 `headSha` 找（README §11.0 第 7 條）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.8% → 92.0%：`raw_quarterly_financials_yfinance` 0% → 50%（I039 方案 A 上線，5／10 列有 EPS），`raw_yearly_financials_yfinance` 仍 0%。
- **PIT 稽核（指令 9）**：exit 0（K1 0、K2 0、K3b 0、K5 0）。
- **修復同步**：本輪 I038：重跑 [Q067](questions/Q067-product-mix-shift-filer-freeze.md) **6／6 PASS**，新增 C6（申報清單掃描範圍不含期限未過的月份，hidden＋pop；負對照：今天換成 11-01 會抓到 11510）；**[I038](issues/I038-product-revenue-filer-list-frozen-before-deadline.md) closed**。還有 deployed：I039（Q069）、I040（Q073），各一輪。
- **清空前 passing 重跑**：第 84 輪順延到本輪，修復同步優先，再順延；I039、I040 處理完後的第一輪插入（從 Q001 起）。
- **出題（指令 2）**：可跑的 draft 有 3 題（Q090、Q091、Q092），不用補。
- **修復佇列（給修復 agent，§7.4）**：沒有待修的 diagnosed issue（I039、I040 已 deployed 待驗證）；I041 傾向方案 B（只揭露，屬文件，修復 agent 跳過）。

## 前次盤點發現（2026-12-05 第 84 輪指令 7，`snapshots/2026-12-05_1824.json`）

- **第 83 輪的提交**：`45be425` → PR #82 全過。修復 agent 之後推了 I037（`f9e4b3b`、`b3adfad`）、I038（deployed，CI 紀錄 `e7c00bf`）、I039（`9024327` blocked → 使用者決定方案 A，`942714e` fixing）、I040（`6488ad0`、`6146a10`、`4eb7a61`，deployed），CI 都通過。
- **使用者決定（§10.7 第 8 條）**：每 3 輪插一題清空前的 passing 重跑（輪號 3 的倍數；修復同步優先時順延一輪）；README 指令 7 新增「重跑清空前的 passing」。本輪 84 被修復同步用掉，順延到第 85 輪（第 85 輪若還有 deployed 的 fixes，修復同步仍優先）。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.8%；`raw_foreign_ownership` 98.4% → 100.0%（I037 修後重爬）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **修復同步**：deployed 有 I037、I038、I040，一輪處理一個 issue，本輪 I037：重跑 [Q010](questions/Q010-financial-holding-valuation.md) **7／7 PASS**，新增 C6（`raw_foreign_ownership` 沒有 NULL，全表）、C7（外資持股資料日落後 ≤ 12 天，全表）；**[I037](issues/I037-mi-qfiis-today-empty-body-frozen.md) closed**。方案 B（月取樣上限 `CURRENT_DATE`）沒有凍結證據，記在 I037「同類但未修」，不另開。下一輪：I038（Q067）、再下一輪 I040（Q073）。
- **I039**：使用者決定走方案 A（`earnings_history.epsActual` 補 EPS，對不上的季度揭露為已知限制）；修復 agent `942714e` 實作中（fixing）。Q069 仍依賴 I039，跳過。
- **出題（指令 2）**：可跑的 draft 有 3 題（Q090、Q091、Q092），不用補。
- **修復佇列（給修復 agent，§7.4）**：I039 進行中（方案 A）；I041 傾向方案 B（只揭露，屬文件，修復 agent 跳過）。

## 前次盤點發現（2026-12-05 第 83 輪指令 7，`snapshots/2026-12-05_1537.json`）

- **第 82 輪與流程拆分的提交**：`f0f8e1f`（第 82 輪）、`3aec60b`（README §11.0 兩 agent 分工、`agent_lock.py`）→ PR #82，都 8／8 通過。修復 agent 的 `c1626b6`、`51dce2d`（I042）也都通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.8%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **修復同步（§11.0 第 6 條，第一次）**：`fixes/I042.md` 是 deployed（修復 agent 15:15 重啟 API、刪 3718 2026-09 重爬，唯讀重跑 Q085 5／5）。本輪挑題改成重跑 found_by 的 [Q085](questions/Q085-otc-holding-company-code-change.md)，補爬與斷言持有 verify 鎖：**6／6 PASS**，C1 2／2、C4 接上（原 FAIL／INCONCLUSIVE），決策從「資料不足」變 −6.23% 降低權重。**[I042](issues/I042-tpex-trading-stock-first-day-asterisk-dropped.md) closed**。依 fixes 檔「給驗證 agent」：Q085 新增 C6（全表上市／上櫃月日 K 第一筆＝上市日，涵蓋 3718、7710）；README §7.3 補「先 grep API log 的 `only .* parsed`」；借券、外資持股的同類日期解析記在 issue。
- **出題（指令 2）**：可跑的 draft 有 3 題（Q090、Q091、Q092），不用補。
- **修復佇列（給修復 agent，§7.4）**：I038、I039（S2，完整性）、I037（S2，可取得性）；I037＋I038 建議同一次修（方案 B＋A）；I039＋I040 同一次修（同一組 TTM 函式）；I041 依 Q087 結果傾向方案 B（只揭露，屬文件，修復 agent 跳過）。

## 前次盤點發現（2026-12-05 第 82 輪指令 7，`snapshots/2026-12-05_1429.json`）

- **第 81 輪提交**：`d24951d` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.8%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（I039）、Q084（I041）、Q085（I042）跳過；執行最舊的可跑 draft [Q089](questions/Q089-twse-ipo-first-day.md)（第一次）。**5／5 PASS**：上市首日 10-27 有列（漲跌 NULL，STOCK_DAY `X0.00`），三天價量對 MI_INDEX、25 個交易日都有、24 天漲跌接前日收盤、上市日對 ISIN。**I042 只在上櫃**：TWSE 首日日期沒有星號，這條路徑正常。首日收盤抱到 11-30 −24.7% → 新股首日不追價規則成立。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q090、Q091），補 1 題：**[Q092](questions/Q092-ex-dividend-gap-fill.md)**（收益；除息後填息）。golden：TWT49U 除權息前收盤價（Q090 同一份）、MI_INDEX 除息日價量、FMTQIK 交易日曆（窗口內平日休市 06-19、07-10、09-25、09-28）；漲跌連續性排除除息日（基準是參考價）。
- **建議修復順序（§7.4）**：I042 先修（S2，改動小）；I037＋I038 同一次修；I039＋I040 同一次修；I041 傾向方案 B（只揭露）。

## 前次盤點發現（2026-12-05 第 81 輪指令 7，`snapshots/2026-12-05_1423.json`）

- **第 80 輪提交**：`3f310f6` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.8%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（I039）、Q084（I041）、Q085（I042）跳過；執行最舊的可跑 draft [Q088](questions/Q088-sbl-september-loans-returned.md)（第一次；資料出題時已在庫，dry-run 0）。**4／4 PASS**：9/1–9/4 的 61 列還券合約都對得上 TWSE 歷史借券成交明細，9 月還券合計不超過借出；`sbl_history` 第一次有管線外 golden 的準確性斷言。2330 9 月借出只還 29.2% → 降低權重。觀察：t13sa710 標費率異動（`**`）的兩筆，兩頁都記 0.25%，看不出是異動前還是後的費率；run 紀錄與卡片都改成不下判斷（第一版寫成「還券明細不反映異動」，沒有根據）。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q089、Q090），補 1 題：**[Q091](questions/Q091-otc-valuation-yield-vs-dividend.md)**（收益；Q090 的上櫃版）。golden 是 TPEx 除權除息計算結果表 `bulletin/exDailyQ`；6488 半年配，股利年度歸屬寫成「推測」，執行時確認。第一次 dry-run 股利事件 pending 0（「hidden 沒有 … 的列」），是因為上櫃三檔的 FinMind 股利歷史還沒爬，crawl 補上 `company_finmind_list`。
- **流程文件**：README 指令 2 的 dry-run 規則補「pending 0 且說明是 hidden 沒有列＝上游母體沒爬」。
- **建議修復順序（§7.4）**：I042 先修（S2，改動小）；I037＋I038 同一次修；I039＋I040 同一次修；I041 傾向方案 B（只揭露）。

## 前次盤點發現（2026-12-05 第 80 輪指令 7，`snapshots/2026-12-05_1417.json`）

- **第 79 輪提交**：`d101d6d` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.8%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（I039）、Q084（I041）、Q085（I042）跳過；執行最舊的可跑 draft [Q087](questions/Q087-nci-companies-t51sb02-consistency.md)（I041 的範圍掃描，第一次）。標題原本寫「EPS 年增」、決策是下半年 vs 上半年，執行前改標題。**4／4 PASS**：統一、遠東新、中鋼的財務分析頁 EPS（3.45／1.55／−0.29）和季報四季加總完全相同，純益率 4.64／6.66 相同、2002 −1.26 vs −1.11（差 0.15 < 0.2）。→ **「MOPS 對非控制權益大的公司系統性用錯口徑」不成立**，I041 可比 9 家只有 5347 一家，比較像個案；I041 的同類掃描、影響段已更新，修復方案傾向 B（只揭露）。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q088、Q089），補 1 題：**[Q090](questions/Q090-valuation-yield-vs-dividend-table.md)**（收益）。收盤價 × 殖利率（TWSE BWIBBU）對股利表（FinMind）同一股利年度的現金股利合計，季配的 2330 要四季相加，抓股利年度對錯；股利表息值另對 TWT49U 7 個除息。出題時發現 **TWT49U 息值是捨去到 6 位**（5.00001754 → 5.000017），門檻照捨去寫；crawl 的 seed 名稱寫錯（`dividend_list`）是 `crawl_card.py --dry-run` 才報出來，run_checks 試跑不會。
- **流程文件**：README 指令 2 加「crawl 段也要 dry-run 一次確認 seed 名稱」；§7.2 捨入規則補 TWT49U 捨去到 6 位。
- **建議修復順序（§7.4）**：I042 先修（S2，改動小）；I037＋I038 同一次修；I039＋I040 同一次修；I041 依 Q087 結果傾向方案 B（只揭露）。

## 前次盤點發現（2026-12-05 第 79 輪指令 7，`snapshots/2026-12-05_1410.json`）

- **第 78 輪提交**：`89d0c72` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.8%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0；K4 2026-05-05 母體 1,074（TWSE 當日 1,072，已下市 3 檔中 1 檔當天有估值）。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（I039）、Q084（I041）、Q085（I042）跳過；執行最舊的可跑 draft [Q086](questions/Q086-distressed-delisting-full-delivery.md)（第一次）。執行前依第 78 輪新增的 README §7.2 把決策 SQL 的 inner join 改成 LEFT JOIN。**4／4 PASS**：全額交割、分盤交易的 26 個交易日都有日 K（17 天一價到底）、停在最後交易日、三天價量和 MI_INDEX 完全相等、估值收盤接得上日 K；05-14 → 06-22 −79.7%，「公告當天出場」規則有效。觀察：出題時引新聞說「淨值為負」並推測 PBR 會是 NULL，實際 PBR 6.8／4.07／8.55（隱含每股淨值 5.11 → 0.66），和 TWSE 個股月查詢原頁相同；管線沒錯，卡片改成「新聞稱」並在已知限制寫實測值（未查證的卡片說法不當成事實，第 72 輪起的做法）。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q087、Q088），補 1 題：**[Q089](questions/Q089-twse-ipo-first-day.md)**（事件；上市新股 7710 東擎）。維度矩陣只剩 `financial_yearly_yfinance` 的結構性空格，改出「同一張表多一種情境」：I042 是上櫃首日被丟，這題驗上市首日（STOCK_DAY 首日漲跌 `X0.00`）作為對照組，另加漲跌＝當日收盤 − 前日收盤的列錯位檢查。golden：MI_INDEX 3 天、FMTQIK 交易日曆、ISIN 上市日。
- **建議修復順序（§7.4）**：I042 先修（S2，改動小）；I037＋I038 同一次修；I039＋I040 同一次修；I041 等 Q087 量出範圍。

## 前次盤點發現（2026-12-05 第 78 輪指令 7，`snapshots/2026-12-05_1356.json`）

- **第 77 輪提交**：`8eb2450` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.8%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（I039）、Q084（I041）跳過；執行最舊的可跑 draft [Q085](questions/Q085-otc-holding-company-code-change.md)（第一次）。C2、C3、C5 PASS；C1 第一次跑 2 列違規，分成兩件事：(1) 5371 成交量 2,135,000 vs 2,134,870 是**斷言錯**：tradingStock 只給千股，README §7.1 已寫明（Q060），出題時仍寫成完全相等 → 改成容差 500 股；(2) 3718 首日 2026-09-03 **整列缺**：raw JSON 從 09-04 開始，上游原頁有這一列但日期是 `115/09/03*`（另一檔新上櫃股 7869 也是；一般月份沒有星號，TWSE 首日也沒有），`_parse_roc_slash` 解析失敗就 continue → L1，開 **[I042](issues/I042-tpex-trading-stock-first-day-asterisk-dropped.md)**（S2，完整性）。C4 因此 INCONCLUSIVE。決策 SQL 原本是 inner join，缺列時回 0 列、「資料不足」分支出不來，改成 LEFT JOIN；外部 golden 算出的首日報酬 −6.23%。3718 的 09-05 估值整列 NULL 是 TPEx 原頁 N/A（新控股公司還沒有財報），合法無資料。draft → failing。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q086、Q087），補 1 題：**[Q088](questions/Q088-sbl-september-loans-returned.md)**（籌碼；`sbl_history` 的準確性格原本是空的）。golden 是 TWSE 歷史借券成交明細 `SBL/t13sa710`（同一借券系統的另一個介面，管線用的是還券明細 t13sa870）：9 月 1–4 日三檔 45 組（成交日、方式、費率），還券明細 61 列都找得到、張數都沒超過借出；月合計也守住。資料出題時已在庫，試跑 4／4 0 違規。
- **流程文件**：README §7.2 加「決策 SQL 也從期待集合出發」（Q085 的 inner join）；§7.3 第 1 步加「缺列時先比 raw 與上游原頁的列數」（adapter 部分丟列沒有紀錄，I042）；§7.1 TPEx dailyQuotes 註記補上成交股數容差 500 股。
- **建議修復順序（§7.4）**：I042（S2，L1，改動小：日期解析去掉註記符號，並記錄部分丟列）可以先修；I037＋I038 同一次修；I039＋I040 同一次修；I041 等 Q087 量出範圍再選方案。

## 前次盤點發現（2026-12-05 第 77 輪指令 7，`snapshots/2026-12-05_1352.json`）

- **第 76 輪提交**：`42335de` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.8%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q084](questions/Q084-otc-annual-ratios-eps-margin.md)（第一次）。C3、C4 PASS；**C1、C2 FAIL，都是 5347 世界**：財務分析頁 EPS 4.22（公告與季報四季加總 4.30）、純益率 16.27%（季報營收加權 15.99%）。§7.3 分流：直接 POST MOPS t51sb02 原頁就是這兩個值（不是暫時性、adapter 21 欄對位正確、golden 口徑沒錯）→ L0，開 **[I041](issues/I041-t51sb02-eps-margin-mismatch-nci.md)**（S3，準確性）。數字關係顯示財務分析頁的純益率像用歸屬母公司淨利、EPS 像用合併淨利，和損益表口徑相反；5347 是 6 家可比裡唯一非控制權益明顯的（VSMC 60%）。draft → failing；之後挑題依「依賴未修 issue」跳過，和 Q069 同。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q085、Q086），補 1 題：**[Q087](questions/Q087-nci-companies-t51sb02-consistency.md)**（體質；I041 的範圍掃描）。挑子公司多、非控制權益大的統一、遠東新、中鋼，比財務分析頁和季報四季的 EPS、純益率；三家都一致代表 I041 可能只是 5347 的申報問題，都不一致代表 MOPS 的系統性口徑。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039＋I040 同一次修（同一組 TTM 函式）；I041 先等 Q087 量出範圍再選方案（A 新增損益表 EPS 欄位／B 只揭露）。

## 前次盤點發現（2026-12-05 第 76 輪指令 7，`snapshots/2026-12-05_1349.json`）

- **第 75 輪提交**：`0f1580e` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.8%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q083](questions/Q083-otc-monthly-revenue-announcements.md)（第一次）。年增率 2／2、完整性、可用日都 PASS。**C1 第一次 FAIL**：5347 9 月 DB 59.037 億，中時寫 59.03 億（捨去，不是四捨五入）。README §7.2 已寫「新聞金額容許一個最小單位」，出題時寫成半個單位 → 門檻寫錯，改成 100 萬重跑 PASS，draft → passing。README 指令 2 加一句提醒（Q074 同樣寫成半個單位，剛好沒踩到）。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q084、Q085），補 1 題：**[Q086](questions/Q086-distressed-delisting-full-delivery.md)**（事件；財務危機下市）。補 Q075、Q078 已知限制裡的「非併購下市」：森崴能源 2026-05-15 起全額交割＋分盤集合競價、06-23 終止上市。C2 用 TWSE FMTQIK 的交易日當期待集合（扣 06-19 端午），驗全額交割期間 26 個交易日的日 K 都在；C1 最後正常交易日（跌停一價到底）、全額交割首日、最後交易日對 MI_INDEX；出題時 C3（下市日對公告）已一致。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039＋I040 同一次修（同一組 TTM 函式）。

## 前次盤點發現（2026-12-05 第 75 輪指令 7，`snapshots/2026-12-05_1346.json`）

- **第 74 輪提交**：`b14b03b` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.8%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q082](questions/Q082-trading-halt-cross-table.md)（第一次）。5／5 PASS，draft → passing：玉山金、三商、三商壽 2025-11-05 停牌，三張表各自合理且一致（日 K「有列、成交 0、無價格」、估值回溯 11-04 且收盤對日 K、法人「有列、全欄 NULL、raw reason null」），停牌前後 9 個價量對 MI_INDEX 完全相同。2905 +5.30%、2867 +1.12% 正面，收購方 2884 −1.16%。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q083、Q084），補 1 題：**[Q085](questions/Q085-otc-holding-company-code-change.md)**（事件；上櫃換代號）。從 `delisted_company_list` 2025-06 起的 16 家找到 5371 中光電 2026-09-03 以 1 比 1 股份轉換成 3718 中光電投控：公司沒消失、代號換了，是倖存者偏差的另一種樣子。C4 用上游的漲跌欄驗「新碼首日參考價 = 舊碼最後收盤」（83.50），C5 驗新碼沒被回填舊歷史；出題時 C2（上下櫃日對公告）已 2／2。另外看到 6806 森崴能源、1589 永冠-KY 這類非併購下市，可做全額交割／暫停交易後下市的題目（Q075、Q078 已知限制提過）。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039＋I040 同一次修（同一組 TTM 函式）。

## 前次盤點發現（2026-12-05 第 74 輪指令 7，`snapshots/2026-12-05_1343.json`）

- **第 73 輪提交**：`63bc87e` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.8%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q081](questions/Q081-cht-q3-three-pipelines.md)（第一次）。季報營收與 EPS 2／2、產品別三個月加總對季報營收 2／2（2026Q3 67,593.17 百萬兩邊完全相同）都 PASS。**C2 第一次 FAIL**：yfinance 淨利 122.215 億對上，但讀的 pop `latest_quarter_date` 是 NULL。分流：那個欄位是 **EPS** 的季別（I039 證據段已寫），出題時誤當成淨利季別 → 斷言寫錯，改讀 raw `net_income` 的季別（Q071 同）。C4 的 yfinance 分支同樣讀錯，而且 `IS NOT NULL` 把兩列都濾掉，等於 0 列 = PASS，一併改。5／5 PASS，draft → passing。EPS +28.7% 列入，但主要是一次性收益。
- **流程文件**：I039 證據段補「欄位名容易誤用」；README §7.2 期待集合那條補「`IS NOT NULL` 篩選遇到整欄 NULL 也是 0 列 = PASS」。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q082、Q083），補 1 題：**[Q084](questions/Q084-otc-annual-ratios-eps-margin.md)**（體質；上櫃版的 Q076）。`financial_analysis` 的 EPS 準確性只驗過上市（Q012、Q076），本題補 6488 15.29、5347 4.30；C3 改成期待集合 LEFT JOIN（Q076 C3 直接查表，沒爬時 0 列 = PASS）。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039＋I040 同一次修（同一組 TTM 函式；I039 方案 B 若把 `latest_quarter_date` 改成淨利季別，Q081 這類誤用就不會發生）。

## 前次盤點發現（2026-12-05 第 73 輪指令 7，`snapshots/2026-12-05_1340.json`）

- **第 72 輪提交**：`5a66189` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.3% → 89.8%（`raw_institutional_net_buy_sell` 進來，23 個有列）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q080](questions/Q080-otc-institutional-flow-accuracy.md)（第一次）。3／3 PASS，draft → passing：上櫃四檔 8 列 × 7 欄和 TPEx 舊版三大法人明細完全相同，12 列各法人加總都等於合計。`institutional_net_buy_sell` 的準確性第一次涵蓋上櫃。5347、8069 降低權重，6488 列入觀察（11-05 合計是負的，只看合計會誤判外資方向）。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q081、Q082），補 1 題：**[Q083](questions/Q083-otc-monthly-revenue-announcements.md)**（成長；上櫃月營收）。上櫃月營收的準確性只有 Q064 一檔（3264），本題補 6488、5347 的公司公告月營收與年增率；6488 的邊界案例是 7 月火災後單月年增 11.2% 但前 10 月累計年減 3.1%。
- **流程觀察（README §10.7 第 8 條，新增）**：draft 先於 passing、指令 2 每輪補回 3 題，清空前的 passing 題在重建期間一直輪不到（77 題 passing 只有 Q010、Q061–Q080 是清空後跑的）。比例要使用者決定，沒有決定前照原規則。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039＋I040 同一次修（同一組 TTM 函式）。

## 前次盤點發現（2026-12-05 第 72 輪指令 7，`snapshots/2026-12-05_1335.json`）

- **第 71 輪提交**：`fd9fc15` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.3%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q079](questions/Q079-delisted-institutional-flow.md)（第一次）。C1 3／3 對 TWT38U／TWT44U；C3 下市後沒有列。**C2 第一次 1 列 FAIL**：2867 as_of 2025-11-05 全欄 NULL。§7.3 分流：raw `reason` 是 null（不是上游失敗），重打 T86 1,267 列沒有 2867，日 K 當天成交 0，新聞證實三檔因玉山金併購重大訊息全天停牌 → 現實如此，C2 期待集合扣掉停牌日（附出處），重跑 PASS，draft → passing，不開 issue。
- **附帶發現**：pop 表把停牌和上游失敗都存成全欄 NULL，只有 raw 的 `reason` 分得出；LEDGER 剖析基線那筆「8 檔小型股 2012–2017 待查」多了停牌這個可能解釋，已補註。README §7.2 期待集合那條補「扣掉個股停牌日」。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q080、Q081），補 1 題：**[Q082](questions/Q082-trading-halt-cross-table.md)**（事件；同一次停牌的三檔）。把分流時看到的停牌行為寫成斷言：日 K 停牌日成交 0、價格 NULL（C1 對 MI_INDEX 的 `--`；C2 全表規則）、估值回溯到 11-04 且收盤價對日 K（C3）、法人列存在但全欄 NULL 且 raw 不是 `upstream_error`（C4）、三檔 11 月日期集合相同（C5）。試跑抓到 `WARN §5.2`，補 C5。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039＋I040 同一次修（同一組 TTM 函式）。

## 前次盤點發現（2026-12-05 第 71 輪指令 7，`snapshots/2026-12-05_1332.json`）

- **第 70 輪提交**：`8589e50` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 89.3%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q078](questions/Q078-delisted-last-trading-day-ohlcv.md)（第一次）。3／3 PASS，draft → passing：三檔已下市股的日 K 都正好停在最後交易日（2888 30 天、2809 78 天、2867 299 天），最後一天價量對 TWSE MI_INDEX 完全相同，2025-06-05 收盤對估值表一致。Q075 名單抱到最後交易日：2809 +13.8%、2867 +85.5%、2888 −0.8%。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q079、Q080），補 1 題：**[Q081](questions/Q081-cht-q3-three-pipelines.md)**（成長；中華電信 2026Q3）。先試了大盤總市值的準確性（`market_valuation_summary` 只有 Q062 的家數），證交所只公布月底與週末的總市值，管線取樣在每月 5 日，對不上，放棄。改成同一家公司同一季三條管線互相印證：季報（t163sb06）營收與 EPS、yfinance 淨利對公司公布值，產品別月營收（t05st08）三個月加總對季報營收。試跑抓到 `make_date(numeric, …)` 型別錯與 `WARN §5.2`（第 70 輪改的 `grep` 看法有效），都在出題時修掉。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039＋I040 同一次修（同一組 TTM 函式）。

## 前次盤點發現（2026-12-05 第 70 輪指令 7，`snapshots/2026-12-05_1315.json`）

- **第 69 輪提交**：`0ba9903` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 88.8% → 89.3%（`raw_financial_analysis`、`raw_mops_quarterly_financials` 進來，22 個有列）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q077](questions/Q077-shipping-telecom-dividend-dates-accuracy.md)（第一次）。5／5 PASS，draft → passing：長榮、中華電兩條股利路徑的金額、除息日 4／4、FinMind 發放日 3／3 對公司公告；2603 −50.8% 降低殖利率權重。
- **補斷言**：執行時 `run_checks.py` 印 `WARN §5.2`（沒有完整性斷言）。出題時試跑用 `| tail` 截掉了印在標題前的警告；補 C5（兩條路徑的事件一一對上），README 指令 2 改成用 `grep -E 'WARN|^   C'` 看試跑結果。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q078、Q079），補 1 題：**[Q080](questions/Q080-otc-institutional-flow-accuracy.md)**（籌碼；上櫃四檔）。`institutional_net_buy_sell` 的準確性只有 Q040 的上市 15 列，估值、日 K 都有上櫃版（Q059、Q060），法人沒有。TPEx 新版的外資買賣超彙總介面試了 4 個路徑都不是買賣超（`insti/qfii` 是持股比例），改用舊版 `3itrade_hedge_result.php`：同一份統計的另一個介面，可能共用後端（已知限制）。C2 合計＝各法人加總（上游給的合計，adapter 不加總，查過原始碼）。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039＋I040 同一次修（同一組 TTM 函式）。

## 前次盤點發現（2026-12-05 第 69 輪指令 7，`snapshots/2026-12-05_1313.json`）

- **第 68 輪提交**：`b2d9576` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 88.8%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q076](questions/Q076-annual-ratios-eps-margin-cross-source.md)（第一次）。4／4 PASS，draft → passing：2412、2603 年度 EPS 對公司公布值；年度純益率（t51sb02）對四季季報營收加權（t163sb06）三檔差 ≤ 0.002pp。只有 2330 列入品質名單；觸發值抽查 ROE 35.39% 對台積電法說會 35.4% 一致。
- **更正出題時的判斷**：Q076 出題時以為 ROE 沒有口徑一致的公司公布值（看到第三方網站的 35.06%），執行後發現財務分析頁和法說會一致；卡片已知限制已改。教訓：第三方財經網站的比率是自己算的，不能拿來判斷「公司公布值口徑不同」，要找公司自己的數字。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q077、Q078），補 1 題：**[Q079](questions/Q079-delisted-institutional-flow.md)**（籌碼；Q075 名單當天的外資買賣超）。把倖存者偏差防線延伸到第三張市場表（估值 Q075、日 K Q078、法人 Q079）：C2 每月都有、C3 下市後沒有，C1 對 TWT38U／TWT44U（管線走 T86）。`institutional_net_buy_sell` 的時點正確性原本只有 Q040 C4。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039＋I040 同一次修（同一組 TTM 函式）。

## 前次盤點發現（2026-12-05 第 68 輪指令 7，`snapshots/2026-12-05_1309.json`）

- **第 67 輪提交**：`9af5b23` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 88.8%（不變）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q075](questions/Q075-delisted-financials-survivorship.md)（第一次）。3／3 PASS，draft → passing：三檔之後併購下市的金融股，2025-01-05 起到最後交易日的 36 個取樣日都有 PBR，下市後沒有列（seed 上界 `delisting_date − 1` 正確）。2025-06-05 PBR 0.83／0.99／0.81 都列入價值股名單；觸發值抽查 TWSE 個股 BWIBBU 介面 3／3 一致。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q076、Q077），補 1 題：**[Q078](questions/Q078-delisted-last-trading-day-ohlcv.md)**（估值；Q075 名單抱到最後交易日的報酬）。把倖存者偏差防線從估值延伸到日 K：C2 每檔最後一筆日 K 正好是最後交易日（下市月沒被截斷、停止買賣後沒有列），C1 最後一天的開高低收量對 TWSE MI_INDEX（管線的歷史日 K 走 STOCK_DAY）。出題時發現新聞寫三商壽最後交易日「平盤價 9.83」，證交所收盤是 9.70：盤中數字不能當收盤 golden，已寫進卡片邊界案例。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039＋I040 同一次修（同一組 TTM 函式）。

## 前次盤點發現（2026-12-05 第 67 輪指令 7，`snapshots/2026-12-05_1306.json`）

- **第 66 輪提交**：`207b40f` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 88.2% → 88.8%（`raw_yearly_financials` 6 列進來，21 個有列）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q074](questions/Q074-monthly-revenue-company-announcements.md)（第一次）。4／4 PASS，draft → passing：`monthly_revenue_twse` 第一次對公司公告，4 個月營收、3 個年增率都在公告精度內；2317 +12.66%、2330 +14.66% 列入短線營收動能名單，2412 −2.67% 不動作。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q075、Q076），補 1 題：**[Q077](questions/Q077-shipping-telecom-dividend-dates-accuracy.md)**（股利；長榮 32.5 → 16 元、中華電 5.0 → 5.2 元）。股利金額已有 Q014（證交所結果表 27 列），本題第一次驗**發放日**、第一次用公司公告驗 yfinance 路徑的除息日；試跑時 2412 兩個事件在兩條路徑都已對上。
- **流程文件**：出 Q076 時先用了法說會的 2330 EPS 66.25（稀釋），對照 README §7.2「定義相同」那段（MOPS 是基本 EPS 66.26）才拿掉，第 66 輪提交時的卡片還沒改；該段加「出題前先查本段」與「新聞的公告日 ≠ FinMind `announcement_date`」（Q077 出題時發現 2412 差 10 天）。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039＋I040 同一次修（同一組 TTM 函式，修好後重跑 Q069、`raw_yearly_financials` 6 列重爬）。

## 前次盤點發現（2026-12-05 第 66 輪指令 7，`snapshots/2026-12-05_1259.json`）

- **第 65 輪提交**：`e957072` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 88.2%（yfinance 財報 found=false，I039＋I016）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q073](questions/Q073-finmind-ttm-eps-year-start.md)（第一次）。4／4 PASS，draft → passing：FinMind 年初快照的最新一季 6／6 都是前一年 Q3；2330 TTM 61.20、單季 17.44、2317 單季 4.15 和公司公布值誤差 0。2330 +52.9% 列入年度成長名單、2317 +19.2% 不動作、2882 −13.8% 移出。
- **新 issue [I040](issues/I040-ttm-float-sum-noise.md)（S4 精確性）**：決策輸出的 TTM 是 `13.709999999999999`。`app/service.py` 的 `_ttm_value`、`_yf_anchored_ttm` 直接 `sum()` 4 個 float，6 列中 3 列帶雜訊；Q055 C1 只驗單季位數所以之前沒抓到。只診斷（指令 7 不跑指令 5），建議方案 A：回傳前 `round(x, 2)`，6 列重爬。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q074、Q075），補 1 題：**[Q076](questions/Q076-annual-ratios-eps-margin-cross-source.md)**（體質；2025 年 ROE／負債比）。`financial_analysis` 的準確性只有 Q012 的 EPS（2330、2317、2454），本題補 2412、2603 的公司公布 EPS，並加跨頁一致性：年度純益率（t51sb02）對四季季報（t163sb06）營收加權。ROE、負債比沒有口徑一致的公司公布值（台積電法說會 ROE 35.4% 和財報比率網站 35.06% 不同），不拿來當 golden；年報 PDF 本機沒有文字工具可讀，寫進已知限制。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039 方案 A 獨立（修好後重跑 Q069）；I040 可以和 I039 一起修（同一個檔案、同一組 TTM 函式，修好後 `raw_yearly_financials` 6 列重爬）。

## 前次盤點發現（2026-12-05 第 65 輪指令 7，`snapshots/2026-12-05_1256.json`）

- **第 64 輪提交**：`cd38454` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 88.2%（yfinance 財報 found=false，I039＋I016）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q072](questions/Q072-cht-segment-revenue-accuracy.md)（第一次）。3／3 PASS，draft → passing：中華電信產品別三個月加總 5／5 對上公司公布的事業群季營收；企業客戶 2026Q3 年增 8.2% → 不動作；國際電信 +6.6% 和公司新聞稿的「年增 6.6%」一致。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q073、Q074），補 1 題：**[Q075](questions/Q075-delisted-financials-survivorship.md)**（估值；2025-06-05 三檔之後併購下市的金融股）。依 §4.3 時點正確性的建議補「歷史橫斷面含已下市公司」：C2 從 golden 的最後交易日推期待集合（每月 5 日都要有 PBR），C3 守下市後沒有估值、資料日不晚於最後交易日；C1 下市日對證交所公告（出題時 3／3 已一致）。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039 方案 A 獨立（修好後重跑 Q069）。

## 前次盤點發現（2026-12-05 第 64 輪指令 7，`snapshots/2026-12-05_1253.json`）

- **第 63 輪提交**：`8147972` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 88.2%（同第 63 輪，原因是 yfinance 財報 found=false，I039＋I016）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q071](questions/Q071-yfinance-net-income-vs-company-reports.md)（第一次）。3／3 PASS，draft → passing：yfinance 2026Q3 單季淨利 3／3 在公司公布的歸屬母公司淨利 0.004 億內；營收 TTM 對 MOPS 四季合計差 < 0.001%。2317 +29.3%、2454 +14.6% 列入獲利動能觀察，6488 −60.3% 降低權重。出題時以為 6488 as_of 08-31 會是 NULL，實際只有 TTM 是 NULL、單季淨利有值（`_latest_quarter_value` 不需要 4 季），卡片已更正。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q072、Q073），補 1 題：**[Q074](questions/Q074-monthly-revenue-company-announcements.md)**（成長；10 月營收月增）。維度矩陣只剩結構性空格（`sbl_history` 準確性：TWSE 借券每日成交 `t13sa710` 也回空，確認沒有替代來源；`financial_yearly_yfinance` 要到 2027），所以改成「準確性最高、同一張表多一種 golden」：`monthly_revenue_twse` 第一次用公司公告（Q021、Q033 用 MOPS 原始頁），出題時 2317 已在庫的 10 月 1,305,319,612,000 元、年增 45.7304% 都和公告一致。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039 方案 A 獨立（修好後重跑 Q069）。

## 前次盤點發現（2026-12-05 第 63 輪指令 7，`snapshots/2026-12-05_1250.json`）

- **第 62 輪提交**：`c57fc8d` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變。**raw 平均 usable 98.0% → 88.2%**：第 62 輪 Q069 補的 yfinance 財報 9 列全部 `found=false`（季表 5 列 `eps_not_reported_on_yahoo`＝I039、1 列與年表 3 列 `outside_yahoo_window`＝I016 已知），兩個欄位各 0%，拉低平均；不是新的缺陷。I039 修好後季表的 5 列會變成 found。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029（使用者保留）、Q069（依賴未修的 I039）跳過；執行最舊的可跑 draft [Q070](questions/Q070-foreign-ownership-top20-accuracy.md)（第一次）。4／4 PASS，draft → passing：C1 外資持股數與比率 12／12 等於 TWSE「外資持股比率前二十名」；1590 −2.29pp → 降低權重，其餘不動作。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q071、Q072），補 1 題：**[Q073](questions/Q073-finmind-ttm-eps-year-start.md)**（成長；2330、2317、2882 年初 EPS TTM）。填 `raw_yearly_financials` 的及時性空格（C1：年初快照最新一季 = 前一年 Q3），並加一種 golden（C2：台積電新聞稿 TTM 61.20、2025Q3 17.44，鴻海 2025Q3 4.15；出題時直接打 API 2330 TTM 61.2、最新一季 17.44）。出題時發現 C1 原寫法在還沒爬時會「0 列 = PASS」，改成從期待的「股票 × 年」出發 LEFT JOIN，缺列也算違規。
- **流程改進**：指令 8 補上 runner DNS 解析失敗的例子（第 61 輪 `597960e`）。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039 方案 A 獨立（修好後重跑 Q069）。

## 前次盤點發現（2026-12-05 第 62 輪指令 7，`snapshots/2026-12-05_1244.json`）

- **第 61 輪提交**：`597960e` → PR #82：`test-upstream` 第一次 FAIL（`test_tpex_revenue_contract`：CI runner 解析 TPEx 網域失敗 `Name or service not known`，與本輪改動無關），`gh run rerun --failed` 後 8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 98.0%（18 個欄位有列）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029 跳過；最舊的可跑 draft 是 [Q069](questions/Q069-yfinance-quarterly-net-income.md)。5／6，**C1 FAIL 5／5**（淨利有值的列最新一季 EPS 全部 NULL，`eps_not_reported_on_yahoo`）→ draft → failing，issues 填 [I039](issues/I039-yahoo-dropped-basic-eps-rows.md)。I039 是出題時就診斷的已知 issue，C1 是預期中的 FAIL，本輪是它在 pop 的第一次重現；依挑題規則，Q069 在 I039 修好前跳過。決策只用淨利與營業利益率：2330、2454 列入成長觀察；6488 as_of 08-31 是 `outside_yahoo_window`（Yahoo 只留到 2025-12-31，補爬比期限晚三個月，I016 已知限制）→ 不動作。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q070、Q071），補 1 題：**[Q072](questions/Q072-cht-segment-revenue-accuracy.md)**（產業；中華電信企業客戶事業群年增）。主攻準確性：`product_revenue` 最後一個沒有 golden 的空格。2412 的產品別就是事業群，出題時直接打 API：產品別三個月加總和公司公布的事業群季營收 5 個值全部吻合（2025Q3 351.79／189.06／23.25 vs 351.8／189.1／23.3 億；2026Q2 個人家庭 357.26 vs 357.3；2026Q3 國際電信 24.78 vs 24.8）。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039 方案 A 獨立（修好後重跑 Q069）。

## 前次盤點發現（2026-12-05 第 61 輪指令 7，`snapshots/2026-12-05_1241.json`）

- **第 60 輪提交**：`7d42fe4` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 97.9%（17 個欄位有列）。**母體回補完成**（README §10.7 第 3 步）：背景回補 `company_list` 2,382 列（29 分鐘）、`company_basic_info_list` 1,959 列（25 分鐘，每列連帶 `raw_dividend_history_yfinance` 一次 API）；其餘是各題 crawl 先補的。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029 跳過；最舊的 draft 是 [Q062](questions/Q062-market-constituents-isin.md)：它只靠大盤 seed，不必等母體，先把 crawl 改成自足（budget 2 → 13）、加 `until: yesterday`，C4 上界改成「台北昨天」（I037 同類）。4／4 PASS，draft → passing：總列數 1,087 = ISIN 1,087；上市家數一年 +3.1%（1,052 → 1,085）→ IPO 熱潮（試跑 +3.4% 是 I033 修前）。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q069、Q070），補 1 題：**[Q071](questions/Q071-yfinance-net-income-vs-company-reports.md)**（成長；2317、2454、6488 2026Q3 單季淨利季增）。主攻準確性：`financial_quarterly_yfinance` 的準確性空格（C1：yfinance 單季淨利對公司法說會公布的**歸屬母公司**稅後淨利，3 列 golden；出題時直接打 API 三家都在 0.004 億內）；另補時點正確性（C2）與營收 TTM 對 MOPS 四季合計（C3，cross-source）。出題時確認 yfinance `Net Income` 是母公司口徑（2454 合併 281.99 億 vs 母公司 278.82 億）。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039 方案 A 獨立。

## 前次盤點發現（2026-12-05 第 60 輪指令 7，`snapshots/2026-12-05_1237.json`）

- **第 59 輪提交**：`d82de25` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變；raw 平均 usable 97.5%（產品營收 raw 加入，14 個欄位有列）。`company_basic_info_list` 回補中（+440）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029 跳過；Q062 等母體回補完；執行 [Q068](questions/Q068-dividend-yield-event-freshness.md)（第一次）。4／4 PASS，draft → passing：2330、2412、2886 近 12 個月殖利率 1.06%／3.23%／3.69%，都不到 4% → 不動作。兩條股利路徑的最新除息事件都在一個配息週期內（事件母體剛抓，還沒凍結過期）；公告日都早於除息日 15–23 天。抽查 2886 2025 年度現金股利 1.75 元相符。
- **出題（指令 2）**：可跑的 draft 只剩 Q069，補 1 題：**[Q070](questions/Q070-foreign-ownership-top20-accuracy.md)**（籌碼；3711、1590、6415、2923 外資持股比率）。§4 判讀已改成「準確性、時點正確性是主攻」，本題填 `foreign_ownership` 的準確性（C1：對 TWSE「外資及陸資持股比率前二十名」MI_QFIIS_sort_20，和管線的 MI_QFIIS 全市場表是不同 endpoint，12 列 golden）與時點正確性（C2）兩個空格。避開 I037：只用過去的取樣日（`until: yesterday`）。
- **建議修復順序（§7.4）**：I037＋I038 同一次修；I039 方案 A 獨立。

## 前次盤點發現（2026-12-05 第 59 輪指令 7，`snapshots/2026-12-05_1232.json`）

- **第 58 輪提交**：`a6a5a12` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變。`company_basic_info_list` 回補中（+396）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029 跳過；Q062 等母體回補完；執行 [Q067](questions/Q067-product-mix-shift-filer-freeze.md)（第一次）。5／5 PASS，draft → passing：2412 個人家庭占比 52.99% → 60.25%（+7.26pp）→ 業務結構在變（項目相同、「其他」大降，媒體報導 10 月手機銷售熱絡），2303、3711 不動作。C1 第一次守住 I038：3 包申報清單都在期限後才抓。抽查 2412 10 月營收 237.48 億相符。
- **出題（指令 2）**：可跑的 draft 只剩 Q068，補 1 題：**[Q069](questions/Q069-yfinance-quarterly-net-income.md)**（成長；2330、2454、6488 淨利 TTM 與營業利益率）。填 `financial_quarterly_yfinance` 6 個空格（完整、唯一、及時、有效、精確、合理）＋`financial_yearly_yfinance` 2 個（唯一、有效）。
- **新 issue（指令 4）**：出題時直接打 API 發現 **[I039](issues/I039-yahoo-dropped-basic-eps-rows.md)**（S2，完整性，L0＋L1）：Yahoo 季財報對台股拿掉「Basic EPS」列（yfinance 1.6.0 直接驗證，2330.TW、2454.TW 都沒有任何 EPS 列），yfinance 路徑的 EPS 全部 NULL；12-01 修 I016 時 1,536 列還有最新一季 EPS。`earnings_history.epsActual` 仍有最近 4 季（方案 A 的備援來源）。目前 0 列，Q069 C1 會在執行時 FAIL。剖析基線的 `latest_quarter_eps`（99.7% 合法）已加註。
- **建議修復順序（§7.4）**：三個 S2：I037＋I038 同一次修（取樣當下還沒定案），I039 方案 A（EPS 改用 earnings_history 備援）獨立；都需要使用者選方案。

## 前次盤點發現（2026-12-05 第 58 輪指令 7，`snapshots/2026-12-05_1228.json`）

- **第 57 輪提交**：`57d8fe5` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變。`company_basic_info_list` 回補中（+40）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029 跳過；Q062 等母體回補完；執行 [Q066](questions/Q066-food-industry-business-items.md)（第一次）。先把 crawl 改成自足（只補 golden 的 24 家，§10.7 第 6 步），不等全表回補。5／5 PASS，draft → passing：上市食品工業 24 家中 17 家登記 F203010（70.8%）→ 列入通路比較組；C1 母體對 ISIN 雙向 24／24，C2 1,988 家上市櫃基本資料全部 found。沒有 F203010 的 7 家裡，1702 南僑是控股公司（只有一般投資業），1256 是外國公司（`not_in_gcis`）。
- **出題（指令 2）**：可跑的 draft 只剩 Q067，補 1 題：**[Q068](questions/Q068-dividend-yield-event-freshness.md)**（股利；2330、2412、2886 近 12 個月殖利率）。填 3 個空格：`dividend` 及時性、精確性，`dividend_yfinance` 及時性。設計時發現兩條股利路徑的事件母體（`raw_dividend_history`、`_yfinance`）每檔只抓一次整段歷史就被 IMMV 凍結，之後的新除息事件要重抓歷史才會出現：C1、C2 用「最新事件距今天不超過一個配息週期」（季配 120 天、年配 400 天）守它；目前剛重建、還沒有症狀，所以不開 issue，等 C1／C2 第一次 FAIL 再診斷（和 I038 同類，可以一起考慮）。
- **流程改進**：`crawl_card.py` dry run 在「hidden 沒有 since 之後的列」時也要標「可能低估」（Q068 的 `dividend_event_list` 要等 `company_finmind_list` insert 才有列，原本只顯示「hidden 沒有」，看起來像卡片寫錯）。
- **建議修復順序（§7.4）**：I037、I038（都是 S2）同一次指令 5 修（I037 方案 B＋I038 方案 A）。

## 前次盤點發現（2026-12-05 第 57 輪指令 7，`snapshots/2026-12-05_1226.json`）

- **第 56 輪提交**：`d938283` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變。`company_basic_info_list` 回補中（每列連帶 `raw_dividend_history_yfinance` 打一次 API，所以約 40 列／分）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029 跳過；Q062 等母體回補完；執行 [Q065](questions/Q065-momentum-bar-record-time.md)（第一次）。6／6 PASS，draft → passing：2454 近 20 日 +13.57% → 列入動能觀察，2330、2317 不動作。**第一次用 `fetch_record.first_at` 守日 K 的記錄時間**（141 根都在收盤後才抓），月表與當月表 11-28 重疊 3 列量價相同。抽查 2454 11-06 收盤 3,390 與 Goodinfo 快照弱相符，12-04 INCONCLUSIVE。
- **出題（指令 2）**：可跑的 draft 只剩 Q066（Q062 等母體），補 1 題：**[Q067](questions/Q067-product-mix-shift-filer-freeze.md)**（產業；2303、2412、3711 第一大產品占比變動）。填 `product_revenue` 5 個空格：完整性（C1 申報清單期限後才抓，全表）、及時性（C2）、可取得性（C3）、精確性（C4）、合理性（C5 百分比加總 100 ± 0.1）。
- **新 issue（指令 4）**：出題時直接打 API 發現 **[I038](issues/I038-product-revenue-filer-list-frozen-before-deadline.md)**（S2，完整性）：`product_revenue_filer_scope_list` 上限是當月，12-05 的 11511 上市清單只有 13 家（10 月 143 家）、11512 是 `found: true` 的空清單；期限前爬到就被 IMMV 凍結，晚申報公司的產品營收永遠缺，`retry_failed.py` 也看不到。目前 0 列，還沒凍結；Q067 的 crawl 只補期限已過的 11508–11510。和 I037 同類（取樣「還沒定案」的日子），方案 A 是 scope 上限改成期限已過的月份。
- **流程改進**：`crawl_card.py` dry run 的「可能低估」改成只看真正的上游（經 raw 表遞迴、忽略 SQL 註解）：本輪 Q065 的 sbl、估值原本被誤標，Q067 的 `product_revenue_filer_list`（經 `raw_product_revenue_filers` 讀 scope）原本漏標。
- **建議修復順序（§7.4）**：I037、I038（都是 S2）都是「取樣當下還沒定案」，建議一起選方案：I037 方案 B（月取樣上限 `CURRENT_DATE - 1`）＋I038 方案 A（scope 上限期限已過的月）可以在同一次指令 5 修。

## 前次盤點發現（2026-12-05 第 56 輪指令 7，`snapshots/2026-12-05_1215.json`）

- **第 55 輪提交**：`64de3ec` → PR #82，8／8 通過。
- **盤點（指令 1）**：沒有新的全空欄位、實體重複不變。`company_list` 回補完成（2,392 列），`company_basic_info_list` 回補中。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029 跳過；Q062 要等母體回補完，執行 [Q064](questions/Q064-latest-quarter-revenue-freshness.md)（第一次）。5／5 PASS，draft → passing：三檔「最新一季 EPS 年增＋最新月營收年增」→ 列入成長觀察；freshness C1、C2 用台北日期算出應有的期別，第一次在 `monthly_revenue_twse`、`mops_quarterly_financials` 守住「資料夠新」。抽查 1101 兩季（−1.36／0.24 vs DB −1.35／0.25，累計相減捨入）與 2603 2025Q3 相符；2603 2026Q3 找不到公司公布值（INCONCLUSIVE）。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q062、Q065），補 1 題：**[Q066](questions/Q066-food-industry-business-items.md)**（產業；上市食品工業登記食品什貨零售的比例）。填 2 個空格：`company_basic_info_list` 可取得性（C2：1,988 家上市櫃公司的基本資料全部 found，**確認 `raw_company_info` 的 found=false 都是興櫃／下市代號**）、`company_business_items` 唯一性（同一代碼兩種敘述才算矛盾；完全相同的重複是上游合法重複，全表 16 家）。錯值防線 C1：母體對照 TWSE ISIN 的「食品工業」24 家（取得於 12:17）。
- **建議修復順序（§7.4）**：I037（S2，可取得性）方案 A 或 B，需要使用者選。

## 前次盤點發現（2026-12-05 第 55 輪指令 7，`snapshots/2026-12-05_1212.json`）

- **第 54 輪提交**：`980de9d` → PR #82，8／8 通過。
- **盤點（指令 1）**：和第 54 輪比沒有新的全空欄位、實體重複不變（基線）；`company_list` 背景回補中（`raw_company_info` 82.7%，found=false 都是興櫃／下市代號）。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。
- **挑題**：failing 的 Q005、Q029 跳過；draft 依 ID 執行 [Q063](questions/Q063-otc-quarterly-accuracy.md)（Q062 要等母體回補完）。crawl 區塊改自足（12 列 MOPS otc）。4／4 PASS，draft → passing：3105（+98%）、3264（+27%）獲利加速 → 列入觀察；5483、6488 轉弱。3264 EPS 3.10 抽查與鉅亨 CSIA 報告相符（只有一家轉載）。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q062、Q064），補 1 題：**[Q065](questions/Q065-momentum-bar-record-time.md)**（技術；2330、2317、2454 近 20 日漲跌）。填 2 個空格：`ohlcv_daily` 時點正確性（**第一次用記錄時間做 PIT**：每根日 K 的 `fetch_record.first_at` 要晚於該交易日 14:30，守住 `ohlcv_current_day_list` 上界 `CURRENT_DATE - 1` 的設計）、`sbl_history` 及時性（freshness，不期待今天的取樣日）。設計時發現 `ohlcv_current_day_list` 從「月初與 7 天前較早者」開始，月初會和上個月的月表重疊（12-05 時是 11-28）：C3 要求重疊日兩張表量價相同，否則 `UNION` 去不掉、同一天算兩次。
- **建議修復順序（§7.4）**：I037（S2，可取得性）方案 A 或 B，需要使用者選。

## 前次盤點發現（2026-12-05 第 54 輪指令 7，`snapshots/2026-12-05_1205.json`）

- **第 53 輪提交**：`242bec1` → PR #82：7／8 通過，`test-pipeline` 失敗（run 47476643490，`tests/pipeline/test_crawl_card.py` 收集時 `ModuleNotFoundError: yaml`：CI 用 `requirements-py311.txt`，沒有 PyYAML）。`1b2c2a9` 補上 PyYAML 後 8／8 通過；README 指令 8 第 1 步寫進「本機與 CI 的 requirements 不同」。
- **盤點（指令 1）**：和第 53 輪比，`company_list` 背景回補到 1,149 家；`raw_company_info` usable 83.0%（205 列 found=false，清空前 17.7%，同一類興櫃／下市代號，I014／I015 結構性）。實體重複回到清空前的基線（`company_business_items` 263 合法、`finmind_news` 2 合法）；沒有新的全空欄位。`http_log` 對經濟部 2,378 次全部 200。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 0。K3 回填比例 97–100%（本輪補的都是歷史取樣日，預期如此）；即時 6 個 URL（今天 12-05 的估值與 11-29 期限的季報）。
- **挑題**：failing 的 Q005、Q029 跳過（使用者保留）；draft Q061、Q062、Q063 都沒跑過，依 ID 執行 [Q061](questions/Q061-news-heat-availability.md)。crawl 區塊改成自足，**`crawl_card.py` 新增 `until`**：今天就是取樣日，FinMind 只收當天新聞，中午爬會凍結成半天的新聞數（補進 [I037](issues/I037-mi-qfiis-today-empty-body-frozen.md) 的同類掃描，方案 B 的理由多一條）。4／4 PASS，draft → passing；11-05 新聞 37 則 < 40（前 6 個月平均 × 1.5）→ 不判斷。
- **出題（指令 2）**：可跑的 draft 剩 2 題（Q062、Q063），補 1 題到 3 題：**[Q064](questions/Q064-latest-quarter-revenue-freshness.md)**（成長；2317、1101、2603 最新一季 EPS 與最新月營收年增）。填維度矩陣 2 個空格：`monthly_revenue_twse`、`mops_quarterly_financials` 的及時性（freshness，用台北日期與 seed 的期限算「應該已入庫」的期別）；錯值防線是季營收 vs 三個月月營收（不同申報、不同 adapter）；PIT：決策 T = 2026-12-05、只取 `available_date ≤ T`，C3 point-in-time。試跑時三檔都還沒爬，C1、C2、C4 FAIL 是「還沒爬」。
- **建議修復順序（§7.4）**：I037（S2，可取得性）方案 A（只對今天以後的空 body 回溯）或方案 B（月取樣 seed 上限改成台北時間昨天，一併解決當天新聞與盤中資料凍結），需要使用者選。

## 前次盤點發現（2026-12-05 第 53 輪指令 7，`snapshots/2026-12-05_1148.json`，資料庫清空重建後第一輪）

- **前置條件**：使用者清空 Docker（container 與 volume）後，依新的 [`SETUP.md`](../SETUP.md) 重建：poc 70、pop 70、hidden 27，`pop_definition_drift` 70／70 ok，離線與 SQL 測試 617 passed。MCP 已註冊但本 session 沒載入 tool，改用 `server.py` 函式；API 在 5002，`app/` 沒有未 commit 的改動。
- **盤點（指令 1）**：pop 總列數 117,314 → 9,855（只剩本輪補的根節點 seed 與母體），**是重建基準點，不是品質變化**（README §10.7）。全空欄位 0、實體重複 289 → 0 都是因為表是空的。`snapshot.py` 原本把 21 個 0 列的 raw 排除在平均之外、印出「usable 100.0%」，本輪改成同時印出 0 列欄位數，並在總列數掉到 10% 以下時標出重建。
- **PIT 稽核（指令 9）**：K1 0、K2 0、K3b 0、K5 未登記 0；K3、K4 沒有市場資料，空白。`fetch_record` 從 2026-12-05 起重新累計。
- **重建補爬**：根節點 seed 全部（`listed_company_list` 1,988、`delisted_company_list` 653、`chain_list` 47、`chain_info_list` 6,944）；`company_list` → `company_basic_info_list` 2,385 家在背景回補（row_cnt 20、間隔 2 秒）。
- **挑題**：failing 的 Q005、Q029 只剩使用者保留的 FAIL（跳過）；執行最舊的 draft [Q010](questions/Q010-financial-holding-valuation.md)。問題卡原本假設 2882 已有資料，改成從空資料庫也能跑（加 `foreign_ownership` 與 `since`）。5／5 PASS，draft → passing；2891 PER 是近 3 年中位數的 128% → 不追價（PER 15.44 對 TWSE 個股月查詢相符）。
- **新 issue**：[I037](issues/I037-mi-qfiis-today-empty-body-frozen.md)（S2，可取得性，L1＋L0，diagnosed）：今天是 12-05（週六、每月 5 日取樣日），TWSE MI_QFIIS 對今天的非交易日回空 body（過去的週末有「表頭、0 列」），adapter 的 I010 防線把它當成封鎖頁 → 502 → 3 列 NULL 凍結。同類掃描：BWIBBU、T86、t13sa870、TPEx qfii 都正確回溯，只有 MI_QFIIS。
- **補爬中的其他失敗**：MOPS 2886 三列 502（mopsov Unreachable Server）、正規化 IMMV 自己拿到 200（I011 型）。`retry_failed.py` 刪除被 rollback，照 §10.5 依序 `refresh_immv`，0 次 HTTP，NULL 3 → 0。
- **出題（指令 2）**：可跑的 draft 剩 3 題（Q061、Q062、Q063），不出新題。
- **流程改善**：`crawl_card.py` 自動補卡片股票的母體（`company_list` → `company_basic_info_list`），dry run 會標出因上游還沒 insert 而低估的 pending；README 新增 §10.7「資料庫被清空、沒有備份時」與指令 7 的清空後挑題規則（先重爬 `last_run` 早於清空日的 passing、這段期間不跑指令 6）；`tests/` 根目錄的 3 個工具測試不在任何 CI job 裡，搬進 `tests/pipeline/`。
- **建議修復順序（§7.4）**：I037（S2，可取得性：方案 A 只對「今天以後」的空 body 回溯，保留 I010 防線；修好後 `retry_failed.py raw_foreign_ownership` 重爬 3 列）。

## 前次盤點發現（2026-12-02 第 52 輪指令 7＋第一次 PIT 稽核，`snapshots/2026-12-01.json`，branch `enhance/point-in-time-quality`）

- **前置條件**：MCP `twstock-db` 連線逾時，改用 `server.py` 函式；API 在 5002，`app/` 沒有未 commit 的改動。
- **和第 51 輪比（§7.5）**：全空欄位 13 → 5（I016 的 8 欄有值了；剩下 5 個結構性）；實體重複 701 → 289；`raw_quarterly_financials_yfinance` usable 100% → 0.1%（I016：以前是 found=true 的空結果，現在是誠實的 found=false＋reason）。新的重複：`financial_quarterly_yfinance (stk_code, latest_quarter_date)` 24 組，都是 11-14 期限 Yahoo 還沒有 Q3、最新一季仍是 Q2 的列（reason `expected_quarter_not_on_yahoo_yet`，合法，Yahoo 補上後用 `retry_failed.py --include-not-found` 重爬）。
- **PIT 稽核（指令 9，第一次）**：`pit_audit.py` 登記 21 張表；K1 0、K2 0、K5 未登記 0；K3 幾乎全是回填（2026-11-25 重建）；K4 2017-05 上市公司中 6.0% 之後下市、不在現行清單。新開 4 個 issue（都已 diagnosed）：
  - [I033](issues/I033-market-valuation-uses-current-shares.md)（S1）大盤估值用現行清單與現行股數算歷史市值權重（之後下市的被排除、2314 減資前後股數差 54%）——[Q006](questions/Q006-market-per-percentile.md) 的大盤本益比百分位受影響。
  - [I032](issues/I032-pit-no-known-time-product-revenue-financial-analysis.md)（S2）`product_revenue` 以營收月 1 號當 as_of（前視約 40 天）、`financial_analysis` 只有 year，兩者都沒有公告時點欄位。
  - [I034](issues/I034-population-survivorship-and-current-attributes.md)（S2）個股母體與屬性沒有歷史版本（存活者偏差）。
  - [I035](issues/I035-record-time-not-stored-backfill.md)（S3）沒有記錄第一次抓取時間，回填列可能含事後更正。
- **挑題**：failing 的 Q005、Q029 都只剩使用者保留的 FAIL（跳過）；執行最舊的 draft [Q007](questions/Q007-quarterly-eps-yfinance-vs-mops.md)（I016 剛修好）。補爬 MOPS 20 列＋`retry_failed` 兩輪；**決策 SQL 改成 PIT**（決策時點 T、只用 `available_date ≤ T`、會計季排序、8 季連續）——舊版不看公告時點、NULL 列排最前面，讓 2882 的近四季 EPS 年增算成 −31.9%（實為 +71.2%）。5／5 PASS，draft → passing；2330、2882、6488 列入觀察。準確性抽查 MOPS t163sb04 累計 EPS 3 個值相符。
- **出題（指令 2）**：可跑的 draft 有 4 題（Q010、Q061、Q062、Q063），不出新題。
- **回歸（passing 題，不補爬）**：5 題 FAIL，處理後剩 2 題：
  - Q004 C1、C3：期望格點上限寫 `CURRENT_DATE`，月初會期待未來的 12-05（斷言本身的前視錯誤，L7）→ 改成 `CURRENT_DATE - 4`（同 Q016 等題），PASS；規則寫進 README §13.5。
  - Q002 C4：6488 as_of 2023-11-14 的 raw 在 Q007 補爬時冷啟動 504、凍結成 NULL → `crawl_delete_rows`＋重爬 1 列，PASS。
  - Q013 C1：12-01 的 FinMind 月營收還沒爬 → 補 3 列，PASS。
  - Q011 C6（freshness）：預期 12-01，但 `ohlcv_current_day_list` 用 DB 的 `CURRENT_DATE`（UTC），台北 08:00 前上界還停在 11-30。不會前視（只會晚），08:00 後補爬即過；後續：日表上界改用台北日期（I021 的追加修正）。
  - Q001 C6：Q007 補爬 6488 舊季度後多了 3 列可比對，6488 2024 上半年增資（436.1 → 478.1 百萬股），TPEx 的隱含 EPS 用期末股數 → 開 [I036](issues/I036-implied-eps-vs-share-count-change.md)（S3，L0＋L7），Q001 改為 failing。
- **流程文件**：README 新增 §13（前視偏誤防線：四個時間、七條查詢原則、`pit_audit.py`、出題／執行清單、現況）與指令 9（PIT 稽核）；指令 1、2、7 接上指令 9 與 §13.5；DATA_QUALITY_DIMENSIONS 新增 §5（PIT 框架與指標）。`tests/pipeline/test_pit_registry.py` 讓新的正規化表必須先登記 PIT。
- **提交**：`351edf5` → [PR #85](https://github.com/jeffrey82221/twstock_api/pull/85)（base `enhance/data_quality`，未合併，等 review），8 個 check 全過。
- **建議修復順序（§7.4）**：I033（S1，及時性／準確性：大盤估值改用當時股數）→ I032（S2，及時性：兩張表加 `available_date`）→ I034（S2，完整性：需使用者決定 A／B／C）→ I035（S3，及時性：記錄第一次抓取時間＋公告期限 cron）→ I036（S3，一致性：Q001 C6 改成股數區間，與 Q010 C2 合併）。

## 前次盤點發現（2026-11-30 01:40 第 51 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 50 輪比**：沒有任何變化。
- **第 50 輪提交**：`7035a4a`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q060](questions/Q060-otc-daily-quotes-accuracy.md)（最久未跑、可跑的 draft），4／4 PASS；上櫃 4 檔一個月跌 26–52%（超跌）。
- **出題（指令 2）**：試過 TWSE 借券的另外兩個 endpoint（`SBL/t13sa710`、`SBL/TWT72U`）都回空，`sbl_history` 仍沒有 accuracy。改補 **[Q063](questions/Q063-otc-quarterly-accuracy.md)**：第一次驗上櫃季報的 accuracy（6488、3105 的 2026Q3 營收、EPS、毛利率對公司公布，5 個值相符；3105 EPS 4.56 vs 公布 4.55 是累計相減的捨入）。5483、3264 找不到可信的公布值，不放進 golden。
- **DATA_QUALITY_DIMENSIONS §4**：293 條斷言。
- **建議修復順序（§7.4）**：同第 45 輪。

## 前次盤點發現（2026-11-30 01:15 第 49 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 48 輪比**：沒有任何變化。
- **第 48 輪提交**：`f660c5a`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q058](questions/Q058-yfinance-dividend-accuracy-twt49u.md)（最久未跑、可跑的 draft），4／4 PASS；yfinance 上市股利 18 個事件 = TWT49U；2330、2317、2882 配息穩定，1101、2454 縮水。
- **出題（指令 2）**：補 1 題 **[Q061](questions/Q061-news-heat-availability.md)**，填 `finmind_news` 的可取得性：`raw_finmind_news` 的 26 列不可用（盤點最低的三個之一），用 `http_log` 最近一次狀態確認全部是 404（沒有新聞），不是 5xx；同一 URL 在 11-25 前也有 500，最後一次都是 404。新聞日期、連結、標題全表有效。
- **README**：§7.1 補上「可取得性要分 404 與 5xx」。
- **DATA_QUALITY_DIMENSIONS §4**：可取得性 17 → 18 張表（出題分數 1.21 → 0.79）。
- **建議修復順序（§7.4）**：同第 45 輪。

## 前次盤點發現（2026-11-30 01:05 第 48 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 47 輪比**：沒有任何變化。
- **第 47 輪提交**：`6b94b8a`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q057](questions/Q057-valuation-implied-roe.md)（最久未跑、可跑的 draft），4／4 PASS；2330 品質合理價（觸發值已在 [Q041](questions/Q041-valuation-accuracy-bwibbu-stock.md) golden 裡）。
- **出題（指令 2）**：補 1 題 **[Q060](questions/Q060-otc-daily-quotes-accuracy.md)**：櫃買中心每日收盤行情 `dailyQuotes` 當上櫃日 K 的 golden（管線用個股月查詢 `tradingStock`），12 列開高低收、漲跌、筆數完全相符。量與值不同：管線只到千股、千元（最大差 495 股、417 元），寫成精確性斷言 C2（容許半個單位）。上櫃 4 檔一個月都跌超過 25%。
- **README**：§7.1 accuracy 來源補上 `dailyQuotes` 與上櫃量值精度。
- **DATA_QUALITY_DIMENSIONS §4**：281 條斷言，準確性 25 → 26 條。
- **建議修復順序（§7.4）**：同第 45 輪。

## 前次盤點發現（2026-11-30 00:55 第 47 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 46 輪比**：沒有任何變化。
- **第 46 輪提交**：`f28a55f`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q055](questions/Q055-finmind-operating-margin-precision.md)（最久未跑、可跑的 draft），5／5 PASS；2330 近四季營益率 43.6% → 49.5%（用 MOPS 季報加權重算相同），2454 轉弱。
- **出題（指令 2）**：補 1 題 **[Q059](questions/Q059-otc-valuation-accuracy-peqrystock.md)**：找到櫃買中心的個股估值查詢 `peQryStock`（`date` 要寫 `YYYY/MM/DD`，回整個月；`peQryStock` 的民國年格式查不到），上櫃 4 檔 × 3 個取樣日 12 列 PER／PBR／殖利率完全相符。這是上櫃估值第一個 accuracy（上市版是 [Q041](questions/Q041-valuation-accuracy-bwibbu-stock.md)）。
- **README**：§7.1 accuracy 來源補上 `peQryStock`。
- **DATA_QUALITY_DIMENSIONS §4**：277 條斷言；準確性 22 → 25 條（[Q058](questions/Q058-yfinance-dividend-accuracy-twt49u.md)、[Q059](questions/Q059-otc-valuation-accuracy-peqrystock.md) 試跑中）。
- **建議修復順序（§7.4）**：同第 45 輪。

## 前次盤點發現（2026-11-30 00:45 第 46 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 45 輪比**：沒有任何變化。
- **第 45 輪提交**：`2923d8c`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q054](questions/Q054-yfinance-dividend-ttm-ex-marker.md)（最久未跑、可跑的 draft；[Q056](questions/Q056-business-items-design-share.md) 被 [I029](issues/I029-business-item-code-in-description.md) 擋住），6／6 PASS；2330、2317 股利成長，一次 TWT49U 區間查詢抽查 10 個事件全部相符（只差第 6 位小數）。
- **出題（指令 2）**：把抽查變成斷言，補 **[Q058](questions/Q058-yfinance-dividend-accuracy-twt49u.md)**：yfinance 上市股利對 TWT49U 的 accuracy（18 個事件，最大差 0.000001）＋事件完整、6 位小數精度（全表 487 列）、事件唯一。這是 yfinance 上市股利第一個能上線的 accuracy（[Q014](questions/Q014-cash-dividend-accuracy.md) 被 [I024](issues/I024-dividend-rights-issue-as-event.md) 擋住），也填掉 `dividend_yfinance` 的精確性空格。
- **DATA_QUALITY_DIMENSIONS §4**：精確性 10 → 11 張表。
- **建議修復順序（§7.4）**：同第 45 輪。

## 前次盤點發現（2026-11-30 00:30 第 45 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 44 輪比**：沒有任何變化。
- **第 44 輪提交**：`3909f53`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q053](questions/Q053-revenue-mom-two-sources.md)（最久未跑的 draft，不需補爬），6／6 PASS；2317 9 月營收月增 25.7% → 旺季拉貨（與科技新報報導相同）。
- **出題（指令 2）**：補 2 題。**[Q056](questions/Q056-business-items-design-share.md)** 填 `company_business_items` 的有效性並補完整性：試跑 C2 FAIL，6695 芯鼎的 6 個營業項目代碼被經濟部寫在說明欄、代碼欄留空，adapter 當成文字敘述 → 開 **[I029](issues/I029-business-item-code-in-description.md)**（S3，完整性，L1＋L0，diagnosed）。[Q056](questions/Q056-business-items-design-share.md) 因此被 [I029](issues/I029-business-item-code-in-description.md) 擋住，可跑的 draft 只剩 2 題，再補 **[Q057](questions/Q057-valuation-implied-roe.md)**：填 `company_valuation` 的合理性（隱含 ROE = PBR ÷ PER，全表 0–52.6%），錯值防線是隱含 ROE vs 財報 ROE（14 組；容許 25% 或 3 個百分點，ROE 低時相對差會放大）。
- **README**：§7.2 補上「比率的相對門檻要搭配絕對門檻」。
- **DATA_QUALITY_DIMENSIONS §4**：29 個 issue（16 已修，55%）；完整性未結負擔 22 → 24；有效性 17 → 18、合理性 13 → 14 張表。
- **建議修復順序（§7.4）**：[I023](issues/I023-mops-revenue-page-truncated.md)、[I027](issues/I027-ttm-without-contiguity-check.md)（S1）→ [I026](issues/I026-yfinance-otc-dividend-wrong-and-missing.md)（S1，L0）→ [I019](issues/I019-financial-q3-frozen-as-previous-quarter.md) → [I028](issues/I028-company-list-only-ic-chain-members.md) → [I022](issues/I022-product-revenue-negative-items-dropped.md) → [I020](issues/I020-2882-twse-per-eps-vs-mops.md) → [I016](issues/I016-yfinance-financials-ttm-always-null.md)（S2）→ [I025](issues/I025-valuation-drops-report-period.md) → [I029](issues/I029-business-item-code-in-description.md) → [I024](issues/I024-dividend-rights-issue-as-event.md)（S3）→ [I021](issues/I021-ohlcv-current-month-frozen.md)、[I018](issues/I018-finmind-news-duplicates-single-day.md)。

## 前次盤點發現（2026-11-30 00:10 第 44 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 43 輪比**：沒有任何變化。
- **第 43 輪提交**：`b948e0e`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q052](questions/Q052-roe-trend-financial-analysis-uniqueness.md)（最久未跑的 draft，不需補爬），4／4 PASS；2330 體質強化（ROE 35.39%，對台積電法說會公布的 35.4% 抽查相符）。
- **出題（指令 2）**：補 1 題 **[Q055](questions/Q055-finmind-operating-margin-precision.md)**，填 `raw_yearly_financials` 的精確、合理與 `mops_quarterly_financials` 的可取得；錯值防線是 FinMind 季 EPS = MOPS 季 EPS（24 組、最大差 0.01）。試跑時發現漏了完整性斷言（§5.2），補 C5。
- **工具**：`run_checks.py` 對 draft 檢查 §5.2 的硬性條件（有完整性、≥ 3 個維度、3–8 個斷言），不合格印 `WARN §5.2`。第一次跑就抓到 [Q053](questions/Q053-revenue-mom-two-sources.md)、[Q054](questions/Q054-yfinance-dividend-ttm-ex-marker.md) 也沒有完整性斷言，兩題各補 C6（0 違規）。README 指令 2 補上。
- **DATA_QUALITY_DIMENSIONS §4**：精確性 9 → 10、合理性 12 → 13、可取得性 16 → 17 張表。矩陣空格剩 12 張表，其中 yfinance 兩張（[I016](issues/I016-yfinance-financials-ttm-always-null.md)）、`product_revenue`（[I022](issues/I022-product-revenue-negative-items-dropped.md)）、`finmind_news`（[I018](issues/I018-finmind-news-duplicates-single-day.md)）卡在未修 issue。
- **建議修復順序（§7.4）**：同第 38 輪。

## 前次盤點發現（2026-11-29 23:55 第 43 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 42 輪比**：沒有任何變化。
- **第 42 輪提交**：`526fd70`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q051](questions/Q051-ex-dividend-day-reference.md)（最久未跑的 draft，不需補爬），4／4 PASS；2330、2882 當日填息 → 對 TWSE TWT49U 抽查前一日收盤、股利、參考價都相符。
- **出題（指令 2）**：補 1 題 **[Q054](questions/Q054-yfinance-dividend-ttm-ex-marker.md)**，一次填 `dividend_yfinance` 的 4 個空格（及時、有效、可取得、合理）：yfinance 除息日在 TWSE 日 K 都有 X 標記（60 個事件）、開盤在參考價 ±10% 內。yfinance 只有 6 檔上市股兩年都有事件，原本想做的「全市場股利成長比例」不可行，改成 5 檔近 12 個月 vs 前 12 個月。
- **README**：§6.2 抽查欄補上「觸發值已在 golden 裡就不另外抽查」。
- **DATA_QUALITY_DIMENSIONS §4**：可取得性 15 → 16、有效性 16 → 17、及時性 14 → 15、合理性 11 → 12 張表；第二名換成完整性（1.69，先修維度：要靠修 [I016](issues/I016-yfinance-financials-ttm-always-null.md)、[I022](issues/I022-product-revenue-negative-items-dropped.md)、[I023](issues/I023-mops-revenue-page-truncated.md)、[I028](issues/I028-company-list-only-ic-chain-members.md) 降負擔）。
- **建議修復順序（§7.4）**：同第 38 輪。

## 前次盤點發現（2026-11-29 23:40 第 42 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 41 輪比**：沒有任何變化。
- **第 41 輪提交**：`2ff0a1b`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q050](questions/Q050-gross-margin-accuracy-reasonableness.md)（最久未跑的 draft，不需補爬），4／4 PASS；2330 毛利率 66.4% 比 8 季平均高 4.1 個百分點 → 列入觀察。
- **出題（指令 2）**：補 1 題 **[Q053](questions/Q053-revenue-mom-two-sources.md)**，一次填 4 個空格：`monthly_revenue`（FinMind）的有效、可取得、合理，`monthly_revenue_twse` 的合理（相鄰月營收 1/3–3 倍，TWSE 全表 526 組最大 2.65 倍）；錯值防線是 FinMind = TWSE 完全相等（16 組）。順手確認 `monthly_revenue_twse` 的年增率是 adapter 用兩個月的值算的（全部超過 2 位小數），和前一年同月的列一致（379 組 0 違規）。
- **工具**：`quality_summary.py` 加 `--gaps`，列出每張表還沒有斷言的維度；README 指令 2、DATA_QUALITY_DIMENSIONS §4.4 補上用法。
- **DATA_QUALITY_DIMENSIONS §4**：可取得性覆蓋 14 → 15、有效性 15 → 16、合理性 9 → 11 張表。
- **建議修復順序（§7.4）**：同第 38 輪。

## 前次盤點發現（2026-11-29 23:20 第 41 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 40 輪比**：沒有任何變化。
- **第 40 輪提交**：`4a8cf6c`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q049](questions/Q049-foreign-flow-vs-price-calendar.md)（最久未跑的 draft，不需補爬），4／4 PASS；2317、1101、2330 取樣日外資方向與漲跌一致率 83–100%（外資主導）。
- **出題（指令 2）**：補 1 題 **[Q052](questions/Q052-roe-trend-financial-analysis-uniqueness.md)**，填 `financial_analysis` 的唯一性（過去只有剖析；全表 300 列 0 重複）；錯值防線是 t51sb02 年度 EPS vs t163sb04 四季加總（全表 84 組、最大差 0.01）。「ROE ≥ ROA」不成立（8／252 列，ROA 分子加回利息），不寫成規則。
- **README**：§7.2 補上季報的必定成立組合（四季加總 = t163sb04 全年，因為 Q4 是相減得來）。
- **DATA_QUALITY_DIMENSIONS §4**：唯一性覆蓋 15 → 16 張表（出題分數 1.37 → 1.09）。
- **建議修復順序（§7.4）**：同第 38 輪。

## 前次盤點發現（2026-11-29 23:05 第 40 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 39 輪比**：沒有任何變化。
- **第 39 輪提交**：`54c22e4`，PR #82 8 個 check 全過。提交訊息寫「237 條斷言」，實際 236（§4 檔頭為準）。
- **挑題**：執行 [Q048](questions/Q048-sbl-returns-precision.md)（最久未跑的 draft，不需補爬），4／4 PASS；2317 完成還券降到前 3 個月的 53%。
- **出題（指令 2）**：補 1 題 **[Q051](questions/Q051-ex-dividend-day-reference.md)**，填 `dividend` 的合理性空格：除息日開盤落在參考價 ±10% 內（59 個事件最大 4.54%）；錯值防線是 FinMind 除息日 vs TWSE 日 K 的除權息標記（59／59）。反方向有 2 個 X 日沒有 FinMind 事件，前一天都是全天無成交的列（2317 2025-07-30、1101 2025-08-13），TWT49U 也查不到除權息，寫進已知限制，不開 issue。
- **README**：§5.1 股利列補上「除息日 vs X 標記與參考價」的比對機會，並標明 `dps / close_price` 是互推。
- **DATA_QUALITY_DIMENSIONS §4**：合理性覆蓋 8 → 9 張表（出題分數 1.06 → 0.94）。
- **建議修復順序（§7.4）**：同第 38 輪。

## 前次盤點發現（2026-11-29 22:50 第 39 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 38 輪比**：沒有任何變化。
- **第 38 輪提交**：`cd03890`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q047](questions/Q047-market-yield-availability.md)（最久未跑的 draft，不需補爬），4／4 PASS；大盤殖利率 1.83% < 5 年中位數 2.87% → 股息偏貴（準確性未驗證：沒有錯值防線）。
- **出題（指令 2）**：補 1 題 **[Q050](questions/Q050-gross-margin-accuracy-reasonableness.md)**，填 `mops_quarterly_financials` 的合理性空格（相鄰兩季單季營收 0.5–2 倍，全表 357 組 0 違規），並第一次驗三率的 accuracy（台積電 2025Q4、2026Q3 與聯發科 2026Q3 新聞稿，7 個值相符）；錯值防線另有 EPS（t163sb04）與純益率（t163sb06）同號。先試過「營益率 ≤ 毛利率」，1103 嘉泥有處分利益（營益率 228%），不成立。
- **OTC 主檔順手比對**：上櫃 392 家對 ISIN `strMode=4`，產業名稱只有「業」字差異，上市日 11 家不同（ISIN 日期多為換發 ISIN 的日子），與上市同一個現象，不另出題。
- **README**：§7.1 合理性範例補上 IFRS 營益率的反例。
- **DATA_QUALITY_DIMENSIONS §4**：合理性覆蓋 7 → 8 張表（出題分數 1.18 → 1.06）。
- **建議修復順序（§7.4）**：同第 38 輪（[I028](issues/I028-company-list-only-ic-chain-members.md) 排在 S2 前段）。

## 前次盤點發現（2026-11-29 22:35 第 38 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 37 輪比**：盤點時沒有變化；本輪補爬後 `company_list`、`company_basic_info_list` 各 +43、上市 480 → 523 家。
- **第 37 輪提交**：`d5267d8`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q046](questions/Q046-basic-info-listing-isin.md)（最久未跑的 draft）。決策分母只有 43／96 家上市半導體業，補爬 `company_list`、`company_basic_info_list` 各 43 列（基本資料兩批遇上游 45 秒逾時，減半重試成功，43／43 可用）。補完仍缺 10 家：它們不在任何產業鏈上，`hidden.company_list` 不會產生。新增 C5（ISIN 96 家都要在）→ FAIL，status failing。
- **新 issue**：**[I028](issues/I028-company-list-only-ic-chain-members.md)**（S2，完整性，L3＋L0）`company_list` 的母體只有產業鏈平台收錄的公司，上市 100／1,087、上櫃 31／899 家永遠進不了管線（3661 世芯-KY、6415 矽力*-KY 等 KY 股、汽車、生技為主）。指令 4 診斷完成：修法是新增上市櫃 OpenAPI 根節點 seed 與 `company_list_v2`（rule 18）。
- **出題（指令 2）**：補 1 題 **[Q049](questions/Q049-foreign-flow-vs-price-calendar.md)**，填 `institutional_net_buy_sell`、`ohlcv_daily` 的可取得性；錯值防線是 T86 與 STOCK_DAY 的交易日曆（全表 529 列 0 違規）。
- **README**：§5.2 新增「分母要完整」；§12 補 [I028](issues/I028-company-list-only-ic-chain-members.md)。
- **DATA_QUALITY_DIMENSIONS §4**：28 個 issue（16 已修，57%）；完整性未結負擔 18 → 22；可取得性覆蓋 12 → 14 張表，出題第一名換回準確性（3.01）。
- **建議修復順序（§7.4）**：[I023](issues/I023-mops-revenue-page-truncated.md)、[I027](issues/I027-ttm-without-contiguity-check.md)（S1）→ [I026](issues/I026-yfinance-otc-dividend-wrong-and-missing.md)（S1，L0）→ [I019](issues/I019-financial-q3-frozen-as-previous-quarter.md) → **[I028](issues/I028-company-list-only-ic-chain-members.md)** → [I022](issues/I022-product-revenue-negative-items-dropped.md) → [I020](issues/I020-2882-twse-per-eps-vs-mops.md) → [I016](issues/I016-yfinance-financials-ttm-always-null.md)（S2）→ [I025](issues/I025-valuation-drops-report-period.md) → [I024](issues/I024-dividend-rights-issue-as-event.md)（S3＋S4）→ [I021](issues/I021-ohlcv-current-month-frozen.md)、[I018](issues/I018-finmind-news-duplicates-single-day.md)。[I028](issues/I028-company-list-only-ic-chain-members.md) 排在 S2 前段：影響所有「全市場」類的個股統計，修法只加 seed 不動既有列。

## 前次盤點發現（2026-11-29 22:15 第 37 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 36 輪比**：沒有任何變化。
- **第 36 輪提交**：`602f4fd`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q045](questions/Q045-foreign-ratio-trend-availability.md)（最久未跑的 draft，不需補爬），5／5 PASS；2882、2317 外資加碼 → 列入觀察（對 TWSE MI_QFIIS 抽查 4 個值相符），2330、2454、1101 外資減碼。
- **出題（指令 2）**：補 1 題 **[Q048](questions/Q048-sbl-returns-precision.md)**，填 `sbl_history` 的精確性空格（全表費率 2 位小數、張數整數、還券收盤價落在升降單位）；錯值防線用上游的「借券天數」= 完成還券日 − 借券成交日（全表 28,926 列 0 違規，兩邊都是上游原樣欄位）。2317 完成還券張數降到前 3 個月的 53%。
- **README**：§7.2 補上「兩邊都是上游原樣欄位時算獨立」的例子。
- **DATA_QUALITY_DIMENSIONS §4**：精確性 8 → 9 張表、及時性 13 → 14 張表。
- **建議修復順序（§7.4）**：同第 30 輪。

## 前次盤點發現（2026-11-29 22:05 第 36 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 35 輪比**：沒有任何變化。
- **第 35 輪提交**：`8b236c4`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q044](questions/Q044-finmind-quarter-eps-accuracy.md)（最久未跑的 draft，不需補爬），4／4 PASS；2026 年初時點 2317、2330 Q3 EPS 動能向上，2454 轉弱（之後 [Q039](questions/Q039-mediatek-q3-accuracy.md) 顯示 2026Q3 已恢復）。
- **出題（指令 2）**：補 1 題 **[Q047](questions/Q047-market-yield-availability.md)**，填 `market_valuation_summary` 的可取得性（出題分數第一名的維度）；另加家數穩定（合理性）與計數自洽（有效性）。大盤殖利率沒有獨立來源，已知限制寫「沒有錯值防線」。最新殖利率 1.83% < 5 年中位數 2.87%。
- **README**：§8.1 補上市場層級 seed 的 `filters: {}` 寫法。
- **DATA_QUALITY_DIMENSIONS §4**：可取得性覆蓋 11 → 12 張表（出題分數 4.23 → 3.63）。
- **建議修復順序（§7.4）**：同第 30 輪。

## 前次盤點發現（2026-11-29 21:55 第 35 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 34 輪比**：沒有任何變化。
- **第 34 輪提交**：`7193ff6`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q043](questions/Q043-finmind-revenue-accuracy.md)（最久未跑的 draft，不需補爬、沒打 FinMind），4／4 PASS；2317 動能持續，2330 只有 4 月年增 17.5% 低於門檻。
- **出題（指令 2）**：補 1 題 **[Q046](questions/Q046-basic-info-listing-isin.md)**，填 `company_basic_info_list` 的準確、唯一 2 個空格（golden 取自 TWSE ISIN 編碼查詢 12 檔）。全表 480 家上市比對：產業名稱只有代碼 14、18、20 少一個「業」字（56 家）；上市日 5 家不同，但 DB 與 MOPS t05st03 一致，是 ISIN 日期定義不同（轉上市或換發 ISIN），不開 issue，寫進 [Q046](questions/Q046-basic-info-listing-isin.md) 已知限制。
- **README**：§7.1 accuracy 來源補上 ISIN 與它的日期陷阱。
- **DATA_QUALITY_DIMENSIONS §4**：準確性覆蓋 10 → 11／17（出題分數 2.97）；唯一性 14 → 15 張表。
- **建議修復順序（§7.4）**：同第 30 輪。

## 前次盤點發現（2026-11-29 21:40 第 34 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 33 輪比**：沒有任何變化。
- **第 33 輪提交**：`84bd169`，PR #82 8 個 check 全過（`gh pr checks --watch` 中途一次 GitHub API 504，重試即可）。
- **挑題**：執行 [Q042](questions/Q042-ohlcv-monthly-accuracy-fmsrfk.md)（最久未跑的 draft，不需補爬），4／4 PASS；1101 放量 → 列入觀察，其餘 4 檔量縮。
- **出題（指令 2）**：補 1 題 **[Q045](questions/Q045-foreign-ratio-trend-availability.md)**，填 `foreign_ownership` 的可取得性、合理性 2 個空格。找不到外資持股的管線外逐檔來源（`MI_QFIIS_sort_20` 只有前二十名、`MI_QFIIS_cat` 只有類股合計），錯值防線改用股本跨來源比對；比對時發現 2882、1101 的實收資本額含特別股（2882A／2882B 共 15.333 億股、1101B 2 億股），補進 C5 與 README §7.1。合理性門檻 5 個百分點只適用上市股：上櫃半導體單月可變動 12.5 個百分點。
- **README**：§7.1「定義相同」補上特別股的例子。
- **DATA_QUALITY_DIMENSIONS §4**：可取得性覆蓋 10 → 11 張表（出題分數 4.83 → 4.19），合理性 6 → 7 張表。
- **建議修復順序（§7.4）**：同第 30 輪。

## 前次盤點發現（2026-11-29 21:25 第 33 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 32 輪比**：沒有任何變化。
- **第 32 輪提交**：`b7a8ec9`，PR #82 8 個 check 全過。
- **挑題**：執行 [Q041](questions/Q041-valuation-accuracy-bwibbu-stock.md)（最久未跑的 draft，不需補爬），4／4 PASS；5 檔都不符合存股條件（2317、2882 殖利率 > 3% 但 PBR > 1.5，1101 虧損）。
- **出題（指令 2）**：可跑的 draft 剩 [Q042](questions/Q042-ohlcv-monthly-accuracy-fmsrfk.md)、[Q043](questions/Q043-finmind-revenue-accuracy.md)，補 1 題到 3 題：**[Q044](questions/Q044-finmind-quarter-eps-accuracy.md)**（`raw_yearly_financials` 的準確、唯一、有效 3 個空格；FinMind 每年 1 月 1 日的最新一季 EPS 對照公司公布值 6 列）。2330 2024Q3 FinMind 12.55 vs 台積電新聞稿 12.54（稀釋），定義不同不放進 golden。全表檢查時看到 1997-01-01 只有 3 季，TTM 正確地留 NULL。
- **README**：§7.2 捨去規則補上新聞金額的例子（[Q043](questions/Q043-finmind-revenue-accuracy.md)）。
- **DATA_QUALITY_DIMENSIONS §4**：準確性覆蓋 9／17 → 10／17（出題分數 3.48）；唯一性覆蓋 13 → 14 張表。
- **建議修復順序（§7.4）**：同第 30 輪。

## 前次盤點發現（2026-11-29 21:15 第 32 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 31 輪比**：只有第 31 輪 [Q001](questions/Q001-valuation-per-percentile.md) 補爬的日 K（`ohlcv_daily` +740、raw +37）；全空欄位 13、實體重複 701，與基線相同。
- **第 31 輪提交**：`add8015`（rebase 到使用者的 8 個文件提交之上），PR #82 8 個 check 全過。
- **挑題**：執行 [Q040](questions/Q040-institutional-accuracy-twt38u.md)（最久未跑的 draft，不需補爬），4／4 PASS；2882 法人同步買超 → 列入觀察，1101 土洋對作。
- **出題（指令 2）**：補 2 題，填 2 個準確性空格：**[Q042](questions/Q042-ohlcv-monthly-accuracy-fmsrfk.md)**（`ohlcv_daily`，日 K 月彙總對照 TWSE 個股月成交資訊 FMSRFK，30 列完全相符；月成交股數相等也證明沒漏日）、**[Q043](questions/Q043-finmind-revenue-accuracy.md)**（`monthly_revenue`，FinMind 月營收對照公司公告 6 列）。[Q043](questions/Q043-finmind-revenue-accuracy.md) 試跑時 2317 7 月差 0.0054 億：新聞把 9,465.1254 億捨去成 9,465.12，容許值改成一個最小單位並寫進已知限制。
- **放棄的規則**：「成交均價在當日高低價之間」全表 49 列偏出 1% 以上，都是鉅額交易或 TPEx 量值捨入，不是錯值；寫進 README §7.2 與 [Q042](questions/Q042-ohlcv-monthly-accuracy-fmsrfk.md) 已知限制。
- **README**：§7.2 補上成交均價的反例；指令 8 補上 push 被拒時的 fetch／rebase 做法。
- **DATA_QUALITY_DIMENSIONS §4**：準確性覆蓋 7／17 → 9／17，出題分數 5.23 → 4.04，第一名換成可取得性（4.77，多為剖析格子，要打折看）。
- **建議修復順序（§7.4）**：同第 30 輪。

## 前次盤點發現（2026-11-29 21:05 第 31 輪指令 7，`snapshots/2026-11-29.json`）

- **和第 30 輪比**：沒有任何變化；raw 平均 usable 96.1%，全空欄位 13、實體重複 701，都與基線相同。24 小時內沒有 cron 請求（排程全停）。
- **第 30 輪提交**：`864eac7`（加上使用者的 `d91921b`），PR #82 8 個 check 全過；第 25–30 輪卡住的經濟部 GCIS 504 已恢復。
- **前置條件**：MCP `twstock-db` 連線逾時，改用 `server.py`；API 沒在跑，本輪啟動。
- **遠端新提交**：push 時發現使用者在 2026-11-28 推了 8 個文件提交（Q／I 編號加連結、`quality_summary.py`、DATA_QUALITY_DIMENSIONS.md §4、矩陣 N/A 與核對）。本輪 rebase 上去：LEDGER 以遠端版本為底重做本輪變更，並依新規則重算 §4（準確性覆蓋 5／17 → 7／17，出題分數 6.53 → 5.23）。
- **挑題**：沒有可跑的 draft；failing 的 [Q008](questions/Q008-product-revenue-concentration.md)（[I022](issues/I022-product-revenue-negative-items-dropped.md)）、[Q029](questions/Q029-otc-dividend-two-sources.md)（[I026](issues/I026-yfinance-otc-dividend-wrong-and-missing.md)）依賴沒修的 issue，[Q005](questions/Q005-income-dividend-consistency.md) 是使用者保留，都跳過。改跑最久未跑的 passing：**[Q001](questions/Q001-valuation-per-percentile.md)**。補爬日 K 37 列（2317、6488 窗口前段沒爬過），C4 窗口內可比對 74 → 111。依 README §12.1 改寫 C3（原互推必定成立），新增 C6（隱含 EPS vs MOPS，78 列、0 違規）。6／6 PASS。
- **出題（指令 2）**：補 2 題，填 3 個矩陣空格：**[Q040](questions/Q040-institutional-accuracy-twt38u.md)**（`institutional_net_buy_sell` 準確，golden 取自 TWSE TWT38U／TWT44U，15 列完全相符）、**[Q041](questions/Q041-valuation-accuracy-bwibbu-stock.md)**（`company_valuation` 準確與精確，golden 取自 TWSE 個股月查詢 BWIBBU，15 列完全相符；全表 2 位小數 0 違規）。兩題試跑都全過。
- **README**：§7.1 accuracy 來源補上「同一份統計的另一個查詢介面」及其限制；挑題規則補上「failing 但 issue 沒修」也跳過、沒題可跑時跑最久未跑的 passing；§12.1 更新 [Q001](questions/Q001-valuation-per-percentile.md) C3 狀態。
- **建議修復順序（§7.4）**：同第 30 輪：[I023](issues/I023-mops-revenue-page-truncated.md)、[I027](issues/I027-ttm-without-contiguity-check.md)（S1）→ [I026](issues/I026-yfinance-otc-dividend-wrong-and-missing.md)（S1，L0）→ [I019](issues/I019-financial-q3-frozen-as-previous-quarter.md) → [I022](issues/I022-product-revenue-negative-items-dropped.md) → [I020](issues/I020-2882-twse-per-eps-vs-mops.md) → [I016](issues/I016-yfinance-financials-ttm-always-null.md)（S2）→ [I025](issues/I025-valuation-drops-report-period.md) → [I024](issues/I024-dividend-rights-issue-as-event.md)（S3＋S4）→ [I021](issues/I021-ohlcv-current-month-frozen.md)、[I018](issues/I018-finmind-news-duplicates-single-day.md)。

## 前次盤點發現（2026-11-28 06:10 第 30 輪指令 7，`snapshots/2026-11-28.json`）

- **和第 29 輪比**：沒有任何變化；raw 平均 usable 96.1%，全空欄位 13、實體重複 701，都與基線相同。
- **第 29 輪提交**：`77fabeb`，本機 pytest 510 passed；PR #82 `test-upstream`、`test-live-sql` 仍是經濟部 GCIS 504。第 25 輪（04:19）起每次 push 都是這兩個 check 失敗、其餘 6 個通過；背景每 2 分鐘探一次 GCIS，恢復就對最新一次 run 執行 `gh run rerun --failed`。
- **挑題**：執行 [Q039](questions/Q039-mediatek-q3-accuracy.md)（唯一可跑的 draft，不需補爬），4／4 PASS；2454 Q3 恢復成長。
- **回歸（指令 6）**：`run_checks.py --status passing` 32 題全過，沒有 status 不同步警告。
- **出題**：本輪是這次 30 輪循環的最後一輪，沒有出題；可跑的 draft 為 0，下一次循環從指令 2 開始。被 issue 擋住的 draft：[Q007](questions/Q007-quarterly-eps-yfinance-vs-mops.md)（[I016](issues/I016-yfinance-financials-ttm-always-null.md)）、[Q010](questions/Q010-financial-holding-valuation.md)（[I019](issues/I019-financial-q3-frozen-as-previous-quarter.md)、[I020](issues/I020-2882-twse-per-eps-vs-mops.md)）、[Q014](questions/Q014-cash-dividend-accuracy.md)（[I024](issues/I024-dividend-rights-issue-as-event.md)）；failing：[Q005](questions/Q005-income-dividend-consistency.md)（[I003](issues/I003-yfinance-dividend-adjusted.md)，使用者保留）、[Q008](questions/Q008-product-revenue-concentration.md)（[I022](issues/I022-product-revenue-negative-items-dropped.md)）、[Q029](questions/Q029-otc-dividend-two-sources.md)（[I026](issues/I026-yfinance-otc-dividend-wrong-and-missing.md)）。
- **建議修復順序（§7.4）**：[I023](issues/I023-mops-revenue-page-truncated.md)、[I027](issues/I027-ttm-without-contiguity-check.md)（S1，同一段 TTM 程式，一起修）→ [I026](issues/I026-yfinance-otc-dividend-wrong-and-missing.md)（S1，L0，方案 A 0 成本）→ [I019](issues/I019-financial-q3-frozen-as-previous-quarter.md) → [I022](issues/I022-product-revenue-negative-items-dropped.md) → [I020](issues/I020-2882-twse-per-eps-vs-mops.md) → [I016](issues/I016-yfinance-financials-ttm-always-null.md)（S2）→ [I025](issues/I025-valuation-drops-report-period.md) → [I024](issues/I024-dividend-rights-issue-as-event.md)（S3＋S4）→ [I021](issues/I021-ohlcv-current-month-frozen.md)、[I018](issues/I018-finmind-news-duplicates-single-day.md)（S3，待使用者決定）。

## 前次盤點發現（2026-11-28 06:00 第 29 輪指令 7，`snapshots/2026-11-28.json`）

- **和第 28 輪比**：沒有任何變化。
- **第 28 輪提交**：`de283c3`，本機 pytest 510 passed；PR #82 `test-upstream`、`test-live-sql` 仍是經濟部 GCIS 504（06:00 本機仍 504），背景等待中。
- **挑題**：執行 Q038（唯一可跑的 draft，不需補爬），3／3 PASS；大盤 PBR 近 5 年第 90.2 百分位 → 減碼一成。大盤 PBR 本身沒有權威來源可抽查，記 INCONCLUSIVE。
- **出題（指令 2）**：補 1 題 **Q039**（2454 季報 accuracy）。發現季 EPS 的 0.01 差另有原因：Q2–Q4 單季值是 MOPS 累計相減（I001），聯發科 2026Q2 DB 15.27 vs 公布 15.28（稀釋不會大於基本，只能是相減捨入）。README §7.1 與 Q034 已知限制補上。
- **建議修復順序**：同第 25 輪。

## 前次盤點發現（2026-11-28 05:50 第 28 輪指令 7，`snapshots/2026-11-28.json`）

- **和第 27 輪比**：沒有任何變化。
- **第 27 輪提交**：`c1a8709`，本機 pytest 510 passed；PR #82 `test-upstream`、`test-live-sql` 仍是經濟部 GCIS 504（05:4x 本機仍 504），背景等待中。
- **挑題**：執行 Q037（唯一可跑的 draft，不需補爬），4／4 PASS；2317 前三季 EPS 年增 28.6% → 成長加速。
- **出題（指令 2）**：補 1 題 **Q038**（市場）：把 Q023 的「估算總市值月變動 vs 加權指數」延伸到 5 年（61 個取樣日的加權指數 golden），60 個月比值 0.9844–1.0143；給 Q006 的窗口補上外部防線。試跑 3／3 PASS，大盤 PBR 在近 5 年第 90.2 百分位。
- **建議修復順序**：同第 25 輪。

## 前次盤點發現（2026-11-28 05:35 第 27 輪指令 7，`snapshots/2026-11-28.json`）

- **和第 26 輪比**：只有 Q035 補爬的 `raw_yearly_financials` +4。
- **第 26 輪提交**：`5d27acd`，本機 pytest 510 passed；PR #82 `test-upstream`、`test-live-sql` 仍因經濟部 GCIS API 504 失敗（04:19 起，05:22 仍未恢復，本機同樣 504）。背景每 2 分鐘探一次（最多 3 小時），恢復就 rerun 最新一次 run 的失敗 job。
- **挑題**：執行 Q036（唯一可跑的 draft，不需補爬），4／4 PASS；2330 新聞熱度 1.14 倍，無訊號。
- **出題（指令 2）**：補 1 題 **Q037**（2317 季報 accuracy）：Q3 營收／EPS 與前三季累計 EPS 13.35 對照法說會，試跑 4／4 PASS；前三季 EPS 年增 28.6%、Q3 營收年增 46.5%。
- **建議修復順序**：同第 25 輪。

## 前次盤點發現（2026-11-28 04:30 第 26 輪指令 7，`snapshots/2026-11-28.json`）

- **和第 25 輪比**：沒有任何變化（新的一天第一份 snapshot）。
- **第 25 輪提交**：`3c9e455`，本機 pytest 510 passed；PR #82 `test-upstream`、`test-live-sql` 都失敗，原因都是經濟部 GCIS API（`data.gcis.nat.gov.tw`）回 504（台北 04:19；`company_business_items` 的 poc view 也因此逾時）。本機同時打也是 504，所以不立刻 rerun，改成背景每 2 分鐘探一次，恢復後 `gh run rerun 46062729913 --failed`（結果記在下一輪）。
- **挑題**：執行 Q035（唯一可跑的 draft），補爬 FinMind 4 列；5／5 PASS（FinMind TTM vs MOPS 16 列一致）。2317、2330 獲利向上，2454 向下。
- **出題（指令 2）**：補 1 題 **Q036**（事件）：2330 新聞熱度（以 link 去重避開 I018）、新聞欄位有效性與日期；`finmind_news` 第一次有斷言。試跑 4／4 PASS。
- **建議修復順序**：同第 25 輪。

## 前次盤點發現（2026-11-28 04:20 第 25 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 24 輪比**：沒有任何變化。
- **第 24 輪提交**：`06edc08`，本機 pytest 510 passed；PR #82 第一次 `test-live-sql` 失敗（`raw_market_valuation_summary` 45 秒逾時，第三次出現同一模式），rerun 後 8 個全過。
- **環境**：`caffeinate -dimsu -t 36000` 在 04:1x 到期，已重新啟動（使用者要求的防休眠）。
- **挑題**：執行 Q034（唯一可跑的 draft，不需補爬），5／5 PASS。
- **出題（指令 2）**：補 1 題 **Q035**：`raw_yearly_financials`（FinMind，唯一沒有斷言的 raw）的 TTM EPS vs MOPS 四季加總。出題時發現 **I027**：`app/service.py` 的 TTM 取「最近 N 個有資料的期」不檢查連續，FinMind 缺 2000Q1 時 1103、2330 2001-01-01 的 TTM 跨 5 季；同一寫法也在兩個月營收 TTM（其中 TWSE 那個就是 I023 的錯值機制）。
- **建議修復順序（§7.4）**：I023、I026、I027（S1）→ I019 → I022 → I020 → I016（S2）→ I025 → I024 → I021、I018。I023 與 I027 一起修最省（同一段 TTM 程式）。

## 前次盤點發現（2026-11-27 22:05 第 24 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 23 輪比**：沒有任何變化。
- **第 23 輪提交**：`89c2e89`，本機 pytest（pipefail）510 passed；PR #82 第一次 `test-upstream` 失敗：TPEx OpenAPI `mopsfin_t187ap03_O` 回 525（第 21 輪是 403），本機同一 URL 回 200。`gh run rerun 46008524673 --failed` 後 8 個全過。README 指令 8 把這個模式列進「上游環境」例子。
- **挑題**：執行 Q033（唯一可跑的 draft，不需補爬），4／4 PASS；3264 10 個月都年增。
- **出題（指令 2）**：補 1 題 **Q034**（2330 季營收、季 EPS accuracy）：季營收 3 筆、上半年累計 1 筆、季 EPS 4 筆。發現台積電新聞稿的 EPS 是**稀釋**、MOPS 是**基本**，2025Q4、2026Q3 各差 0.01（與年度 2025 的 66.25 vs 66.26 同一件事），C3 容許 0.015 並寫明理由。試跑 5／5 PASS。
- **建議修復順序**：同第 20 輪。

## 前次盤點發現（2026-11-27 21:55 第 23 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 22 輪比**：沒有任何變化。
- **第 22 輪提交**：`12cca5d`，本機 pytest（pipefail）510 passed；PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q032（唯一可跑的 draft，不需補爬），5／5 PASS；四檔上櫃半導體實收資本額 42–64 億，都標記中小型。
- **出題（指令 2）**：補 1 題 **Q033**（上櫃 3264 月營收 accuracy，Q021 的上櫃版）：3 個單月＋2 個累計公告值，試跑 4／4 PASS。
- **建議修復順序**：同第 20 輪。

## 前次盤點發現（2026-11-27 21:45 第 22 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 21 輪比**：列數變化全部來自 Q030 補爬（估值 +36、日 K +720）。
- **第 21 輪提交**：`1c86c23`。**本機 `pytest -q` 其實不是全綠**（279 passed、234 errors：pgserver 的 `initdb`／`pg_ctl` 在記憶體不足時被 macOS SIGKILL），但 `pytest | tail -1 && git commit` 看的是 tail 的結束碼，commit 照樣送出——違反指令 8 第 1 步。記憶體恢復後重跑 510 passed、0 error，確認是環境問題。CI：`test-upstream` 第一次失敗（TPEx OpenAPI `mopsfin_t187ap03_O` 對 CI runner 回 403），`gh run rerun 46006102672 --failed` 後 8 個全過。README 指令 8 第 1 步補上 `set -o pipefail` 與 SIGKILL 的判斷方式。
- **挑題**：執行 Q031（唯一可跑的 draft，不需補爬），4／4 PASS；FinMind 上櫃股利對 TPEx 除息結果 23／23 一致。四檔都不是股利成長股。
- **出題（指令 2）**：可跑的 draft 為 0，補 1 題 **Q032**（上櫃基本資料：資本額 vs TPEx 發行股數），試跑 5／5 PASS。
- **建議修復順序**：同第 20 輪。

## 前次盤點發現（2026-11-27 20:35 第 21 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 20 輪比**：列數變化全部來自 Q029 補爬（股利 +15、yfinance 股利 +11、3105 股利歷史 +1）。
- **第 20 輪提交**：`2789dd2`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q030（最舊的可跑 draft），補爬 TWSE 72 列；5／5 PASS。三檔銀行股 PBR 都在近 12 個月最高 → 不追價，TWSE 官網抽查一致。
- **出題**：本輪沒有出題（可跑的 draft 還有 Q031；主機記憶體不足，見下）。
- **環境**：本輪後段主機 swap 用到 7.7／9.2 GB，`import server`（fastmcp、beartype 等）卡在讀 site-packages，CPU 只用 0.34 秒、牆鐘 100 秒以上。佔記憶體的是 Docker VM、VS Code、Heptabase、瀏覽器與其他 Claude session，不是本流程的程序。等記憶體壓力下降再繼續下一輪。
- **LEDGER**：修正第 20 輪 `dividend_yfinance` 的矩陣格（C2 是一致性、C1 缺事件是完整性）。
- **建議修復順序**：同第 20 輪。

## 前次盤點發現（2026-11-27 20:40 第 20 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 19 輪比**：沒有任何變化（第 19 輪沒有補爬）；raw 平均 usable 96.1%。
- **第 19 輪提交**：`f5f05b7`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q029（最舊的可跑 draft）。補爬 FinMind 16、yfinance 11；C1、C2 FAIL。用 TPEx 除權除息計算結果表（`exDailyQ`，管線沒有用到）判定：FinMind 3 筆爭議都對，yfinance 一筆錯值（5483 2023-01-12：5.57 vs 3.20）、一筆缺事件（3264 2023-06-20），直接呼叫 yfinance 確認是 Yahoo 原值（L0）→ **I026（S1）**。另一組 5483 2024-07-25／26 是凱米颱風休市（L7），C1 改成「同日或 3 天內且金額相同」。
- **出題（指令 2）**：補 1 題 **Q031**：櫃買中心除息結果 23 個事件當 golden，驗 FinMind 的上櫃股利（上市版是 Q014）。試跑 23／23 一致。
- **建議修復順序（§7.4）**：I023（S1）、I026（S1，L0，方案 A 0 成本）→ I019 → I022 → I020 → I016（S2）→ I025 → I024 → I021、I018。

## 前次盤點發現（2026-11-27 20:30 第 19 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 18 輪比**：Q027 補爬讓 `raw_sbl_history` usable 77.0 → 79.1%（新增 36 列全部可用）、`sbl_history` +2,164。
- **第 18 輪提交**：`d744b5e`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q028（最舊的可跑 draft，不需補爬），4／4 PASS；5483 法人主導，TPEx 三大法人與日 K 官網抽查一致（TPEx 法人單位是股、日 K 是仟股，換算後對得上）。
- **出題（指令 2）**：補 1 題 **Q030**（銀行股估值）：5880、2886、2892，避開 I019／I020 影響的壽險型金控，只用 PBR。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 20:25 第 18 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 17 輪比**：列數變化全部來自 Q026 補爬（外資持股、法人各 +36）。
- **第 17 輪提交**：`482a1ab`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q027（最舊的可跑 draft），補爬 TWSE 36 列（上櫃股借券也在 t13sa870）；6／6 PASS，還券日收盤 vs TPEx 日 K 2,097 筆一致。3264 費率 0.22 倍 → 放空壓力解除，官網抽查一致。
- **出題（指令 2）**：補 1 題 **Q029**（上櫃股利）：Q020 換成上櫃三檔；hidden 裡 3264 的 FinMind 事件比 yfinance 多 1 個，C1 會看是不是 I024 類。
- **上櫃路徑小結**：第 15–18 輪用 5483、3105、3264 驗了 TPEx 估值、日 K、月營收（otc 頁）、季報、qfii、三大法人、借券，全部通過。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 20:20 第 17 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 16 輪比**：列數變化全部來自 Q025 補爬（月營收 +39、季報 +12）。
- **第 16 輪提交**：`ceec411`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q026（最舊的可跑 draft），補爬 TPEx 72 列；6／6 PASS，TPEx qfii 的比率也符合捨去規則。3105 外資持股 4 個月 26.6% → 45.5%：發行股數不變、增持約占同期成交量 10%，合理。
- **出題（指令 2）**：補 1 題 **Q028**（上櫃量價）：Q018 換成上櫃，不需補爬；試跑 4／4 PASS（均價 716 天、買賣超 ≤ 成交量 36 次）。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 20:15 第 16 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 15 輪比**：列數變化全部來自 Q024 補爬（估值 +36、日 K +720）。
- **第 15 輪提交**：`270af87`，PR #82 第一次 `test-live-sql` 失敗：`poc.company_valuation` 45 秒逾時（0 bytes），同 log 有 `/quarterly-financials` 504，和第 2 輪同一種上游環境失敗（本 commit 只改 `verify_questions/`）。`gh run rerun 45994768248 --failed` 後 8 個全過。README 指令 8 把這個模式列進「上游環境造成的」例子。
- **挑題**：執行 Q025（最舊的可跑 draft）。補爬前確認 MOPS `otc/t21sc03` 頁完整；補爬 51 列，5／5 PASS（季營收 vs 月營收 16 季一致、沒有重複營收月）。3105、3264 成長動能強，3264 營收抽查一致。
- **出題（指令 2）**：補 1 題 **Q027**（上櫃借券）：Q009 換成 5483、3105、3264。上櫃股可能有月份沒有還券（合法 404），C4 違規時先查。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 20:10 第 15 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 14 輪比**：沒有任何變化。
- **第 14 輪提交**：`bbe306d`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q024（最舊的可跑 draft），補爬 TPEx 72 列；5／5 PASS（TPEx 估值收盤 vs TPEx 日 K 36 列一致）。三檔 PER 都在第 16.7 百分位 → 觀察（11 月大盤 −16%）。TPEx peQryDate 官網抽查 2 檔一致。
- **出題（指令 2）**：補 1 題 **Q026**（上櫃籌碼）：Q015 的外資持股內部一致性，換成 TPEx qfii 與 TPEx 三大法人。TPEx 的比率是捨去還是四捨五入沒有另外確認，若違規先查 L7。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 20:05 第 14 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 13 輪比**：沒有任何變化。
- **第 13 輪提交**：`cceade4`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q023（最舊的可跑 draft，不需補爬），4／4 PASS；大盤 PBR 第 53.8 百分位，不調整持股。
- **出題（指令 2）**：補 1 題 **Q025**（上櫃成長）：上櫃月營收走 TPEx OpenAPI＋MOPS `otc/t21sc03`，I023 的截斷發生在 `sii` 頁，`otc` 頁沒驗過；C2 季營收 vs 三個月月營收、C3 營收月唯一性。預估 MOPS 51 列。
- **可跑的 draft**：Q024、Q025。被擋住的：Q007（I016）、Q010（I019、I020）、Q014（I024）。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 20:00 第 13 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 12 輪比**：沒有任何變化（第 12 輪沒有補爬）。
- **第 12 輪提交**：`a0a850a`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q022（最舊的可跑 draft，只讀），4／4 PASS；半導體產業鏈三段母體覆蓋率 33–43%，還不能做段別比較。
- **出題（指令 2）**：補 1 題 **Q024**（上櫃估值）：上櫃股只有 6488 驗過 TPEx 路徑（估值 peQryDate、日 K tradingStock），這題擴大到 5483、3105、3264，預估 TPEx 72 列。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 19:55 第 12 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 11 輪比**：列數變化全部來自 Q020 補爬（股利 +19、yfinance 股利 +16、2454 股利歷史 +1）。
- **第 11 輪提交**：`ab92f80`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q021（最舊的可跑 draft，不需補爬），5／5 PASS；台積電 2026 年 10 個月都年增。
- **出題（指令 2）**：補 1 題 **Q023**（市場）：大盤 PBR 百分位；**估算總市值的月變動 ÷ 加權指數月變動 介於 0.97–1.03**（加權指數取自 TWSE FMTQIK，管線沒有用到的 endpoint），12 個月實測 0.984–1.014。這是 `market_valuation_summary` 第一道外部防線（Q006 寫過「沒有錯值防線」）。README §7.1 補「參考序列驗走勢」。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 19:50 第 11 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 10 輪比**：只有 Q019 補爬的 `financial_analysis` +4。
- **第 10 輪提交**：`de51a3d`，PR #82 8 個 check 全過，沒有補救。
- **流程發現**：§8.3 規則 6 的 FinMind 額度檢查用 `crawl_status`，但它只算 cron（`crawl_runs`），手動 `crawl_insert_filtered` 看不到（Q013 剛補 17 列 FinMind，`crawl_status` 仍 0）。README 改成數 `http_log` 的 FinMind 系 endpoint。
- **挑題**：執行 Q020（最舊的可跑 draft），補爬 FinMind 20、yfinance 16；5／5 PASS（兩源 19 個除息事件金額一致）。決策情境原本把 `announcement_date` 當董事會決議日，實際是除權息公告（除息前 2–3 週），依 §7.3 第 2 步改寫（L7）。
- **出題（指令 2）**：補 1 題 **Q022**（產業）：半導體產業鏈上中下游的母體覆蓋率（目前 33–43%，都不夠做段別比較）；產業鏈表的公司名稱 vs 基本資料簡稱 872 家 0 不一致（兩個獨立上游）。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 19:40 第 10 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 9 輪比**：沒有任何變化（第 9 輪沒有補爬）。
- **第 9 輪提交**：`e0b6122`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q019（最舊的可跑 draft），補爬 6488 4 列；5／5 PASS。只有 2330 財務穩健，流動比率與負債比由台積電 2025 年報資產負債表驗算一致。
- **出題（指令 2）**：補 1 題 **Q021**（2330 月營收 accuracy）：4 個單月公告值＋2 個累計值（1–5 月、1–10 月）。累計值是很強的防線：缺一個月或重複一個月，加總就對不上公告。試跑 5／5 PASS。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 19:30 第 9 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 8 輪比**：列數變化全部來自 Q017 補爬（7769 日 K +242、外資持股 +1）。
- **第 8 輪提交**：`a7acfea`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q018（最舊的可跑 draft，不需補爬），4／4 PASS；2317 2026-09-04 法人買超占成交量 58.5%，T86／STOCK_DAY 抽查一致。
- **回歸（指令 6，順便做）**：`run_checks.py --status passing` 12 題全過。過程中發現 **Q002 問題卡的 status 還是 failing**（11-26 修好時只更新了 LEDGER 與歷次結果），所以之前的 `--status passing` 一直漏掉它。補正問題卡；`run_checks.py` 新增「問題卡 status 與 LEDGER 不同步」警告（README 指令 6）。
- **出題（指令 2）**：補 1 題 **Q020**（股利，2454、6488、3045）：公告 → 除息 → 發放的日期順序（全表 0 違規）與 FinMind vs yfinance 的除息日、金額。FinMind 補爬剛好 20 列（§8.3 上限）。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 19:20 第 8 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 7 輪比**：列數變化全部來自 Q013 補爬（FinMind 月營收 +17、TWSE +9）。
- **第 7 輪提交**：`13396b9`，PR #82 8 個 check 全過；該 commit 漏了 LEDGER（見前次），本輪補上。
- **挑題**：執行 Q017（最舊的可跑 draft），5／5 PASS；C2 實收資本額 vs 發行股數 × 10 五檔比值 1.0000（2317 1.0034）。7769 掛牌剛滿 1 年 → 歷史不足。
- **出題（指令 2）**：補 1 題 **Q019**（體質）：速動 ≤ 流動、收現日數 ≈ 365 ÷ 週轉率（MOPS 分別公布的欄位），全表 0 違規。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 19:15 第 7 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 6 輪比**：列數變化全部來自 Q016 補爬（估值 +42、日 K +1,098）。
- **第 6 輪提交**：`80c991f`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q013（I023 上游恢復後解除跳過）。FinMind 補爬前確認 60 分鐘內沒有 FinMind 寫入。5／5 PASS；C2 可比對 16（預期 15，多出的 2330 2026/04 已查明）。2330 營收動能轉強，台積電公告抽查一致。
- **出題（指令 2）**：補 1 題 **Q018**（籌碼＋量價）：法人買賣超 ≤ 當日成交量（T86 vs STOCK_DAY，全表 493 列 0 違規）、成交均價在漲跌停內。後者第一版用「均價在最高最低價之間」全表 104 列違規（成交金額含鉅額／盤後），改用漲跌停仍有 6 列：TPEx 的成交量／金額是仟股／仟元，冷門股 1 張時均價只有千元精度，容許 ±500 後 0 違規。
- **提交注意**：第 7 輪的 commit `13396b9` 漏了 LEDGER（更新腳本中途失敗、但 commit 沒有被擋下），LEDGER 的第 7 輪內容隨第 8 輪提交。之後更新腳本與 `git commit` 用 `&&` 串起來。
- **建議修復順序**：同第 6 輪。

## 前次盤點發現（2026-11-27 19:10 第 6 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 5 輪比**：列數變化全部來自 Q015 補爬（外資持股、法人各 +36）。
- **I023 上游恢復**：MOPS `t21sc03_115_9_0.html` 在台北 18:58 重新產生，456,350 bytes、997 家、結尾完整。但 API 的記憶體快取（24 小時）還是截斷頁，**重啟 uvicorn 後** 2308 as_of 2026-10-10 才回 2026/09。pop 的 6 列仍凍結，留給指令 5。Q013 不再被跳過。
- **第 5 輪提交**：`cbe3130`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q016（最舊的可跑 draft），5／5 PASS；補爬 TWSE 96 列。1101 PBR 第 100 百分位 → 不追價，官網抽查一致。2454 股價 2026-04 → 10 從 1,465 漲到 5,165，隱含每股淨值穩定，資料一致。
- **出題（指令 2）**：補 1 題 **Q017**（產業）：`company_basic_info_list`、`chain_info_list` 第一次有斷言。實收資本額 vs 外資持股表的發行股數 × 10 是獨立兩源（有特別股的 1101、2882 不適用：1101 差額剛好 2 億股特別股）。產業鏈表的實體鍵要含子鏈，否則誤報 2,275 列。
- **建議修復順序**：I023（S1，上游已恢復，可以修了）→ I019 → I022 → I020 → I016（S2）→ I025 → I024 → I021、I018。

## 前次盤點發現（2026-11-27 19:05 第 5 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 4 輪比**：列數變化全部來自 Q012 補爬；`raw_financial_analysis` usable 94.8 → 94.9%（新增 8 列全部可用）。I023 上游仍截斷。
- **第 4 輪提交**：`c247cdf`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q015（唯一可跑的 draft），6／6 PASS；三檔都沒有籌碼訊號。跳過 Q005、Q007、Q010、Q013、Q014（同前）。
- **出題（指令 2）**：補 1 題 **Q016**（估值，2454、2882、1101 PBR 百分位）。原本想加「同一財報季內隱含每股淨值不變」的合理性斷言：用公告期限推換季日，全表 49／1,065 組誤判（公司常提早公告）。TWSE BWIBBU 有「財報年/季」欄，adapter 也有解析，但沒有輸出 → 開 **I025**。這一欄同時是 I020（2882 EPS 基準）診斷需要的證據。
- **建議修復順序**：I023（S1，等上游）→ I019 → I022 → I020 → I016（S2）→ I025（S3，也解鎖 I020 的確認）→ I024（S3＋S4）→ I021、I018。

## 前次盤點發現（2026-11-27 18:55 第 4 輪指令 7，`snapshots/2026-11-27.json`）

- **和第 3 輪比**：只有 `ohlcv_daily` +6（Q011 重爬當月）。I023 上游仍截斷。
- **第 3 輪提交**：`944bd98`，PR #82 8 個 check 全過，沒有補救。
- **挑題**：執行 Q012（可跑的 draft 中最舊的）。補爬 MOPS 29 列全部 found；C1、C2 對公司公布的 EPS 9＋8 列全部一致。跳過 Q005、Q007、Q010（同前）、Q013（I023 上游）、Q014（依賴 I024，C5 必定 FAIL）。
- **出題（指令 2）**：可跑的 draft 為 0。補 1 題 **Q015**（籌碼）：外資持股的股數／比率／上限三欄內部一致（上游直接給的欄位，算錯值防線）。出題時發現 TWSE 的持股比率是**捨去**不是四捨五入（全表 35／88 列用四捨五入會誤判），以及 2004 年 1103 有 6 列上游把上限寫成 0.00（L0，已寫進 C3）。
- **README**：指令 7 出題每輪最多 2 題（被 issue 擋住的 draft 會越積越多）。
- **建議修復順序**：同第 3 輪。I024 方案 B（0 次上游呼叫）修好後 Q014 就能跑。

## 前次盤點發現（2026-11-27 18:40 第 3 輪指令 7，`snapshots/2026-11-27.json`）

- **和 18:29（第 2 輪）比**：沒有任何變化（列數、usable%、剖析都一樣）。
- **第 2 輪提交**：`c1606a3`，PR #82 第一次 `test-live-sql` 失敗：`poc.raw_market_valuation_summary` 45 秒逾時（0 bytes），同一段 log 還有 `/quarterly-financials`、`/financial-analysis` 的 504，屬上游環境（本 commit 只改 `verify_questions/`）。依指令 8 `gh run rerun 45983338681 --failed` 重跑一次，8 個 check 全過。
- **I023 上游仍未恢復**：MOPS 115/09 頁 18:40 仍是 133,276 bytes、284 家。Q013 的 TWSE 補爬繼續延後。
- **挑題**：執行 Q011（可跑的 draft 中最舊的）。依 §8.3 規則 5 先 `crawl_delete_rows` 當月 3 列（pin 3、0 次上游）再重爬（3 次 API），日 K 最新日從 11-25 變成 11-27。跳過 Q005、Q007、Q010（同前）、Q013（等 I023 上游）。
- **出題（指令 2）**：可跑的 draft 剩 Q012、Q013，補 1 題 **Q014**（股利，第二個 `accuracy`）：golden 取自 TWSE 除權除息計算結果表（27 個事件），FinMind 與 yfinance 都分毫不差（調整後配息率，例：2317 2026 公告 7.2 元、實際 7.171792 元）。C5 抓到 I024。
- **新 issue**：I024（S3＋S4）FinMind 股利把增資／減資除權當成金額全 0 的股利事件；`dividend` 只有 1 列，但 `raw_dividend_history` 裡還有 331 個（6.1%），cron 輪到時會白打 331 次 FinMind。
- **建議修復順序（§7.4）**：I023（S1，等上游）→ I019 → I022 → I020 → I016（S2）→ I024（S3＋S4，方案 B 0 次上游呼叫，成本最低）→ I021、I018（S3，待使用者決定）。

## 前次盤點發現（2026-11-27 18:29 第 2 輪指令 7，`snapshots/2026-11-27.json`）

- **和 18:15（第 1 輪）比**：列數變化全部來自第 1 輪的 Q008 補爬；§7.5 剖析報出 `monthly_revenue_twse` 3 組新的實體重複，就是 I023（剖析能抓到這個失效模式，確認有報警）。24 小時內 API 請求 44 次、5xx 0 次。
- **I023 上游還沒恢復**：`upstream_peek.py t21sc03 sii:115:9` 18:29 仍是 133,276 bytes、284 家、Last-Modified 09:59:23 GMT。
- **第 1 輪提交**：`2f54762`，[PR #82](https://github.com/jeffrey82221/twstock_api/pull/82) 8 個 check 全過（test-db-demo、endpoint、live-sql、pg-tool、pipeline、source、sql、upstream），沒有補救。
- **挑題**：執行 Q009（最舊的可跑 draft）。跳過 Q005、Q007、Q010（理由同第 1 輪）。
- **工具**：`crawl_card.py` 新增 `since`：`crawl_insert_filtered` 的 filters 只有 = 與 IN，Q009 的 360 列 pending 全在窗口外，照 DESC 補會白爬 6 列。Q008、Q009 的 crawl 步驟補上 `since`。
- **LEDGER 結構**：「前次盤點發現」只留最近一輪，更早的搬到 [`LEDGER_HISTORY.md`](LEDGER_HISTORY.md)（README §6.4）。
- **出題（指令 2）**：draft 剩 Q007、Q010、Q011，但 Q007、Q010 被 issue 擋住，可跑的只有 Q011。指令 7 原文「draft 少於 3 題」沒扣掉被擋住的題，改成「可跑的 draft 少於 3 題」（README 指令 7），本輪補 2 題：
  - **Q012**（體質）2330、2317、2454 年度 EPS 連續成長：**第一個 `accuracy` 斷言**，golden 值 8 筆（年報、法說會），C1 年度、C2 四季合計，加完整、唯一、精確。預估補爬 MOPS 29 列。2330 2025 的 66.25（法說稀釋 EPS）vs DB 66.26 定義不同，先不放。
  - **Q013**（成長）2330、2317、1402 月營收年增率：`monthly_revenue`（FinMind）第一次有斷言（完整、唯一、及時、一致、精確），預估補爬 FinMind 17、TWSE 9 列。**補爬前要先確認 MOPS 115/09 頁恢復**（2317 在截斷點之後，I023）。
  - 兩題的 SQL 都已執行過；C1／C2／C3 的 FAIL 是還沒補爬的列，已有的 2330 列全部通過。
- **建議修復順序**：同第 1 輪（I023 → I019 → I022 → I020 → I016 → I021、I018）。

## 前次盤點發現（2026-11-27 18:15 第 1 輪指令 7，`snapshots/2026-11-27.json`）

- **和 00:04 那份比**：只有 `sbl_history` −296 列、跨 as_of 重複 302 → 0（I017 修復）；沒有新的全空欄位，raw 平均 usable 96.0% 不變，24 小時內 API 請求 9 次、5xx 0 次。
- **工具修正**：`snapshot.py` 同一天重跑時原本和前一天的 snapshot 比，會把今天稍早的變化重報一次，也看不到這一輪的變化；改成一律和最近一份比（讀進記憶體後才覆寫）。`retry_failed.py` 的 `raw_dividend_history_yfinance` seed 還寫 `company_list`（I015 前的上游），`--apply` 會刪錯 seed；改成 `company_basic_info_list`。
- **挑題**：執行 Q008（最舊的 draft）。跳過 Q005（只剩使用者決定保留的 C1）、Q007（依賴 I016）、Q010（依賴 I019、I020，C2、C3 必定 FAIL）。Q009、Q011 留給下一輪。
- **新 issue**：I022（S2，L1）產品營收負數列被丟掉；I023（S1，L0＋L1）MOPS 9 月月營收頁在台北 17:59 被截斷，adapter 當成完整頁，本輪補爬的 2308、2882、3045 有 6 列缺 9 月。I023 是從 Q008 C3 的可比對列數 12 < 預期 15 追到的。
- **出題**：draft 有 Q007、Q009、Q010、Q011 四題，不需要補。
- **建議修復順序（§7.4）**：I023（S1 完整性；先確認上游恢復）→ I019（S2 唯一性／及時性）→ I022（S2 完整性）→ I020（S2 一致性，假說待確認）→ I016（S2 完整性，方案待決定）→ I021、I018（S3，待使用者決定）。

## 前次盤點發現（2026-11-27 00:04 指令 7，第一份含 §7.5 剖析）

- **raw 平均 usable 96.0%**，與前次相同；只多了 Q005 補爬的 9 個股利事件。
- **第一次維度剖析**：13 個全空欄位（8 個 I016、5 個結構性），4 組實體重複（2 個缺陷 I017、I018，2 個合法），2 組部分空值待查（法人 27 列、月營收 YoY）。分類見「剖析基線」。
- **新 issue（全部 diagnosed）**：I017 借券視窗重疊（S2）、I018 新聞重複與單日覆蓋（S3，待決定）、I019 金融股 Q3 凍結成上一季（S2）、I020 2882 TWSE 隱含 EPS 與 MOPS 差 6–7%（S2，假說待確認）、I021 日 K 當月凍結（S3，待決定）。
- **維度矩陣的空格**：準確一欄全空；精確、合理只有 Q011／Q009 的 draft 試跑；唯一性正式斷言只有 Q008 C5（draft）。
- **挑題**：執行 Q006（最舊的 draft）。跳過 Q005（failing，但唯一的 FAIL C1 是使用者決定保留的）與 Q007（依賴未修的 I016，且使用者在 `app/service.py` 有進行中的修改）。
- **提交**：`93db519`，[PR #81](https://github.com/jeffrey82221/twstock_api/pull/81) 8 個 check 全過（test-db-demo、endpoint、live-sql、pg-tool、pipeline、source、sql、upstream），沒有補救。
- **提交（續）**：`2567b60`（補記 CI）PR #81 8 個 check 全過。
- **I017 修復（指令 5）**：`sbl_history` 27,058 → 26,762 列，跨 as_of 重複 302 → 0，0 次上游呼叫；Q009 6／6、Q004 5／5 PASS。
- **環境**：MCP `twstock-db` 連線逾時，改用 `server.py` 函式；API 原本沒有啟動。DB 時區是 UTC，台北時間 00:00–08:00 的 `CURRENT_DATE` 是前一天（已寫進 README §7.2）。

## 前次盤點發現（2026-11-26 指令 7）

- **raw 平均 usable 96.0%**，與 I015 後相同；三個最低的 raw 都是已知的合法無資料。
- **新現象 1（→ I016）**：`financial_quarterly_yfinance`／`financial_yearly_yfinance` 共 1,331 列的 `eps_ttm`、`revenue_ttm`、`net_income_ttm`、`operating_margin_pct` 全部 NULL，raw 卻是 `found=true`。usable% 只看 found，看不出這種「成功但全空」。
- **新現象 2（→ Q008 待分流）**：`product_revenue` 166 組（stk_code, ym）中有 16 組產品金額或占比加總對不上（金融業最多，2891 占比合計 449%）。
- **新現象 3**：`company_list` 1,057／2,250（47%），不少上市公司（例：1402 遠東新、1519 華城）還沒進母體；不是品質問題，是還沒爬。
- **沒被任何問題覆蓋的 pop 表**：`monthly_revenue`（FinMind）、`raw_yearly_financials`、`finmind_news`。

## 前次盤點發現（2026-11-26 重建後）

依使用者要求，照 repo README 刪除並重建 `poc`、`pop`、`hidden` 三個 schema（README §10.6），再還原 seed、跑 `retry_failed.py`：

- **usable% 變化（對 2026-11-25）**：`raw_company_valuation` 89.5 → 99.8、`raw_monthly_revenue_twse` 75.1 → 100、`raw_sbl_history` 40.8 → 77.0、`raw_financial_analysis` 88.3 → 94.8、`raw_yearly_financials` 83.0 → 100、`raw_dividend_history` 90.4 → 100、`raw_dividend` 95.1 → 100、`raw_institutional_net_buy_sell` 100 → 100（533 列，假日回溯後取樣日不同）。
- **剩下的非可用列多為正當的 404**：`raw_sbl_history` 85 列（該月無借券）、`raw_finmind_news` 26 列（2330 2019–2024 部分月份 FinMind 無新聞）、`raw_financial_analysis` 15 列。`raw_product_revenue` 剩 1 列為 2637（KY）免申報的合法無資料（I013），`raw_mops_quarterly_financials` 1 列是 8463 上市前。
- **重建後少掉的列**：yfinance 年／季財報約 300／270 列、FinMind 股利事件 5 筆、借券 2 個月。這些 key 已不在目前 seed SQL 的產生範圍內（不是遺失）。
- **新發現**：I011（raw／正規化分歧）、I012（FinMind 股利 end_date 截掉當次事件）。兩者都已修復。
- 備份：`data/backup/pop_hidden_20261125.dump`、`data/backup/pop_seed_lists_20261125.sql.gz`、DB schema `seed_backup_20261125`（23 張 seed，17,332 列；確認無誤後可 DROP）。

## 前次盤點發現（2026-11-25，`snapshots/2026-11-25.json`）

第一份 snapshot，沒有前一份可比；與 README §12（2026-11-24 手動觀察）相比：

- **usable% 變化**：`raw_sbl_history` 40.5 → 40.8（指令 0 重爬 1 列）；其他不變。cron 全部未排程、24 小時內只有 2 次真實 HTTP 請求，資料庫處於靜止狀態。
- **新現象 1：上櫃股完全沒有估值資料**。`raw_company_valuation` 的 168 列 NULL 全是上櫃股（25 檔），且上櫃股可用列數 = 0。`/api/company-valuation` 的上游 TWSE BWIBBU_d 只涵蓋上市。
- **新現象 2：`raw_financial_analysis` 2026 年 19／19 列 NULL**。年報要隔年才公布，seed 卻產生了當年度，每列都是必定作廢的呼叫。另有 2012–2020 年零星 NULL（每年 1–3 檔）。
- **新現象 3：`raw_finmind_news` 的 26 列 NULL 有 24 列是同一檔股票的 2019–2020 全年**，其餘 2 列零星。
- **沒被任何問題覆蓋的 pop 表**：全部 20 張（尚未出題）。

