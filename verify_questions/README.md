# verify_questions — 以投資問題驅動的資料品質驗證

用「真的會拿來做投資決策的問題」當作資料庫的端到端測試。每一題都走同一條路：

1. 用 `crawl_insert_filtered` 補爬這題需要的資料。
2. 用 `select` 查出決策資料。
3. 用 SQL 斷言驗證資料品質。
4. 斷言失敗就追到根因，修 [`db/poc/*.sql`](../db/poc/) 或 [`app/`](../app/) 的 API。
5. 清掉壞資料、重爬，再驗證一次。

問題、執行紀錄、issue 都以檔案留在本資料夾。日常操作是把 [§11 AI 指令](#11-ai-指令) 貼給 Claude，讓它照本文件推進。

---

## 1. 核心概念

[`tests/`](../tests/) 驗證「程式照規格運作」；本系統驗證「資料拿來做決策時是否可信」。

| | `tests/` | `verify_questions/` |
| --- | --- | --- |
| 測試案例來源 | 函式／endpoint 規格 | 投資決策問題 |
| 資料 | fixture、mock | live DB 的 `pop` schema（真實爬到的資料） |
| 擅長抓的錯 | parser、route、SQL 語法 | 單位錯、日期錯位、覆蓋缺口、跨來源矛盾、白爬的列 |
| 通過條件 | assert | SQL 斷言回傳 0 列違規 |

一題問題通常橫跨多張 `pop` 表與多個上游，最容易暴露單元測試看不到的整合問題。

五個原則：

- **斷言就是 SQL**：每個斷言是一句可以直接丟給 MCP `select` 的 `SELECT`，回傳「違規列」，0 列＝通過。
- **補爬是按需的**：只爬問題需要的列，不等 cron 輪到，也不浪費 API 額度。
- **修復要閉環**：程式改好不算完。seed 列一旦 insert，IMMV 結果就固定了，所以還要清 cache、刪壞列、重爬，再重跑原本失敗的斷言，issue 才能關。
- **不為了通過而放寬斷言**：斷言只有在能說明「現實就是如此」時才可以改（例：春節休市），而且要寫進問題卡的「已知限制」。
- **品質維度照 DAMA**：斷言依 DAMA-DMBOK2 的六個核心維度（完整、唯一、及時、有效、準確、一致）加三個延伸維度（精確、可取得、合理）分類，一般定義見 [`DATA_QUALITY_DIMENSIONS.md`](DATA_QUALITY_DIMENSIONS.md)，在本專案的意思與檢核手法見 §7.1。LEDGER 用「表 × 維度」矩陣追蹤哪些格子還沒驗過。沒驗過不等於沒問題：Q001–Q008 的 39 個斷言只有 1 個驗唯一性，2026-11-26 補盤一次就在 4 張表找到重複（§12.1）。

```
            ┌───────────────── 指令 1 盤點 ─────────────────┐
            ▼                                               │
   snapshots/ ＋ LEDGER 維度矩陣                              │
            │                                               │
      指令 2 出題 ─► questions/Q###.md (draft)               │
            │                                               │
      指令 3 執行 ─► 補爬 ─► 取數 ─► 斷言 ─► runs/<日期>_Q###.md │
            │                          │                    │
            │ 全部通過 → passing        │ 失敗                │
            │                          ▼                    │
            │              issues/I###.md (open)            │
            │                          │                    │
            │              指令 4 診斷 → 根因層級 L0–L7       │
            │                          │                    │
            │              指令 5 修復 → 測試 → 上線 → 重爬 → 重跑斷言
            │                          │                    │
            └──── 指令 6 回歸（定期重跑所有 passing 題）◄──────┘
```

出題／驗證（指令 1、2、3、4、6、7、9）和修 issue（指令 5）由兩個 agent 平行執行，各自的工作目錄、可寫的檔與 commit 分開，交接只透過 `issues/` 與 `fixes/`（§11.0）。

## 2. 前置條件

與 [`SETUP.md`](../SETUP.md) 的步驟編號相同（從空 Docker 建置的完整步驟也在那裡）：

- (3) Postgres 正在執行
- (5) API 在 port 5002
- (6) MCP `twstock-db` 已連線
- (8) `pop` schema 已建立

開工前快速確認：

```bash
claude mcp get twstock-db                 # Status: ✔ Connected
curl -s http://localhost:5002/api/health  # API 存活
```

沒通過時：

- **API 沒在跑**：先看 `agent_lock.py status`，`fix` 持有中代表修復 agent 正在重啟或上線，等它釋放（§11.0 第 3 條）；沒有人持有時，在 repo 根目錄以背景方式執行 `.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 5002`，再確認 health 回 200。
- **MCP 連不上**：`server.py` 的 tool 也可以直接呼叫，結果相同（`run_checks.py`、`snapshot.py` 就是這樣做的）：`.venv/bin/python -c "import server; print(server.select('SELECT 1'))"`。寫入類 tool（`crawl_insert_filtered` 等）同樣先 dry run。在 run 紀錄的「前置條件」寫明用的是哪一種。
- **API 跑的是工作目錄的程式**：`git status` 顯示 `app/` 有未 commit 的改動時，先看 diff。補爬會把當下 API 的回應凍結進 IMMV，所以不要補爬受這些改動影響的 endpoint，並寫進 run 紀錄。

## 3. 資料夾結構

```
verify_questions/
├── README.md                   # 本文件：方法與 AI 指令
├── DATA_QUALITY_DIMENSIONS.md  # DAMA 資料品質維度的一般定義（§7.1 的依據）
├── LEDGER.md                   # 總帳：問題狀態、issue 清單、維度矩陣、剖析基線、品質趨勢、最近兩輪的盤點發現
├── LEDGER_HISTORY.md           # 更早的盤點發現（由新到舊）
├── questions/                  # 問題卡，一題一檔
│   └── Q001-valuation-per-percentile.md
├── runs/                       # 每次執行一份：補爬紀錄、斷言結果、維度結論、決策資料、結論
│   └── 2026-11-24_Q001.md
├── issues/                     # 資料品質問題，一個根因一檔
│   └── I001-sbl-history-pre2015-404.md
├── checks/                     # 可重用的斷言模板（Jinja 參數，同 db/poc 的 {{ schema }} 慣例）
│   └── ohlcv_daily/ohlc_consistency.sql
├── snapshot.py                 # 指令 1 盤點：四個 MCP 呼叫＋維度剖析（§7.5），和最近一份 snapshot 比較
├── crawl_card.py               # 指令 3 補爬：依問題卡的 crawl 區塊 dry run → 分批 insert（§8.3 的 row_cnt 上限）
├── run_checks.py               # 執行問題卡的決策 SQL 與斷言
├── upstream_peek.py            # 繞過 adapter 直接看上游原始頁面（準確性抽查、§9.1 診斷）
├── eps_source_scan.py          # 全市場比對 MOPS 財務分析頁與損益表的 EPS／純益率（I041 方案 C，4 次 MOPS）
├── fa_ratio_scan.py            # 全市場用查核過的財報（t163sb04、t163sb05）重算財務分析頁的自填比率並比對（I046，8 次 MOPS）
├── pr_report.py               # 產生 PR 描述的資料品質報告三節（圖、已修復的 issue、未結 issue），每輪 push 後 --update（指令 8 第 3 步）
├── retry_failed.py             # 重爬被凍結的上游失敗列（§10.5）
├── agent_lock.py               # 驗證 agent／修復 agent 共用 DB 與 API 的執行期鎖（§11.0）
├── fixes/                      # 修復 agent 的修復紀錄，一個 issue 一檔（§6.5），只有修復 agent 寫
│   └── I042.md
├── locks/                      # agent_lock.py 的鎖檔（gitignore，不 commit）
└── snapshots/                  # 每次盤點的 MCP 原始輸出與剖析
    └── 2026-11-24.json
```

- 問題用 `Q###`、issue 用 `I###`，三位數遞增、不重用；檔名的 slug 用英文小寫。
- `checks/` 的模板用 `{{ stk_codes }}`、`{{ since }}` 參數。問題卡裡放的是代入參數後、可以直接執行的 SQL。

## 4. 系統循環

| 步驟 | 做什麼 | 用到的 MCP tool | 產出 |
| --- | --- | --- | --- |
| 1 盤點 | 拍下資料庫現況，和最近一份比較（`.venv/bin/python verify_questions/snapshot.py` 一次做完四個呼叫與 §7.5 維度剖析，並印出比較；同一天重跑時比的是今天稍早那份；每次執行另存一個檔，不覆寫，LEDGER 引用印出的檔名） | `crawl_pop_tables`、`pop_raw_quality`、`crawl_status(1440)`、`http_stats(1440)`、`select` | `snapshots/<日期>_<時分>.json`、LEDGER 品質趨勢、維度矩陣、剖析基線 |
| 2 出題 | 依維度矩陣的空格、覆蓋缺口與策略維度（§5）寫問題卡 | `describe_table`、`select`（確認欄位與現有資料） | `questions/Q###.md`（`status: draft`） |
| 3 補爬 | 依問題卡的 `crawl` 區塊補資料（規則見 §8；`.venv/bin/python verify_questions/crawl_card.py Q001 --dry-run` 先看 pending，再拿掉 `--dry-run` 執行。卡片上的股票不在母體時，會自動先補 `company_list` → `company_basic_info_list`（§8.1）；dry run 標「可能低估」的 seed 直接或經由 raw 表讀前面還沒 insert 的 seed（例：`product_revenue_filer_list` 經 `raw_product_revenue_filers` 讀 scope），pending 要等上游真的 insert 後才準；只在 SQL 註解提到的不算） | `select` 看現有 → `crawl_insert_filtered` dry run → 實際寫入 | run 紀錄的「補爬」表 |
| 4 取數 | 執行問題卡的決策 SQL | `select` | run 紀錄的「決策資料」與結論 |
| 5 驗證 | 逐一執行斷言，判定 PASS / FAIL / INCONCLUSIVE（`.venv/bin/python verify_questions/run_checks.py Q001 --decision` 一次跑完決策 SQL 與所有斷言，每個斷言旁印出它的 DAMA 維度；印成 `[?]` 代表標籤不在 §7.1，要改），再依維度彙整 | `select` | run 紀錄的「斷言結果」與「維度結論」；失敗依 §7.3 分流 |
| 6 診斷修復 | 根因分析（§9），修程式並閉環（§10） | `select`（含 `job_control.*`、`hidden.*`）、`poc_rebuild_views`、`pop_check_definitions`、`pop_update_mat_views`、`crawl_delete_rows`、`http_cache_evict`、`crawl_insert_filtered` | `issues/I###.md` 更新、程式 diff、測試結果 |
| 7 回歸 | 定期只跑斷言、不補爬，找出退化 | `select` | LEDGER 狀態更新；退化就開 issue |

**補爬前後的差異**：補爬前的時間序列缺口是「還沒爬」，不算品質問題。完整性斷言一律在步驟 3 之後判定；補爬後仍然有洞，才是品質問題（seed 沒產生該格點，或爬取失敗）。

## 5. 問題設計

### 5.1 策略維度 × 資料表

出題時優先挑「資料錯了會直接導致錯誤決策」的問題，並刻意安排跨來源比對，因為最多品質問題藏在那裡。

| 策略維度 | 典型決策問題 | 主要 `pop` 表 | 跨來源／內部一致性比對機會 |
| --- | --- | --- | --- |
| 估值 | PER／PBR 在自身 N 年第幾百分位？低於大盤？ | `company_valuation`、`market_valuation_summary` | `close_price` vs `ohlcv_daily.close`；`close_price / eps_ttm ≈ per`；`close_price / bvps ≈ pbr`；`eps_ttm` vs `financial_quarterly_yfinance.eps_ttm` |
| 成長 | 月營收 YoY 連 3 個月 > 20%？季毛利率連升？ | `monthly_revenue_twse`、`monthly_revenue`、`mops_quarterly_financials`、`financial_quarterly_yfinance` | TWSE／MOPS vs FinMind 月營收；MOPS vs yfinance 季 EPS；季營收量級 vs 三個月月營收合計 |
| 體質 | ROE > 15% 且負債比 < 50% 連 3 年？ | `financial_analysis`、`financial_yearly_yfinance` | `financial_analysis.eps` vs MOPS 四季 EPS 合計 |
| 股利 | 連續配息幾年？現金殖利率？除息後多久填息？ | `dividend`、`dividend_yfinance`、`company_valuation`、`ohlcv_daily` | FinMind vs yfinance 現金股利；FinMind 除息日 vs TWSE 日 K 的除權息標記（`change` 為 NULL）與參考價（Q051）；`dps / close_price` vs `dividend_yield_pct` 是互推，不算 |
| 籌碼 | 外資連續買超？外資持股比上升？（借券賣出／餘額目前沒有來源：`sbl_history` 是 t13sa870 的**已完成還券**合約，不能當放空壓力） | `institutional_net_buy_sell`、`foreign_ownership`、`sbl_history` | 法人買賣超方向 vs 外資持股比變化方向 |
| 技術 | 站上 60 日均線？近 20 日波動度？ | `ohlcv_daily` | 日 K vs 估值收盤價；交易日曆 vs 法人資料的交易日 |
| 產業 | 同產業鏈誰估值最低、成長最快？產品營收結構？ | `chain_info_list`、`company_basic_info_list`、`company_business_items`、`product_revenue` | `product_revenue.total_revenue` vs 月營收 |
| 事件 | 重大新聞後股價反應？ | `finmind_news`、`ohlcv_daily` | 新聞日 vs 交易日對齊 |
| 市場 | 大盤 PER 是否在歷史高檔？ | `market_valuation_summary` | 市場市值 vs 個股 `market_cap` 加總量級 |

### 5.2 一題好問題的條件

- **可決策**：有明確的 if-then（「PER 低於第 20 百分位就列入觀察」），不是單純「列出資料」。
- **範圍可負擔**：補爬量要在 §8.3 預算內。通常 ≤ 5 檔、時間窗 ≤ 3 年。
- **涵蓋邊界**：每批問題合計至少涵蓋上市與上櫃、金融股、近一年新上市、除權息月份、長假（春節）。
- **分母要完整**：決策是「某產業／全市場中有多少比例」時，先用 TWSE ISIN（§7.1）對照 `company_basic_info_list` 的母體，缺的公司寫成 completeness 斷言。`company_list` 只收產業鏈平台上的公司，上市約 9% 永遠進不來（I028）；第 38 輪 Q046 補爬後仍缺 10／96 家上市半導體業，結論從「擴張」翻成「以權值股為主」。
- **至少一道錯值防線**：至少一個斷言要能抓到「有值但錯」（S1）：`accuracy`（對照管線以外的權威參考值），或兩邊**獨立**的 `cross-source`／`internal`／`temporal`。獨立的意思是兩邊的值不是同一段程式由對方算出來的，寫之前先查 §9.4 的程式（§7.2）。反例：`company_valuation` 的 `eps_ttm`、`bvps`、`dps` 是 adapter 由 PER、PBR、殖利率反推的，拿來互推 PER 必定成立，什麼錯都抓不到。資料庫裡真的沒有獨立來源時（例：Q006 的大盤 PER 全由同一份個股資料加總），題目仍可 `passing`，但要在已知限制寫「沒有錯值防線」與候選來源，run 的維度結論中準確性寫「未驗證」，投資面結論也要寫出這點。
- **至少 3 個 DAMA 維度**：斷言標題以 §7.1 的標籤開頭；一題至少涵蓋 3 個維度，其中要有完整性。
- **一批題目要填矩陣空格**：指令 2 一次出的題目，合計至少要填 LEDGER 維度矩陣的 2 個空格，準確性與唯一性優先。六個核心維度在 `passing` 的題目中都要至少出現一次。
- **斷言數 3–8 個**：同一個標籤最多一個斷言，避免重複（比對範圍不同時例外，在標題寫明）。

### 5.3 代表性股票池

| 代號 | 名稱 | 用途 | 2026-11-24 狀態 |
| --- | --- | --- | --- |
| 2330 | 台積電 | 上市大型權值，資料最完整，當作基準 | 已在 `company_basic_info_list` |
| 2317 | 鴻海 | 上市大型 | 已在 |
| 2454 | 聯發科 | 上市大型 | **尚未進 `company_list`**，需先走 §8.1 依賴鏈 |
| 1101 | 台泥 | 傳產、穩定配息 | **尚未進 `company_list`** |
| 2882 | 國泰金 | 金融股：財報科目不同，毛利率等常為 NULL | 已在 |
| 6488 | 環球晶 | 上櫃（TPEx 路徑在 `ohlcv` 只有 17／1093 列，覆蓋低） | 已在 |
| 7769 | 鴻勁 | 2025-11-27 新上市：資料起點邊界 | 已在 |

## 6. 檔案格式

### 6.1 問題卡 `questions/Q###-<slug>.md`

以下範例的 SQL 已於 2026-11-24 在 live DB 驗證可執行。C2、C4 於 2026-11-26 依 §7.2 的獨立性規則改寫，也已驗證（C4 可比對 34 列、0 違規）。

````markdown
---
id: Q001
title: 2330、2317 目前本益比在自身近 3 年的第幾百分位？
strategy: valuation          # §5.1 的維度
status: draft                # draft | passing | failing | blocked
stocks: ["2330", "2317"]
window: {since: 2023-11-01, until: 2026-11-24}
pop_tables: [company_valuation, ohlcv_daily, mops_quarterly_financials]
crawl:                       # 步驟 3 依序執行；budget = 本題此 seed 最多補幾列
  - seed: company_valuation_monthly_list
    filters: {stk_code: ["2330", "2317"]}
    order_by: ["valuation_date"]
    budget: 72               # 3 年 × 12 月 × 2 檔
  - seed: ohlcv_monthly_list
    filters: {stk_code: ["2330", "2317"]}
    order_by: ["month_start_date"]
    since: 2023-11-01        # 選填：只補時間欄 >= since 的列（crawl_card.py 轉成 IN 清單；filters 沒有範圍條件）
    budget: 24
  - seed: mops_quarterly_financials_quarter_list
    filters: {stk_code: ["2330", "2317"]}
    order_by: ["quarter_end"]
    budget: 32               # 3 年 × 4 季 × 2 檔，加上窗口前 4 季（C4 要近四季合計）
issues: []
last_run: null
---

## 決策情境
目前 PER 低於自身 3 年第 20 百分位、且殖利率高於 3 年中位數 → 列入分批買進觀察；
PER 高於第 80 百分位 → 不追價。

## 決策 SQL
```sql
WITH v AS (
  SELECT stk_code, as_of, per, dividend_yield_pct
  FROM pop.company_valuation
  WHERE stk_code IN ('2330','2317') AND as_of >= DATE '2023-11-01'
), latest AS (
  SELECT DISTINCT ON (stk_code) stk_code, as_of, per, dividend_yield_pct
  FROM v ORDER BY stk_code, as_of DESC
)
SELECT l.stk_code, l.as_of, l.per,
       round(100.0 * (SELECT count(*) FROM v WHERE v.stk_code = l.stk_code AND v.per <= l.per)
             / NULLIF((SELECT count(per) FROM v WHERE v.stk_code = l.stk_code), 0), 1) AS per_pctile,
       l.dividend_yield_pct,
       (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY dividend_yield_pct)
          FROM v WHERE v.stk_code = l.stk_code) AS yield_median,
       (SELECT count(*) FROM v WHERE v.stk_code = l.stk_code) AS n_months
FROM latest l
```

## 斷言（每句回傳違規列，0 列 = PASS）

### C1 completeness — 每檔每月 5 日都有一筆估值
```sql
WITH expected AS (
  SELECT s.stk_code, (date_trunc('month', g) + INTERVAL '4 days')::date AS as_of
  FROM unnest(ARRAY['2330','2317']) AS s(stk_code)
  CROSS JOIN generate_series(DATE '2023-11-01', CURRENT_DATE, INTERVAL '1 month') AS g
)
SELECT e.stk_code, e.as_of AS missing_as_of
FROM expected e
LEFT JOIN pop.company_valuation v ON v.stk_code = e.stk_code AND v.as_of = e.as_of
WHERE v.stk_code IS NULL AND e.as_of <= CURRENT_DATE
```

### C2 validity — PER、PBR、殖利率在合理範圍
```sql
SELECT stk_code, as_of, per, pbr, dividend_yield_pct
FROM pop.company_valuation
WHERE stk_code IN ('2330','2317') AND as_of >= DATE '2023-11-01'
  AND (per <= 0 OR per > 300 OR pbr <= 0 OR pbr > 50
       OR dividend_yield_pct < 0 OR dividend_yield_pct > 25)
```

### C3 cross-source — 估值收盤價 = 日 K 收盤價（誤差 1%）
```sql
SELECT v.stk_code, v.data_date, v.close_price, o.close
FROM pop.company_valuation v
JOIN pop.ohlcv_daily o ON o.stk_code = v.stk_code AND o.trade_date = v.data_date
WHERE v.stk_code IN ('2330','2317') AND abs(v.close_price - o.close) > 0.01 * o.close
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
SELECT count(*) FROM pop.company_valuation v
JOIN pop.ohlcv_daily o ON o.stk_code = v.stk_code AND o.trade_date = v.data_date
WHERE v.stk_code IN ('2330','2317')
```

### C4 cross-source — 估值隱含 EPS（收盤價 ÷ PER，TWSE BWIBBU）= MOPS 近四季單季 EPS 合計（誤差 2% 或 0.05 元，排除 3 月取樣）
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps, available_date
  FROM pop.mops_quarterly_financials WHERE stk_code IN ('2330','2317') AND eps IS NOT NULL
), m AS (
  SELECT v.stk_code, v.as_of, v.eps_ttm, s.n_q, s.span, s.mops_4q
  FROM pop.company_valuation v
  CROSS JOIN LATERAL (
    SELECT count(*) AS n_q, sum(eps) AS mops_4q,
           max(fiscal_year * 4 + quarter) - min(fiscal_year * 4 + quarter) AS span
    FROM (SELECT fiscal_year, quarter, eps FROM q
          WHERE q.stk_code = v.stk_code AND q.available_date <= v.as_of
          ORDER BY fiscal_year DESC, quarter DESC LIMIT 4) last4) s
  WHERE v.stk_code IN ('2330','2317') AND v.as_of >= DATE '2023-11-01'
    AND v.eps_ttm IS NOT NULL AND extract(month FROM v.as_of) <> 3
)
SELECT stk_code, as_of, round(eps_ttm, 3) AS twse_implied_eps, mops_4q
FROM m WHERE n_q = 4 AND span = 3 AND abs(eps_ttm - mops_4q) > greatest(0.05, 0.02 * abs(mops_4q))
```
可比對列數（必須 > 0，否則 INCONCLUSIVE）：
```sql
WITH q AS (
  SELECT DISTINCT stk_code, fiscal_year, quarter, eps, available_date
  FROM pop.mops_quarterly_financials WHERE stk_code IN ('2330','2317') AND eps IS NOT NULL
), m AS (
  SELECT v.stk_code, v.as_of, s.n_q, s.span
  FROM pop.company_valuation v
  CROSS JOIN LATERAL (
    SELECT count(*) AS n_q, max(fiscal_year * 4 + quarter) - min(fiscal_year * 4 + quarter) AS span
    FROM (SELECT fiscal_year, quarter FROM q
          WHERE q.stk_code = v.stk_code AND q.available_date <= v.as_of
          ORDER BY fiscal_year DESC, quarter DESC LIMIT 4) last4) s
  WHERE v.stk_code IN ('2330','2317') AND v.as_of >= DATE '2023-11-01'
    AND v.eps_ttm IS NOT NULL AND extract(month FROM v.as_of) <> 3
)
SELECT count(*) FROM m WHERE n_q = 4 AND span = 3
```

### C5 timeliness — 實際資料日與取樣日差距 ≤ 12 天
```sql
SELECT stk_code, as_of, data_date, as_of - data_date AS lag_days
FROM pop.company_valuation
WHERE stk_code IN ('2330','2317') AND data_date < as_of - 12
```

## 已知限制
- 虧損期間 PER 為 NULL，這是定義上的空值，不是缺值；百分位只算非 NULL 月份。
- `eps_ttm`、`bvps`、`dps` 是 adapter 由 PER、PBR、殖利率反推的（`app/valuation_source.py`），彼此互推必定成立，所以不拿來寫一致性斷言。C4 改和 MOPS 季報比：不同發布者、不同 adapter。
- C4 排除 3 月取樣：公司常在 3/31 期限前就公告年報，TWSE 會先換 EPS 基準，本系統的 PIT 則以期限為準。2330 在 2020–2026 每年 3 月的取樣都對不上，其他月份 0 違規。
- C4 的 ±2% 只對「四季內股本不變、沒有特別股」的公司成立：交易所 PER 的分母是當時的股數（含特別股），公告 EPS 是加權平均的普通股。有特別股時下限改成普通股比例（[Q010](questions/Q010-financial-holding-valuation.md) C2，[I020](issues/I020-2882-twse-per-eps-vs-mops.md)）。股本有變動時不可判定、不放寬區間：MOPS 單季 EPS 是累計 EPS 相減，累計 EPS 用會計年度年初起的加權股數，四季合計沒有可比的股數基準；只判「最早一季所屬年度 1/1 到 as_of」每月都有股數、變動 ≤ 0.5% 的列，寫法見 [Q001](questions/Q001-valuation-per-percentile.md) C6（[I036](issues/I036-implied-eps-vs-share-count-change.md)）。
- C5 容忍 12 天：2022-02-05 取樣日的實際資料日是 2022-01-26（春節休市 10 天）。

## 歷次結果
| 日期 | 結果 | run | 備註 |
| --- | --- | --- | --- |
````

### 6.2 執行紀錄 `runs/<YYYY-MM-DD>_Q###.md`

````markdown
# Q001 run — 2026-11-24

## 補爬
| seed | filters | dry-run pending | inserted | 秒數 | 本次列的 raw 可用率 |
| --- | --- | ---: | ---: | ---: | ---: |

## 決策資料
（決策 SQL 的結果表）

## 斷言結果
| 斷言 | 維度 | 結果 | 違規列數 | 可比對列數 | 說明 |
| --- | --- | --- | ---: | ---: | --- |
| C1 | 完整性 | PASS | 0 | — | |

## 維度結論
（十個維度各一行：PASS／FAIL／未驗證（時點正確性 2026-12-03 起從及時性拆出）。未驗證要寫原因；只有推導欄位互推、沒有獨立比對的，寫「未驗證」）
| 維度 | 狀態 | 依據 |
| --- | --- | --- |
| 準確性 | 未驗證 | 沒有 accuracy 斷言；C4 是獨立來源互證，屬一致性 |

## 準確性抽查（決策結論會觸發動作時才做；觸發值已在本題 accuracy 斷言的 golden 裡時，寫「在 Cn 的 golden 裡，不另外抽查」）
| 值 | DB | 權威來源（URL、取得時間） | 權威值 | 結果 |
| --- | --- | --- | --- | --- |

## 結論
- 投資面：（依決策情境給出結論；資料有 FAIL 時明寫「結論不可信」；列出決策用到、但狀態是「未驗證」的維度）
- 品質面：新開 issue／附加到既有 issue／修改斷言（附理由）
````

「斷言結果」的結果欄以**最終結果**開頭（`PASS`、`FAIL`、`INCONCLUSIVE`），補充寫在後面的括號：`quality_summary.py` 只看開頭的字。同一輪先 FAIL、改寫斷言後 PASS 時寫 `PASS（改寫後；原版 FAIL 1）`，不要寫 `FAIL → PASS`（第 95 輪 Q094 C4 這樣寫，被算成 FAIL）。

### 6.3 Issue `issues/I###-<slug>.md`

````markdown
---
id: I001
title: raw_sbl_history 在 2015-09 以前全部 404
severity: S4                 # §7.4
dimension: 可取得性           # 違反的 DAMA 維度（§7.1）
layer: null                  # 診斷後填 L0–L7（§9.2）
status: open                 # open | diagnosed | closed | wontfix（修復中的進度在 fixes/I###.md，§6.5）
pop_tables: [raw_sbl_history, sbl_history]
seeds: [sbl_history_monthly_list]
found_by: [Q005]
---

## 症狀（附可重現的 SQL）
## 證據（http_log、直接呼叫 API 的結果、上游官網對照）
## 根因
## 同類掃描（同一個失效模式寫成 SQL 掃所有 pop 表的結果；不同根因另開 issue）
## 修復方案（改哪些檔、要不要新增 _v2 SQL、影響多少既有列、預估重打 API 次數）
## db/poc 規則檢查（修復方案動到 SQL 時必填，逐條對照 db/poc/README.md，見 §10.1）
## 修復紀錄（驗證 agent 關單時寫：diff 摘要、測試結果，連到 fixes/I###.md）
## 重爬與驗證（驗證 agent 關單時寫：重爬的實際數字、found_by 問題重跑的結果與 run 連結）
## 修復驗證失敗（只在退回 diagnosed 時寫：哪個斷言、實際值，給修復 agent 看）
````

issue 檔只有驗證 agent 寫。修復 agent 不改 issue 檔，進度寫在 `fixes/I###.md`（§6.5），驗證 agent 關單時把摘要搬進上面兩段。

### 6.4 `LEDGER.md`

```markdown
# Ledger

## 問題
| ID | 策略 | 標題 | 狀態 | 最後執行 | 未結 issue |

## Issues
| ID | 嚴重度 | 維度 | 層級 | 標題 | 狀態 | 發現於 | 修復 commit |

## 維度矩陣（pop 表 × DAMA 維度）
| pop 表 | 策略 | 完整 | 唯一 | 及時 | 有效 | 準確 | 一致 | 精確 | 可取得 | 合理 |
（列出所有 pop 正規化表。格子寫最近一次的斷言結果與出處，例：`Q001-C1 ✓`、`Q005-C1 ✗`；
只有 §7.5 剖析涵蓋、沒有斷言時寫 `剖析`；推導欄位互推不算；都沒有就寫 `—`。
`—` 是下一輪出題的目標，準確與唯一優先）

## 剖析基線（§7.5）
| pop 表 | 欄位或實體鍵 | 現況 | 分類 | 依據 |
（部分空值欄位、全空欄位、實體重複各一行。分類：結構性空值／合法無資料／缺陷（附 issue）。盤點只報告相對這張表的變化）

## 品質趨勢（每次盤點一行）
| 日期 | raw 平均 usable%（可取得） | 最低三個 raw（usable%） | 全空欄位數（完整） | 實體重複列數（唯一） | 新開／關閉 issue |

## 最新盤點發現／前次盤點發現
（指令 1、7 的發現；只留最近兩輪，更早的搬到 LEDGER_HISTORY.md 最前面）

## 重爬紀錄
| 日期 | seed | filters | 刪除列數 | pinned | 重爬後狀態 | 相關 issue |
```

`snapshots/<日期>_<時分>.json`（2026-12-05 前是一天一個 `<日期>.json`，同一天重跑會覆寫）的格式是 `{"taken_at": ..., "crawl_pop_tables": [...], "pop_raw_quality": [...], "crawl_status": [...], "http_stats": {...}, "profile": {...}}`。前五項是各 tool 的原始輸出；`profile` 是 §7.5 的剖析：`fields`（每表 `rows` 與每欄 `non_null` 列數）、`entity_dups`（每表的實體鍵、`keys` 重複組數、`extra_rows` 多出的列數）、`latest`（每表最新資料日）。

### 6.5 修復紀錄 `fixes/I###.md`（修復 agent 專用）

````markdown
---
issue: I042
status: fixing               # fixing | deployed | blocked
branch: fix/I042-tpex-first-day
plan: A                      # 採用 issue「修復方案」的哪一個
commits: []                  # 這個 issue 的 fix commit（程式＋上線紀錄）
blocked_reason: null         # blocked 時寫原因與解除條件
---

## 修改（diff 摘要、新增的重現測試）
## 測試（§10.1 該層必跑測試的指令與結果）
## 上線（重啟 API／重建 view、IMMV 的步驟，持有 fix 鎖的起訖時間）
## 刪除與重爬（crawl_delete_rows／http_cache_evict／crawl_insert_filtered 的實際數字，先 dry run）
## found_by 斷言（run_checks.py 唯讀重跑的結果；不寫 runs/、不改問題卡）
## CI（commit、run、結果與補救）
## 給驗證 agent（流程文件的建議、要補的復發防線斷言、要更新的已知限制）
````

- `deployed`：程式已快轉併回共用分支、API／view 已上線、壞列已重爬、found_by 的斷言用 `run_checks.py` 重跑全過、CI 全過。驗證 agent 看到 `deployed` 才會去正式重跑與關單（§11.0 第 6 條）。
- `blocked`：缺使用者決定、上游額度、或修到一半發現方案不成立；寫清楚，驗證 agent 會在「最新盤點發現」列出。

## 7. 品質斷言

### 7.1 品質維度（DAMA）

維度採用 DAMA-DMBOK2 的六個核心維度加三個延伸維度，一般定義見 [`DATA_QUALITY_DIMENSIONS.md`](DATA_QUALITY_DIMENSIONS.md)。下表把每個維度落到本專案：「在本專案問的是」是它在這個資料庫裡的意思；「標籤」是斷言標題開頭要寫的字，一個標籤只屬於一個維度；「常見根因」是 §9 診斷的起點。

| 維度 | 在本專案問的是 | 標籤 | 範例（回傳違規列） | 常見根因 |
| --- | --- | --- | --- | --- |
| 完整性 Completeness | 期望的每個格點都有列，而且有列的必要欄位有值。`found=true` 也可能整欄是空的（I010、I016），所以要看欄位，不能只看 found | `completeness`（格點）、`field`（欄位） | 格點：`generate_series` 產生期望格點 `LEFT JOIN` 實際表，取 NULL（§6.1 C1）。欄位：`SELECT stk_code, as_of FROM pop.financial_quarterly_yfinance WHERE stk_code IN (...) AND eps_ttm IS NULL` | L3 seed 漏格點；L1 把失敗當成功；L0 來源本來就沒有 |
| 唯一性 Uniqueness | 同一個實體（交易日、事件、季度、新聞、借券交易）只算一次。有唯一索引的表主鍵不會重複，要查的是**實體鍵**：同一事實被兩個 as_of 取到、上游清單重複、相鄰取樣窗口重疊。重複會讓百分位、次數、加總多算 | `uniqueness` | `SELECT stk_code, fiscal_year, quarter, array_agg(as_of ORDER BY as_of) FROM pop.mops_quarterly_financials WHERE fiscal_year IS NOT NULL GROUP BY 1, 2, 3 HAVING count(*) > 1`。各表的實體鍵見 `snapshot.py` 的 `ENTITY_KEYS` | L3 兩個格點對到同一期；L5 攤平沒去重；L0 上游重複 |
| 及時性 Timeliness | 資料夠新：資料日不落後取樣日太多、最新一期已經進來 | `timeliness`、`freshness` | 落後：`WHERE data_date < as_of - 12`。最新一期：見下方 freshness | 還沒爬；L0 上游晚公告；L6 排程 |
| 時點正確性 Point-in-time（2026-12-03 起從及時性拆出，後果係數 4） | 決策時點只看得到當時已公布、而且是當時版本的資料：不早於公告（前視）、母體含之後下市的公司（存活者）、不是事後更正的版本 | `point-in-time` | `available_date > as_of`（Q002 C3）；大盤估值用當天股數（Q006 C6）。完整防線（四個時間、查詢原則、`pit_audit.py`）見 §13 | L2／L3 as_of 設計；L0 上游只有現行母體（I034） |
| 有效性 Validity | 格式、型態、代碼、數值範圍符合規格 | `validity` | `WHERE per <= 0 OR per > 300 OR pbr <= 0 OR pbr > 50`（§6.1 C2）；`WHERE stk_code !~ '^[0-9]{4}[0-9A-Z]{0,2}$'` | L1 parser；L5 型別轉換 |
| 準確性 Accuracy | 值和現實相符。只有對照**管線以外**的權威參考值才算：公司公告、年報、官網頁面上的 golden 值，或指令 3 的官網抽查。兩個來源一致屬於一致性，因為兩邊可能同錯 | `accuracy` | golden 值骨架見下方 | L1 單位、欄位對錯；L0 上游錯 |
| 一致性 Consistency | 同一事實在同表欄位、不同來源、不同時間點之間一致，單位與定義相同。兩邊必須獨立（§7.2） | `internal`、`cross-source`、`temporal`、`unit` | internal：三大法人合計（上游提供）= 各法人加總（Q004 C2）。cross-source：估值隱含 EPS = MOPS 近四季 EPS（§6.1 C4）。temporal：TTM = 分次抓到的 12 個月加總（Q002 C6）。unit：季營收 vs 三個月月營收合計，比值偏離 1 一個數量級以上就算違規 | L1 單位、民國年；L5 日期對齊；raw 與正規化分歧（I011） |
| 精確性 Precision | 細緻度足以支撐決策與門檻：價格落在升降單位上，金額單位的捨入不會吃掉比對門檻 | `precision` | 升降單位：見下方 | L5 型別（numeric 轉 int）；上游四捨五入；還原價混入 |
| 可取得性 Accessibility | 需要時拿得到：補爬的列 raw 可用，上游沒有封鎖或限流 | `availability` | `SELECT stk_code, as_of FROM pop.raw_company_valuation WHERE stk_code IN (...) AND (company_valuation IS NULL OR company_valuation->>'found' = 'false')`。盤點另看 `pop_raw_quality` 與 `http_stats` 的 5xx | L6 限流（402 凍結）；L0 封鎖；L3 打了必定沒資料的格點（S4） |
| 合理性 Reasonableness | 欄位間的邏輯與常理：日期先後、物理關係、時間序列跳動在交易制度的限制內 | `reasonableness` | OHLC：`WHERE high < GREATEST(open, close) OR low > LEAST(open, close)`。漲跌幅：見下方 | L1 欄位錯位、日期錯置；L0 減資、除權（寫進已知限制） |

既有問題卡的標籤照舊有效（`availability` 歸可取得性）。可取得性的斷言不必要求 raw 全部 found：上游本來就沒有資料時會是 404，要分的是 404（合法無資料）與 5xx／逾時（被凍結的失敗），用 `job_control.http_log` 該 URL 最近一次的狀態判斷（Q061 C1）。只檢查「欄位有值」的斷言改用 `field`（例：Q007 C2）。

以下範例於 2026-11-26 在 live DB 驗證。

**freshness**：只拿「最新一筆」做決策的題目要寫（例：目前的 PER）。completeness 的格點畫到 `CURRENT_DATE` 時，已經涵蓋最新一期。下例檢查月營收最新的取樣日是不是最近一個已過的 10 日，0 違規：

```sql
SELECT s.stk_code, max(r.as_of) AS latest_as_of,
       (date_trunc('month', CURRENT_DATE - 9) + INTERVAL '9 days')::date AS expected_as_of
FROM unnest(ARRAY['2330','2454','6488']) AS s(stk_code)
LEFT JOIN pop.monthly_revenue_twse r ON r.stk_code = s.stk_code AND r.latest_month_value IS NOT NULL
GROUP BY s.stk_code
HAVING max(r.as_of) IS DISTINCT FROM (date_trunc('month', CURRENT_DATE - 9) + INTERVAL '9 days')::date
```

**precision**：收盤價要落在升降單位上（只套 4 碼股票，ETF 規則不同）。2010–2026 約 2.3 萬列，0 違規；混入還原價或浮點誤差時會違規：

```sql
SELECT stk_code, trade_date, close
FROM pop.ohlcv_daily
WHERE close IS NOT NULL AND stk_code ~ '^[1-9][0-9]{3}$'
  AND close % CASE WHEN close < 10 THEN 0.01 WHEN close < 50 THEN 0.05 WHEN close < 100 THEN 0.1
                   WHEN close < 500 THEN 0.5 WHEN close < 1000 THEN 1 ELSE 5 END <> 0
```

**reasonableness**：單日漲跌不超過漲跌停（2015-06-01 起 10%，之前 7%）。用 `change` 推前一日參考價，不受資料缺口影響；除權息日 TWSE 標 `X`，`change` 解析成 NULL，自動排除。全表 0 違規。新上市前 5 日沒有漲跌幅限制，碰到要寫進已知限制。財報比率的「常理」也要先跑全表：IFRS 下處分利益可列在營業利益內，營益率可以高於毛利率（1103 2020Q4 營益率 228%，Q050 已知限制）：

```sql
SELECT stk_code, trade_date, close, change, round(100 * change / (close - change), 2) AS pct
FROM pop.ohlcv_daily
WHERE change IS NOT NULL AND close - change > 0
  AND abs(change) > (CASE WHEN trade_date >= DATE '2015-06-01' THEN 0.10 ELSE 0.07 END) * (close - change) + 0.01
```

**accuracy**（骨架，不能直接執行）：golden 值由出題的 AI 從管線以外的權威來源取得，每列在註解寫出處與取得日期。不可從 `pop` 抄，否則只是拿自己比自己。來源優先順序：

1. 交易所／主管機關的結果表，而且和管線用的不是同一個 endpoint（例：TWSE 除權除息計算結果表 `rwd/zh/exRight/TWT49U`，Q014）。同一份統計的另一個查詢介面也算：管線用全市場日查詢時，改查個股月查詢或彙總表（法人買賣超 T86 → 外資 `fund/TWT38U`、投信 `fund/TWT44U`，Q040；估值 `BWIBBU_d` → 個股 `afterTrading/BWIBBU?stockNo=`，Q041；上櫃估值 `peQryDate` → 個股 `tpex.org.tw/www/zh-tw/afterTrading/peQryStock?code=<代號>&date=<YYYY/MM/DD>`，回整個月，Q059；上櫃日 K `tradingStock` → 全市場 `afterTrading/dailyQuotes?date=<YYYY/MM/DD>&type=EW`，量值是精確股數與元，管線只到千股、千元，斷言成交股數要容差 500 股，Q060、Q085）。這類 golden 抓得到 adapter 的錯（欄位錯位、取樣日回溯取錯日、「-」轉成 0），抓不到發布者自己算錯，要寫進已知限制。主檔類（上市日、產業別）可用 TWSE 證券編碼查詢 `isin.twse.com.tw/isin/C_public.jsp?strMode=2`（上市；上櫃 `strMode=4`），但它的日期在轉上市或換發 ISIN 時會變，挑 golden 前先全表比一次，對不上的用 MOPS t05st03 判定（Q046）。
2. 公司年報、財報新聞稿（Q012 的台積電）。
3. 新聞轉載的公司公告，至少兩家一致，並在已知限制寫明。

沒有可比的水準值時，管線外的**參考序列**也能驗走勢：Q023 用 TWSE 加權指數（FMTQIK）的月變動驗估算總市值的月變動（比值 ±3%），抓單位錯與漏掉成分股，但不驗水準，標籤用 `reasonableness`。

先確認 golden 和 DB 欄位的**定義相同**：董事會公告的整數股利 ≠ 調整流通股數後的實際配發率（2317 2026 年 7.2 vs 7.171792）；法說會的稀釋 EPS ≠ MOPS 的基本 EPS（2330 2025 年 66.25 vs 66.26）；公司基本資料的實收資本額含特別股，外資持股表（MI_QFIIS）的發行股數只有普通股，特別股另有代號（2882A、2882B、1101B，Q045 C5）。出題前先查本段：第 66 輪 Q076 一開始用了法說會的 2330 66.25，對照本段才改掉。日期欄位也一樣：媒體報導公司「訂 7 月 9 日除息」的日期（2412 2026-06-05）早於 FinMind 的 `announcement_date`（06-15），兩者不是同一個公告，公告日不要拿新聞日期當 golden（Q077）。價格也一樣：新聞的「平盤價」「最高來到」是盤中或前一日的數字（三商壽最後交易日新聞寫 9.83，證交所收盤 9.70），收盤價、成交量的 golden 改用交易所另一個介面（例：歷史日 K 走 STOCK_DAY 時用 MI_INDEX，Q078）。第三方財經網站（財務比率表、統計網站）的數字多半是它們自己從 MOPS 算的：不能當 golden，也不能拿來判斷「公司公布值的口徑不同」（Q076 出題時看到第三方的 ROE 35.06% 就放棄 ROE，執行後才發現財務分析頁 35.39% 和法說會 35.4% 一致）。定義不同時不放進 golden，寫進已知限制。季 EPS 另有一層：Q2–Q4 的單季值是 MOPS 累計值相減得來（I001），和公司直接公布的單季 EPS 會差 ±0.01（2454 2026Q2 15.27 vs 15.28），golden 容許值至少 0.01 並寫明原因（Q034、Q039）。

```sql
WITH golden(stk_code, year, eps) AS (VALUES
  ('<代號>', <年度>, <每股盈餘>)   -- 出處：<年報或官網頁面>，取得於 <日期>
)
SELECT g.stk_code, g.year, g.eps AS golden_eps, f.eps AS db_eps
FROM golden g LEFT JOIN pop.financial_analysis f USING (stk_code, year)
WHERE f.eps IS NULL OR abs(f.eps - g.eps) > 0.005
```

### 7.2 寫法規範

- 單一 `SELECT` 或 `WITH`，不可含 `;`（MCP `select` 的限制）。可以讀 `pop`、`hidden`、`job_control`。
- 送進 `select` 前去掉 `--` 註解：`select` 會把 SQL 包成子查詢，結尾的註解會吃掉外層的 `) LIMIT`。`checks/` 模板的說明寫在註解裡，代入參數後要先去掉。
- 回傳的欄位要足以直接診斷：主鍵、日期，以及出問題的值本身，不要只回 `count(*)`。
- 標題寫成 `### Cn <標籤> — <說明>`，標籤取自 §7.1。
- 比對類斷言（`internal`、`cross-source`、`temporal`、`unit`、`accuracy`）都要另附「可比對列數」查詢。可比對列數為 0 時，結果是 **INCONCLUSIVE**，不是 PASS。可比對列數能事先算出來時（檔數 × 期數），寫在問題卡；實際少於預期時，PASS 也要追少掉的是哪幾組，因為缺的那幾組正是沒被驗到的地方（例：Q008 C3 預期 15、實際 12，追到 I023 的截斷頁）。
- 不是比對類、但針對「指定股票 × 期別」的斷言（`freshness`、`completeness`），寫成從期待集合出發（`unnest(ARRAY[...]) CROSS JOIN 期別` 再 `LEFT JOIN` 資料表），讓缺列也回傳違規；直接 `FROM pop.<表> WHERE ...` 的寫法在還沒爬時是「0 列 = PASS」（第 63 輪 Q073 C1 試跑時發現）。時點類斷言用 `<欄位> IS NOT NULL` 篩選時也一樣：欄位整欄 NULL（例：I039 後的 yfinance `latest_quarter_date`）就 0 列 = PASS，要讀不會 NULL 的欄位或另有斷言保證有值（Q081 C4 第一次執行時發現）。期待集合是「每個交易日都有」時，要扣掉個股停牌日：停牌當天交易所的全市場表不列該股，管線存成全欄 NULL（2867 2025-11-05，Q079 C2 第一次執行 FAIL 的原因），用日 K 成交量 0 或新聞查停牌紀錄。全表規則（`validity`、`precision`、`reasonableness`）不受影響。
- **決策 SQL 也從期待集合出發**：決策 SQL 寫了「資料不足」分支時，要從期待的股票／日期 `LEFT JOIN` 資料表；直接 `FROM a JOIN b` 在缺列時回 0 列，「資料不足」永遠不會出現，run 紀錄看起來像是決策 SQL 壞了而不是資料缺了（第 78 輪 Q085：3718 首日缺列，inner join 回 0 列）。
- **兩邊要獨立**：比對類斷言的兩邊，不能有一邊是同一段程式由另一邊算出來的，否則必定成立。寫之前查 §9.4 的程式與 adapter 原始碼。已知的推導欄位：`company_valuation` 的 `eps_ttm`＝收盤價 ÷ PER、`bvps`＝收盤價 ÷ PBR、`dps`＝收盤價 × 殖利率；`market_valuation_summary` 的 `market_per`、`market_pbr`、`market_dividend_yield_pct` 由同表的加總欄位算出（都在 `app/valuation_source.py`）。這類比對只是算術檢查，不算任何維度的證據，也不填進維度矩陣。季報也有一個：Q4 單季 EPS／營收是 t163sb04 的全年累計減 Q1～Q3（I001），所以「四季加總 = t163sb04 全年」必定成立；要比就和另一份報表的全年值比（t51sb02 的年度 EPS，Q052 C2）。反過來，兩邊都是上游原樣給的欄位、adapter 沒有互算時算獨立：t13sa870 的「借券天數」與兩個日期（Q048 C2）、T86 的三大法人合計與各法人（Q004 C2）。
- **推導值的位數要另外驗**：adapter 自己算的欄位（TTM、比率、年增率）沒有來源位數可對，`float` 加總會留下 `13.709999999999999` 這種雜訊（I040，第 66 輪 Q073 決策輸出才看到）。精確性斷言只驗上游原樣給的欄位（例：Q055 C1 的單季 EPS）時，推導欄位不算被覆蓋；和 golden 比用容差，不要用 `=`；看到決策輸出的長小數要回頭查 adapter 有沒有捨入。
- 斷言只讀 `pop`，不讀 `poc`。`poc` view 每次查詢都會打 HTTP，結果不穩定，也會消耗額度。
- **年、季欄位是 numeric**：`mops_quarterly_financials.fiscal_year`、`quarter` 等是 numeric，`make_date(fiscal_year, 11, 14)` 會報 `function make_date(numeric, integer, integer) does not exist`，要寫 `make_date(fiscal_year::int, …)`（Q081 試跑時抓到）；`extract(...)` 回傳的也是 numeric，同樣要轉。
- **日期用台北時間**：DB 時區是 UTC，台北時間 00:00–08:00 的 `CURRENT_DATE` 還是前一天。freshness、PIT 這類跟「今天」比的斷言，用 `(now() AT TIME ZONE 'Asia/Taipei')::date`（例：Q011 C6）。只是畫格點上限的 `CURRENT_DATE` 差一天沒有影響，可以不改。
- 門檻要寫出理由（例如 C5 的 12 天＝春節最長休市），放在斷言標題或「已知限制」。兩邊的單位或小數位不同時，門檻至少是較粗那邊的半個單位（例：百萬元對千元，誤差下限是 0.5 百萬元），小公司用百分比門檻時要特別檢查。比率類的相對門檻在分母很小時會放大，要同時給絕對門檻（例：隱含 ROE vs 財報 ROE 容許 25% 或 3 個百分點，1101 的 3.8% vs 5.56% 相對差 32%、絕對只差 1.8，Q057 C2）。先確認上游是四捨五入還是**捨去**（TWSE 除權除息計算結果表 TWT49U 的息值捨去到小數第 6 位，5.00001754 → 5.000017，Q090）：TWSE 外資持股比率是捨去到 0.01%，用 ±0.005 的四捨五入門檻全表 35／88 列誤判，改成單邊區間 `[0, 0.01)` 後 0 違規（Q015 C2）。新聞轉載的金額也一樣：「9,465.12 億元」可能是 9,465.1254 捨去而來（Q043 C1），golden 的容許值取一個最小單位，不要取半個。
- **規則要先對全表跑一次**：新規則先不限股票對全表執行，確認違規列不是「現實就是如此」。例：「交易日不是週末」不成立，`ohlcv_daily` 有 83 個 2010–2018 年的週六補行交易日；「成交均價（成交金額 ÷ 成交股數）落在當日高低價之間」也不成立，全表 49 列偏出 1% 以上，都是鉅額交易（價格另議）或 TPEx 量值以千為單位捨入（Q042 已知限制）。

### 7.3 斷言失敗後的分流

1. **排除暫時性**：同一斷言重跑一次。若是爬取當下上游 5xx 或逾時，重跑就會通過；記在 run 的說明欄，不開 issue。

   **缺列時先比 raw 與上游原頁的列數**：`pop` 少一列時，先 grep API 的 log 有沒有 `only .* parsed`（I042 修好後，TWSE STOCK_DAY 與 TPEx tradingStock 解析出的列數少於原始列數會記 `[source-error] … N raw rows but only M parsed`，該月也不寫磁碟快取；`/api/ohlcv` 回應的 `found` 不受影響），再看 `raw_*` 的 JSON 有沒有那一列；raw 也沒有，就直接打上游原頁比列數。上游有、raw 沒有，是 adapter 丟列：上游常在日期或代號欄加註記符號（TPEx 個股月成交 `tradingStock` 的掛牌首日寫成 `115/09/03*`，I042），解析失敗的列被 `continue` 掉，而多數 adapter 只在「全部列都解析失敗」時才記錄。這類缺陷重爬不會好（已結束的月份有快取）。

2. **判斷是否現實如此（L7）**：休市、虧損 PER 為 NULL、金融股沒有毛利率、新上市資料不足。這類情況修改斷言或縮小範圍，並寫進「已知限制」，不開 issue。
3. **其餘開 issue**：先搜尋 `issues/`，看有沒有相同 `pop_tables` 與症狀的未結 issue。有就把本題加進該 issue 的 `found_by`，沒有才開新的。issue 的 `dimension` 填違反的 DAMA 維度。問題卡的 `status` 改為 `failing`，`issues` 欄加上 issue 編號。
4. **資料拿不到（L0 或額度）**：`status: blocked`，寫明阻擋原因與解除條件（例：「等 FinMind token」）。

### 7.4 嚴重度（修復順序 S1 → S4）

| 等級 | 定義 | 為什麼排這個順序 |
| --- | --- | --- |
| S1 錯值 | 有值但錯（單位、日期錯位、張冠李戴） | 看起來正常，會直接誤導決策，最危險 |
| S2 缺值 | NULL、found=false、時間序列有洞 | 看得出來，但會讓結論偏誤（例：百分位少算月份） |
| S3 過時 | 資料日落後太多、未更新 | 影響時效型決策 |
| S4 浪費 | 必定作廢的 API 呼叫、重複請求 | 不影響正確性，但拖慢所有 seed 的填滿速度 |

各維度的預設嚴重度（再依實際後果調整）：準確性、一致性、單位、PIT 錯誤，以及會重複計入決策的唯一性問題 → S1；完整性與可取得性的真缺值 → S2；及時性的落後 → S3；必定作廢的呼叫 → S4。有效性、合理性、精確性看後果：值錯歸 S1，值缺歸 S2。

**常設規則：資料要盡量真實（使用者／PM，2026-12-07，I041、I046 起適用）。** 寫修復方案、選方案時：
1. **查核過的來源當主欄**：同一個數字有會計師查核過的來源（財報）時，以它為主欄，決策 SQL 用它。
2. **自填或第三方衍生的值原樣保留**（例：t51sb02 財務分析、yfinance）：不改寫、不「更正」，欄位說明標出來源與「未經查核」。
3. **不一致要從資料本身查得到**：主欄和自填值並列，並用旗標欄標出不一致的列，不能只寫在文件。
4. **「只揭露」的方案只在找不到可靠來源時才建議**；要揭露時也寫明哪些列受影響。
5. 同級 issue 中，影響決策欄位（題目的決策 SQL 有用到）的先修。

### 7.5 維度剖析（盤點時做，不需要問題）

斷言只驗證問題碰到的列。`snapshot.py` 另對所有正規化 `pop` 表做下列剖析，存在 snapshot 的 `profile`，印出與上一份的差異：

| 維度 | 剖析 | 看什麼 |
| --- | --- | --- |
| 完整性 | 每欄非 NULL 列數（`profile.fields`） | 新的全空欄位、非空率下降 ≥ 1 點。I016 的 4 個 TTM 欄位 0% 非空，`pop_raw_quality` 卻是 100%：只看 found 抓不到 |
| 唯一性 | 依 `ENTITY_KEYS` 的實體鍵算重複（`profile.entity_dups`） | 新出現或變多的重複 |
| 及時性 | 每張表最新的資料日（`profile.latest`） | 跟該表的取樣節奏比；落後是「還沒爬」還是「爬了但沒更新」 |
| 可取得性 | `pop_raw_quality` 的 usable%、`http_stats` 的 5xx | usable% 下降、5xx 集中的 endpoint |

部分空值很常見，多數是合理的（例：虧損期間 PER 為 NULL、2017-12-18 前沒有外資自營欄位）。第一次剖析時要逐欄分類，寫進 LEDGER「剖析基線」：

- **結構性空值**：來源本來就沒有這個欄位，或只在特定情況才有值。寫出依據（adapter 程式或上游文件）。
- **合法無資料**：現實就是如此（虧損、金融股沒有毛利率、新上市）。
- **缺陷**：依 §7.3 開 issue。
- **待查**：查了還分不出是合法還是缺陷時，寫出已知的證據與下一步，下一輪指令 1 優先查。不要為了填滿表格硬歸類。

之後盤點只報告相對基線的變化。新的全空欄位與新的實體重複，預設當作缺陷，直到查明為止。

## 8. 補爬規則（`crawl_insert_filtered`）

### 8.1 seed 依賴鏈

主題 seed 的母體來自上游 seed。股票還沒進上游時，主題 seed 的 dry run 會是 `pending_matching = 0`，必須由上往下補。

```
chain_list → chain_info_list → company_list ─┬─► company_basic_info_list ─┬─► ohlcv_monthly_list
                                             │   （raw_company_info 是    ├─► company_valuation_monthly_list
                                             │     found=true 的公司才進） ├─► institutional_monthly_list
                                             │                           ├─► foreign_ownership_monthly_list
                                             │                           ├─► sbl_history_monthly_list
                                             │                           ├─► financial_month_twse_list / financial_month_list
                                             │                           ├─► mops_quarterly_financials_quarter_list
                                             │                           ├─► financial_analysis_year_list
                                             │                           ├─► financial_year_list
                                             │                           ├─► finmind_news_monthly_list
                                             │                           ├─► financial_year_yfinance_list ─► financial_quarter_yfinance_list
                                             │                           ├─► company_finmind_list ─► (raw_dividend_history) ─► dividend_event_list
                                             │                           └─► (raw_dividend_history_yfinance) ─► dividend_event_yfinance_list
                                             └─► (raw_company_info：判定是否上市櫃；I015 起兩條股利歷史都改從 company_basic_info_list 出發)
product_revenue_filer_scope_list ─► (raw_product_revenue_filers) ─► product_revenue_filer_list
market_valuation_date_list（市場層級，無個股上游）
us_macro_change_list（美國市場層級，無個股上游）
us_trade_change_list（美國市場層級，無個股上游）
comtrade_change_list（各國層級，無個股上游；先手動執行 tools/comtrade_fetch.py）
sec_update_list（美國公司層級，無台股上游；先手動執行 tools/sec_update.py download）
sec_text_update_list、sec_tw_alias_list（美國公司層級，無 seed 上游；先手動執行 tools/sec_update.py aliases、mentions、agreements）
finnhub_news_update_list（美國公司層級，無台股上游；先手動執行 tools/finnhub_update.py download）
us_stock_update_list（美國公司與 ETF 層級，無台股上游；先手動執行 tools/sec_update.py download、tools/us_price_update.py download）
factory_registry_snapshot_list（市場層級，無個股上游；每月手動一次）
us_listed_check_list（美股全市場，無個股上游；每天一列）
listed_company_list ─► openfun_company_list（每家公司一列；不排程）
taifex_derivatives_day_list → taiwan_vix_estimate_day_list（市場層級，無個股上游；不排程）
```

例：要分析 2454，先做 `company_list {stk_code: "2454"}`，再做 `company_basic_info_list {stk_code: "2454"}`，最後才做主題 seed。市場層級的 `market_valuation_date_list` 沒有個股欄，問題卡的 crawl 寫 `filters: {}` 加 `since`（Q047）。

seed 的 INSERT 要求**所有欄位 NOT NULL**（[`pipeline.py` `_build_seed_insert_sql`](../pipeline.py)）。只要 `hidden.<seed>` 的任一欄位為 NULL，該列永遠不會被選進 `pop`，下游也就不會有這檔股票。

### 8.2 seed 速查表

| seed | 常用 filter 欄位 | 時間欄（`order_by`） | 下游 `pop` 表 | 上游資料源 |
| --- | --- | --- | --- | --- |
| `company_list` | `stk_code` | — | `raw_company_info`、`company_business_items` | TWSE/TPEx OpenAPI、經濟部 |
| `company_basic_info_list` | `stk_code`、`market`、`industry_code` | `listing_date` | （主題 seed 的母體）、`raw_dividend_history_yfinance` | 純 SQL；yfinance |
| `company_finmind_list` | `stk_code` | — | `raw_dividend_history` | FinMind |
| `ohlcv_monthly_list` | `stk_code` | `month_start_date` | `raw_ohlcv_monthly`、`ohlcv_daily` | TWSE STOCK_DAY／TPEx |
| `company_valuation_monthly_list` | `stk_code` | `valuation_date` | `raw_company_valuation`、`company_valuation` | TWSE BWIBBU_d |
| `market_valuation_date_list` | `valuation_date` | `valuation_date` | `raw_market_valuation_summary`、`market_valuation_summary` | TWSE BWIBBU_d |
| `institutional_monthly_list` | `stk_code` | `month_start_date` | `raw_institutional_net_buy_sell`、`institutional_net_buy_sell` | TWSE T86／TPEx |
| `foreign_ownership_monthly_list` | `stk_code` | `month_start_date` | `raw_foreign_ownership`、`foreign_ownership` | TWSE MI_QFIIS |
| `sbl_history_monthly_list` | `stk_code` | `month_start_date` | `raw_sbl_history`、`sbl_history` | TWSE t13sa870 |
| `financial_month_twse_list` | `stk_code` | `month_start_date` | `raw_monthly_revenue_twse`、`monthly_revenue_twse` | TWSE OpenAPI＋MOPS t21sc03 |
| `financial_month_list` | `stk_code` | `month_start_date` | `raw_monthly_revenue`、`monthly_revenue` | FinMind |
| `mops_quarterly_financials_quarter_list` | `stk_code` | `quarter_end` | `raw_mops_quarterly_financials`、`mops_quarterly_financials` | MOPS t163sb06／04 |
| `financial_analysis_year_list` | `stk_code` | `year` | `raw_financial_analysis`、`financial_analysis` | MOPS t51sb02 |
| `financial_year_list` | `stk_code` | `year_start_date` | `raw_yearly_financials`（無正規化表） | FinMind |
| `financial_year_yfinance_list` | `stk_code` | `year_start_date` | `raw_yearly_financials_yfinance`、`financial_yearly_yfinance` | yfinance |
| `financial_quarter_yfinance_list` | `stk_code` | `quater`（schema 拼法如此） | `raw_quarterly_financials_yfinance`、`financial_quarterly_yfinance` | yfinance |
| `dividend_event_list` | `stk_code` | `reference_date` | `raw_dividend`、`dividend` | FinMind |
| `dividend_event_yfinance_list` | `stk_code` | `reference_date` | `raw_dividend_yfinance`、`dividend_yfinance` | yfinance |
| `finmind_news_monthly_list` | `stk_code` | `month_start_date` | `raw_finmind_news`、`finmind_news` | FinMind |
| `product_revenue_filer_list` | `stk_code`、`ym` | `report_month` | `raw_product_revenue`、`product_revenue` | MOPS t05st08 |
| `market_material_info_day_list` | —（全市場一天一列，用 `since`／`until`） | `spoke_date` | `raw_market_material_info`、`material_info` | MOPS t05st02 |
| `openfun_material_info_day_list` | —（上市櫃一天一列，用 `since`／`until`） | `spoke_date` | `raw_openfun_material_info`、`openfun_material_info`、`openfun_material_info_day` | 歐噴 OpenFun（原始來源 MOPS） |
| `openfun_company_list` | `stk_code` | —（每家公司一列） | `raw_openfun_company`、`openfun_company`、`openfun_company_version`、`openfun_company_board_seat` | 歐噴 OpenFun（原始來源經濟部公司登記） |
| `factory_registry_snapshot_list` | —（一份快照一列，`filters: {}`） | `available_date` | `raw_factory_registry`、`listed_company_factory` | 登記工廠名錄（經濟部） |
| `us_macro_change_list` | —（一次異動一列，`filters: {}`） | `obtained_date` | `raw_us_macro`、`us_macro_daily` | 美國公債殖利率（聯準會理事會 H.15）、WTI 原油（EIA） |
| `us_trade_change_list` | —（一個方向、月份、取得日一列，`filters: {}`） | `obtained_date` | `raw_us_trade`、`us_trade_hs4_monthly` | 美國 HS4 進出口（普查局） |
| `comtrade_change_list` | —（一個期間、一個取得日一列，`filters: {}`） | `obtained_date`、`period` | `raw_comtrade`、`comtrade_dataset`、`comtrade_trade` | UN Comtrade（只讀本機已下載的資料；補爬不用額度） |
| `sec_update_list` | `cik` | `obtained_date` | `raw_sec_company`、`raw_sec_filing`、`raw_sec_financial`、`sec_company`、`sec_filing`、`sec_financial` | SEC EDGAR（只讀本機已下載的資料；補爬不打 SEC） |
| `sec_text_update_list` | `cik` | `obtained_date` | `raw_sec_tw_mention`、`raw_sec_agreement`、`raw_sec_filing_scan`、`sec_tw_mention`、`sec_agreement`、`sec_filing_scan` | 同上（`sec_event` 由 `sec_update_list` 帶出） |
| `sec_tw_alias_list` | `stock_id` | `obtained_date` | —（seed 本身就是資料） | 經濟部出進口廠商登記資料、MOPS（只讀本機） |
| `finnhub_news_update_list` | `symbol` | `obtained_date`、`news_month` | `raw_finnhub_news`、`finnhub_news`、`finnhub_news_day` | Finnhub（只讀本機已下載的資料；補爬不打 Finnhub）。**紀錄只寫通過／失敗與違規列數，不寫新聞內容、公司則數或衍生結果**（條款） |
| `us_stock_update_list` | `symbol` | `obtained_date` | `raw_us_stock_price`、`raw_us_stock_valuation`、`us_stock_daily`、`us_stock_coverage`、`us_stock_valuation_daily`、`us_stock_valuation_basis` | Yahoo Finance（只讀本機已下載的資料；補爬不打 Yahoo）。**紀錄只寫通過／失敗與違規列數，不寫股價與估值** |
| `us_history_update_list` | `security_id` | `obtained_date` | `raw_us_history_price`、`us_history_daily`、`us_history_security` | DoltHub 美股日線，含下市公司（只讀本機已建立的資料；補爬不打上游） |
| `us_listed_check_list` | —（一天一列，`filters: {}`） | `obtained_date` | `raw_us_listed_check`、`us_listed_check`、`us_listed_security` | SEC 代號檔（一天一次請求，只有今天）。**不可刪列**：過去的日期無法重抓 |
| `sp500_update_list` | —（一份清單一列，`filters: {}`） | `obtained_date` | `raw_sp500`、`sp500_membership`、`sp500_change` | S&P 500 歷年成分股（同上） |

### 8.3 預算與護欄

每次執行一題時，各上游的補爬上限如下。這些是初始值：觀察 `http_stats` 與 `crawl_runs` 後，直接修改這張表。

| 上游 | 每題上限（seed 列） | 單次 `row_cnt` | 理由 |
| --- | ---: | ---: | --- |
| FinMind | 20 | ≤ 5 | 免費層 300 req/hr，cron 已用約 240。超額時 API 回錯誤，該列退回並等重試（I070）；連續 3 列失敗就停止這一次 |
| TWSE www | 120 | ≤ 12 | 非官方限制約每 5 秒 3 次，過頻會暫時封 IP |
| MOPS | 60 | ≤ 8 | 過頻回「查詢過於頻繁」；頁面已下載時不受限（§8.4） |
| yfinance | 150 | ≤ 20 | 寬鬆 |
| `company_list`／`company_basic_info_list` | 50 | ≤ 20 | `company_list` 每列會打經濟部；`company_basic_info_list` 每列會打 yfinance 股利歷史 |

規則：

1. **先看現有**：先用 `select` 查 `pop` 已有的列，能不爬就不爬。
2. **dry run 再寫入**：看 `pending_matching` 和產生的 SQL，確認在預算內才以 `dry_run=false` 執行。pending 遠大於 budget 時，先確認 DESC 取到的是窗口內的列：窗口有下限時在 crawl 步驟寫 `since`，否則窗口內補完後 budget 會被更舊的列吃掉（Q009：360 列 pending 全在窗口外）。
3. **分批**：`row_cnt` 不超過上表，`timeout_seconds=300`。逾時會整批 rollback，此時把 `row_cnt` 減半重試。
4. **爬完立刻驗可得性**：只看本次 insert 的列的 raw 可用率，不必等整體的 `pop_raw_quality`。`found=true` 不代表內容完整：上游回 200 但頁面被截斷時，adapter 可能把缺的部分當成「沒資料」（I023）。所以再看一眼本次列的實體鍵有沒有重複（§7.5 的 `ENTITY_KEYS`，例：同一個營收月出現在兩個 as_of）。
5. **當月的日 K 在另一張表**：2026-12-01 起（I021 方案 B）`ohlcv_monthly_list` 只產生已結束的月份，當月的交易日由 `ohlcv_current_day_list` 逐日補（`ohlcv_daily_current`）。題目要用最近幾天的日 K 時，補爬 `ohlcv_current_day_list {stk_code: [...]}`（同一天所有股票共用一次全市場呼叫），查詢以歷史表為準、當月表只補歷史表沒有的日子（`UNION ALL … WHERE NOT EXISTS` anti-join，db/poc README 查詢契約），不要用 `UNION` 去重：上櫃兩張表的成交量口徑不同（當月 dailyQuotes 含鉅額交易、單位股；歷史 tradingStock 不含、張 × 1000，[I044](issues/I044-otc-volume-definition-differs-between-paths.md)），同一天兩列不會被 `UNION` 合併。比對兩張表成交量的斷言，上櫃的容差要加當天鉅額交易股數（TPEx `tpex_daily_trading_block`，Q096 C2、Q097 C1）；用上櫃成交量算量能指標的題目，已知限制要寫月份交界換口徑。不再需要刪當月列重爬。
6. **FinMind 先查額度**：`crawl_status` 只算 cron（`crawl_runs`），**手動 `crawl_insert_filtered` 不會算進去**（第 11 輪：Q013 剛補爬 17 列 FinMind，`crawl_status` 仍是 0）。改數 `http_log` 裡打 FinMind 系 endpoint 的真實請求，加上 `crawl_status` 的 cron 列數，合計超過 200 時延後這題的 FinMind 補爬：
   ```sql
   SELECT count(*) FROM job_control.http_log
   WHERE started_at > now() - INTERVAL '60 minutes'
     AND url ~ '/revenue(\?|$)|/dividend(/history)?(\?|$)|/news/finmind|/financials(\?|$)'
   ```
7. **不動排程**：除非 issue 的修復步驟需要，不呼叫 `crawl_set_schedule`／`crawl_pause`。
8. **一列可能打上游好幾次**：上表的上限是**上游請求數**，seed 列數要乘上每列的請求數。`market_valuation_date_list` 每列打 TWSE 兩次（BWIBBU_d＋MI_QFIIS 當天股數，I033），一題 ≤ 60 列；超過就分幾輪補（每輪 `since`／`until` 切一段）。第 99 輪 Q006 一次補 102 列（約 200 次），後段 MI_QFIIS 被 TWSE 回 **428 Anti-DDoS Flood Protection**，39 列 raw 凍結成 NULL；封鎖期間不要再用 curl／API 試探（每一次都延長封鎖），等下一輪再確認。

### 8.4 mopsov 只按需爬取

`mopsov.twse.com.tw` 的 robots.txt 對一般程式是 `Disallow: /`。使用者決定（2026-12-25）：資料可以爬進本機資料庫，但只在研究需要時才爬，而且不放進 repo；研究需要全市場時，可以抓全市場。

適用的 seed（`pipeline.ON_DEMAND_SEEDS`）：`financial_analysis_year_list`、`financial_month_twse_list`、`market_material_info_day_list`、`mops_quarterly_financials_quarter_list`、`product_revenue_filer_list`、`product_revenue_filer_scope_list`。

`openfun_material_info_day_list` 也在 `ON_DEMAND_SEEDS`：它讀歐噴 OpenFun，不連 mopsov，第 4、6 點的 mopsov 間隔與封鎖機制不適用（自己的規則在 `app/openfun_client.py`），但內容是 MOPS 公告，第 1–3、5 點照樣適用。

1. **只按需**：先有研究問題，再用 `crawl_insert_filtered` 或 `crawl_card.py` 補。範圍由研究決定，可以是全市場與長期歷史。不為了盤點、回歸或測試去爬 mopsov 的 seed；其他來源可以為了抽樣覆蓋率補（§11 指令 7 的 `scope_coverage.py`，使用者 2026-12-31），規模先給使用者看。
2. **不排程**：不用 `crawl_set_schedule`。資料庫重建（§10.6、§10.7）時不自動還原這些 seed 的舊範圍，等研究用到再補。
3. **資料不進 repo**：測試用虛構的公司、代號與數字。**新的 `runs/`、`questions/`、`issues/`、`fixes/` 與 LEDGER 紀錄不寫入 mopsov 的原始數值**（EPS、營收、比率、公告內容等），改寫通過／失敗、筆數或誤差百分比；兩個來源的比對寫「相差 0.4%」，不寫兩邊的值。2026-12-25 以前的既有紀錄不改（使用者決定）。
4. **遇到驗證碼、「查詢過於頻繁」或封鎖就停**：停下回報使用者，不重試、不換 IP 或標頭、不繞過。程式偵測到時會停止這台電腦上所有 mopsov 請求（API 回 5xx，訊息含 `clear-block`），使用者確認後才執行 `tools/mopsov_prefetch.py clear-block`；agent 不自行解除。
5. `retry_failed.py --apply` 沒有指名時會跳過這些 view；要重爬就指名（例：`raw_monthly_revenue_twse`）。
6. **控制速率，已存的不重抓**：所有 mopsov 請求共用至少 3 秒的間隔（`app/mopsov_client.py`，跨模組、跨程序），新程式一律用 `mopsov_client.send()`。`crawl_insert_filtered` 只會挑 `pop` 還沒有的列。
7. `eps_source_scan.py fetch`、`fa_ratio_scan.py fetch`、`upstream_peek.py` 與 `RUN_MOPSOV_LIVE_TESTS=1` 的測試也會連 mopsov，同樣只在需要時手動執行，輸出存在 repo 外。

**大範圍補爬：先下載頁面，再寫入資料庫**

1. 看要抓幾頁、多久（不送請求）：
   ```bash
   .venv/bin/python tools/mopsov_prefetch.py revenue --from 2022-11 --to 2024-12
   ```
2. 加 `--download` 才會下載。中斷或失敗後重跑同一個指令會從缺的頁面繼續；連續失敗 3 頁或遇到封鎖就停。
3. 下載完再用 `crawl_insert_filtered` 寫入：`filters` 給 `{}`（所有公司）或只給期間（例：`{"year": 2024}`），用 `row_cnt` 分批，重複到 `pending_after` 為 0。這時 API 讀磁碟，不再受 3 秒間隔影響。

| 種類 | 對應 seed | 請求數 | 全範圍（2026-12-25） |
| --- | --- | --- | --- |
| `revenue` | `financial_month_twse_list` | 每市場每月 1 | 407 次，約 27 分鐘 |
| `quarterly` | `mops_quarterly_financials_quarter_list` | 每市場每季 2 | 220 次，約 15 分鐘 |
| `annual` | `financial_analysis_year_list` | 每市場每年約 3 | 86 次，約 6 分鐘 |
| `material-info` | `market_material_info_day_list` | 每天 1 | 12,414 次，約 14 小時 |
| `product-filers` | `product_revenue_filer_scope_list` | 每市場每月 2 | 近 5 年約 240 次，約 16 分鐘 |
| `product-detail` | `product_revenue_filer_list` | 每家每月 1 | 先跑 `product-filers` 才知道；以 2026-10 的家數（上市 142、上櫃 82）推估近 5 年約 13,400 次，約 15 小時 |

- **期間是資料的期間，不是 `as_of`**：月營收的 TTM 要查詢月往前 26 個月，Q2–Q4 的單季值要前一季。範圍不夠時 API 的錯誤訊息會寫出要補的指令。
- **先寫入、後下載會留下 NULL**：缺的頁數在 25 秒內抓不完時，API 不送請求、直接回 503，該列退回並記在 `job_control.seed_failure`（I070 之前會凍結成 NULL）。下載後再 insert 一次；還沒到重試時間就加 `retry_now=true`。
- **最近的期間會重抓**：遲交的公司還沒到齊前（月資料到申報期限後 15 天、財報到期末後 180 天）存的頁面只用 6 小時，所以最近的期間下載完要當天寫入。
- §8.3 的「每題 60」是一般問題的上限；研究需要全市場時可以超過，但先把第 1 步的頁數寫進 run 紀錄。
- **母體**：個股 seed 只涵蓋已在 `company_basic_info_list` 的公司，全市場補爬前先確認它已補齊。

## 9. 診斷手冊

### 9.1 症狀 → 第一個要看的證據

| 症狀 | 先看 | 可能層級 |
| --- | --- | --- |
| 主題 seed dry run `pending=0`，`pop` 也沒有該股 | `hidden.<seed>` 有沒有這檔。沒有 → 往上游 seed 查（§8.1）；有但某欄位為 NULL → 被 NOT NULL 條件擋掉 | 上游未爬／L3 |
| raw jsonb 為 NULL | `job_control.http_log` 該 URL 的 `status_code`：404 → API 判定無資料；5xx → API 例外；無紀錄 → 逾時或傳輸錯誤（看 `crawl_runs`） | L1／L0／L6 |
| `found=false` | raw JSON 的 `reason`／`source_errors`。402 或限流 → L6；as_of 早於掛牌日或資料源起點 → L3；上游官網其實有資料 → L1 | L1／L3／L6 |
| raw 可用，但正規化表沒列或欄位 NULL | 對照 raw JSON 結構與正規化 SQL 的 JSON 路徑 | L5 |
| 數值可疑 | raw JSON 本身就錯？是 → 直接呼叫 API、比對上游官網；否 → 正規化 SQL | L1／L5 |
| 時間序列有洞 | `hidden.<seed>` 有沒有產生該格點。有 → 爬取失敗；沒有 → seed 邊界 | L6／L3 |
| 跨來源不一致 | 找第三方（官網）判定誰對；檢查單位與日期對齊（除息日 vs 基準日、as_of vs data_date） | L1／L5／L7 |
| 同一 URL 重複請求多 | `http_stats` 的 `repeated_requests` | L4／L6（S4） |
| 同一實體出現在兩個 as_of、可比對列數少於預期 | 直接打 API 看是不是 API 就回舊的一期；是的話用 `upstream_peek.py` 看上游頁面是否完整（大小、結尾、列數和相鄰期比） | L0＋L1（I023）／L3（I019） |
| 合計對不上、而且全部偏同一個方向 | `upstream_peek.py` 看上游原始儲存格：adapter 是否丟掉了負數、空白或特殊列 | L1（I022） |

### 9.2 根因層級

| 層 | 位置 | 典型問題 |
| --- | --- | --- |
| L0 上游 | TWSE／TPEx／MOPS／FinMind／yfinance 本身 | 官網也沒有、格式改版、歷史資料起點 |
| L1 source adapter | `app/*_source.py`、`app/sources.py`、`app/service.py` | parser、單位、民國年、fallback、cache key |
| L2 API route | `app/main.py` | 參數、as_of 回溯、錯誤碼映射、response schema |
| L3 seed 邊界 | `db/poc/*_list.sql` | 格點早於資料源可得日、漏格點、重複格點（rule 13、15、17） |
| L4 raw 呼叫 | `db/poc/raw_*.sql` | URL 參數錯、as_of 取錯日 |
| L5 正規化 | `db/poc/<view>.sql` | JSON 路徑、型別轉換、單位換算、攤平漏列 |
| L6 爬取設定 | cron 排程、`job_control.http_config`、限流 | 402 凍結、逾時、速率 |
| L7 問題本身 | `questions/Q###.md` | 斷言太嚴、誤解欄位語意 |

### 9.3 常用診斷查詢

```sql
-- 某 URL 的實際 HTTP 結果（http_log 只記真實請求，cache 命中不記）
SELECT started_at, status_code, error_message, url FROM job_control.http_log
WHERE url LIKE '%/2330/sbl-history?as_of=2015-08-05%' ORDER BY started_at DESC LIMIT 5

-- cache 內容（2xx、4xx 都會 cache，TTL 見 job_control.http_config 的 cache_ttl_seconds，預設 3600）
SELECT status_code, fetched_at, content FROM job_control.http_cache
WHERE url LIKE '%/2330/sbl-history?as_of=2015-08-05%'

-- seed 母體有沒有這檔、有沒有 NULL 欄位
SELECT * FROM hidden.company_basic_info_list WHERE stk_code = '2454'

-- 某 raw 的可用率依年份分布（找「某年以前全部作廢」的邊界問題）
SELECT extract(year FROM as_of)::int AS yr, count(*) AS total,
       count(*) FILTER (WHERE sbl_history IS NULL OR sbl_history->>'found' = 'false') AS unusable
FROM pop.raw_sbl_history GROUP BY 1 ORDER BY 1
```

直接呼叫 API（從主機打 `localhost`；SQL 內的 URL 是 `host.docker.internal`）：

```bash
curl -s 'http://localhost:5002/api/company/2330/sbl-history?as_of=2015-08-05' | python -m json.tool | head -50
```

改完 SQL、在上 `pop` 前先用 `poc` 驗證時，查詢**務必帶 WHERE 與小 limit**，因為 `poc` view 會即時打 HTTP。

### 9.4 資料血緣速查表

| 主題 | `pop` 正規化表 | raw | seed | API endpoint | 程式 | source 測試（`tests/source/`） |
| --- | --- | --- | --- | --- | --- | --- |
| 日 K | `ohlcv_daily` | `raw_ohlcv_monthly` | `ohlcv_monthly_list` | `/api/ohlcv` | `app/ohlcv_source.py` | `test_ohlcv_stock_month_cache.py` |
| 個股估值 | `company_valuation` | `raw_company_valuation` | `company_valuation_monthly_list` | `/api/company-valuation` | `app/valuation_source.py` | `test_valuation_source.py` |
| 市場估值 | `market_valuation_summary` | `raw_market_valuation_summary` | `market_valuation_date_list` | `/api/market-valuation-summary` | `app/valuation_source.py` | `test_valuation_source.py` |
| 三大法人 | `institutional_net_buy_sell` | `raw_institutional_net_buy_sell` | `institutional_monthly_list` | `/api/institutional-net-buy-sell` | `app/institutional_source.py` | （無，修復時補） |
| 外資持股 | `foreign_ownership` | `raw_foreign_ownership` | `foreign_ownership_monthly_list` | `/api/company/{id}/foreign-ownership` | `app/foreign_ownership_source.py` | `test_foreign_ownership_source.py` |
| 借券 | `sbl_history` | `raw_sbl_history` | `sbl_history_monthly_list` | `/api/company/{id}/sbl-history` | `app/twse_sbl_source.py` | `test_twse_sbl_source.py` |
| 月營收（TWSE／MOPS） | `monthly_revenue_twse` | `raw_monthly_revenue_twse` | `financial_month_twse_list` | `/api/company/{id}/revenue/twse` | `app/sources.py`、`app/service.py` | `test_revenue_twse_source.py` |
| 月營收（FinMind） | `monthly_revenue` | `raw_monthly_revenue` | `financial_month_list` | `/api/company/{id}/revenue` | `app/sources.py`、`app/service.py` | （無） |
| 季財報（MOPS） | `mops_quarterly_financials` | `raw_mops_quarterly_financials` | `mops_quarterly_financials_quarter_list` | `/api/company/{id}/quarterly-financials` | `app/mops_quarterly_financials.py` | `test_mops_quarterly_financials_source.py` |
| 年度財務比率 | `financial_analysis` | `raw_financial_analysis` | `financial_analysis_year_list` | `/api/v1/fundamentals/financial-analysis` | `app/mops_financial_analysis.py` | `test_mops_financial_analysis_source.py` |
| 財報（yfinance） | `financial_yearly_yfinance`、`financial_quarterly_yfinance` | `raw_yearly_financials_yfinance`、`raw_quarterly_financials_yfinance` | `financial_year_yfinance_list`、`financial_quarter_yfinance_list` | `/api/company/{id}/financials/yfinance` | `app/yfinance_source.py`、`app/service.py` | （無） |
| 財報（FinMind） | — | `raw_yearly_financials` | `financial_year_list` | `/api/company/{id}/financials` | `app/sources.py`、`app/service.py` | （無） |
| 股利（FinMind） | `dividend` | `raw_dividend` ← `raw_dividend_history` | `dividend_event_list` ← `company_finmind_list` | `/dividend`、`/dividend/history` | `app/sources.py`、`app/service.py` | （無） |
| 股利（yfinance） | `dividend_yfinance` | `raw_dividend_yfinance` ← `raw_dividend_history_yfinance` | `dividend_event_yfinance_list` ← `company_list` | `/dividend/yfinance`、`/dividend/history/yfinance` | `app/yfinance_source.py`、`app/service.py` | （無） |
| 新聞 | `finmind_news` | `raw_finmind_news` | `finmind_news_monthly_list` | `/api/company/{id}/news/finmind` | `app/finmind_news_source.py` | `test_finmind_news_source.py` |
| 產品營收 | `product_revenue` | `raw_product_revenue` ← `raw_product_revenue_filers` | `product_revenue_filer_list` ← `product_revenue_filer_scope_list` | `/api/company/{id}/product-revenue`、`/api/product-revenue/filers` | `app/sources.py`、`app/service.py` | `test_product_revenue_filers_source.py` |
| 公司基本資料 | `company_basic_info_list`、`company_business_items` | `raw_company_info` | `company_list` | `/api/company/{id}/basic`、`/business-items` | `app/sources.py`、`app/service.py` | （無） |
| 產業鏈 | `chain_info_list` | `raw_chain_info` | `chain_list` | `/api/chain/{ic_code}` | `app/icchain.py` | （無） |

endpoint 測試都在 `tests/endpoint/test_main_endpoints.py`（新聞另有 `test_finmind_news_endpoint.py`）。各 view 的欄位說明見 [`db/poc/README.md`](../db/poc/README.md)。

## 10. 修復與重爬

### 10.1 各層修復流程

| 層 | 改哪裡 | 必跑測試 | 上線方式 | 既有資料處理 |
| --- | --- | --- | --- | --- |
| L0 | 不改資料；上游格式改版就按 L1 處理 | `RUN_UPSTREAM_CONTRACT_TESTS=1 pytest tests/upstream/ -m upstream_contract -q` | — | 寫進問題卡「已知限制」與 `db/poc/README.md` 對應章節 |
| L1／L2 | `app/` | `pytest tests/source/ tests/endpoint/ -q`，並新增重現本 issue 的測試 | 重啟 uvicorn | §10.2 重爬受影響的列 |
| L3 | `db/poc/*_list.sql` | `pytest tests/sql/ -q` | `poc_rebuild_views` → `pop_check_definitions` → `pop_update_mat_views(dry_run=true)` → 執行（seed 只替換 `hidden` view，資料保留） | 新邊界外的舊列：保留或刪除，在 fixes 檔寫明理由 |
| L4／L5 | `db/poc/raw_*.sql`、`db/poc/<view>.sql` | `pytest tests/sql/ -q`；`RUN_POC_VIEW_SELECT_TESTS=1 pytest -m poc_view_select tests/live_sql/ -v` | 同 L3，但 IMMV 會 DROP 再重建，對所有既有 seed 列重打 API | 執行前先估重打成本（見下方注意事項） |
| L6 | 排程、`job_control.http_config` | — | `crawl_set_schedule`／`crawl_pause` | §10.2 重爬被凍結的列 |
| 已被修好的舊問題 | — | — | — | API 現在已回正確資料、只是舊列被凍結（例：§12 的借券 404）→ 直接 §10.2 重爬 |
| L7 | `questions/Q###.md` | — | — | — |

注意事項：

- **改 SQL 要對照 [`db/poc/README.md`](../db/poc/README.md) 的規則**：只要動到 `db/poc/*.sql`（含 `_list`、`raw_*`、正規化 view）或 `db/setting.sql`，在 issue 的「db/poc 規則檢查」表逐條寫出檢查結果（範例見 I017）。至少檢查：

  | 規則 | 檢查什麼 |
  | --- | --- |
  | 1、3 | 非 `_list` 不可有 mutable 操作（`::DATE`、`http_get`）；需要時封裝成 `db/setting.sql` 的 immutable function |
  | 2、9、11 | `_list` 不可呼叫 `http_get_content`（DAG 根節點例外）；`raw_*` 要有 `_list` 上游、不重複發查 |
  | 6、7 | 列唯一；主鍵取自 `_list` 的欄位（I004） |
  | 13 | `_list` 的邊界寫進產生器，不要「多產生再 WHERE」；起點對齊資料源實際覆蓋 |
  | 14、15、20、21 | 不同時間維度、事件 vs 連續、不同上游、多方消費的展開 view 各自分 `_list` |
  | 16 | 只用 INNER／CROSS JOIN（pg_ivm 不支援 OUTER JOIN）；也避免 window function、`DISTINCT`、`GROUP BY`、WHERE 內的 subquery、CTE（I018 的 `DISTINCT ON` 去重因此不可行） |
  | 17 | 事件 key 選全部非 NULL 的欄位 |
  | 18 | 欄位規格會變動時（增刪欄位、換主鍵、換 endpoint）新增 `<name>_v2.sql`，不要就地改寫；只修 bug、規格相容時才就地改 |
  | 22 | 包在函式裡的巢狀 JSON 路徑，第一步加括號 |

  再跑 `pytest tests/sql/ -q`（含 view 建立與 LineageX 欄位血緣），上線前用 `pop_check_definitions` 看 drift。同一份 `db/poc/README.md` 中該 SQL 的段落（設計理念、邊界）若因此不成立，要一起改。
- **IMMV 重建成本**：`pop_update_mat_views(dry_run=true)` 會列出 `seed_upstreams`。重打 API 次數約等於該 seed 的 `pop_rows`（扣掉 http_cache 命中）。FinMind 系超過 200 列時，先 `crawl_pause` 相關 FinMind 排程並分時段執行，否則 402 會把整批列凍結成 found=false。
- 修改涉及 SQL 通用規則時，同步更新 `db/poc/README.md`。

### 10.2 被凍結的壞資料要重爬

seed 列一旦 insert，下游 IMMV 的那一列就固定了，修好 API 後舊列也不會自己變好。重爬步驟：

1. **確認 API 已是修好的版本**：直接 `curl` 一個受影響的 URL，確認回應已正確。
2. **刪除壞列**：`crawl_delete_rows`，先 dry run，看 `matching_rows`、`pinned_responses`，以及每個下游 IMMV 的 `one_to_one`；確認後以 `dry_run=false` 執行，結果必須是 `deleted`。
3. **確認快取**：`crawl_delete_rows` 已清掉它 pin 過的 URL。若還有其他相關 URL 在一小時內被抓過（2xx、4xx 都會被 cache），用 `http_cache_evict` 先 dry run 再清。API 端的磁碟快取（`/tmp/ohlcv_cache/`、`/tmp/valuation_cache/`、`/tmp/foreign_ownership_cache/`）存的是**解析後**的 dict：改了解析邏輯，受影響日期／月份的快取檔要先刪（備份到 scratchpad）再重抓，否則重啟 API、重爬 pop 都還是舊值（I042 刪 tradingStock 月檔、I043 刪 MI_INDEX 日檔）。
4. **重爬**：`crawl_insert_filtered`（同 §8.3 預算）。
5. **重跑**：用 `run_checks.py` 唯讀重跑 `found_by` 所列問題的斷言，結果與 1–4 步的數字寫進 `fixes/I###.md`（修復 agent 不寫 LEDGER；驗證 agent 修復同步時把它記成 LEDGER「重爬紀錄」的一行，§11.0 第 6 條）。

注意：

- 刪上游 seed（如 `company_list`）**不會**連動刪下游 seed 表（`company_basic_info_list` 是獨立的表）。
- 該 seed 若有 cron 排程，刪掉的列也可能被 cron 先爬回來（效果等同重爬，但不在你的預算控制內）。大量重爬前可先 `crawl_pause`，完成後再依 `crawl_status` 原本的值 `crawl_set_schedule`。

### 10.3 重爬工具與實測（2026-11-25，指令 0）

[`server.py`](../server.py) 新增了兩個寫入 tool，邏輯在 [`pop_maintenance.py`](../pop_maintenance.py)，測試在 [`tests/pipeline/test_pop_maintenance.py`](../tests/pipeline/test_pop_maintenance.py)。兩者都預設 `dry_run=true`。

| Tool | 行為 | 護欄 |
| --- | --- | --- |
| `crawl_delete_rows(table, filters, dry_run=true, pin_responses=true, allow_unverified=false)` | 在一個交易內：鎖住 seed → pin 回應 → `DELETE` → 驗證 IMMV → 移除 pin → commit | 必須是 seed table；`filters` 不可為空；單次上限 500 列；驗證失敗整批 rollback |
| `company_refresh(dry_run=true, max_companies=50)` | 比對即時的上市櫃名單，移除下市與舊名稱的列，重新載入基本資料缺少或名稱不同的公司（I081） | 任一類超過 `max_companies` 或即時名單太短就不執行；可重跑 |
| `http_cache_evict(url_like, dry_run=true)` | `DELETE FROM job_control.http_cache WHERE url LIKE <url_like>` | `url_like` 必須含 `/api/` 與 4 位以上數字（股票代號或日期）；單次上限 5000 筆 |

**為什麼刪除這麼麻煩**：在真實 DB 實測（pg_ivm 1.17，每個實驗都在交易內 rollback）得到四個事實：

| 實驗 | 結果 |
| --- | --- |
| API 沒開時刪一列 | 失敗：`Failed to connect to host.docker.internal port 5002`。pg_ivm 會對被刪的列**重跑 IMMV 查詢，包含 API 呼叫** |
| 回應沒變的列（2330 2020-01-05） | 1 次 API 呼叫；raw 1 列、正規化 154 列都正確刪除 |
| 回應已變的列（2330 2015-08-05：當初 404，現在 200） | seed 列刪掉了，但 raw 列留著，沒有 pin 就會成為**孤兒** |
| 直接 `DELETE FROM pop.raw_sbl_history` | 被拒：`cannot change materialized view`，孤兒只能用整張 `refresh_immv` 清（每個 seed 列重打 API） |

重爬的情境幾乎都是「回應已變」，所以 `crawl_delete_rows` 會先 **pin**：把每個下游 `raw_*` 已存的回應依 URL 寫進 `http_cache`（NULL 寫成 404），讓 pg_ivm 重算出與當初相同的結果。URL 由 `db/poc/raw_*.sql` 把 `custom.http_get_content(<url>)` 改寫成 `<url>` 算出，22 個 raw view 都適用（有測試檢查）。驗證方式是：與 seed 1:1 的 IMMV（`raw_*` 與 `company_valuation` 這類一列對一列的表）必須剛好少掉被刪的列數；不符就 rollback，所以不會留下孤兒。

**1 列實測（真的 commit）**：`sbl_history_monthly_list {stk_code: "2330", month_start_date: "2015-08-05"}`

- 刪除：pin 1 筆、**0 次 API 呼叫**；`raw_sbl_history` 262 → 261 列（已驗證），`sbl_history` 沒有該月的列，不變；pin 已清除。
- 重爬：`crawl_insert_filtered` insert 1 列，0.04 秒。原本 NULL 的 raw 列變成可用，有 49 筆借券紀錄，`sbl_history` 也多了 49 列。

### 10.4 護欄

- 不 `DROP SCHEMA pop`、不 truncate seed 表；只刪 issue 中列舉的列。例外：使用者明確要求整個資料庫重建時，照 §10.6 先備份再重建。
- 所有寫入 tool 先 dry run，並把 dry run 的數字寫進 `fixes/I###.md`。
- 程式修改在 feature branch 上進行。跑完測試後回報 diff 與測試輸出，**等使用者確認再 commit**。
- 一個 issue 對應一個根因與一個修復範圍。修復時順手發現的其他問題另開 issue。
- 不為了讓斷言通過而放寬斷言（見 §1）。

### 10.5 上游失敗被凍結：`retry_failed.py`

大量爬取時上游常會中途失敗（TWSE 封鎖頁、FinMind 配額／封 IP、MOPS 逾時）。API 回 5xx 時 raw 存成 NULL；回 200 但上游某次呼叫失敗時，回應帶 `source_errors`。I070 起，經 cron、`crawl_insert_filtered` 或 `crawl_card.py` 寫入的列遇到這兩種情況會整列退回，記在 `job_control.seed_failure` 自動重試（`source_errors` 但仍有資料的，失敗 4 次後照收）。`pop_update_mat_views` 先讀完全部回應才換表，有失敗就保留舊表（I072）。**手動執行 `pgivm.refresh_immv` 沒有這層保護**，失敗仍會凍結，要用下面的工具補。

```bash
python verify_questions/retry_failed.py                       # dry run：每個 raw view 的失敗列數
python verify_questions/retry_failed.py raw_sbl_history --apply --batch 5 --pause 2
python verify_questions/retry_failed.py raw_monthly_revenue_twse --apply --include-not-found   # 修好「誤判無資料」的 adapter 之後
```

- 刪除走 `pop_maintenance.delete_seed_rows`（同 `crawl_delete_rows` 的 pin + 1:1 驗證），再從 `hidden.<seed>` 把同一批 key insert 回去。
- NULL 也可能是正當的 404（例：該年度沒有年報）。重試後仍是 NULL 的列，查 `job_control.http_log` 的 `status_code`：404 就是真的沒資料，不用再重試。
- 上游還在封鎖時重試只會再凍結一次：先 `curl` 確認上游恢復；FinMind 回 `ip banned` 時要等 `retry_after` 秒數過去。
- 每次大量爬取（指令 3、§10.6 重建）之後都跑一次 dry run，數字記進當次 run 紀錄。
- **只改了正規化 SQL**（raw 不變）時，不要讓 `update_mat_views` 重打上游：先 `urls = pop_maintenance.pin_seed_responses(conn, '<seed>')`，再 `Pipeline().update_mat_views(['<正規化表>'])`，最後 `pop_maintenance.unpin_responses(conn, urls)`。重建會逐字使用 raw 存的回應，零上游呼叫、兩表一致（I004 第二批實測 8 張、0 次 HTTP）。
- 刪除被 rollback（`pg_ivm recomputed a response that differs`）代表 raw 與正規化 IMMV 當初拿到不同回應（I011）。改成依序重建該 seed 的兩張 IMMV：先 `SELECT pgivm.refresh_immv('pop.raw_<x>', true)`，再 `pop.<x>`。會對該 seed 每列重打一次 API，但第二次全部命中 `job_control.http_cache`（TTL 1 小時），兩表必定一致。先 `curl` 確認上游正常；若 adapter 剛改過，先刪掉該 endpoint 在 `http_cache` 的舊快取。

### 10.6 整個資料庫重建（使用者要求時）

依 [`SETUP.md`](../SETUP.md) 的步驟 (4)(8)：`Pipeline().create_views()` 重建 poc，`Pipeline().create_mat_views(recreate=True)` 重建 pop 與 hidden。重建會清掉所有 seed 列，先備份、重建後還原涵蓋範圍：

1. 備份：`pg_dump -n pop -n hidden -Fc` 與 seed 表 data-only dump 放 `data/backup/`（已 gitignore），並把每張 `pop.*_list` 複製到 DB 內的 `seed_backup_<日期>` schema（重建不會動到）。
2. 確認 API 是新版、上游可用（TWSE／FinMind 沒有封鎖）。快取中毒的磁碟快取先清掉（I010）。
3. 重建後 `pop_check_definitions` 應該沒有任何 drift。
4. 還原（讀 mopsov 的 seed 除外，見 §8.4）：依 seed 依賴順序，把 `hidden.<seed>` 中 key 與備份相同的列分批 insert（下游 IMMV 會用新版 API 重爬）；seed 的 key 規格有改時要對應（2026-11-25 例：月營收 1 日 → 10 日、季報季末 → 公告期限）。FinMind seed 放最後。
   **例外：`us_listed_check_list`**。`hidden` 只有今天，endpoint 也不提供過去的日期，所以資料庫是唯一的一份。第 1 步要把 `pop.raw_us_listed_check` 也複製到 `seed_backup_<日期>`，還原時先放回存下的回應，再直接 insert 日期（不經過 `hidden`），一小時內做完：
   ```sql
   INSERT INTO job_control.http_cache (url, status_code, content, fetched_at)
   SELECT 'http://host.docker.internal:5002/api/us-listed/checks/' || obtained_date, 200, us_listed_check, clock_timestamp()
   FROM seed_backup_20270102.raw_us_listed_check WHERE us_listed_check IS NOT NULL
   ON CONFLICT (url) DO UPDATE SET status_code = 200, content = EXCLUDED.content, fetched_at = EXCLUDED.fetched_at;
   INSERT INTO pop.us_listed_check_list
   SELECT obtained_date FROM seed_backup_20270102.raw_us_listed_check WHERE us_listed_check IS NOT NULL
   EXCEPT SELECT obtained_date FROM pop.us_listed_check_list;
   ```
   核對 `pop.raw_us_listed_check` 的列數與內容和備份相同，再刪掉這些 `http_cache`。
5. 跑 §10.5 的 `retry_failed.py`，把還原過程中的上游失敗重爬。
6. 重跑所有問題（指令 3 的斷言部分）與盤點（指令 1），記進 LEDGER。

2026-11-25 的實際重建紀錄見 LEDGER「重爬紀錄」與 I002／I010。

### 10.7 資料庫被清空、沒有備份時（2026-12-05 第 53 輪）

使用者清掉 Docker container 與 volume 時，§10.6 的備份與還原都不適用，`pop` 從 0 列開始。這時：

1. **照 [`SETUP.md`](../SETUP.md) 重建**：(1)(3)(4)(5)(8)，最後確認 `pop_definition_drift` 全部 `ok`。
2. **先補根節點 seed**：`listed_company_list`、`delisted_company_list`（下游沒有 IMMV，0 次上游呼叫）、`chain_list`（47 次 `raw_chain_info`）、`chain_info_list`（下游沒有 IMMV）。全部 insert，`filters: {}`、`order_by: []`。
3. **母體在背景回補**：`company_list` → `company_basic_info_list`，row_cnt 20、每批間隔 2 秒（每列各打一次經濟部、yfinance，2026-12-05 實測約 1.1、0.75 秒／列，2,385 家約 75 分鐘）。全市場題（Q022、Q046、Q056）要等它跑完（2026-12-05 實際：`company_list` 29 分鐘、`company_basic_info_list` 25 分鐘，期間有零星 15 秒連線逾時，腳本等 30 秒重試即可）。個股題不用等：`crawl_card.py` 會自動先補卡片上股票的母體（§8.1）。
4. **盤點記成基準點**：`snapshot.py` 偵測到 pop 總列數掉到上一份的 10% 以下時會標「資料庫被清空或重建」。這一輪的列數變化、usable%、實體重複變少都不是品質變化；LEDGER 品質趨勢記一行「重建基準」，剖析基線等回補後再比。
5. **題目狀態照舊、資料要重爬**：`passing` 不改，但 `last_run` 早於清空日的題目視同沒有資料。指令 6 回歸（只跑斷言、不補爬）在這段期間會全部 FAIL，**不要執行**；改由指令 7 逐題執行（含補爬），挑題時把「`last_run` 早於清空日的 passing」排在一般 passing 前面（見指令 7 的挑題規則）。
6. **問題卡的 crawl 區塊要自足**：以前的卡片常假設「某檔已有資料」只補差額（例：Q010 原本只補 2891、2886 的季報）。重跑時把 crawl 區塊改成從空資料庫也能得到斷言要的全部資料（含斷言 JOIN 到的表，例：Q010 C2 的 `foreign_ownership`），budget 依完整窗口重算。清空前出的 draft 也一樣：試跑時窗口內的列都已爬，budget 只寫差額（Q062 原本 2，清空後要 13）。全市場題如果只靠自己的 seed（例：Q062 只讀 `market_valuation_date_list`），改成自足後不必等第 3 步回補完；只補 golden 那幾家也可以（Q066 只補 ISIN 的 24 家）。清空前的卡片常常沒有 `since`（當時只補差額，舊月份早已在庫）：`order_by` 由舊到新時，從空資料庫跑 budget 會先被 2010、2012 年起的舊列吃掉，窗口內反而補不到。重跑前逐個 seed 補 `since`（必要時加 `until`，例：Q003 C4 只比到 2025），再看 dry run（第 90、93 輪 Q002、Q003）。
7. **記錄時間重新累計**：`job_control.fetch_record` 也清空了，PIT 稽核 K3 從清空日起重算即時／回填比例；`http_cache` 是空的，第一次補爬的上游呼叫比平常多。
8. **注意 draft 會一直擋住重跑**（第 53–73 輪觀察）：挑題順序是 draft 先於 passing，而指令 2 每輪把可跑的 draft 補回 3 題，所以只要每輪都出得了新題，`last_run` 早於清空日的 passing 題就永遠輪不到（第 73 輪時 77 題 passing 裡只有 Q010、Q061–Q080 是清空後跑的）。**使用者決定（2026-12-05，第 83 輪後）：每 3 輪插一題清空前的 passing 重跑**，規則寫在指令 7 的「重跑清空前的 passing」；指令 2 照常。第 82 輪的數字：84 題 passing 裡 27 題是清空後跑的，**57 題（Q001–Q060 除 Q010 等）`last_run` 仍早於清空日**，斷言沒有在清空後的資料上跑過。
9. **再一次重建時，清空日重新起算**（2026-12-20 第 107 輪：PR #82 在另一台機器上跑，合併後在這台 Mac 從空資料庫重建）：第 8 條的「清空前的 passing」改以新的清空日判斷，所有 `last_run` 早於它的 passing 都重新排隊（第 107 輪時 98 題），第 108、111、114… 輪依 ID 由小到大重跑。重建前先確認 extension 版本（SETUP (3)：pg_ivm 1.17）；本機 image 太舊又拉不到 `postgres:16` 時，2026-12-20 的做法是在既有 image 的 container 內編譯 pg_ivm 後 commit 成新 image（舊 image 改 tag 保留），並在 LEDGER 記下 image 不是由 `db_start/Dockerfile` build 的。

## 11. AI 指令

把下列文字貼給 Claude Code（驗證 agent 在 repo 根目錄、修復 agent 在 worktree，見 §11.0）。`<...>` 換成實際值。

### 11.0 兩個 agent 平行運作：驗證 agent 與修復 agent（2026-12-05 起）

第 53–82 輪的指令 7 只診斷、不修，六個 issue（I037–I042）排著等使用者另外下指令 5。現在拆成兩個 agent，各跑各的迴圈，互不等待：

| | 驗證 agent | 修復 agent |
| --- | --- | --- |
| 執行的指令 | 1、2、3、4、6、7、9（出題、執行、開 issue、診斷） | 5（修 issue，含它自己的指令 8） |
| 工作目錄 | 主目錄（repo 根，API 從這裡啟動） | worktree `../twstock_api-fix` |
| 分支 | 共用分支（目前 `enhance/data_quality`，PR #82），直接 commit | 每個 issue 一條短分支 `fix/I###-<slug>`，從共用分支開，完成後**快轉**併回共用分支 |
| 可以寫的檔 | `verify_questions/**`（`fixes/` 除外）；`tests/pipeline/` 裡測 `verify_questions/*.py` 的測試 | `app/`、`db/`、`tests/`（左欄那些除外）、`server.py`、`pipeline.py`、`pop_maintenance.py`、`requirements*.txt`、`SETUP.md`、`.github/`、`verify_questions/fixes/I###.md` |
| 只讀 | 所有程式碼 | `LEDGER*.md`、`issues/`、`questions/`、`runs/`、`DATA_QUALITY_DIMENSIONS.md`、`README.md` |
| commit 訊息 | `robot: [verify] 第 N 輪指令 7 — …` | `robot: [fix] I### — …` |
| 動 DB／API 前 | `agent_lock.py acquire verify` | `agent_lock.py acquire fix` |
| 每次 push 之後 | `pr_report.py --pr <PR> --update`（指令 8 第 3 步）；標記外的章節選填 | 同左（在主目錄執行）；標記外的章節不改 |

1. **檔案所有權不重疊**：表外的檔兩邊都不改。需要對方改的東西寫下來交給對方，不要自己動手：
   - 驗證 agent 發現的程式問題一律開 issue（含指令 9 的 K5 要在 `app/pit.py` 補登、`verify_questions/*.py` 以外的工具要改）。
   - 修復 agent 對流程文件的建議、要補的復發防線斷言、要更新的已知限制，寫在 `fixes/I###.md` 的「給驗證 agent」段，驗證 agent 關單時併進 README、問題卡。
2. **commit 分開**：一個 commit 只含一個 agent 的檔，所以兩件事的 commit 天生分開。主目錄的 index 會被兩邊用到（修復 agent 快轉併回時），commit 一律帶路徑：`git add <自己的檔>` 之後 `git commit -m "…" -- <同一批路徑>`；不要用不帶路徑的 `git commit`、`git commit -a`、`git add -A`／`git add .`，它們會把對方暫存的檔一起帶走。遇到 `.git/index.lock` 已存在就等 5 秒重試，不要刪它。路徑多時用陣列：`F=(a b c); git add "${F[@]}"; git commit -m … -- "${F[@]}"`（zsh 不會把 `$F` 字串依空白拆開，第 83 輪整串被當成一個路徑，commit 沒成立）。
3. **執行期鎖**（`verify_questions/agent_lock.py`）：DB 與 API 只有一份，兩邊不能同時寫。鎖檔在主目錄的 `verify_questions/locks/`（gitignore），從 worktree 執行也指到同一處。
   - 驗證 agent：從補爬（`crawl_card.py` 不帶 `--dry-run`）到斷言跑完持有 `verify`：`agent_lock.py acquire verify --note "Q085 補爬＋斷言（ohlcv_daily、company_valuation）" --wait 30`，結束 `agent_lock.py release verify`。`snapshot.py`、`pit_audit.py`、出題的試跑是唯讀，不必持有；但 `fix` 持有中時讀到的可能是刪到一半、重爬到一半的資料，等它釋放再跑。
   - 修復 agent：從上線（重啟 API、`poc_rebuild_views`／`pop_update_mat_views`）、`crawl_delete_rows`、`http_cache_evict`、重爬，到 found_by 斷言重跑完持有 `fix`。
   - 拿不到（exit 2）：驗證 agent 本輪只做不碰 DB 的事（寫題目、整理文件），在 LEDGER「最新盤點發現」記一行；修復 agent 再等。超過 3 小時的鎖視為過期（agent 當掉）。中途失敗也要 release；exit 3 代表自己的鎖還在，確定是自己留下的才加 `--force`。
   - **只有修復 agent 會重啟 API**。驗證 agent 發現 API 沒在跑而且沒有 `fix` 鎖時，才依 §2 啟動。
4. **修復 agent 的分支與併回**：
   ```bash
   MAIN=$(git worktree list | head -1 | awk '{print $1}')        # 主目錄
   # 第一次：建立 worktree 與第一條 fix 分支
   git -C "$MAIN" worktree add -b fix/I042-tpex-first-day "$MAIN/../twstock_api-fix" enhance/data_quality
   # 之後每個 issue（在 worktree 裡）：
   git switch -c fix/I###-<slug> enhance/data_quality
   ```
   在 worktree 改程式、跑測試：用主目錄的 venv（`"$MAIN"/.venv/bin/python -m pytest …`）；`tests/sql` 等用自己的 pgserver，不碰共用 DB。測試全綠後在 worktree commit，再併回共用分支：
   ```bash
   git rebase enhance/data_quality                          # worktree 裡，接上驗證 agent 新的 commit
   git -C "$MAIN" merge --ff-only fix/I042-tpex-first-day    # 主目錄快轉，API 跑的就是主目錄的程式
   git push origin enhance/data_quality
   ```
   `--ff-only` 失敗（驗證 agent 剛好又 commit）就重新 rebase 再併。只能快轉，不做 merge commit、不 cherry-pick、不改寫驗證 agent 的 commit；修復 agent 也不直接編輯主目錄的檔。程式要先併回主目錄才能上線（API 從主目錄啟動）；上線、刪列、重爬、found_by 斷言重跑都在主目錄執行（`cd "$MAIN" && .venv/bin/python -c 'import server; …'`、`.venv/bin/python verify_questions/run_checks.py Q###`），那裡的程式才是上線的版本，worktree 的 session 也可能沒有設定 MCP `twstock-db`。
5. **issue 狀態的交接**：

   | 狀態 | 誰改 | 寫在哪裡 |
   | --- | --- | --- |
   | `open` → `diagnosed` | 驗證 agent（指令 3、4） | `issues/I###.md`、LEDGER |
   | `fixing` → `deployed`（或 `blocked`） | 修復 agent（指令 5） | `fixes/I###.md`（§6.5） |
   | `closed`，或退回 `diagnosed` | 驗證 agent（第 6 條的修復同步） | `issues/I###.md`、LEDGER、DATA_QUALITY_DIMENSIONS.md §4 |

   修復 agent 挑 issue：LEDGER Issues 表裡 `diagnosed` 的，依 §7.4（嚴重度高的先；同級先修改動小的）。跳過：修復方案沒有標「建議」或寫明要使用者決定的；使用者決定保留的（例：I026 方案 C）；L0 而且方案只有「揭露」的（那是文件，留給驗證 agent）；已有 `fixes/I###.md` 而且不是 `blocked` 的。issue 被驗證 agent 退回（有「修復驗證失敗」段）時優先處理。使用者指定 issue 時照指定。
6. **修復同步**（驗證 agent 每輪指令 1 之後做）：找 `fixes/*.md` 裡 `status: deployed`、對應 issue 還沒 closed 的。這一輪的挑題改成執行它 `found_by` 的問題（指令 3，含補爬；同一個 issue 的 found_by 可以這一輪全部跑完）。
   - 全部通過 → issue 改 `closed`，「修復紀錄」「重爬與驗證」兩段寫摘要並連到 fixes 檔；把「給驗證 agent」段的建議併進 README、問題卡（復發防線斷言）；更新 LEDGER Issues 表與 DATA_QUALITY_DIMENSIONS.md §4.2。
   - 仍有 FAIL → issue 退回 `diagnosed`，加「修復驗證失敗」段（哪個斷言、實際值）。
   - `blocked` 的 fixes 檔把原因列進「最新盤點發現」。
7. **CI**：兩邊推同一個分支，一次 push 的 CI 可能也含對方的 commit。各自等含自己 commit 的那次 run 跑完：用 `gh run list -L 10 --json headSha,status,conclusion,databaseId` 依 `headSha` 找（第 84 輪 `gh run list --commit <sha>` 回空陣列，until 迴圈等到逾時；對方很快又 push 時，自己的 sha 可能被併進對方那次 run，看最新一次含自己 commit 的 run）。失敗時用 `gh run view <run-id> --log-failed` 看失敗的測試或檔案屬於誰（第 1 條的表），只修自己的；對方的留給對方（修復 agent 造成的由修復 agent 在下一個 `[fix]` commit 修，驗證 agent 造成的在下一輪修）。上游環境造成的失敗（指令 8 第 5 步）誰碰到誰 rerun。指令 8 結尾「前一次 push 的 CI 還沒通過時，不要開始下一個 issue」只約束修復 agent 自己的 commit。
8. **啟動**：開兩個 Claude Code session。
   - 驗證 agent（repo 根目錄）：`/loop 3h 依 verify_questions/README.md 執行指令 7`
   - 修復 agent（`cd ../twstock_api-fix`，第一次先照第 4 條建立 worktree）：`/loop 2h 依 verify_questions/README.md 以修復 agent 身分執行指令 5`

   只開一個也可以，那個 agent 仍然只做自己那一欄的事。兩個都沒開時，照舊由使用者手動下指令。兩邊都不 merge PR。

**品質提升總結的維護（驗證 agent 的指令共通）**：[`DATA_QUALITY_DIMENSIONS.md`](DATA_QUALITY_DIMENSIONS.md) §4 是各維度的品質提升總結與出題優先序，數字來自 LEDGER、問題卡與 run。驗證 agent 的指令只要改了下列任一項，就要在同一次 commit 重算並更新 §4（做法見該檔 §4.4），不要留到之後；修復 agent 不改這個檔，issue 關單造成的變化由驗證 agent 在修復同步時重算。會觸發重算的變動：新增或刪除問題卡、問題卡的斷言增減或標籤改變、最新斷言結果改變、issue 開立或 status 改變（含嚴重度、維度）、維度矩陣的格子改變、品質趨勢出現新的量測值。做法：先核對問題卡與最新 run 並更新矩陣，把不適用的格子標 `N/A`，再執行 `.venv/bin/python verify_questions/quality_summary.py`，把輸出貼進 §4.1，重算 §4.3 通過率並依「出題分數」更新「本次快照的判讀」，再更新 §4.2 的「已解決的問題」與可量測改善、檔頭的截止日期與題數／斷言數／issue 數。數字一律用腳本重算，不可只改文字。

### 指令 0：初始化（只做一次；2026-11-25 已完成，結果見 §10.3）

```text
依 verify_questions/README.md §3 建立資料夾骨架（LEDGER.md 依 §6.4、questions/ runs/ issues/ checks/ snapshots/），
再依 §10.3 在 server.py 新增 crawl_delete_rows 與 http_cache_evict 兩個預設 dry_run 的 MCP tool，並補上測試。
完成後用 1 列實測刪除 seed 列是否觸發 API 呼叫，把結果寫回 README §10.3。
回報 diff 與測試結果，不要 commit。
```

### 指令 1：盤點

```text
依 verify_questions/README.md §4 步驟 1 盤點資料庫：執行 .venv/bin/python verify_questions/snapshot.py
（crawl_pop_tables、pop_raw_quality、crawl_status(lookback_minutes=1440)、http_stats(minutes=1440) 加上 §7.5 維度剖析），
存成 snapshots/<今天>_<時分>.json（每次執行一個檔，LEDGER 引用印出的檔名）；再執行指令 9 的 PIT 稽核（.venv/bin/python verify_questions/pit_audit.py）。與上一份 snapshot 及 LEDGER「剖析基線」比較，更新 LEDGER.md 的品質趨勢、維度矩陣與剖析基線；
基線裡還沒分類的欄位與實體重複，依 §7.5 分類。最後依上方「品質提升總結的維護」更新 DATA_QUALITY_DIMENSIONS.md §4。列出：usable% 下降的 raw、新的全空欄位或非空率下降的欄位、
新出現或變多的實體重複、最新資料日異常的表、維度矩陣的空格（準確、唯一優先）、可疑的新現象（各附一句證據）。
```

### 指令 2：出題

```text
依 verify_questions/README.md §5 出 <N> 題新問題卡（status: draft），格式照 §6.1。
優先填 DATA_QUALITY_DIMENSIONS.md §4.3 排在前面的維度與 LEDGER 維度矩陣的空格（準確、唯一優先；`quality_summary.py --gaps` 列出每張表還沒有斷言的維度；`column_coverage.py` 列出還沒有任何斷言檢查的欄位；`mutation_test.py` 故意改錯值，列出斷言抓不到的欄位（全表約 15 分鐘，背景執行）；`scope_coverage.py` 算每張歷史表的斷言檢查到幾年、幾格「產業 × 成立年代」，補爬與選公司先挑沒覆蓋的格子與年份），再來是沒被覆蓋的 pop 表與 §12 的候選 issue。
每題照 §5.2：斷言標題用 §7.1 的標籤、至少 3 個 DAMA 維度、至少一道錯值防線（先查 adapter，確認比對的兩邊獨立，§7.2）、
§13.5 的 PIT 檢查清單（決策 SQL 寫出決策時點 T、週期性資料以 known ≤ T 篩選、至少一條 point-in-time 斷言）、
至少一個邊界案例，補爬量要在 §8.3 預算內。accuracy 的 golden 值從管線以外的權威來源取得，註解寫出處與取得日期。邊界案例裡對「上游會怎麼呈現」的推測（例：淨值為負 → TWSE 不給 PBR），出題時就打一次原頁確認，確認不了寫成「推測」；第 79 輪 Q086 引新聞寫「淨值為負、PBR 可能 NULL」，TWSE 原頁的 PBR 一直是正的。
出題前先用 golden 名稱與決策關鍵字 grep 既有題目（`grep -l 'TWT49U\|填息' questions/*.md`），讀命中題目的斷言標題，確認不是重複：第 98 輪寫完 Q099（除息填息＋TWT49U 參考價）試跑後才發現 Q092 已問同一個填息決策、Q051 已驗除息日漲跌 NULL 與參考價，草稿刪掉、該輪不出題。門檻依 §7.2 寫出理由；新規則先對全表跑一次。每句 SQL 都先用 select 確認可執行，crawl 段也要 `crawl_card.py Qxxx --dry-run` 一次（seed 名稱寫錯只有這裡會報錯，run_checks 試跑看不出來；第 80 輪 Q090 寫成不存在的 `dividend_list`）。斷言裡寫死的篩選值（`market = …`、狀態碼、類別）先用 `SELECT DISTINCT` 查實際的值；全表斷言的篩選值寫錯會變成 0 列的空檢查而 PASS（第 89 輪 Q093 C2 寫成 `market = 'twse'`，實際是 `'上市'`），試跑時另外數一次「條件成立的列數」確認不是 0。golden 寫在 `VALUES` 裡的整數是 int4：乘上單位（仟元 × 1000）可能超過 2,147,483,647，要寫 `::bigint`；草稿試跑時 golden 還 join 不到列，乘法不會被算到，第一次執行才報 `integer out of range`（第 97 輪 Q095 C1）。dry-run 印 `pending=0`、說明是「hidden 沒有 … 的列」時，代表這個 seed 的上游母體還沒爬（例：上櫃股票的 `dividend_event_list` 要先補 `company_finmind_list`，第 81 輪 Q091），要把上游 seed 加進 crawl；用 run_checks.py 試跑時，draft 少了完整性、不到 3 個維度或斷言數不在 3–8 會印 `WARN §5.2`，要補到沒有警告。`WARN` 印在題目標題**之前**，用 `| tail` 看結果會被截掉（第 66 輪出 Q077 時就是這樣漏掉，第 70 輪執行時才補 C5）；試跑改用 `run_checks.py Qxxx 2>&1 | grep -E 'WARN|^   C'`。新聞轉載的金額當 golden 時，容許值取**一個**最小單位（§7.2 門檻那條）：第 64 輪出 Q074、第 73 輪出 Q083 都寫成半個單位（Q074 剛好沒踩到），Q083 第一次執行就因 5347 的 59.037 億被新聞捨去成 59.03 而 FAIL。
寫完更新 DATA_QUALITY_DIMENSIONS.md §4（題數、斷言數、表覆蓋），列出清單（標題、策略、覆蓋的表 × 維度、預估補爬列數）給我審，不要補爬。
```

### 指令 3：執行問題

```text
依 verify_questions/README.md §4 步驟 3–5 執行 <Q###>：
先 select 現有資料 → agent_lock.py acquire verify（§11.0 第 3 條）→ 依 §8 補爬（先 dry run，遵守 §8.1 依賴鏈與 §8.3 預算）→ 跑決策 SQL → 跑全部斷言 → agent_lock.py release verify。
寫 runs/<今天>_<Q###>.md（格式 §6.2），含維度結論：十個維度各是 PASS、FAIL 或未驗證。
補爬用 crawl_card.py（先 --dry-run）。決策結論會觸發動作時（例：列入觀察），對觸發結論的 1–2 個關鍵值做準確性抽查：查官網或公司公告（MOPS 可用 upstream_peek.py），
算進 §8.3 預算，上游封鎖時記 INCONCLUSIVE。更新問題卡的 status、last_run、歷次結果，以及 LEDGER（含維度矩陣）。
斷言失敗依 §7.3 分流，需要時開 issue（格式 §6.3，填 dimension）。最後依「品質提升總結的維護」更新 DATA_QUALITY_DIMENSIONS.md §4（缺陷產出率、通過率）。不要修改程式。
```

### 指令 4：診斷

```text
依 verify_questions/README.md §9 診斷 <I###>：
用 §9.1 的證據順序收集證據（http_log、http_cache、hidden、直接呼叫 API、對照 raw JSON 與正規化 SQL、必要時對照上游官網），
判定根因層級 L0–L7 與違反的 DAMA 維度（§7.1），把證據、根因、修復方案寫回 issue。修復方案要包含：改哪些檔、
是否需要 _v2 SQL（rule 18）、影響多少既有列、預估重打 API 次數；動到 db/poc SQL 時，依 §10.1 逐條對照 db/poc/README.md 的規則，
寫進 issue 的「db/poc 規則檢查」。再做同類掃描：把同一個失效模式寫成 SQL 掃所有 pop 表，
結果寫進 issue 的「同類掃描」；掃到不同根因的另開 issue。status 改為 diagnosed。只讀，不改程式，也不寫 DB。
```

### 指令 5：修復（修復 agent）

```text
以修復 agent 的身分（verify_questions/README.md §11.0），依 §10 修一個 issue：<I###>，沒指定時照 §11.0 第 5 條從 LEDGER 挑。
只在 worktree ../twstock_api-fix 工作，只改 §11.0 表上修復 agent 那一欄的檔；LEDGER、issues/、questions/、runs/、
DATA_QUALITY_DIMENSIONS.md、README.md 只讀。
建立 verify_questions/fixes/<I###>.md（格式 §6.5，status: fixing）→ 開 fix/<I###>-<slug> 分支照 issue 已寫好的方案修改 →
動到 db/poc SQL 時照 §10.1 對照 db/poc/README.md 的規則，檢查結果寫進 fixes 檔 → 補上能重現本 issue 的測試 →
跑該層的必跑測試（用主目錄的 venv）→ commit（robot: [fix] <I###> — …，帶路徑）→ rebase 共用分支後在主目錄 merge --ff-only 併回 → push、用 pr_report.py 更新 PR 內容（指令 8 第 3 步）、等 CI 全過 →
agent_lock.py acquire fix --wait 60 → 上線（重啟 API 或重建 view／IMMV，先 dry run）→ 依 §10.2 用 crawl_delete_rows 刪壞列（先 dry run）、
必要時 http_cache_evict、crawl_insert_filtered 重爬 → 用 run_checks.py 唯讀重跑 found_by 所列問題的斷言（不寫 runs/、不改問題卡）→ agent_lock.py release fix。
確認復發時有東西會報警：found_by 的斷言或 §7.5 剖析抓得到這個失效模式，沒有就把要補的斷言寫進 fixes 檔的「給驗證 agent」段。
每一步的實際數字寫進 fixes 檔；斷言全部通過、CI 全過才把 fixes 檔改成 status: deployed，再 commit 一次（robot: [fix] <I###> — 上線與重爬紀錄）、併回、push、更新 PR 內容、等 CI。每一輪結束時 worktree 不留未提交的檔（指令 8 第 6 步）。
issue 的 closed 由驗證 agent 重跑後決定（§11.0 第 6 條）。卡住時 status: blocked 並寫原因，換下一個 issue。不要 merge PR。
```

### 指令 6：回歸

```text
依 verify_questions/README.md §4 步驟 7 回歸：對所有 status 為 passing 的問題只跑斷言（不補爬；run_checks.py --status passing，
它會先警告問題卡 status 與 LEDGER 不同步的題目，有警告先修正，否則該題會被漏掉），
再跑 .venv/bin/python verify_questions/snapshot.py --no-save，對照 LEDGER「剖析基線」。
變成 FAIL 的問題改為 failing；剖析相對基線退化（新的全空欄位、非空率下降、新的實體重複）也算退化。
兩者都依 §7.3 開 issue 或附加到既有 issue。在 LEDGER 品質趨勢記一行，並更新 DATA_QUALITY_DIMENSIONS.md §4（通過率、新 issue）。
```

### 指令 7：一輪完整循環

```text
以驗證 agent 的身分（verify_questions/README.md §11.0）跑一輪：
§2 前置條件 → 指令 1 → 指令 9（PIT 稽核）→ §11.0 第 6 條的修復同步（有 deployed 的 fixes 檔時，這輪就跑它的 found_by 題）→ 否則挑一題（優先順序：failing > 最久未跑的 draft > 最久未跑的 passing；跳過的題見下方）執行指令 3 →
對新開的 issue 執行指令 4 → 可跑的 draft（扣掉下方「挑題時跳過」的）少於 3 題時執行指令 2，補到 3 題，但每輪最多 2 題（指令 7 不修 issue，被擋住的 draft 會越積越多，不設上限的話出題會吃掉整輪；優先填維度矩陣的空格）。補爬遵守 §8.3。
不要執行指令 5、不改程式（那是修復 agent 的事）；把建議修復的 issue 依 §7.4 嚴重度排好（附維度）寫進「最新盤點發現」，修復 agent 從這裡挑。補爬與斷言前後拿放 verify 鎖。最後執行指令 8（commit 只帶 verify_questions/ 的路徑、訊息以 robot: [verify] 開頭，push、用 pr_report.py 更新 PR 內容、確認 PR check 全過；本輪結束時不留未提交的檔）。
```

資料庫清空後（§10.7）：「最久未跑的 passing」改成先挑 `last_run` 早於清空日的題目，依 LEDGER 的 ID 由小到大，直到每題都重爬過一次；這段期間不跑指令 6。

重跑清空前的 passing（§10.7 第 8 條，使用者 2026-12-05 決定）：輪號是 3 的倍數（84、87、90…）時，這輪的挑題改成「`last_run` 早於清空日的 passing 裡 ID 最小的一題」（含補爬，指令 3），取代 draft；順序變成 failing > 清空前的 passing > draft。

- 修復同步優先：那一輪被修復同步用掉時，清空前的題順延到下一輪（下一輪照樣插，不必等到下一個 3 的倍數），之後回到 3 的倍數。
- 跳過規則照舊（依賴未修 issue、上游出錯、碰到未 commit 的 endpoint）；跳過的題寫進「最新盤點發現」，改挑下一個 ID。
- 指令 2 照常：可跑的 draft 少於 3 題就補，不因為這輪跑舊題而暫停。
- 跑完後 run 紀錄與 LEDGER 那一列註明「清空前重跑」；DATA_QUALITY_DIMENSIONS 標頭的「除 Q010、Q061–Qxxx 外」把這題也排除（清空後已跑過）。
- 每一題清空前的 passing 都重跑過後，這條規則失效，回到一般的挑題順序。

挑題時跳過：

- `failing` 但所有 FAIL 都是使用者決定保留的（寫在問題卡的已知限制，例：Q005 C1）。重跑只會得到同樣結果，視同 `passing`，由指令 6 回歸處理。
- 決策或斷言依賴一個還沒修好的 issue 的 draft 或 `failing` 題（`issues` 欄有未 closed 的 issue，而且該 issue 讓題目一定 FAIL，例：Q007 依賴 I016、Q008 依賴 I022）。等 issue 修好再跑，那次執行就是 issue 的驗證。
- 照上面規則跳完後沒有 failing、也沒有 draft 可跑時，跑最久未跑的 passing 題（含補爬）。補爬會帶進新的月份，也是檢查舊斷言是否還成立的機會：例如把 §12.1 列為「待改」的斷言改掉（第 31 輪的 Q001 C3）。
- 補爬會打到工作目錄有未 commit 改動的 endpoint 的題目（§2）。
- 補爬依賴的上游正在出錯、會把錯的回應凍結進 pop 的題目（例：I023 的 MOPS 截斷頁還沒恢復時的 Q013）。先用 `upstream_peek.py` 確認恢復。

跳過的題與理由寫進 LEDGER「最新盤點發現」。

### 指令 9：PIT 稽核（指令 1 之後執行；新增資料源、改 seed 的 as_of 設計後也要執行）

```text
依 verify_questions/README.md §13 執行 PIT 稽核：.venv/bin/python verify_questions/pit_audit.py。
K1（known > as_of）或 K2 有違規：依 §7.3 開 S1 issue（dimension 及時性，layer 多半是 L2／L3），附 pit_audit 的輸出。
K5 有未登記的表：開 issue（layer L1，修復方案寫要在 app/pit.py 的 PIT_REGISTRY 補登的 event、known、known_src、rule，不確定公告時間時查法定期限），由修復 agent 補登（§11.0：驗證 agent 不改 app/）。
K3 回填比例、K4 存活者偏差記一行到 LEDGER 品質趨勢；比上一輪變差（例：新表 K3 100%、K4 差額變大）時寫進「最新盤點發現」。
同時檢查本輪新出或執行的題目是否符合 §13.5 的清單；不符合的題目在「最新盤點發現」列出並在下一次執行時修正。
最後依「品質提升總結的維護」更新 DATA_QUALITY_DIMENSIONS.md §5（PIT 指標）。
```

### 指令 8：提交並確認 PR check 全過（每次改 pipeline 邏輯或解完一個 issue 都要做）

觸發時機：修復 agent 每修好一個 issue（程式 commit、上線紀錄 commit 各一次），驗證 agent 每跑完一輪；兩邊各自提交自己的檔（§11.0 第 1、2 條），不要累積多個改動才一起提交，也不要把對方的檔一起 commit。

```text
依 verify_questions/README.md 指令 8 提交這次的改動：
0. 確認 DATA_QUALITY_DIMENSIONS.md §4 已隨這次的問題卡、issue、LEDGER 變動重算（見「品質提升總結的維護」），並一起 stage。
1. 跑該層的必跑測試（至少 `pytest -q` 全綠）。用 `| tail` 看結果時先 `set -o pipefail`，否則 `&&` 串的 commit 看的是 tail 的結束碼（第 21 輪就因此在 234 個 error 時照樣 commit）。本機記憶體不足時 pgserver 會被 macOS 以 SIGKILL 砍掉（`initdb: program "postgres" is needed` 或 `pg_ctl ... died with SIGKILL`），等記憶體恢復重跑，不要當成程式錯誤。這次改到 db/poc/*.sql 或 db/setting.sql 時，確認 issue 的「db/poc 規則檢查」
   已逐條填好（§10.1），而且 `pytest tests/sql/ -q` 全綠。
   只 stage 這次指令產生的檔案，commit 時帶路徑（`git commit -m "…" -- <路徑>`，§11.0 第 2 條）；工作目錄裡不屬於這次的改動（使用者進行中的修改、另一個 agent 的檔）不要一起 commit。
   **CI 和本機裝的套件不同**：本機 `.venv` 用 `requirements.txt`，CI 用 `requirements-py311.txt`。新程式或新測試 import 了新套件（含 `verify_questions/` 的工具被 `tests/pipeline/` 測到時），兩份都要加；本機全綠、CI 收集階段 `ModuleNotFoundError` 就是這個（第 53 輪 PyYAML，`1b2c2a9`）。
2. git commit（訊息以 `robot: [verify]` 或 `robot: [fix]` 開頭，寫明輪次或 issue 編號、根因、修法、實測數字），然後 git push 共用分支（修復 agent 先依 §11.0 第 4 條快轉併回主目錄再 push）。
   使用者可能從別的地方往同一個 branch 推文件提交（第 31 輪 push 被拒：遠端多了 8 個提交）。push 被拒時 `git fetch` 看遠端多了什麼，再 `git rebase origin/<branch>`：使用者的工作目錄改動先 `git stash`，衝突的 LEDGER 以遠端為底重做本輪變更（不要整份蓋掉），遠端新增的規則（例：DATA_QUALITY_DIMENSIONS.md §4 的維護）當輪就照做。
3. **更新 PR 內容**（使用者 2026-12-07：每一輪 commit、push 完成之後都要做；兩個 agent 都做）。找出這個 branch 對 main 的 PR（`gh pr list --head <branch> --base main`）：
   - **還沒有 PR（第一次）**：開一個，base main，描述用 `pr_report.py --new-body` 產生，內容和 PR #82 一樣有「資料品質維度的變化（圖）」「已修復的 issue」「未結 issue」三節：
     ```bash
     .venv/bin/python verify_questions/pr_report.py --branch <branch> --new-body > /tmp/pr_body.md
     gh pr create --base main --head <branch> --title "verify_questions：資料品質驗證與修復（<分支主題>）" --body-file /tmp/pr_body.md
     ```
   - **圖不放進表格**（手機上看不到，使用者 2026-12-31）：一張圖一段，由上往下排；自己加的圖也一樣。
   - **已經有 PR**：每次 push 之後重產三節並寫回：`.venv/bin/python verify_questions/pr_report.py --pr <PR> --update`。
   - 三節由腳本從已 push 的分支（`origin/<branch>`）的 git 歷史重產（圖：r1 起每一輪最後一個 commit 的題卡、`runs/`、LEDGER，用 `quality_summary.py` 的算法重算，維度分類與 N/A 格套用最新版本，前後同一口徑；issue 兩節：LEDGER Issues 表），放在 `<!-- dq-report:start … -->`／`<!-- dq-report:end -->` 標記之間，**不要手改標記之間的內容**；兩個 agent 重產的結果相同，後跑的覆蓋先跑的不會掉資料。標記外的其他章節（結果摘要、程式變更、CI、Review 重點、怎麼下指令）是選填，要改時讀最新的描述再改（`gh pr view <PR> --json body`），不要用舊的副本蓋掉對方剛寫的內容。
   - 修復 agent 在主目錄執行（`cd "$MAIN" && .venv/bin/python verify_questions/pr_report.py --pr <PR> --update`），跟上線、重爬同一個地方（§11.0 第 4 條）。
   - 不要 merge PR。
4. 等這次 push 觸發的 CI 跑完（`gh pr checks <PR> --watch`），確認所有 check 都通過。
5. 有 check 失敗就補救：用 `gh run view <run-id> --log-failed` 找出原因。
   - 程式或測試造成的（包括測試裡寫死、已和新邏輯不一致的值）：修好 → 回到第 1 步，再 commit、push、等 CI。
   - 上游環境造成的（例如 TWSE／MOPS 對 CI runner 回 307 WAF 封鎖頁、`rate_limited=True`、FinMind 402；或 `test-live-sql` 某個 poc view `Operation timed out after 45001 milliseconds with 0 bytes received`，同一段 log 還有其他 endpoint 的 504——2026-11-27 出現兩次，`c1606a3` 與 `270af87`，都只改了 `verify_questions/`，rerun 後通過；`test-upstream` 的 TPEx OpenAPI `mopsfin_t187ap03_O` 對 runner 回 403 或 525，`1c86c23`、`89c2e89` 連兩次，本機同一 URL 回 200，rerun 後通過；`test-upstream` 的 `test_tpex_revenue_contract` `httpx.ConnectError: [Errno -2] Name or service not known`，是 runner 的 DNS 解析失敗，`597960e`，rerun 後通過）：
     附上 log 證據，用 `gh run rerun <run-id> --failed` 重跑一次；重跑仍失敗才當成程式問題處理。
     重跑仍失敗、但兩次的錯誤都是上游環境類（而且不一樣，例：第 87 輪 `607d02d` 只改 `verify_questions/`，第一次 TPEx DNS 失敗，重跑變成 TWSE／MOPS 對 runner 回 307、TPEx 回 HTML 封鎖頁，本機同一 URL 200；之後第二次 rerun 通過）時，不是程式問題：先做下一輪，邊做邊再 rerun 一次（不要用 sleep 空等）；在 LEDGER「最新盤點發現」記 run id、兩次的錯誤與本機對照。只有錯誤指向本次改到的程式或測試時，才照「程式或測試造成的」處理。
   重複直到所有 check 都通過。
6. 把 commit hash、PR 連結、CI 結果（含補救過程）寫下來：驗證 agent 寫進 LEDGER「最新盤點發現」，修復 agent 寫進 `fixes/I###.md` 的「CI」段。
   **每一輪結束時工作目錄不留未提交的檔**（使用者 2026-12-05：「每一輪做一次 git commit push」）：CI 結果寫進 LEDGER／fixes 檔之後，用帶路徑的 commit 提交（修復 agent 是 `robot: [fix] I### — CI 紀錄`，再 rebase、`merge --ff-only` 併回、push），然後再做一次第 3 步更新 PR。這最後一次 push 的 CI 不必再等、也不必再記。
```

注意（修復 agent）：自己前一次 push 的 CI 還沒通過時，不要開始下一個 issue。每個 issue 都要在 check 全過的狀態下收尾，CI 失敗才找得到是哪一次改動造成的。

### 持續執行

兩個 agent 各開一個迴圈（§11.0 第 8 條）：

```text
# 驗證 agent（repo 根目錄）：只補爬、只寫 verify_questions/，不改程式
/loop 3h 依 verify_questions/README.md 執行指令 7

# 修復 agent（../twstock_api-fix）：一次修一個 issue，上線與重爬時持有 fix 鎖
/loop 2h 依 verify_questions/README.md 以修復 agent 身分執行指令 5
```

注意：主機睡眠時 Docker 會暫停，迴圈與 cron 都會停（長時間跑可用 `caffeinate -s`）。FinMind 額度與 cron 共用，兩個迴圈都會打 FinMind（補爬、重爬），間隔不要短於 1 小時；修復 agent 估重爬成本時（§10.1 IMMV 重建）把驗證 agent 同一小時的補爬算進去。

## 12. 現況基線（2026-11-24）

撰寫本文件時，透過 MCP 對 live DB 觀察到的現況。這些可以作為第一批 issue 與問題的素材。

| 觀察 | 證據 | 初步判斷（待指令 4 確認） |
| --- | --- | --- |
| `raw_sbl_history` usable 僅 40.5%（200／336 列 NULL） | NULL 全是 HTTP 404，集中在 2005-01 ～ 2015-08；2330 在 2015-09 之後 0 列 NULL。**2026-11-25 更新**：2330 2015-08-05 現在 API 回 200，重爬後有 49 筆（§10.3），剩 199 列 | 很可能是 2026-11-23 backend 回溯修正前被凍結的舊列，屬「已被修好的舊問題」，只需 §10.2 重爬。仍要抽查更早年份（2005–2014）是否也拿得到，拿不到的部分才是 L3／L0 |
| `raw_monthly_revenue_twse` 有 111 列 found=false | 全部是 as_of 2010-01 ～ 2013-01；2013-02 之後全部可用 | 同上：seed 邊界（L3）或 MOPS t21sc03 舊格式（IFRS 前）parser 不支援（L1） |
| `raw_company_info` 有 187 列 found=false（17.7%） | 這些公司進不了 `company_basic_info_list`，所有主題 seed 都不會有它們 | 需要確認是興櫃／下市（L0，已知限制）還是漏抓（L1） |
| `raw_finmind_news` usable 72.6%（26 列 NULL） | — | 待診斷（FinMind 限流 L6？） |
| `company_valuation` 有 12 列 data_date 落後 as_of 超過 7 天 | 全是 as_of 2022-02-05 → data_date 2022-01-26 | **不是資料問題**：春節休市（L7）。斷言門檻應為 12 天，如 Q001 C4 |
| 2454、1101 不在 `company_list` | `company_list` 目前 1,055／約 2,250 家 | 不是品質問題，是還沒爬到；執行問題時依 §8.1 由上往下補。**2026-11-29 補充**：另有上市 100 家、上櫃 31 家連 `hidden.company_list` 都沒有（不在產業鏈上），補爬解決不了（I028） |
| 2317 近 3 年估值只有 13／37 個月 | `pop.company_valuation` | 還沒爬到；Q001 第一次執行時補爬即可 |

已驗證通過（可作為回歸基準）：`ohlcv_daily` 的 OHLC 合理性與主鍵唯一性；估值收盤價 vs 日 K 收盤價（543 列可比對、0 違規）；FinMind vs yfinance 現金股利（26 列可比對、0 違規）。

### 12.1 DAMA 維度補盤（2026-11-26）

導入 §7.1 時，依九個維度對 live DB 補盤一次。以下是候選問題，要經指令 3／4 確認。2026-11-27 的指令 7 已轉成 issue：借券重複 → I017、新聞重複 → I018、2882 季度重複 → I019、2882 EPS 落差 → I020；必定成立的斷言已改寫 Q006 C2、Q001 C3（2026-11-29，改成只驗範圍，另加 C6 對 MOPS），Q005 C3 待改。

| 維度 | 觀察 | 證據 | 初步判斷 |
| --- | --- | --- | --- |
| 準確性（斷言設計） | Q001–Q008 共 39 個斷言沒有一個 `accuracy`；6 個 `internal` 中有 3 個比的是 adapter 由對方算出來的欄位，必定成立：Q001 C3 的互推部分、Q005 C3、Q006 C2 | `app/valuation_source.py`：`eps`＝close ÷ PER 等（354–356 行）；`market_per`＝Σ市值 ÷ Σ純益（490–496 行） | L7：改寫成獨立比對。Q001 可改用 §6.1 範例的 C4；Q005 C3、Q006 C2 保留範圍與 NULL 檢查，刪掉互推部分 |
| 準確性 | 2882 的估值隱含 EPS 比 MOPS 近四季 EPS 合計低 6–7%，6／6 列都偏低。同一個比對在 2330 只有 3 月對不上（早公告年報，見 §6.1 已知限制），6488 0 違規 | as_of 2026-06-05 ～ 08-05：6.59 vs 7.03；09-05 ～ 11-05：8.48 vs 9.12 | 待診斷：TWSE 對金控的 EPS 基準不同，或 I009 修正後金融股的 MOPS EPS 有誤 |
| 唯一性 | `finmind_news` 同一 link 重複 321 組、多 431 列（全表 1,955 列的 22%），幾乎都在同一個 as_of 內 | 同一篇「不斷更新」文章收錄了多個標題版本；Yahoo股市與奇摩股市轉載同一 link | 新聞數類的事件決策會重複計算：L5 去重，或寫進已知限制 |
| 唯一性 | `sbl_history` 同一筆借券交易出現在兩個 as_of：290 組、多 302 列 | 例：2317 2025-03-27 議借 432 張，同時出現在 as_of 2025-09-05 與 2025-10-05 | 相鄰取樣窗口重疊，跨月加總會重複算。另有 445 列是同一 as_of 內條件完全相同的列，可能是真實的多筆交易，待確認 |
| 唯一性／及時性 | `mops_quarterly_financials` 的 2882 2026Q2 出現兩次（as_of 2026-08-31、2026-11-14） | as_of 11-14 那列應該是 Q3，卻回 Q2 | 金融業 Q3 還拿不到時回了上一季，並被凍結。待診斷是 L0（尚未公告）還是 L1（fallback） |
| 唯一性 | `company_business_items` 有 11 家公司的同一營業項目代碼重複，多 263 列 | seed `company_list` 沒有重複代號（1,057／1,057），重複來自上游清單 | L0；L5 加 DISTINCT，或寫進已知限制 |
| 完整性 | 13 個全空欄位：8 個是 I016 的 TTM 欄位，其餘 5 個待分類（`company_valuation.reason`、`financial_analysis.reason`、`dividend_yfinance` 的 3 個日期欄位） | `snapshot.py` 剖析 | 下一次指令 1 依 §7.5 分類 |

已驗證通過（新增的回歸基準）：收盤價升降單位、漲跌幅限制、月營收最新一期（§7.1 範例），以及估值隱含 EPS vs MOPS 近四季 EPS（§6.1 C4，2330 34 列）。

## 13. 前視偏誤（Point-in-Time）防線

### 13.1 為什麼另立一節

前視偏誤不是「值錯」，是「時間錯」：值本身是官方的、兩個來源也一致，只是決策當時還看不到。§7 的斷言大多比對值，所以抓不到它；DAMA 的及時性問的是「夠不夠新」，前視偏誤問的是「當時看不看得到」，兩者方向相反。過去的 PIT 問題（I002 營收／季報前視、I016 yfinance TTM、I019 金控期限、I021 當月日 K、I027 TTM 不連續）都是一題一題撞到的。本節把它變成每張表都要回答、每輪都會檢查的固定流程。

### 13.2 四個時間

| 時間 | 意思 | 本系統的欄位（例） |
| --- | --- | --- |
| 事件時間 event | 資料代表的期間或發生日 | 季末 `data_date`、營收月 `latest_month_label`、`trade_date`、除息基準日 `reference_date` |
| 公告時間 known | 市場最早取得的時點 | `available_date`（月營收、季報）、`announcement_date`（股利）、交易日收盤後（行情、法人、估值）；沒有欄位的表用公告期限規則推（`app/pit.py`） |
| 查詢時點 as_of | 本系統回答「as_of 當天看得到什麼」 | 各表的 `as_of`（seed 日期，I004） |
| 記錄時間 record | 這一列第一次被抓下來的時間 | `job_control.fetch_record.first_at`（每個 URL 第一次成功抓取；`custom.http_get_content_logged` 寫入，IMMV 重建不會清掉；之後再抓內容不同時 `n_changes` +1＝上游改版，[I035](issues/I035-record-time-not-stored-backfill.md)） |

PIT 正確 = `known ≤ as_of`（看得到）且 `record ≈ known`（看到的是當時的版本）。前者由 API 的 as_of 語意保證（I002 起），後者只有「在公告時點附近爬」才成立：pop 的列 insert 後就凍結，等於免費的版本化；事後回填拿到的則是上游現在的版本，可能含更正。

### 13.3 查詢原則（出題、寫決策 SQL、回測都適用）

1. **只取 `known ≤ T`**。T 是決策時點：寫死的日期或 `(now() AT TIME ZONE 'Asia/Taipei')::date`。不可用期間結束日、事件月、`report_month` 當作可用日，有 `available_date` 就用它（I002、[I032](issues/I032-pit-no-known-time-product-revenue-financial-analysis.md)）。
2. **盤後資料隔日成交**。收盤價、三大法人、估值、借券都是 T 收盤後才確定；用 T 的這些資料產生的訊號，成交價用 T+1（開盤或收盤）。決策情境要寫明。
3. **低頻對高頻用公告日對齊**（as-of join），不用期間對齊：
   ```sql
   -- 每個交易日 d，取 d 當天已公告的最新一期月營收
   SELECT o.stk_code, o.trade_date, o.close, r.latest_month_label, r.latest_month_yoy_pct
   FROM pop.ohlcv_daily o
   CROSS JOIN LATERAL (
     SELECT latest_month_label, latest_month_yoy_pct FROM pop.monthly_revenue_twse m
     WHERE m.stk_code = o.stk_code AND m.available_date <= o.trade_date
     ORDER BY m.available_date DESC LIMIT 1) r
   ```
4. **滾動指標從 T 當天應已公告的最新一期起算，而且期數連續**（I016、I027）。缺期就回 NULL，不拿更舊的一期湊數。季報的法定期限以 `app/pit.py` 為準：上市金控（`FINANCIAL_HOLDING_CODES`，14 家）Q1／Q3 是 60 天（05-30、11-29），不是一般公司的 45 天（I019、[I045](issues/I045-yfinance-holding-q3-deadline-45-days.md)）；斷言或決策 SQL 手寫期限時要套同一規則（Q007 決策 SQL 與 C4）。
5. **不覆寫、不更新**。pop 只 insert；上游更正以新的 as_of 進來。重爬（§10.2）會換掉舊版本，只在「舊版本本身是錯的」時才做，並記進 issue。
6. **企業行動**：日 K（`ohlcv_daily`）是原始成交價；yfinance 股利是還原值（I003）。要還原報酬時用除權息事件（`dividend`）自己算，不用外部的還原價；還原只能用 T 以前已發生的事件。
7. **母體與屬性用當時的版本**。現行上市清單沒有已下市公司（存活者偏差），產業別、名稱、股數都是現在的值（[I033](issues/I033-market-valuation-uses-current-shares.md)、[I034](issues/I034-population-survivorship-and-current-attributes.md)）。歷史橫斷面的題目要在已知限制寫出偏差大小（§13.4 K4）。
8. **財務分析比率用查核欄**（I041、I046，README §7.4「資料要盡量真實」）。`financial_analysis` 的 `roe`、`debt_ratio`、`eps` 等 21 欄是公司在 MOPS 自填、未經查核的值（2025 年 263／1,971 家至少一欄和財報差 > 1%：填稀釋 EPS、母公司口徑、單位差 100 倍、正負號相反）。決策 SQL 與 golden 比對用 `<欄位>_audited`（負債比、流動比、ROE、稅前純益占股本、純益率、EPS，由查核過的年報彙總表重算）；自填值只並列。兩者不一致是上游現實（L0），看 `audited_mismatch_fields`，不寫成 FAIL。速動比率、ROA、週轉率、現金流量比率重算不了，仍只有自填值：用到時在題卡已知限制寫明。全市場自填錯誤率每年年報公布後（4 月）用 `fa_ratio_scan.py` 跑一次，記一行到 LEDGER 品質趨勢。

### 13.4 登記表與稽核：`pit_audit.py`

每張承載決策值的 pop 表都要在 [`pit_audit.py`](pit_audit.py) 的 `PIT_REGISTRY` 登記：

| 欄位 | 意思 |
| --- | --- |
| `kind` | `snapshot`（有 as_of）／`event_key`（沒有 as_of，查詢端套規則）／`entity`（屬性表） |
| `event`、`known` | 事件時間、公告時間的 SQL 運算式 |
| `known_src` | `column`（表裡有）／`derived`（由公告期限推）／`close`（收盤後即公開） |
| `future_event` | 事前公告的未來事件（除權息）：公告早於事件是正常的 |
| `rule` | 一句話的公告規則，報告直接引用 |

`tests/pipeline/test_pit_registry.py` 檢查 `db/poc/` 每個非 `raw_`、非 `_list` 的 view 都登記了——新的正規化表沒登記，CI 就會失敗。

```bash
.venv/bin/python verify_questions/pit_audit.py          # Markdown 報告；K1／K2 有違規、K3b 不是 0 或有未登記的表時 exit 1
.venv/bin/python verify_questions/pit_audit.py --json
```

| 檢查 | 內容 | 期望 |
| --- | --- | --- |
| K1 | `known > as_of` 的列（看得到還沒公布的資料） | 0 |
| K2 | 期間型：`known < event`；未來事件：`known > event` | 0 |
| K3 | 記錄時間（`fetch_record.first_at`）：第一次抓取距 endpoint 資料可用日 > 14 天＝回填、0–14 天＝即時；產品營收以次月 10 日、日 K 以請求視窗結束日、年度財務分析（只帶 `year`）以隔年 3/31 為基準；再抓時內容不同＝上游改版 | 回報比例；即時比例隨每期準時爬而上升 |
| K3b | `http_log` 有成功紀錄、`fetch_record` 沒有的 URL（寫入點漏掉） | 0 |
| K4 | 存活者偏差：當天 TWSE 上市家數中，不在現行清單（之後下市）的家數 | 回報；修 I033 後大盤估值應為 0 |
| K5 | pop 裡沒有登記的表 | 無 |

K1、K2 是硬性檢查（違規就開 S1 issue），K3b 也是（寫入點漏掉，開 L3 issue）；K3、K4 是揭露用的量測，記進 LEDGER 品質趨勢。

回填列不算錯值：accuracy 抽查發現「上游現在的值 ≠ 當時公告的值」時，先看 `fetch_record`——第一次抓取在公告之後很久，就記為 L0 更正（上游事後改版），寫進題卡已知限制，不開 issue。要讓之後的列是當時的版本，公告型 seed（月營收、季報、yfinance 財報）要在公告期限當天由 cron 爬（排程由使用者決定，§8.3 規則 7）。

### 13.5 PIT 檢查清單

出題（指令 2）：

- 決策 SQL 寫出決策時點 T，所有週期性資料以 `known ≤ T` 篩選（§13.3 第 1 條）；沒有 `available_date` 欄位的表用 `pit_audit.py` 登記的規則。
- 題目用到週期性資料（營收、財報、股利）時，至少一條 `point-in-time` 斷言（`available_date ≤ as_of`、`announcement_date ≤ as_of` 等）。
- 歷史橫斷面或回測題：已知限制寫出 K3 回填比例與 K4 存活者偏差；成交價用 T+1。存活者偏差（[I034](issues/I034-population-survivorship-and-current-attributes.md)，2026-12-03 方案 A）：**市場資料**（日 K、估值、法人、借券、外資持股）的母體從 2017-05 起包含已下市公司（`delisted_company_list`），橫斷面要用「現行 ∪ 終止日晚於 T 的已下市公司」，不要只用 `company_basic_info_list`；2017-05 以前仍只有現行公司，要揭露。**財報類**（MOPS 月營收彙總、季報、財務分析、基本資料、產品營收）上游已移除下市公司、FinMind 不完整、yfinance 沒有，仍只有現行公司，題目要寫出 K4 的下市比例。用 `verify_questions/delisted_probe.py` 可重測哪些 endpoint 拿得到。用 `verify_questions/delisted_probe.py` 可重測哪些 endpoint 拿得到。
- 斷言的期望格點不可超過今天（台北）：每月 5 日取樣的格點上限寫 `CURRENT_DATE - 4`，或加 `WHERE <格點> <= (now() AT TIME ZONE 'Asia/Taipei')::date`。否則每月 1–4 日都會期待「還沒到的取樣日」（第 52 輪 Q004 C1、C3 在 12-02 FAIL）。DB 的 `CURRENT_DATE` 是 UTC，台北 00:00–08:00 仍是前一天，要和「今天」比的斷言用台北日期（§7.2）。

執行（指令 3）：決策結論改變時，先確認決策 SQL 沒有用到 T 之後才公告的列（把 T 改成前一天重跑，結果只應少、不應多）。

新增資料源或正規化表（§10.1）：先在 `PIT_REGISTRY` 登記，寫清楚公告時間從哪裡來；上游沒有公告時間時，用法定期限，並在 `app/pit.py` 寫成函式。

### 13.6 現況（2026-12-01，第一次 PIT 稽核）

| 項目 | 結果 |
| --- | --- |
| 登記 | 21 張表（snapshot 14、event_key 4、entity 3），K5 未登記 0 |
| 公告時間來源 | 表內欄位 5（月營收 TWSE、季報、股利；2026-12-02 起加 `product_revenue`、`financial_analysis`，I032）、由規則推 4、收盤後 9 |
| K1／K2 | 0／0（I002、I016、I019、I021 修好後） |
| K3 回填 | 幾乎 100%：資料庫 2026-11-25 重建，所有歷史 as_of 都是這週抓的。2026-12-02 起記錄時間存在 `job_control.fetch_record`（I035，從 `http_log` 回填 15,389 個 URL）：10,684 個帶日期的 URL 中即時 31（0.29%），K3b 0 |
| K4 存活者偏差 | 2017-05 上市 896 家中 54 家（6.0%）之後下市、不在現行清單；2026-05 2 家。2026-12-03 方案 A（I034）後：母體含 124 家 2017-05 以後下市的公司（上市 58、上櫃 66），每年 5 月取樣日「已下市股當天有估值」= 母體中的已下市家數（2017-05：58／58） |
| 未結 PIT issue | 無；I033（S1）、I032（S2）、I035（S3）2026-12-02 已修，I034（S2）2026-12-03 方案 A＋C 已修 |
