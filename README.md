# 測試指南

測試依模組與執行需求分資料夾；`.github/workflows/test-all.yml` 對每個測試資料夾設有獨立 job，pull request 時都會執行。`tests/conftest.py` 提供共用 fixture，`pytest.ini` 註冊全域 marker。

## 測試資料夾與 workflow jobs

| 資料夾 | 範圍 | PR workflow | 潛在失敗原因（程式碼） | 排障方針 |
| --- | --- | --- | --- | --- |
| `tests/source/` | 資料源解析、轉換、查詢與 cache | `test-source` | parser、欄位映射、日期／單位轉換或 fallback/cache 邏輯錯誤 | 對照 fixture 與來源模組，修正解析或資料處理規則 |
| `tests/endpoint/` | FastAPI route 與 HTTP response | `test-endpoint` | route、參數驗證、錯誤映射或 response schema 不符 | 檢查 `app/main.py` 的 route 和 schema，修正狀態碼或回應欄位 |
| `tests/db_demo/` | db-demo 管理端點及輔助功能 | `test-db-demo` | 認證、OpenAPI 重試、資料庫統計或 job 執行邏輯錯誤 | 沿失敗功能檢查 `db_demo/` 對應模組與依賴邊界 |
| `tests/pipeline/` | Pipeline 初始化行為、`pop_maintenance`、`verify_questions/` 的工具（snapshot、crawl_card、quality_summary、PIT 登記表） | `test-pipeline` | 初始化例外被吞掉、略過初始化的選項失效；verify_questions 工具的輸出或規則改變 | 檢查 `Pipeline.__init__` 的 `setup_db` 分支與例外傳遞；工具測試對照 `verify_questions/README.md` 的對應章節 |
| `tests/pg_tool/` | PostgreSQL 欄位及 view dependency 工具 | `test-pg-tool` | catalog 查詢、schema 選擇、欄位順序或依賴遞迴錯誤 | 檢查 `pg_tool.py` 的 catalog SQL、schema 條件及遞迴計算 |
| `tests/sql/` | POC view 建立與 SQL lineage 驗證 | `test-sql` | view SQL 語法／依賴錯誤，或靜態 lineage 與資料庫結果不一致 | 先修正 view 與上游依賴，再依 lineage 失敗欄位檢查 SQL 寫法 |
| `tests/live_sql/` | POC view 真實資料端到端測試 | `test-live-sql` | SQL HTTP 呼叫鏈、API route 或 view 資料轉換錯誤 | 從失敗 view 追查 `custom.http_get_content`、`app/main.py` 與來源解析 |
| `tests/upstream/` | 官方上游 HTTP response contract | `test-upstream` | 上游格式變更未被 parser／欄位映射支援 | 查看失敗 URL 與實際 schema，確認是上游變更後再更新 adapter 與測試 |

在本機可用 `pytest tests/<folder>/ -q` 執行單一資料夾。全套非即時測試可執行：

```bash
pytest tests/ -m "not upstream_contract and not poc_view_select" -q
```

## 新增資料源與 endpoint 測試

新增資料源 endpoint 時，必須分別測試資料源邏輯與 HTTP route，不可只修改 `app/main.py` 或只測 happy path。兩種測試依測試對象分別放入 `tests/source/` 和 `tests/endpoint/`；同一檔若同時涵蓋兩層，應拆成兩個測試檔。

### 資料源層：`tests/source/test_<source>_source.py`

- 直接測試 source adapter／service 的 parser、資料清洗、日期規則、cache 與查詢／fallback 邏輯；不呼叫 FastAPI route。
- 使用固定 fixture，不連外部網路；以 `monkeypatch` mock HTTP。
- 覆蓋正常、空資料、缺欄位、非法數值、日期錯誤、上游 schema 變更，以及 retry、cache、timeout、HTTP error、rate limit。
- 驗證民國日期轉西元日期、單位換算、欄位、排序、去重與資料型別。

### API endpoint 層：`tests/endpoint/test_<source>_endpoint.py`

- 使用 FastAPI `TestClient` 或 `httpx.AsyncClient` 呼叫實際 route；mock source adapter／service 邊界，不直接 mock endpoint handler。
- 驗證 HTTP status、response JSON、Pydantic response model、OpenAPI 欄位與 `source`。
- 覆蓋成功、股票不存在、缺少參數、非法日期、超出歷史下限、空資料及主要來源錯誤。

### 日期與資料正確性

- 數值型或交易日資料：測試交易日、週末、國定假日與無資料日期；若規則要求 interpolation，向前找到最近資料，並回傳 `as_of` 與實際 `data_date`。
- 新聞、公告等事件／文字資料：不可 interpolation 或回溯，只查指定 `as_of`；當日無資料回 HTTP 404，成功時 `data_date == as_of`。
- API description 應標示資料源最早可查日期，並測試早於該日期的 HTTP 400。
- 至少使用 `2330`、`2317`、`2454`、`1101`、`2882` 等代表性股票及多個日期；驗證股票代號、日期、來源欄位及計算結果。
- 明確測試 `None`、空字串、`-`、零、負值及缺欄位；來源錯誤遵守 `source_errors` 與 `found=False` 行為，不可吞掉錯誤或回傳假資料。

## 上游 contract 測試

`tests/upstream/test_upstream_contracts.py` 驗證 TWSE、TPEx、FinMind、GCIS、IC Chain、yfinance、外資持股、法人買賣、OHLCV、valuation 、歐噴 OpenFun、TAIFEX（期貨／選擇權行情、Put/Call 比、三大法人，含 OpenAPI 交叉比對）、登記工廠名錄、美國 H.15 殖利率與 EIA 原油、美國普查局 HS4 貿易、重大訊息 OpenAPI 的官方 response shape。此測試會連線至上游服務，可能受 rate limit、暫時 outage 或上游資料變動影響；`test-upstream` workflow job 會在每次 PR 自動執行。本機執行方式：

```bash
RUN_UPSTREAM_CONTRACT_TESTS=1 pytest tests/upstream/ -m upstream_contract -q
```

`mopsov.twse.com.tw` 的 robots.txt 禁止自動擷取，CI 不連線：它的 contract 測試在 `tests/mopsov_local/`，讀它的 12 個 poc view 也不進 `test-live-sql`。解析邏輯由 `tests/source/` 的離線測試（虛構資料）檢查。只有研究上需要時才手動執行（約 10 次請求）：

```bash
RUN_MOPSOV_LIVE_TESTS=1 pytest tests/mopsov_local -q
```

規則見 [`verify_questions/README.md` §8.4](verify_questions/README.md#84-mopsov-只按需爬取)。

大範圍抓取前先把頁面下載到本機（不加 `--download` 只顯示頁數與時間）：

```bash
python tools/mopsov_prefetch.py revenue --from 2022-11 --to 2024-12
```

### 需要金鑰的即時測試

`us-trade`、`comtrade`、`openfun`、`sec`、`finnhub` 五組要用 repository secret（`CENSUS_API_KEY`、`COMTRADE_API_KEY`、`OPENFUN_TOKEN`、`SEC_USER_AGENT`、`FINNHUB_API_KEY`）。

- **這個 repo 自己的 PR 一定要驗**：缺少 secret 時，該組的 `test-live-sql` 與 `test-upstream` 直接失敗（workflow 設 `REQUIRE_LIVE_KEYS=1`），不會略過。
- **fork 的 PR 與 Dependabot** 拿不到 secret，標 `NOT VERIFIED` 並略過；本機沒有金鑰也一樣。
- **看有沒有真的驗過**：`<來源> live data verified` 是綠色才算，Skipped 就是沒驗。

### UN Comtrade 的即時測試

CI 用 repo secret `COMTRADE_API_KEY` 向聯合國查很小的範圍，只傳給 `comtrade` 群組：

- **請求數**：每次 CI 8 次（contract 5 次：2022 年的台灣、美國、墨西哥；live view 3 次：2022 年的台灣）。額度每天 500 次，和本機下載共用。上游出錯會重試，兩個 job 最多 7 次和 5 次，超過就失敗。
- **不外流**：條款不允許散布資料，而 CI log 是公開的。輸出只有筆數、檢查名稱、程式行號與 HTTP 狀態碼，不含數值或回應內容；下載的資料留在該 job 的暫存目錄，不要上傳成 artifact 或存進 cache。
- **沒驗證看得出來**：fork 的 PR 沒有金鑰，或上游回 HTTP 403 說每日額度用完時，標示 `NOT VERIFIED` 並略過，`comtrade live data verified` 也會是 Skipped。金鑰無效、上游錯誤、資料不符都會失敗。

本機有金鑰時可以直接跑 contract：

```bash
UPSTREAM_GROUP=comtrade RUN_UPSTREAM_CONTRACT_TESTS=1 pytest tests/upstream/ -m upstream_contract -q
```

### SEC EDGAR 的即時測試需要聯絡資訊

SEC 要求程式在 User-Agent 附聯絡方式。CI 從 repository secret `SEC_USER_AGENT` 讀取，只傳給 `sec`、`sec-annual` 與 `sec-listed` 組；來自 fork 的 PR 沒有這個值，這些 contract 與 live view 測試會略過並標示 `NOT VERIFIED`，不算驗證通過。四個 job 平常合計約 18 次請求；`SEC_MAX_REQUESTS` 強制上限分別是 7、4、2、9 次（含重試），合計不超過 22 次，超過就失敗，每個 job 最後會印出實際次數。CI 只讀 NVDA 與 Apple 的少量文件，準確度在本機抽樣檢查。本機設定後（環境變數或 `envs/.env`）用 8 次請求：

```bash
UPSTREAM_GROUP=sec RUN_UPSTREAM_CONTRACT_TESTS=1 pytest tests/upstream/ -m upstream_contract -q
```

### Finnhub 的即時測試

CI 從 repository secret `FINNHUB_API_KEY` 讀取金鑰，只傳給 `finnhub` 組，每次 CI 共 3 次請求。條款不允許散布資料，而 CI log 是公開的，所以輸出只有檢查名稱、程式行號與 HTTP 狀態碼，不含新聞內容。fork 的 PR 沒有金鑰，標示 `NOT VERIFIED` 並略過，`finnhub live data verified` 也會是 Skipped；金鑰無效、上游錯誤、格式改變都會失敗。

```bash
UPSTREAM_GROUP=finnhub RUN_UPSTREAM_CONTRACT_TESTS=1 pytest tests/upstream/ -m upstream_contract -q
```

### 期交所資料的 contract 測試

| CI 分組 | 來源 | 遇到 Cloudflare 驗證頁 |
|---|---|---|
| `taifex`（upstream、live-sql） | 服務實際使用的 OpenAPI 與 FinMind | skip，標 `NOT VERIFIED` |
| `taifex-download`（upstream） | 預設關閉的 `www.taifex.com.tw` CSV 下載；2026-12-25 起對程式回驗證頁 | skip，標 `NOT VERIFIED` |

`factory` 另有一條規則：`serv.gcis.nat.gov.tw` 從 2026-12-30 起有時拒絕 GitHub 的機器，回 Cloudflare 的封鎖頁（403、`server: cloudflare`、標題含 Cloudflare、`cf-error-details`）。這一頁也標 `NOT VERIFIED`；真的讀到資料時 `factory live data verified` 才會是綠色。Skipped 時請在本機執行 `factory` 群組。這個來源的其他錯誤仍是失敗。

- 只有同時符合 403、`cf-mitigated: challenge` 標頭與標題 "Just a moment..." 才算驗證頁。其他 403、5xx、逾時、欄位改變、0 列、API 自己出錯都是失敗。
- **綠燈不等於驗過**：看 `taifex live data verified`（Skipped 就是沒驗）。兩組 `taifex` 都真的連到資料並通過才會是綠色。`taifex-download` 不計入，因為服務不依賴它。被擋的測試另列在 job summary 與 warning annotation。
- 判斷規則在 `app/errors.py` 的 `is_cloudflare_challenge` 與 `tests/upstream_block.py`，由 `tests/source/test_upstream_block.py` 離線檢查。來源選擇、拒收、保存、冷卻與額度由 `tests/source/test_taifex_free_sources.py`（虛構資料）檢查。
- 不繞過封鎖：不偽裝 user agent 或標頭、不用代理、不解驗證、不靠重跑換主機；遇到驗證頁後 6 小時內不再對該網站發請求。

```bash
UPSTREAM_GROUP=taifex RUN_UPSTREAM_CONTRACT_TESTS=1 pytest tests/upstream/ -m upstream_contract -q
```

Live contract 應驗證 HTTP status、JSON／CSV／HTML 類型、頂層結構、至少一筆資料及 endpoint 必要欄位；錯誤訊息應包含 URL、dataset／參數、缺少欄位與實際 schema，且不可把 outage、空交易日或 rate limit 誤判為 spec change。

### 美國普查局 HS4 貿易的即時測試

- CI 用 repo secret `CENSUS_API_KEY`，只傳給 `us-trade` 分組（`test-live-sql` 與 `test-upstream`）。
- **沒有金鑰**（fork 的 PR）：skip，標 `NOT VERIFIED`，`us-trade live data verified` 不會是綠色。
- **有金鑰**：金鑰無效、上游錯誤、逾時或資料不符都是失敗，不略過。
- 請求數：contract 讀去年一整年，4 次；live-sql 用空的資料夾，只讀近期年份（`US_TRADE_LOAD_FROM_YEAR`），5 次，每年約 1 到 5 月跨兩個年度時 9 到 10 次。逾時與 5xx 每個請求最多重試 2 次。
- log 公開：金鑰只在送出請求時使用，錯誤訊息、httpx log 與 pytest 輸出都不含金鑰（`tests/source/test_upstream_block.py`、`test_us_trade_source.py` 檢查）。

## SQL 測試

新增或修改 `db/poc/*.sql` 前，先閱讀 [`db/poc/README.md`](db/poc/README.md) 的規則；完成後同步更新對應 view 說明。SQL 測試位於 `tests/sql/`，workflow 的 `test-sql` job 會執行整個資料夾：

1. **View 可建立性**（`test_sql_view_creation.py`）：在 pgserver mock database 建立每個 view，確認 SQL 語法與依賴物件。
2. **Table 級 lineage**（`test_sql_table_lineage_consistency.py`）：比對 `pg_tool.get_dependent_views` 的 catalog 結果與 `tools/render_lineagex.py` 的靜態分析結果。
3. **欄位級 lineage**（`test_sql_column_lineage_coverage.py`）：檢查有上游 view 的欄位是否在 LineageX output 中有上游欄位來源。若失敗，調整 SQL 或清楚說明常數／計算欄位等限制，不要壓制錯誤。

可在本機執行全部 SQL 檢查：`pytest tests/sql/ -v`。`tests/live_sql/test_sql_select_one_row.py` 則逐一對 `poc.*` view 執行 `SELECT ... LIMIT 1`，驗證 HTTP 呼叫鏈能取得真實資料；此測試需要 pgsql-http、`host.docker.internal` 指向本機，以及可啟動的 `app/main.py`。workflow 的 `test-live-sql` job 會執行它。

`test-live-sql` 與 `test-upstream` 在 CI 依資料來源分成多個獨立 job（`test-live-sql (valuation)`、`test-upstream (taifex)` …），規則在 `tests/ci_groups.py`：某個來源逾時只會讓自己那個 job 失敗，rerun 也只需重跑那一個 job。本機要只跑某一組：`LIVE_SQL_GROUP=valuation RUN_POC_VIEW_SELECT_TESTS=1 pytest tests/live_sql/`、`UPSTREAM_GROUP=taifex RUN_UPSTREAM_CONTRACT_TESTS=1 pytest tests/upstream/ -m upstream_contract`（不設環境變數就是全部）。新增 view 或上游 contract 測試時，若檔名／函式名對不到任何規則，`tests/pipeline/test_ci_groups.py` 會失敗，請在 `tests/ci_groups.py` 加規則；新增分組時同步更新 workflow 的 matrix。

CI 的 `test-ci-coverage` job（`python tools/ci_coverage.py`）自我檢核這個拆分，任一項不符就失敗並說明要補什麼：
1. **連線測試都有登記**：用 `RUN_*` 環境變數開啟的測試模組（連真實上游的慣例）必須屬於 `tools/ci_coverage.py` 的 `SUITES`，新的連線測試套件不會跑在檢核之外。
2. **拆分後覆蓋不變**：每個套件整包收集一次、每組各收集一次，每個測試剛好落在一組；matrix 必須和 `tests/ci_groups.py` 一致。
3. **分組不會長回一個大 job**：任一組超過 `LIVE_SQL_MAX_PER_GROUP`（20）或 `UPSTREAM_MAX_PER_GROUP`（8）就要拆組。
4. **不會新增沒測試的資料源（棘輪）**：live-sql 看 `db/poc` 的 view；upstream 看 `app/`（含子資料夾）程式裡寫到的每個 `http(s)://` 網址（常數、函式內、f-string，以 host＋path 為單位）和 `DATA_LIBRARIES` 列的資料套件（目前 yfinance）。網址被 contract 測試寫到、import 常數，或經由同模組的函式用到，就算有測試。`tests/ci_coverage_baseline.json` 記下目前沒測試的項目；出現清單外的新項目就失敗，不看比例。清單裡的項目補上測試後，執行 `python tools/ci_coverage.py --update-baseline` 把它移出清單，之後就不能再退回。結果寫進 job summary。

```bash
RUN_POC_VIEW_SELECT_TESTS=1 pytest -m poc_view_select tests/live_sql/ -v
```

新增或修改 SQL 後，需回報三項靜態／mock SQL 檢查的結果與具體 view／欄位；若 SQL 規則有通用變更，請同步更新 `db/poc/README.md`。

## 其他測試模組

- `tests/db_demo/test_db_demo_review_fixes.py`：db-demo 認證、DAG metadata、OpenAPI 重試、row-count snapshot 與 job subprocess 輸出。
- `tests/pipeline/test_pipeline_setup.py`：Pipeline 初始化錯誤傳遞與略過資料庫初始化。
- `tests/pg_tool/test_pg_tool_view_columns.py`：table/view 欄位順序、schema 參數及不存在物件。
- `tests/pg_tool/test_pg_tool_view_dependencies.py`：view 相依關係、遞迴層級、materialized view 與無關物件隔離。

# Data Pipeline 建置與串接測試

從零建立 Postgres 與 `poc`、`pop`、`hidden` schema，以及 API、MCP、排程、監測頁的步驟 (1)–(11)，見 [`SETUP.md`](SETUP.md)。

# TWStock Query · 台灣上市櫃公司查詢平台

> **Version: v0.0.27**

整合免費公開資料源（TWSE OpenAPI、TPEx OpenAPI、FinMind v4、經濟部商工 API），
提供任一上市/上櫃公司的基本資料、主要營業項目、EPS、營收、淨利、股利、營業利潤率、營收成長率、總經理等資訊。

支援 `as_of` 任一日期回推 TTM（trailing twelve months）/ 年化值。

## FinMind TaiwanStockNews endpoint

`GET /api/company/{stock_id}/news/finmind?as_of=YYYY-MM-DD` 查詢指定股票在指定日期的 FinMind 台股新聞。

- 上游：`https://api.finmindtrade.com/api/v4/data`，參數為 `dataset=TaiwanStockNews`、`data_id` 與單日 `start_date`；此 dataset 不接受 `end_date`。
- `as_of` 預設為今天，資料源下限標示為 `2019-01-01`。這是事件／文字資料，不做數值 interpolation；只查詢指定日期，無新聞時回傳 HTTP 404。
- `items` 保留官方 `date`、`stock_id`、`title`、`source`、`link` 欄位，`data_date` 標示實際查詢日期。
- FinMind 免費方案卡片記載每小時 600 次；服務對每個股票／日期快取 6 小時。可設定 `FINMIND_TOKEN` 使用 ******

```bash
curl 'http://127.0.0.1:5003/api/company/2330/news/finmind?as_of=2024-01-07'
```

## 欄位來源對照

| 欄位 | 來源 |
| --- | --- |
| 公司統編 | TWSE/TPEx 基本資料 |
| 公司名稱 | TWSE/TPEx 基本資料 |
| 公司資本額 | TWSE/TPEx 基本資料（實收資本額） |
| 股票代號 | TWSE/TPEx 基本資料 |
| 產業別 | TWSE/TPEx 產業別代碼解碼（半導體業、金融保險業…） |
| 主要營業項目 | 經濟部商工 API`公司登記基本資料`中的「所營事業（Cmp_Business）」。區分為公司自行描述之「敘述條目」（最具識別度，例如台積電「依客戶之訂單製造與銷售積體電路以及其他晶圓半導體裝置」），與「行業分類」（中華民國行業標準分類代碼） |
| EPS | FinMind `TaiwanStockFinancialStatements` `type=EPS`，TTM = 最近 4 季加總 |
| 營收 | FinMind `TaiwanStockMonthRevenue`，最近 12 個月加總（TTM） |
| 淨利 | FinMind FinancialStatements `IncomeAfterTaxes`，TTM |
| 股利股息 | FinMind `TaiwanStockDividend`，取「除息日 ≤ as_of」最後一次 |
| 營業利潤率 | OperatingIncome / Revenue（皆 TTM） |
| 營收成長率 | 月營收 YoY；TTM YoY（最近 12 月 vs 前 12 月） |
| 總經理 | TWSE/TPEx 基本資料 |
| 產業價值鏈定位 | 櫃買中心 產業價值鏈資訊平台（上/中/下游、子鏈分類、上下游公司） |
| 主要產品比重 | 公開資訊觀測站（MOPS）`ajax_t05st08_all` |

## 安裝與啟動

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 5000
```

開啟 http://localhost:5000

## API

- `GET /api/health` 健康檢查
- `GET /api/search?q=2330&limit=20` 模糊搜尋公司
- `GET /api/company/{stock_id}?as_of=YYYY-MM-DD` 查詢公司資訊（聚合 endpoint）
  - `as_of` 可省略，預設今天
  - 若是過去日期，所有 TTM/月營收/股利會用該日「已公告」的最後資料
  - 回應內含 `value_chain.memberships`（公司在哪些產業鏈、上中下游、子分類）與 `value_chain.neighbors_by_chain`（同鏈上下游鄰居公司）
- `GET /api/company/{stock_id}/basic` 公司基本資料
- `GET /api/company/{stock_id}/business-items` 主要營業項目
- `GET /api/company/{stock_id}/financials?as_of=YYYY-MM-DD` 財務指標（EPS、淨利、營業利潤率）
- `GET /api/company/{stock_id}/quarterly-financials?as_of=YYYY-MM-DD` 季度財務分析（MOPS t163sb06 + t163sb04）；最早 `as_of=2013-03-31`
- `GET /api/company/{stock_id}/revenue?as_of=YYYY-MM-DD` 月營收與 TTM / YoY（FinMind）
- `GET /api/company/{stock_id}/revenue/twse?as_of=YYYY-MM-DD` 月營收與 YoY（TWSE/TPEx OpenAPI t187ap05；TTM 欄位始終為 null）
- `GET /api/company/{stock_id}/dividend?as_of=YYYY-MM-DD` 股利（FinMind）
- `GET /api/company/{stock_id}/dividend/yfinance?as_of=YYYY-MM-DD` 股利（yfinance）
- `GET /api/company/{stock_id}/value-chain` 公司在產業鏈的定位與鄰居
- `GET /api/company/{stock_id}/foreign-ownership?as_of=YYYY-MM-DD` 外資及陸資持股（TWSE MI_QFIIS）；若基準日無交易，回溯至最近資料日並以 `data_date` / `row.trade_date` 標示
- `GET /api/company-valuation?stock_id=XXXX&date=YYYY-MM-DD` 單一上市公司估值（TWSE BWIBBU_d：本益比、殖利率、股價淨值比與反推 EPS / BVPS / DPS）；若查詢日無交易，回溯至最近交易日（最多 14 天）並以 `data_date` 標示
- `GET /api/market-valuation-summary?date=YYYY-MM-DD` 全市場市值加權本益比 / 殖利率 / 股價淨值比（TWSE BWIBBU_d）；回溯規則同上
- `GET /api/company/{stock_id}/sbl-history?as_of=YYYY-MM-DD` 借券歷史還券明細（TWSE SBL t13sa870）；以完成還券日期為基準，回溯至最近有事件的 `data_date`
- `GET /api/company/{stock_id}/product-revenue?as_of=YYYY-MM-DD` 主要產品比重（MOPS）
- `GET /api/company/{stock_id}/material-information?as_of=YYYY-MM-DD` 個股當日重大訊息全文，含發言時間、符合條款、事實發生日（MOPS t05st02）；最早 `1992-12-29`，不補值、不回溯：當日沒有公告回 404，上游失敗回 502
- `GET /api/market-material-information?date=YYYY-MM-DD` 全市場單日重大訊息；當日沒有公告回 200 與空陣列（`found=false`），上游失敗回 502
- `GET /api/market-material-information/openfun?date=YYYY-MM-DD`、`GET /api/company/{stock_id}/material-information/openfun?as_of=YYYY-MM-DD` 歐噴（OpenFun）公告歷史庫的重大訊息全文，2013-01-01 起；需要 `OPENFUN_TOKEN`，沒有 Token 或上游失敗回 503。**不含 2025 年底以前下市、下櫃的公司，也不含公司上市櫃前的公告**；漏抓的時段看 `coverage_status`／`coverage_gaps`，沒有全文看 `has_detail`
- `GET /api/company/{stock_id}/registration?as_of=YYYY-MM-DD`、`GET /api/company/{stock_id}/registration/versions` 上市櫃公司的公司登記（歐噴 OpenFun，原始來源經濟部）：名稱、登記現況、資本總額、實收資本額、地址、所營事業代碼、董監事席次（不含姓名）。前者回傳 `as_of` 當天看得到的版本（最早 2013-02-01），後者回傳全部版本。需要 `OPENFUN_TOKEN`，沒有 Token 或上游失敗回 503；已下市公司回 404；存託憑證與多數外國公司（-KY）沒有登記，少數設有台灣分公司的只有名稱、現況與日期
- `GET /api/company/{stock_id}/factories?as_of=YYYY-MM-DD` 個股在台灣的登記工廠（經濟部登記工廠名錄）：登記編號、名稱、地址、狀態、產業類別、主要產品、核准日期。使用取得日 `available_date <= as_of` 的最新快照；沒有工廠回 200、`found=false`，早於第一份快照回 404，下載失敗回 503
- `GET /api/factory-registry/snapshots` 已保存的名錄快照（呼叫時檢查上游，每天最多一次）；`GET /api/factory-registry/listed-factories?available_date=YYYY-MM-DD` 一份快照的全部上市櫃公司與工廠
- `GET /api/us-macro/series/{series_id}?as_of=YYYY-MM-DD&start=&end=` 美國 2／10／30 年期公債殖利率（`US2Y`、`US10Y`、`US30Y`，年利率 %）與 WTI 原油現貨價（`WTI`，美元／桶，可為負值）。`as_of` 是台北日期，回傳當天已公布的最新值，以 `data_date`（美國日期）與 `available_date`（台灣可得日）標示；給 `start`／`end` 另回區間明細。沒有值的日子不回列、不補 0；早於最早可得日回 400，上游失敗回 503
- `GET /api/us-macro/changes` 已保存的異動清單（呼叫時檢查上游，每天最多一次）；`GET /api/us-macro/changes/{series_id}?obtained_date=YYYY-MM-DD` 某一天取得的新增與修訂
- `GET /api/us-trade/hs4/{hs4}?flow=imports&as_of=YYYY-MM-DD&start=&end=` 美國 HS4 品項每月進口（自台灣）／出口（對台灣）金額、全部國家合計與台灣占比（美國普查局），例如 `8542` 積體電路、`8471` 電腦與伺服器。回傳 `as_of` 當天已公布的最新月份，附資料月份、`available_date`（官方公布日）與 `is_revised_history`；最早 `as_of=2010-03-11`；需要 `CENSUS_API_KEY`
- `GET /api/us-trade/changes` 已保存的異動清單（呼叫時檢查上游，每天一次）；`GET /api/us-trade/changes/{flow}?data_month=YYYY-MM-01&obtained_date=YYYY-MM-DD` 一個月在一個取得日的新值與修正
- `GET /api/comtrade/trade?reporter=USA&partner=TWN&commodity=8542&flow=M&frequency=M&as_of=YYYY-MM-DD&start=&end=` UN Comtrade 雙邊貿易金額（美元）。回傳 `as_of` 當天已釋出的版本，每一期都有一列，附 `available_date` 與 `status`（有申報、沒有紀錄、當時的 HS 沒有這個代碼、缺報）；沒有收錄的組合回 400，當天沒有任何資料回 404，本機還沒下載回 503。**Source: UN Comtrade，不得對外散布**
- `GET /api/comtrade/changes` 本機已保存的異動清單；`GET /api/comtrade/changes/{frequency}/{period}?obtained_date=YYYY-MM-DD` 一個期間在某一天取得的新值與修訂。兩者都不會呼叫聯合國
- `GET /api/sec/companies/{company}/financials?as_of=YYYY-MM-DD&metric=&period_type=&start=` 美國上市公司財報主要科目（SEC EDGAR XBRL）：每個科目與期間在 `as_of`（台北日期）已公開的最新版本，附實際採用的 XBRL 科目、申報編號、可得時間、前一版的值與是否推算。`company` 是代號或 CIK，任何美國申報公司都可查；第一次查詢會下載該公司（約 2–5 次 SEC 請求）
- `GET /api/sec/companies/{company}/filings?as_of=YYYY-MM-DD&form=&item=&limit=` 申報清單（10-K、10-Q、8-K、20-F、6-K 等），8-K 附 Item 代碼
- `GET /api/sec/updates` 本機已下載的更新清單；`GET /api/sec/updates/{cik}/profile|filings|financials?obtained_date=YYYY-MM-DD` 一家公司在某一天取得的新內容。都不會呼叫 SEC
- `GET /api/sec/companies/{company}/business?as_of=YYYY-MM-DD&accession_number=` 美國公司最新一份 10-K 的 Item 1 業務說明全文，附可得時間、起訖標題與 `status`；沒切出來時說明原因，不回看似正常的空值。之後的修正申報（10-K/A）列在 `amendments`，不取代原本的版本。第一次查詢最多下載 3 份文件
- `GET /api/sec/companies/{company}/subsidiaries?as_of=YYYY-MM-DD&country=Taiwan&accession_number=` 同一份 10-K 的 Exhibit 21 子公司名單與註冊地。`status` 分得出「有名單但沒有」「沒有附名單」「讀不出來」；**名單沒有列出不代表不存在**
- `GET /api/sec/annual-updates` 本機已讀出的年報清單；`GET /api/sec/annual-updates/{cik}/business|subsidiaries?obtained_date=YYYY-MM-DD` 一家公司在某一天讀出的內容。都不會呼叫 SEC
- `GET /api/us-news/finnhub/companies/{symbol}?as_of=YYYY-MM-DD&mention=` 美股個股新聞（Finnhub）：`as_of` 當天（台灣時間）可得的新聞，附修正時區後的發布時間、公司名稱是否出現在標題或摘要、當天是否被上游截斷。`mention` 可填 `headline` 或 `any`。只讀本機已下載的資料；還沒下載回 503，沒有新聞或不在公司清單回 404。**限個人使用，不得散布資料或衍生結果**
- `GET /api/us-news/finnhub/updates` 本機已下載的更新清單；`GET /api/us-news/finnhub/updates/{symbol}?news_month=YYYY-MM-01&obtained_date=YYYY-MM-DD` 一家公司一個月在某一天取得的新聞。都不會呼叫 Finnhub
- `GET /api/us-stock/companies/{symbol}/prices?as_of=YYYY-MM-DD&days=` 美股日線：開高低收、成交量、股利、分割，附當天**實際成交價**、以 `as_of` 為基準的分割調整價與含息還原價。217 家公司與 14 檔 ETF，最早 1962-01-02。只讀本機已下載的資料；還沒下載回 503。**限自己的研究，不得散布**
- `GET /api/us-stock/companies/{symbol}/valuation?as_of=YYYY-MM-DD` 美股每日市值、本益比（近四季）、股價淨值比、股價營收比，只用當時已公開的 SEC 財報；算不出來是 `null` 並附原因。ETF 沒有估值（404）
- `GET /api/us-stock/updates` 本機已下載的更新清單；`GET /api/us-stock/updates/{symbol}/prices|valuation?obtained_date=YYYY-MM-DD` 一個代號在某一天取得的內容。都不會呼叫 Yahoo
- `GET /api/us-history/securities/{symbol}/prices?as_of=YYYY-MM-DD&days=` 美股日線，**含已下市的公司**（2018-01-02 到 2026-01-28）。`symbol` 是 `as_of` 當天的代號，也可以給 `security_id`。只讀本機已建立的資料
- `GET /api/us-history/sp500?as_of=YYYY-MM-DD` 某一天的 S&P 500 成分股（1996 年起）與當時的股價
- `GET /api/us-history/updates` 本機已建立的更新清單；`GET /api/us-history/updates/{security_id}/prices?obtained_date=YYYY-MM-DD`、`GET /api/us-history/sp500/updates/{obtained_date}` 一次更新的內容。都不會呼叫上游
- `GET /api/us-listed/checks/{obtained_date}` 美股全上市證券清單（SEC 代號檔）：即時讀一次 SEC，**只接受今天**（台北），其他日期回 503。過去的清單查 Postgres 的 `pop.us_listed_security`
- `GET /api/market-derivatives-summary?date=YYYY-MM-DD` 臺股期貨（TX）近月行情與全市場未平倉、臺指選擇權（TXO）買賣權成交量／未平倉與 Put/Call 比（TAIFEX 公布值＋本服務由逐履約價行情計算的 `pcr_volume`／`pcr_oi`）、三大法人期貨／選擇權未平倉（TAIFEX）；最早 `date=1998-07-21`，非交易日回溯最多 14 天並以 `data_date` 標示
- `GET /api/taiwan-vix-estimate?date=YYYY-MM-DD` 臺指 VIX **試算值，非期交所官方 TAIWAN VIX**：Cboe VIX 公式、TXO 近月與次近月每日結算價，附兩個月份、剩餘天數、履約價數、遠期價格來源；算不出來時 `vix_estimate=null` 並附原因；最早 `date=2001-12-24`；`available_date` 是交易日的次一日曆日，查今天只回前一交易日
- `GET /api/ohlcv?stk_code=XXXX&from=YYYY-MM-DD&to=YYYY-MM-DD` 日 K OHLCV 行情（上市 + 上櫃整合，智能切換）：≤ 7 天範圍逐日拉全市場 payload（MI_INDEX / dailyQuotes）+ 磁碟 cache；> 7 天逐月拉單股整月 payload（STOCK_DAY / tradingStock）。TPEx 上游「張 / 仟元」已對齊到「股 / 元」。
- `GET /api/chains` 列出全部 47 條產業鏈（IC 代碼 + 名稱）
- `GET /api/chain/{ic_code}` 取得單一產業鏈完整結構（上/中/下游/子鏈 → 公司清單）

Swagger UI: http://localhost:5000/docs

## 資料來源限制

- **TWSE/TPEx OpenAPI**：免費公開，每日刷新一次基本資料（資本額、總經理可能落後 1 天）
- **FinMind v4**：免費 300 req/hr，無需 token；本服務內建 1 小時 TTL 快取
- **yfinance** (Python Library、Yahoo Finance 非官方 wrapper)：免費、無需 token，請求限制遠寬於 FinMind（經驗值每小時可達數千次）。台股財報細目不如 FinMind 詳盡，偶有 NaN、標籤對應可能不精準；本服務 1 小時 TTL 快取
- **經濟部商工 API**：全國公司登記資料集（`236EE382-...025E7C`），含「所營事業 Cmp_Business」欄位。本服務依「營利事業統一編號 Business_Accounting_NO」查詢，內建 24 小時快取。商工 API 資料集每日更新，公司所營事業變動頻率低（通常最多一年一次）；同一公司可能同時存在「行業分類」與「敘述條目」，後者最具識別度。
- 季財報：依公開資訊觀測站申報日為準（一般 Q1 5 月、Q2 8 月、Q3 11 月、Q4 隔年 3 月）
- 月營收：每月 10 日前公告上月數據
- **櫃買中心 產業價值鏈資訊平台**（`ic.tpex.org.tw`）：47 條產業鏈，server-rendered HTML，無 API。本服務首次查詢時 lazy 背景全量收集（47 頁併發，semaphore=6，~8 秒），落盤至 `data/icchain.json`，TTL 7 天。公司比對採純 `stk_code` 反查（嚴謹，不做模糊比對），約 1853 家上市櫃公司有產業鏈定位資料。
- **公開資訊觀測站（MOPS）主要產品比重**：`ajax_t05st08_all` 月度申報資料，依 `as_of` 自動回溯最近一份有效申報期。
- **公開資訊觀測站（MOPS）季度財務分析**：卡片原記載的 `ajax_t05st21` 已提示改用 IFRS 報表；本 API 使用官方 `ajax_t163sb06` 營益分析彙總表與 `ajax_t163sb04` 綜合損益表，按市場／民國年／季度抓全市場 HTML 後過濾個股。實測 2330 最早資料日為 `2013-03-31`；`as_of` 會選不晚於基準日的最近完整季度並以 `data_date` 標示實際日期。
- **TWSE 外資及陸資投資持股統計（MI_QFIIS）**：官方免費、免 API key 的 Big5 CSV；以單一日期下載全市場資料後過濾股票代號。實測最早可得日期為 `2004-02-11`；`as_of` 不得早於此日。整日 payload 快取於 `/tmp/foreign_ownership_cache`；週末與休市日會逐日往前回溯，並以 `data_date` / `row.trade_date` 標示實際資料日。
- **TWSE 個股本益比、殖利率及股價淨值比（BWIBBU_d）**：官方免費、免 API key 的 JSON，每個交易日一份全上市 payload，資料起始日 `2005-09-02`，快取於 `/tmp/valuation_cache/twse/`。`/api/company-valuation` 與 `/api/market-valuation-summary` 共用這份 payload。查詢日為週末、休市日或當日尚未收盤時，會逐日往前回溯最多 14 天，`date` 保留查詢日，`data_date` 標示實際交易日。回溯範圍內都沒資料時回 404；上游失敗時立即停止回溯並回 502，因為 DB 的 `http_cache` 會快取 4xx 但不快取 5xx，下次 cron 才會重試。當日尚未收盤的空 payload 不寫入快取。
- **TWSE 借券歷史還券明細（SBL t13sa870）**：官方免費、免 API key 的 JSON；以 `startDate`／`endDate` 指定完成還券日期區間，再帶 `stockNo` 查詢單一股票。服務以 31 日視窗快取並向前回溯，實測 2330 最早可得完成還券資料為 `2005-01-28`（更早的 `2005-01-13` 是借券成交日期，不是本 endpoint 的 as_of 日期），並以 `data_date` 標示實際事件日期。

- **臺灣期貨交易所（TAIFEX）每日行情、Put/Call 比、三大法人**：都免費、免 API key。每張表依序找下列來源，實際用到哪一個寫在回應的 `sources`（`app/taifex_source.py`）：
  1. **期交所 OpenAPI**（`https://openapi.taifex.com.tw/v1/`，`taifex_openapi`）：官方，但只有最新一日（Put/Call 比約 19 個交易日），沒有日期參數。內容的日期、欄位、完整性不符就拒收；收下的永久保存於 `~/.local/share/twstock_api/taifex`（`TAIFEX_STORE_DIR` 可改），**請納入備份**，過了當天就無法重新下載。
  2. **FinMind**（`finmind`）：其他日期。期貨自 `1998-07-21`、選擇權自 `2001-12-24`、三大法人自 `2018-06-05`。免 token 每小時 300 次，和其他 FinMind 資料共用，這裡最多用 120 次；額度用完回 503，不存成空資料。原始資料不得對外再散布（[資料授權](https://finmind.github.io/Disclaimer/)）。
  3. **期交所網站 CSV 下載**（`taifex_download`）：2026-12-25 起對程式回 Cloudflare 驗證頁，預設關閉，`TAIFEX_DOWNLOAD=1` 開啟；遇到驗證頁後 6 小時內所有資料表都不再發請求。
  - **Put/Call 比**：`put_volume`～`put_call_oi_ratio_pct` 只放期交所公布值，超過 OpenAPI 範圍的舊日期為 null；`quotes_*`、`pcr_*` 是本服務由逐履約價行情計算。
  - **比對**（2026-12-26）：FinMind 與先前從期交所下載的全部資料相比，1998 年起 7,052 個交易日完全一致，期貨 122,180 個值、三大法人 725 天 63,075 個值、選擇權 304 天（含 64 個結算日）2,736 個值都沒有差異。
  - 三大法人從 2018-06-05 起（FinMind 的第一天，到 2026-12-24 共 2,085 個交易日沒有缺漏），固定不移動；更早沒有免費來源，`institutional_status=outside_window`。
- **登記工廠名錄**（2026-12-25 實測）：經濟部產業發展署，[data.gov.tw/dataset/6569](https://data.gov.tw/dataset/6569)，政府資料開放授權條款第 1 版，免費、免 API key。`serv.gcis.nat.gov.tw` 的 ZIP（約 6 MB），內含一份 UTF-8 CSV，全國 101,674 間工廠；以統一編號對到上市櫃 1,180 家、2,873 間。
  - **只有現況**：上游直接覆蓋舊檔，沒有歷史。服務把每個新版本存成快照，`available_date` 是取得日；每天最多下載一次，內容相同不重複存。早於第一份快照的日期沒有資料，不回填。核准日期不是市場得知的時間。
  - **涵蓋範圍**：只列現存工廠，歇業或註銷的會從下一版消失。不含海外工廠；子公司、分公司以自己的統編登記，不算在母公司。沒有產能或產值；主要產品是分類名稱。TDR 的統編都是 `00000000`，無法比對，回 `reason=no_tax_id`。
  - **個人資料**：工廠負責人姓名在解析時就捨棄，不進 API、資料庫或快照；原始 ZIP 不寫入磁碟。
  - **固定網址**：資料集頁面的下載清單在 `www.ida.gov.tw`，該網站封鎖程式連線，所以不讀清單，直接用 ZIP 網址。網址若更換，下載會失敗（503），要到資料集頁面查新網址並更新 `app/factory_registry_source.py` 的 `ZIP_URL`。遇到封鎖就停下回報，不改標頭、不繞過。
- **美國公債殖利率與 WTI 原油**（2026-12-26 實測）：官方來源、免費、免 API key，每次下載整份歷史檔，每天最多一次。

  | 序列 | 來源與代碼 | 對應的 FRED 代碼 | 最早資料日 |
  | --- | --- | --- | --- |
  | `US2Y` | 聯準會理事會 [H.15](https://www.federalreserve.gov/releases/h15/) `RIFLGFCY02_N.B` | DGS2 | `1976-06-01` |
  | `US10Y` | H.15 `RIFLGFCY10_N.B` | DGS10 | `1962-01-02` |
  | `US30Y` | H.15 `RIFLGFCY30_N.B` | DGS30 | `1977-02-15` |
  | `WTI` | 美國能源資訊署（EIA）[現貨價](https://www.eia.gov/dnav/pet/pet_pri_spt_s1_d.htm) `RWTC` | DCOILWTICO | `1986-01-02` |

  - **不使用 FRED**：[FRED 服務條款](https://fred.stlouisfed.org/legal/)禁止以 API 儲存、快取內容或放進資料庫（沒有個人用途例外）。H.15 與 EIA 的資料原則上屬公有領域，引用時註明出處：Board of Governors of the Federal Reserve System (H.15)、U.S. Energy Information Administration。
  - **可得日**：上游只有現值，沒有歷史版本。第一次取得的值依發布時程推算：H.15 是下一個有值日的隔天（美東 16:15 公布，台灣已是隔天）；EIA 是資料日兩天後起第一個週三再加 3 天。沒有時程佐證的年代（H.15 1997-10-15 以前、EIA 2005-11-09 以前）標為 `assumed`。
  - **修訂**：上線後值有變動，就存成新版本，可得日是取得日，舊版本不改。上線前的修訂看不到，回填的值不一定是當年公布的值。
  - **推估值**：30 年期公債在 2002-02-19 至 2006-02-08 停止公布，H.15 這段仍有值，標 `is_estimated=true`。
  - **上游缺日**：WTI 有部分交易日沒有值，主要在 1994–2006 與 2011 年（EIA 兩個發布頁一致），最長 1999-09-01 至 09-15，不補值。
  - **保存位置**：`~/.local/share/twstock_api/us_macro`（可用 `US_MACRO_DIR` 改）。舊版本無法重新下載，不要當快取清掉。
- **美國 HS4 進出口**（2026-12-26 實測）：美國普查局 [International Trade API](https://www.census.gov/data/developers/data-sets/international-trade.html)，免費，**需要金鑰**（[申請](https://api.census.gov/data/key_signup.html)）。

  > This product uses the Census Bureau Data API but is not endorsed or certified by the Census Bureau.

  - **條款**：[服務條款](https://www.census.gov/data/developers/about/terms-of-service.html)（2026-12-26 閱讀）沒有禁止儲存；要求顯示上面這句聲明、不得用資料辨識個人或企業、不得改動內容後仍宣稱來自普查局。
  - **金鑰**：讀環境變數 `CENSUS_API_KEY`，沒有就讀 `envs/.env`（可用 `TWSTOCK_ENV_FILE` 指定別的檔案）。上游要求金鑰放在網址參數，所以錯誤訊息與 log 都不帶網址。沒有金鑰時只有 `/api/us-trade/*` 抓不到新資料，其他端點不受影響。
  - **範圍**：進口與出口、全部 HS4、台灣（`5830`）與全部國家合計（`-`），2010 年 1 月起（上游最早的月份）。不含其他國家與 HS6：全部國家 × HS4 一個月就逾時，指南也建議分國查詢。
  - **口徑**：進口 `value_usd` 是一般進口的海關價格（不含運費、保險、關稅），依**原產地**歸國；出口是 FAS 價格的總出口，含再出口。單位美元，未季調。和台灣海關的出口（FOB、依目的地）水準不同，只適合比趨勢。
  - **可得日**：FT-900 報告上印的公布日，2010 年 1 月起逐份讀取，存在 `app/us_trade_release_dates.py`；表上還沒有的新月份用取得日（`available_basis=obtained`）。美東 8:30 公布，台灣當天已收盤。
  - **修訂**：HS 明細每月不修，每年 6 月修正最多前五年；上游只有現值。第一次取得前已修正過的月份標 `is_revised_history=true`，之後的修正存成新版本，舊版本不改。
  - **回測怎麼用**：修正後的歷史值可以用，但要看用途。

    | 用途 | 篩選 | 可用的月份（2026-12-26 取得） |
    | --- | --- | --- |
    | 長期趨勢 | 只用 `available_date <= T`，接受修正後的值 | 2010-01 起，202 個月 |
    | 精確的事件回測 | 再加 `NOT is_revised_history` | 2026-01 起，10 個月；之後每月增加 |

    ```sql
    SELECT DISTINCT ON (flow, data_month, country_code, hs4) *
    FROM pop.us_trade_hs4_monthly
    WHERE available_date <= DATE '2026-11-10'   -- 決策日 T
      AND NOT is_revised_history               -- 事件回測才加；看長期趨勢時拿掉
    ORDER BY flow, data_month, country_code, hs4, available_date DESC;
    ```

    端點沒有篩選參數：`GET /api/us-trade/hs4/{hs4}` 的最新值與 `items[]` 每一列都有 `is_revised_history` 與 `vintage_date`，由呼叫端排除 `true` 的列。
  - **保存位置**：`~/.local/share/twstock_api/us_trade`（可用 `US_TRADE_DIR` 改），約 23 MB。舊版本無法重新下載，不要當快取清掉。
- **UN Comtrade 雙邊貿易**（2026-12-26 查閱與實測）：免費金鑰 `COMTRADE_API_KEY`（環境變數或 `envs/.env`），每日 500 次、每次最多 100,000 筆。
  - **條款**：[授權協議](https://comtrade.un.org/en/license-agreement)與[使用政策](https://uncomtrade.org/docs/policy-on-comtrade-data-use/)：內部使用（研究、分析、模型）不需許可；**未經許可不得[再散布](https://uncomtrade.org/docs/re-dissemination-of-data/)**。必須註明「Source: UN Comtrade」。資料只存在本機，repo 沒有實際資料，CI 只在暫存目錄查很小的範圍；這個服務不可以公開。政策的「內部使用」以機構員工定義，沒有提到個人；repo 擁有者已知悉，並決定以自用、不散布的方式採用這個解讀（2026-12-26）。
  - **手動下載**：`tools/comtrade_fetch.py`，不排程。API 只讀本機，不用額度。沒有金鑰只影響下載，已下載的資料與其他端點照常。
  - **台灣**是代碼 490「Other Asia, nes」，[只有年資料](https://uncomtrade.org/docs/taiwan-province-of-china-trade-data/)（1997–2024）。月資料要看夥伴國的申報。說明頁沒有寫數字來自哪個機關。
  - **可得日**：官方釋出日的次日。上游每期只留最新版本，2020–2023 年（以 2022 年最多）大量重新釋出，先前的值看不到。2010–2019 年的月資料集有 67% 可得日在 2022 年以後，嚴格依可得日回測時在那之前不能用。
  - **缺口**（2026-12-26）：月資料美國、墨西哥、日本、馬來西亞、香港從 2010-01 起沒有中斷；越南只有 2015–2023；中國缺 2012-10 到 2015-12，最後是 2024-12；韓國 2013 起；印度 2011 起；印尼 2012-12 起。年資料越南沒有 1997–1999 與 2024 以後，台灣沒有 2025。
  - **比對**：美國自台灣進口的 FOB 值和普查局（同上面的「美國 HS4 進出口」，端點 `/api/us-trade/hs4/{hs4}`）56 個值，55 個差 1% 內、最大 1.9%。台灣出口總額和[財政部](https://data.gov.tw/dataset/28537)相比，2016–2024 年差 2.4% 內，2001–2015 年偏低，最多 8.5%（原因未證實）。四位碼的台灣出口沒有第二來源可比對。
  - **保存位置**：`~/.local/share/twstock_api/comtrade`（可用 `COMTRADE_DIR` 改），約 210 MB。舊版本無法重新下載，不要當快取清掉。
- **SEC EDGAR 公司財報**（2026-12-26 查閱與實測）：美國證券交易委員會，免費、免 API key，要設定 `SEC_USER_AGENT`（聯絡用 email，環境變數或 `envs/.env`；只送往 `sec.gov`）。
  - **規範**：[每位使用者每秒最多 10 次，不論用幾台機器，並要表明身分](https://www.sec.gov/about/developer-resources)；超過會[暫時限制](https://www.sec.gov/about/privacy-information)。EDGAR 公開申報內容[可免費取用與再利用](https://www.sec.gov/about/webmaster-frequently-asked-questions)。本服務所有程式合計每秒最多 5 次；遇到 403 或 429 就停止全部請求，由人確認後執行 `python tools/sec_update.py clear-block`。
  - **來源**：`data.sec.gov` 的 `submissions`（申報清單）與 `companyfacts`（XBRL 數字）。不用整包 zip（1.4 GB＋1.6 GB，含全部公司）。
  - **公司範圍**：[`app/sec_companies.csv`](app/sec_companies.csv) 共 217 家（另有 3 個改組前的 CIK）進資料庫，挑選規則見 [`db/poc/README.md`](db/poc/README.md#sec_update_list)。其他公司用 API 個別查詢。
  - **S&P 500 成分股**：2019 年起的成分股（含已下市、改名、改組）另列在 [`app/sp500_ciks.csv`](app/sp500_ciks.csv)，每列有對應期間與依據；只收財報與申報清單，用 `tools/sec_update.py download --sp500` 下載。First Republic、Signature Bank 的財報不在 SEC。
  - **可得時間**：SEC 收件時間換算成台北時間；美東 06:00–22:00 以外收件的，從次一營業日 06:00 起算。財報數字從 10-Q、10-K 公開時算起，公司通常早幾天到幾週先發新聞稿（8-K），這裡不會提早。
  - **科目**：32 個科目各對應一組同義的 XBRL 科目，沒有對應就留空，不用別的科目代替。例如很多公司不標總負債，零售業不單列研發費用。
  - **兩種淨利**：`net_income` 是歸屬母公司股東的淨利，算 EPS、本益比用這個；`net_income_including_nci` 是合併淨利，含子公司少數股權。兩者各自對應申報的科目，不互相填補。清單中有 10 家最近一年只申報合併淨利，例如 Broadcom、Ford。
  - **單季**：現金流量與第四季多半只有累計數，用相減推算並標 `is_derived`。前後口徑不同（停業單位、會計準則改變）就不推算。科目換了名稱時，後一份申報要用新科目重列舊期間、金額和先前公布的完全相同，才視為同一科目。
  - **期間標錯**：少數公司的申報把全年金額標成第四季（Oracle 2019–2022 年的 10-K），或把今年各季的金額標成去年的，或反過來（Amazon、AT&T 等十多家的 10-K）。改過的單季加起來不再等於沒有改的全年，也用來判斷。這些數字不收，保留先前公布的值。
  - EPS 與股數不推算。
  - **上游缺漏**：少數定期報告在 `companyfacts` 沒有數字，2026-12-26 清單公司有 9 份，包括 TSMC 與 UMC 在 2026-04 申報的 20-F。20-F 公司只有年資料。XBRL 從 2009 年起，更早只有申報清單。
  - **單位錯誤**：部分公司把股數或金額填錯一千倍。數值照申報原樣，和前一版或淨利 ÷ EPS 相差約千倍時標 `scale_suspect`。正負號相反的也標，例如 lululemon 2012-09 的 10-Q 把營收填成負數。
  - **保存位置**：`~/.local/share/twstock_api/sec_edgar`（可用 `SEC_EDGAR_DIR` 改），約 11 MB。數字與申報可以重新下載，但取得日與舊的公司基本資料不行，不要當快取清掉。
- **SEC EDGAR 申報文字**（2026-12-26 查閱與實測）：全文搜尋、申報裡提到的台灣公司、8-K 重大合約。規範與聯絡資訊同上。
  - **全文搜尋**：[EDGAR Full-Text Search](https://www.sec.gov/edgar/search/)，涵蓋 2001 年起。使用的查詢端點 `efts.sec.gov/LATEST/search-index` 是該網頁自己用的，SEC 沒有提供文件，格式可能改變。單次最多取到 10,000 份；偶爾回 HTTP 500。
  - **失敗不當成沒有結果**：HTTP 500、逾時或只有部分索引回應，重試後仍失敗就回 503。達到上限時 `total_is_lower_bound = true`，只回一部分時 `is_truncated = true`。批次掃描要收齊每一份才算搜尋過，分頁漏件時自動對半切日期重查。
  - **台灣公司名稱**：經濟部國際貿易署[出進口廠商登記資料](https://data.gov.tw/dataset/79641)（政府資料開放授權條款第 1 版，每日更新），用統一編號對應；不足的由 [`app/tw_company_aliases.csv`](app/tw_company_aliases.csv) 補，每列有來源。共 2,015 家有名稱可搜尋，其餘沒有搜尋。換過公司的簡稱（例：`Powerchip` 是舊力晶 5346 還是力積電 6770）依申報日歸屬，日期不確定的不歸屬。
  - **提到不等於供應關係**：`relation` 只在句型規則（`app/sec_relations.py`）明確成立時有值，其餘是未分類；不使用 AI。每句附文件連結、段落位置與短證據句，不保存全文。
  - **搜尋範圍**：清單公司 2001 年起的 10-K、20-F、40-F、8-K 與附件。10-Q、6-K 不搜尋。
  - **8-K 事件**：由 Item 代碼決定（重大契約是 1.01），不靠關鍵字。
  - **保存位置**：和上面相同，另加約 7 MB。
- **SEC 10-K 的業務說明與子公司名單**（2026-12-27 查閱與實測）：[Form 10-K](https://www.sec.gov/files/form10-k.pdf) 的 Item 1，與 [Regulation S-K 第 601(b)(21) 項](https://www.ecfr.gov/current/title-17/section-229.601)的 Exhibit 21。規範與聯絡資訊同上。
  - **範圍**：公司清單裡的 10-K、10-K405、10-KT 與修正申報，1993 年起。交 20-F 的公司沒有這兩部分。
  - **切不出來就標明**：`status` 寫原因，例如 `index_only`、`refers_elsewhere`、`no_exhibit`、`no_names`。不使用 AI。
  - **名單可能不完整**：規定允許省略合計不重大的子公司。註冊地照原文，不等於營運地點；有些附件不寫註冊地。
  - **保存位置**：結果在 `~/.local/share/twstock_api/sec_edgar`，約 60 MB；年報原文在 `~/.cache/twstock_api/sec`，約 820 MB。
- **Finnhub 美股個股新聞**（2026-12-26 查閱與實測）：[`company-news`](https://finnhub.io/docs/api/company-news)，要設定免費金鑰 `FINNHUB_API_KEY`（環境變數或 `envs/.env`），用標頭傳送。
  - **條款**：[服務條款](https://finnhub.io/terms-of-service)限個人使用；未經書面同意不得把資料或衍生結果提供給他人；訂閱結束時必須刪除全部資料，指令是 `python tools/finnhub_update.py purge --yes`。沒有禁止存在本機。這個服務不可以公開，repo 與 CI 都沒有實際新聞。
  - **速率**：本服務所有程式合計每分鐘最多 48 次；遇到 401、403、429 就停止全部請求，由人確認後執行 `python tools/finnhub_update.py clear-block`。
  - **歷史約 1 年**（實測 360 天）。**不定期更新的話，超過 1 年的缺口補不回來。** 不排程，手動下載見 [`db/poc/README.md`](db/poc/README.md#finnhub_news_update_list)。
  - **截斷**：一次最多 250 則，只留最新的，沒有提示。程式把期間縮到單日；NVDA 這類公司單日也會超過，會標示出來。
  - **發布時間有錯**：CNBC、Benzinga 比原文早 4–5 小時，SeekingAlpha 推估也是，已修正；證據與殘餘誤差見 [`db/poc/README.md`](db/poc/README.md#finnhub_news)。
  - **範圍**：[`app/finnhub_companies.csv`](app/finnhub_companies.csv) 列出 48 家建議公司，只下載指令點名的。ADR 可用，但新聞很少的公司（CHT、HIMX）一週常常只有幾則。沒有情緒分數。
- **美股全上市證券清單**（2027-01-02 查閱與實測）：SEC [`company_tickers_exchange.json`](https://www.sec.gov/files/company_tickers_exchange.json)，欄位是 CIK、名稱、代號、交易所；[說明頁](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)寫明定期更新，不保證正確與完整。9,390 個代號、7,769 家公司；每個代號都有 CIK，152 個沒有交易所。
  - **只有現況**：SEC 不保留舊版本，漏掉的日子補不回來。由 pg_cron 每天經 endpoint 寫進 Postgres 一次，不在本機存檔；2027-01-02 以前沒有資料。檔案沒有產生時間，只記取得時間。
  - **缺少的資料**：沒有 ETF、測試代號、財務狀態、每手股數；ETF 只收錄一部分（有 SPY、沒有 QQQ）。特別股、權證等由代號推論，另存欄位。
  - **消失不等於下市**：只代表不在這份清單。檔案明顯不完整（總數低於 8,000、Nasdaq 低於 3,000、NYSE 低於 2,200，或超過 1% 的列沒有代號或 CIK）時回 503，不寫入。和前一天相比的驟降由 Q203 檢查。
  - **不用 Nasdaq 的代號檔**：nasdaqtrader.com 的[使用條款](https://www.nasdaqtrader.com/Trader.aspx?id=CopyDisclaimMain)不允許未經書面同意就存起來日後使用。
- **含下市公司的美股日線與 S&P 500 歷年成分股**（2026-12-31 查閱與實測）：DoltHub `post-no-preference/stocks`（CC BY-SA 4.0；日線取自 Hugging Face 副本 `siddharthmb/stocks-ohlcv`，該頁沒有寫授權）、GitHub `fja05680/sp500`（MIT）。
  - **手動更新**：`python tools/us_history_update.py download`，再 `build`。不排程、CI 不抓，repo 沒有任何一列資料；測試全部用虛構資料。
  - **沒有上游 contract 測試**：檔案固定版本、只在本機手動下載，CI 不連線；三個來源刻意登記在 `tests/ci_coverage_baseline.json` 的 `untested`。
  - **日線副本停在 2026-01-28**。之後要補，得直接查 DoltHub 的 `ohlcv` 表，這次沒有做。
  - **已知缺漏**：8 個交易日整天沒有資料、4 天的收盤價是前一天的、上游約 2% 的股利有漏或有錯（有 `us_stock_daily` 的 228 家已修正並標示，其餘只修看得出來的）、破產公司停牌後的損失不在價格裡。都有標記或寫在 [`db/poc/README.md`](db/poc/README.md#us_history_daily)。
- **美股日線股價**（2026-12-27 查閱與實測）：Yahoo Finance，經 [`yfinance`](https://github.com/ranaroussi/yfinance)。免費、免金鑰。
  - **使用限制**：Yahoo 的 robots.txt 是 `Disallow: /`，yfinance 說明只供個人研究。repo 擁有者已知悉並決定（2026-12-27）只為自己的研究抓到本機：不排程、CI 不抓、不得散布，這個服務不可以公開；repo、PR、CI log 都沒有實際股價。
  - **手動更新**：`python tools/us_price_update.py download`，一次一個代號、間隔 1 秒，231 個約 7 分鐘。遇到限流、封鎖或連續 3 次失敗就全部停止，由人確認後才執行 `clear-block`。
  - **沒有上游 contract 測試**：和 mopsov 一樣，CI 不連線。解析用虛構資料測試，`test-live-sql (us-stock)` 也用虛構資料走完 API 與 SQL。「不會新增沒測試的資料源」的檢查只看程式裡的網址，而這裡經由套件連線，所以不會擋；這是刻意留下的缺口。
  - **三種價格**：實際成交價、分割調整價、含息還原價。還原價會隨未來的分割與配息改變，不可當成當時看得到的價格；算法見 [`db/poc/README.md`](db/poc/README.md#us_stock_daily)。
  - **已下市的公司**：上游會移除歷史，只保留本機先前下載的。
  - **估值**：由股價和 SEC 財報計算（`app/us_valuation.py`），不是上游提供。市值用申報封面的流通股數，本益比用稀釋股數。封面流通股數等科目只供估值使用（`sec_edgar_source.valuation_facts`），不在財報端點與 `sec_financial`。算法與留空的原因見 [`db/poc/README.md`](db/poc/README.md#us_stock_valuation_daily)。
  - **外國公司的估值**（交 20-F、40-F 的 19 家）：用最近一份年報、ADR 換股比率（`app/us_depositary_ratios.csv`，已查 20-F）和匯率計算，標 `report_frequency=annual`。
  - **匯率**：聯準會 [H.10](https://www.federalreserve.gov/releases/h10/)（公有領域，免金鑰），台幣、人民幣、歐元。一個 2 MB 的檔案含全部歷史；每週公布一次，所以估值用的是 5～21 天前的匯率。`tools/us_price_update.py rates` 手動更新，不排程。
  - **保存位置**：`~/.local/share/twstock_api/us_price`（可用 `US_PRICE_DIR` 改），約 350 MB。
- **MOPS 重大訊息（t05st02）**（2026-12-24 實測）：`POST https://mopsov.twse.com.tw/mops/web/ajax_t05st02`，`TYPEK=all` 一次回傳全市場一天的全文（UTF-8 HTML，忙碌日約 2.6 MB、約 1 秒），免費、免 API key。
  - **日界**：頁面寫明「本日重大訊息包含前一日17:30以後之訊息」，服務只取發言日期等於查詢日的公告。
  - **最早**：`1992-12-29`；往前連續 60 個非週日都明確回「查無」。1990 年代初部分發言時間是整點，可能是事後補登；少數時間是 `0`（沒有記錄），回傳 `null`；事實發生日也多半空白。
  - **現在的值**：公司名稱與市場別是 MOPS 現在的值，舊頁面也一樣（例：2005 年頁面的 2888 顯示 `pub`）。用市場別篩歷史會漏掉已下市公司，所以四個市場都回傳。
  - **其他官方出口**：`t05st01`（個股、可查整年，只有主旨清單，已停止公開發行的公司查不到）、TWSE OpenAPI `/opendata/t187ap04_L` 與 TPEx OpenAPI `/mopsfin_t187ap04_O`（沒有日期參數，只有前一日）。2026-12-22 的上市 163 則、上櫃 69 則與 t05st02 完全相同；兩者用於 contract 測試（和 t05st02 逐列比對的部分只在本機手動執行）。
  - **使用限制**：`mopsov.twse.com.tw/robots.txt` 對一般 user agent 是 `Disallow: /`，證交所網站條款也限制未經同意的自動下載；OpenAPI 的每日資料則列在政府資料開放平臺（資料集 18415、18418）。repo 擁有者已知悉並接受（2026-12-24），資料只依研究需要抓取，範圍由研究決定，不排程。所有 mopsov 請求共用 ≥ 3 秒的間隔、已結束的日子只抓一次、遇封鎖頁就停止全部 mopsov 請求，等人確認。
  - **為什麼不用 OpenAPI 當來源**：OpenAPI 只給前一日，必須每天收錄，漏抓就永久缺少。t05st02 可用日期查詢任何一天，漏掉的日子之後再補即可，不需要每日排程；代價是上一項的使用限制。
- **歐噴 OpenFun 公告歷史庫**（2026-12-26 實測）：`POST https://elastic-mopsov.api.openfun.app/mopsov_announcements/_search`，原始來源是 MOPS「公告快易查」。資料集「elastic-mopsov 公告快易查搜尋」© OpenFun 歐噴有限公司，[CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/)，[說明](https://data.openfun.tw/datasets/tw.openfun~api~elastic-mopsov/skill.md)、[條款](https://data.openfun.tw/terms)。
  - **用途**：省下從 MOPS 逐日抓全市場歷史；做事件研究與關鍵字查詢。上游沒有對全文建索引，查全文要先存進本機資料庫。
  - **範圍**：只收重大訊息（連結含 `ajax_t05sr01_1`，763,439 則，約 95% 有全文）。其他公告類別約 240 萬筆只有連結、沒有內容，而財報、月營收、年報已有自己的資料源，所以不納入。
  - **和官方版的關係**：分開存放，兩邊都有時以官方版為準。與官方逐日頁比對的結果見 [`db/poc/README.md`](db/poc/README.md#openfun_material_info)。
  - **Token**：放在環境變數或 `envs/.env` 的 `OPENFUN_TOKEN`（worktree 會改讀主目錄的 `envs/.env`；其他位置用 `OPENFUN_ENV_FILE` 指定）。只用 header 傳送，不會出現在 log、錯誤訊息或快取。條款規定 Token 不得共享、不得規避流量管理：每秒最多一次請求，遇到 401／402／403／429 就停止，不重試。
  - **免費期**：手機認證後免費到 2027-02-28，之後價格未公布。之後沒有續用時，已存進資料庫與磁碟快取的日子仍可使用，沒抓過的日子與新公告抓不到，要改用官方版。
  - **CI 即時測試**：公告庫在 `test-upstream (openfun)` 有 4 次請求、`test-live-sql (openfun)` 1 次，每次 CI 共 5 次（上游 5xx 時每次最多重試一次）；只讀 2018-06-16（5 則重大訊息）。Token 是 repo secret `OPENFUN_TOKEN`，只傳給 openfun 群組。沒有 secret 時（例如 fork 的 PR）標示 NOT VERIFIED，`openfun-live-verified` 會略過；Token 失效、權限不足、上游錯誤或資料不符則失敗。公開 log 只有筆數與狀態碼，沒有公告內容（`tests/openfun_live.py`）。條款（v.2026.6.8）沒有禁止自動化，只禁止規避流量管理與共享 Token；API 主機沒有 robots.txt。
  - **查詢上限**：一次最多 10,000 筆，超過回 400，不會默默截斷；本服務每頁 1,000 筆，用 `search_after` 換頁。
  - **保存位置**：`~/.cache/twstock_api/openfun`。內容屬 MOPS，只存本機、不進 repo、不排程。歐噴補齊缺口後要重讀某一天：先刪掉那天的快取檔，再用 `crawl_delete_rows` 刪掉 seed 列，最後 `crawl_insert_filtered` 重爬。直接 `DELETE` seed 會留下孤兒列，不要用。
- **歐噴 OpenFun 台灣公司資料**（2026-12-27 實測）：`GET https://twcompany.openfun.app/api/show/{統一編號}?with_changelog=1`，原始來源是經濟部公司登記（政府資料開放授權條款第 1 版）。[說明](https://data.openfun.tw/datasets/tw.openfun~api~company/knowledge.md)、[程式碼](https://github.com/openfunltd/twcompany)、授權 CC-BY-4.0。Token、速率與免費期同上一項。
  - **用途**：經濟部只提供現況，這裡有 2013 年起每次變更的內容與時間，可以回答「T 日看得到的資本額、名稱、董監事結構是什麼」。
  - **回測用 `available_date`**：歐噴在公開登記資料中偵測到的日期。核准日當天外界還不知道；兩者相差的天數與核對結果見 [`db/poc/README.md`](db/poc/README.md#openfun_company_version)。
  - **範圍**：只有現在的上市櫃公司。已下市公司沒有官方的「代號 → 統一編號」對照；非上市公司抽樣核對沒有達到標準（廢止的公司仍顯示核准設立），所以不提供。
  - **姓名不保存**：不進 API、快取、資料庫。經理人名單自 2026-05 起上游不再提供。
  - **CI 即時測試**：兩個歐噴資料集合計每次 CI 7 次請求（`test-upstream` 5 次、`test-live-sql` 2 次）；公司登記只讀一家，log 只有筆數。
  - **快取**：`~/.cache/twstock_api/openfun/company`，保留 1 天。

## 結構

```
twstock_api/
├── app/
│   ├── main.py        # FastAPI 入口、路由
│   ├── service.py     # 整合邏輯、TTM 計算、來源錯誤聚合
│   ├── sources.py     # TWSE/TPEx/FinMind/商工/MOPS client 與快取、SourceError 追蹤
│   ├── industry.py    # 產業別代碼對照
│   ├── icchain.py     # 櫃買中心產業價值鏈解析、索引、快取
│   └── schemas.py     # Pydantic 回應模型
├── static/            # 前端（純 HTML/CSS/JS，含 as_of 日期選擇器）
├── db/                # PostgreSQL schema / view / 同步腳本（從 FastAPI 延伸）
├── requirements.txt
└── README.md
```

## 版本紀錄

### 未發布 — 2027-01-02

**美股全上市證券清單改成直接寫進 Postgres**

- 結構化資料一律經 endpoint 進 Postgres：`GET /api/us-listed/checks/{obtained_date}` 即時讀 SEC，pg_cron 每天寫入一次。移除本機存檔、`tools/us_listed_update.py`、Mac 排程範本，以及只讀本機檔案的 3 個端點。
- db/poc：`us_listed_security`（每天的整份清單）取代 `us_listed_change`；`us_listed_check` 不再有和前一天比較的欄位。`raw_us_listed_check` 的 SQL 不變，已存的 2027-01-02 保留。

**新增美股全上市證券清單的每日快照**

- 新增 `GET /api/us-listed/...` 4 個端點（`app/us_listed_source.py`）；`tools/us_listed_update.py` 下載與匯入，`tools/us_listed_daily.plist.example` 是每日執行的範本，**沒有啟用**。
- db/poc：`us_listed_check_list` → `raw_us_listed_check` → `us_listed_check`（每天的統計）、`us_listed_change`（只存異動）；不排程，不改既有 SQL。
- 測試全部是虛構資料，CI 加 `us-listed` 組。題目草稿 Q202、Q203。

**美股歷史日線：修正股利、標示不合理的最高最低價（I088、I089）**

- `us_history_daily` 新增 `dividend_listed`（上游原值）、`dividend_basis`（依據）；`dividend`、`total_return_factor` 改用修正後的值。
- `us_history_security` 新增 `dividends_checked_after`、`dividends_checked_until`：哪段期間的股利有第二個來源核對過。
- `price_check = 'bad_range'` 也包含最低價不到開收盤一半、最高價超過兩倍的日子。
- `return_status = 'dividend_gap'` 改成只標沒有核對過的公司，並納入一年配一、兩次的公司。

### 未發布 — 2026-12-31

**新增含下市公司的美股日線與 S&P 500 歷年成分股**

- 新增 `GET /api/us-history/...` 5 個端點；`tools/us_history_update.py` 手動下載與建立。
- 程式：`app/us_history_files.py`（下載）、`app/us_history_source.py`（辨認公司、因子、成分股、保存），查證過的事實在 `app/us_history_renames.csv`、`us_history_events.csv`、`us_history_endings.csv`。
- db/poc：`us_history_update_list` → `raw_us_history_price` → `us_history_daily`、`us_history_security`；`sp500_update_list` → `raw_sp500` → `sp500_membership`、`sp500_change`；不排程，不改既有 SQL。
- 測試：`tests/source/test_us_history_source.py`、`tests/endpoint/test_us_history_endpoint.py`、`tests/sql/test_us_history_sql.py`，以及 CI 的 `us-history` 組，全部是虛構資料。

### v0.0.27 — 2026-12-28

**新增美股日線股價與每日估值**

- 新增 `GET /api/us-stock/companies/{symbol}/prices`、`GET /api/us-stock/companies/{symbol}/valuation`、`GET /api/us-stock/updates`、`GET /api/us-stock/updates/{symbol}/prices|valuation`，只讀本機已下載的資料；`tools/us_price_update.py` 手動更新。
- 程式：`app/us_price_source.py`（還原實際成交價、下載、保存）、`app/us_valuation.py`（估值）、`app/us_price_events.csv`（分拆、合併等事件的分類）。
- 上游漏列或誤記的分拆、分割逐筆查證後修正；價值不明的分拆標 `return_status`，不估計；沒有成交的填充值不收錄。`tools/us_price_update.py review` 列出可能漏列的日子，以及該季沒有配息的公司。
- 交 20-F、40-F 的外國公司用最近一份年報計算（`app/us_fx_source.py`、`app/sec_statement_pages.py`、`app/us_depositary_ratios.csv`），`report_frequency`、`currency`、`fx_rate`、`shares_per_unit` 說明依據；不提供季度倍數。
- 市值用 SEC 申報的流通股數（封面，其次資產負債表，再其次基本平均），來源寫在 `shares_source`；封面分股別列出的由 `app/sec_cover_pages.py` 讀封面頁加總。只申報權益總額的公司扣掉少數股權後計算 P/B。`app/sec_edgar_source.py` 因此多收 9 個 XBRL 科目，**舊的下載要重新執行 `tools/sec_update.py download`，再執行 `tools/sec_update.py covers`**；`sec_financial` 的內容不變。
- 可得日是交易日的隔天（`app/pit.py` 的 `us_close_available_date`）；上游更正與事後補到的財報另存一版，從取得日起算。
- db/poc：`us_stock_update_list` → `raw_us_stock_price`、`raw_us_stock_valuation` → `us_stock_daily`、`us_stock_coverage`、`us_stock_valuation_daily`、`us_stock_valuation_basis`；不排程。
- 測試：`tests/source/test_us_price_source.py`、`tests/source/test_us_valuation.py`、`tests/source/test_sec_cover_pages.py`、`tests/endpoint/test_us_stock_endpoint.py`、`tests/sql/test_us_stock_sql.py`，以及 CI 的 `us-stock` 組，全部是虛構資料。題目草稿 Q147、Q148。

### v0.0.26 — 2026-12-27

**新增 SEC 年報（10-K）：Item 1 業務說明與 Exhibit 21 子公司名單**

- 新增 `GET /api/sec/companies/{company}/business`、`GET /api/sec/companies/{company}/subsidiaries`、`GET /api/sec/annual-updates`、`GET /api/sec/annual-updates/{cik}/business|subsidiaries`；`tools/sec_update.py` 新增 `annual`。
- 程式：`app/sec_annual_report.py`（切段與名單）、`app/sec_places.py`（註冊地對照）、`app/sec_annual_filings.py`（下載與保存）。
- db/poc：`sec_annual_update_list` → `raw_sec_business`、`raw_sec_subsidiary` → `sec_business`、`sec_subsidiary_exhibit`、`sec_subsidiary`；不排程。
- 測試：`tests/source/test_sec_annual.py`、`tests/endpoint/test_sec_annual_endpoint.py`、`tests/sql/test_sec_annual_sql.py`（都是虛構資料）；即時測試是 CI 的 `sec-annual` 組。題目草稿 Q145、Q146。

### v0.0.25 — 2026-12-27

**新增 Finnhub 美股個股新聞**

- 新增 `GET /api/us-news/finnhub/companies/{symbol}`、`GET /api/us-news/finnhub/updates`、`GET /api/us-news/finnhub/updates/{symbol}`（`app/finnhub_news_source.py`），只讀本機已下載的新聞；`tools/finnhub_update.py` 下載、解除封鎖、全部刪除。
- `app/finnhub_client.py` 是所有 Finnhub 請求的唯一出口：跨程式共用速率、重試、遇到拒絕即停；金鑰只放在標頭。
- 發布時間的時區修正在 `app/pit.py`（`finnhub_published_at`）；改寫的新聞另存一版，從取得時間起算。
- db/poc：`finnhub_news_update_list` → `raw_finnhub_news` → `finnhub_news`、`finnhub_news_day`。驗證題 Q141、Q142。
- 測試：`tests/source/test_finnhub_client.py`、`tests/source/test_finnhub_news_source.py`、`tests/endpoint/test_finnhub_news_endpoint.py`、`tests/sql/test_finnhub_news_sql.py`（都是虛構資料）；即時測試是 CI 的 `finnhub` 組。

### v0.0.24 — 2026-12-27

**新增公司登記歷史（歐噴 OpenFun「台灣公司資料」）：上市櫃公司 2013 年起每次變更的登記內容**

- 新增 `GET /api/company/{stock_id}/registration?as_of=`、`GET /api/company/{stock_id}/registration/versions`（`app/openfun_company_source.py`）。
- 每個版本有兩個日期：`approval_date`（核准日）與 `available_date`（歐噴偵測到的日期，回測用這個）。
- 代表人、董監事、經理人的姓名在解析時就捨棄；保留是否換人，以及董監事席次的職稱、所代表法人與股數。
- 歐噴更換讀取方式造成的「假異動」（欄位消失、寫法不同）不算版本。
- db/poc：`openfun_company_list` → `raw_openfun_company` → `openfun_company`、`openfun_company_version`、`openfun_company_board_seat`；不排程。
- 離線測試全部用虛構資料；CI 的 `openfun` 群組每次共 7 個請求。題目草稿 Q143、Q144。

### v0.0.23 — 2026-12-27

**新增 SEC 申報文字：全文搜尋、台灣公司提及、8-K 重大合約**

- 新增 `GET /api/sec/search`、`GET /api/sec/tw-mentions`、`GET /api/sec/tw-aliases`、`GET /api/sec/text-updates`、`GET /api/sec/text-updates/{cik}/mentions|agreements|scans`；`tools/sec_update.py` 新增 `aliases`、`mentions`、`agreements`。
- 程式：`app/sec_text_search.py`（搜尋）、`app/sec_text.py`（段落、Item、句子）、`app/sec_aliases.py` 與 `app/tw_company_aliases.csv`（名稱）、`app/sec_relations.py`（關係規則）、`app/sec_filing_text.py`（掃描與保存）。
- db/poc：`sec_text_update_list` → `raw_sec_tw_mention`、`raw_sec_agreement`、`raw_sec_filing_scan` → `sec_tw_mention`、`sec_agreement`、`sec_filing_scan`；`sec_tw_alias_list`；`raw_sec_filing` → `sec_event`。
- 首頁新增「美國公司申報裡的台灣公司」。
- 測試：`tests/source/test_sec_text.py`、`test_sec_text_search.py`、`test_sec_filing_text.py`、`tests/endpoint/test_sec_text_endpoint.py`、`tests/sql/test_sec_text_sql.py`（都是虛構資料）；`tests/upstream/` 新增 3 個 sec contract；題目草稿 Q139、Q140。

### v0.0.21 — 2026-12-26

**新增 SEC EDGAR：美國公司申報清單與財報主要科目**

- 新增 `GET /api/sec/companies/{company}/filings`、`GET /api/sec/companies/{company}/financials`、`GET /api/sec/updates`、`GET /api/sec/updates/{cik}/profile|filings|financials`（`app/sec_edgar_source.py`），與手動下載工具 `tools/sec_update.py`。
- `app/sec_client.py` 是所有 SEC 請求的唯一出口：跨程式共用速率、快取、重試、封鎖即停；聯絡資訊只放在送往 `sec.gov` 的 header。
- 可得時間規則在 `app/pit.py`（`sec_available_at`）；每個數字保留第一次的值與之後每個不同的版本。
- db/poc：`sec_update_list` → `raw_sec_company`、`raw_sec_filing`、`raw_sec_financial` → `sec_company`、`sec_filing`、`sec_financial`。
- 測試：`tests/source/test_sec_client.py`（含聯絡資訊不外洩）、`tests/source/test_sec_edgar_source.py`、`tests/endpoint/test_sec_edgar_endpoint.py`、`tests/sql/test_sec_edgar_sql.py`（都是虛構資料）；`tests/upstream/` 的 sec contract 在 CI 沒有聯絡資訊時標示 NOT VERIFIED；題目草稿 Q137、Q138。

### v0.0.20 — 2026-12-26

**新增歐噴（OpenFun）公告歷史庫：2013 年起上市櫃公司的重大訊息全文**

- 新增 `GET /api/market-material-information/openfun?date=`、`GET /api/company/{stock_id}/material-information/openfun?as_of=`（`app/openfun_announcements_source.py`、`app/openfun_client.py`）。
- 是否收錄依官方上市櫃名單與上市櫃／終止日期判斷，不用歐噴的市場別（2026-07-27 起多為空白，且混入興櫃公司）。
- 漏抓的時段標記在 `coverage_status`：已與官方確認 2022-11-10 17:10–17:30、2026-11-12 10:20–16:00。
- db/poc：`openfun_material_info_day_list` → `raw_openfun_material_info` → `openfun_material_info`（每則公告一列）、`openfun_material_info_day`（每天一列的收錄狀況）；不排程。
- 離線測試全部用虛構資料；CI 的 `openfun` 群組每次以 5 個請求驗證真實上游（需要 repo secret `OPENFUN_TOKEN`）。題目草稿 Q135、Q136。

### v0.0.19 — 2026-12-26

**新增 UN Comtrade 雙邊貿易（年 1997 起、月 2010-01 起）**

- 新增 `GET /api/comtrade/trade`、`GET /api/comtrade/changes`、`GET /api/comtrade/changes/{frequency}/{period}`（`app/comtrade_source.py`），與手動下載工具 `tools/comtrade_fetch.py`。
- 可得日規則在 `app/pit.py`（`comtrade_available_date`）；修訂存成新版本，不覆蓋第一次的值。
- db/poc：`comtrade_change_list` → `raw_comtrade` → `comtrade_dataset`、`comtrade_trade`。
- 測試：`tests/source/test_comtrade_source.py`（含金鑰不外洩）、`tests/endpoint/test_comtrade_endpoint.py`、`tests/sql/test_comtrade_sql.py`（都是虛構資料）；`tests/upstream/` 與 `tests/live_sql/` 的 comtrade 測試在 CI 用 secret `COMTRADE_API_KEY` 查很小的範圍，輸出不含資料（`tests/comtrade_live.py`）；題目草稿 Q131、Q132。

### v0.0.18 — 2026-12-26

**新增美國 HS4 品項每月進出口（美國普查局），台灣與全部國家合計**

- 新增 `GET /api/us-trade/hs4/{hs4}`、`GET /api/us-trade/changes`、`GET /api/us-trade/changes/{flow}`（`app/us_trade_source.py`）；需要 `CENSUS_API_KEY`。
- 可得日取自 FT-900 報告的公布日（`app/us_trade_release_dates.py`）；修正以取得日存成新版本。
- db/poc：`us_trade_change_list` → `raw_us_trade` → `us_trade_hs4_monthly`（每個版本一列）。
- 測試：`tests/source/test_us_trade_source.py`（含錯誤訊息與 log 不帶金鑰）、`tests/endpoint/test_us_trade_endpoint.py`、`tests/sql/test_us_trade_sql.py`（都是虛構資料）、`tests/upstream/` 的 us-trade contract；題目草稿 Q129、Q130。

### v0.0.17 — 2026-12-26

**臺指 VIX 試算值（非期交所官方 TAIWAN VIX）**

- 新增臺指 VIX **試算值**（非期交所官方 TAIWAN VIX）：`GET /api/taiwan-vix-estimate` 與 `taiwan_vix_estimate_day_list` → `raw_taiwan_vix_estimate` → `taiwan_vix_estimate`。可得日是交易日的次一日曆日；算不出來時為 NULL 並附原因；不排程。和 40 個轉載的公布值平均差 0.14 點、最大 0.79 點

### v0.0.16 — 2026-12-26

**`GET /api/ohlcv` 整個請求限時 35 秒，逾時時指出在等哪個上游**

- 原本單一檔案最長要等 41–92 秒，超過 Postgres 的 45 秒 `http.timeout_msec`，資料庫端只看得到「Operation timed out」。
- 逾時回 504、上游失敗回 502，都不會被 `job_control.http_cache` 快取；`detail` 與 `[source-error]` log 寫明上游、檔案與日期，例如 `TPEx: dailyQuotes 2026-12-25 not ready within the 35s request budget`。
- 逾時後下載會在背景跑完並寫入磁碟 cache；同一個檔案正在下載時，後來的請求等同一份，不重複打上游。
- 單次等待改為 10 秒（MI_INDEX）與 15 秒（其他），重試次數不變。正常回應的內容不變。
- 測試：`tests/source/test_ohlcv_deadline.py`（合成資料、模擬時鐘）。

### v0.0.15 — 2026-12-26

**新增美國 2／10／30 年期公債殖利率與 WTI 原油每日序列**

- 新增 `GET /api/us-macro/series/{series_id}`、`GET /api/us-macro/changes`、`GET /api/us-macro/changes/{series_id}?obtained_date=`（`app/us_macro_source.py`）。
- 可得日規則在 `app/pit.py`（`h15_available_date`、`eia_spot_available_date`）；修訂以取得日存成新版本。
- db/poc：`us_macro_change_list` → `raw_us_macro` → `us_macro_daily`（每個版本一列）。
- 測試：`tests/source/test_us_macro_source.py`、`tests/endpoint/test_us_macro_endpoint.py`、`tests/sql/test_us_macro_sql.py`（都是虛構資料）、`tests/upstream/` 的 us-macro contract；題目草稿 Q126、Q127。

**期交所資料改用免費的 OpenAPI 與 FinMind**

- 期交所網站的 CSV 下載被 Cloudflare 驗證頁擋下，改為預設關閉的選項；最新交易日用 OpenAPI 並永久保存，其他日期用 FinMind。
- 回應新增 `sources`，標明每張表的來源；FinMind 沒有公布值 Put/Call 比，該欄位為 null，不以計算值代替。
- 過去的日子若所有來源都還沒有資料、又不能確定休市，回 502 而不是 404，避免被當成休市存下來。
- 三大法人從「交易日前三年」擴大到 2018-06-05 起。已入庫的舊列用 `tools/taifex_add_institutional.py` 補，保留公布的 Put/Call 比（步驟見 `db/poc/README.md`）。
- `setup_schedules()` 不再替 `taifex_derivatives_day_list` 建排程。
- `taifex_derivatives_daily` 欄位不變；要在資料庫看來源，用 `raw_taifex_derivatives.taifex_derivatives->'sources'`（這版以前的列沒有這個鍵，都來自網站下載）。

### v0.0.14 — 2026-12-25

**Milestone：新增登記工廠名錄（上市櫃公司在台灣的工廠）**

- 新增 `GET /api/company/{stock_id}/factories?as_of=`、`GET /api/factory-registry/snapshots`、`GET /api/factory-registry/listed-factories?available_date=`（`app/factory_registry_source.py`）。
- PIT：名錄只有現況，每個新版本以取得日 `available_date` 存成快照，不回填。
- db/poc：`factory_registry_snapshot_list` → `raw_factory_registry` → `listed_company_factory`（每份快照的每間工廠一列）；不排程，每月手動保存一次。
- 測試：`tests/source/`、`tests/endpoint/`、`tests/sql/` 使用虛構資料，`tests/upstream/` 檢查官方檔案格式；題目草稿 Q124、Q125。

### v0.0.13 — 2026-12-24

**Milestone：新增事件面資料源 MOPS 重大訊息**

- 新增 `GET /api/company/{stock_id}/material-information?as_of=` 與 `GET /api/market-material-information?date=`（`app/mops_material_info_source.py`），保留發言時間與說明全文。
- PIT：公開時間是 `announced_at`（發言日期＋發言時間）；`event_date`（事實發生日）只是事件日。`session` 標示開盤前／盤中／收盤後。更正與補充公告各自成列，原公告保留；讀過的日子不會被後來的頁面覆蓋。
- db/poc：`market_material_info_day_list`（1992-12-29 起每天，含週末）→ `raw_market_material_info` → `material_info`（每則公告一列）。
- 測試：`tests/source/test_mops_material_info_source.py`（真實頁面 fixture）、`tests/endpoint/test_mops_material_info_endpoint.py`、`tests/upstream/` 的 material-info contract；題目草稿 Q122、Q123。

### v0.0.12 — 2026-12-20

**Milestone：新增衍生品面資料源 TAIFEX（臺股期貨 TX / 臺指選擇權 TXO / 三大法人）**

- 新增 `GET /api/market-derivatives-summary?date=YYYY-MM-DD`（`app/taifex_source.py`）：市場層級、與 `/api/market-valuation-summary` 同樣以 `date` 查詢並回溯到最近交易日。
  - `futures`：TX 近月一般時段 OHLC／結算價／成交量／未平倉，近月盤後時段，以及所有單月契約的成交量與未平倉合計。
  - `options`：TXO 買賣權成交量與未平倉（TAIFEX `pcRatioDown` 公布值與比率），以及由 `optDataDown` 逐履約價行情加總、本服務計算的 `pcr_volume`／`pcr_oi`；兩張表實測完全相等，可互相驗證。
  - `institutional`：三大法人 TXF 期貨多空交易／未平倉、TXO 買權／賣權買賣方交易／未平倉；只有交易日前三年（`institutional_status=outside_window`）。
- PIT：資料在 `data_date` 收盤後公布（行情 13:45 後、三大法人約 15:00）；盤後時段依 TAIFEX 慣例歸入次一交易日；當日行情或 Put/Call 比未出時跳過、不快取。
- db/poc：`taifex_derivatives_day_list`（1998-07-21 起的平日）→ `raw_taifex_derivatives` → `taifex_derivatives_daily`（每日一列寬表：TX 近月與全月份、TXO 公布值與逐履約價 PCR、三大法人未平倉）；三大法人完整明細留在 raw JSON。PIT 登記於 `verify_questions/pit_audit.py`。
- 測試：`tests/source/test_taifex_source.py`（真實 TAIFEX 下載 fixture）、`tests/endpoint/test_taifex_endpoint.py`、`tests/upstream/` TAIFEX contract（含 OpenAPI 交叉比對）。

### v0.0.11 — 2026-09-24

**Milestone：db/poc PoC SQL 層補齊先前未覆蓋的 8 個 API endpoint**

- 不動既有 `db/poc/*.sql`，新增 24 個 SQL（8 條 `_list → raw_ → 正規化 view` 三段式 chain），
  完全從既有 `company_basic_info_list`（或全新最上層 `_list`，市場層級 endpoint）往下接：
  - `mops_quarterly_financials_quarter_list` → `raw_mops_quarterly_financials` → `mops_quarterly_financials`
    （`/api/company/{id}/quarterly-financials`，MOPS t163sb06 + t163sb04）
  - `financial_analysis_year_list` → `raw_financial_analysis` → `financial_analysis`
    （`/api/v1/fundamentals/financial-analysis`，MOPS t51sb02 年報）
  - `foreign_ownership_monthly_list` → `raw_foreign_ownership` → `foreign_ownership`
    （`/api/company/{id}/foreign-ownership`，TWSE MI_QFIIS）
  - `sbl_history_monthly_list` → `raw_sbl_history` → `sbl_history`
    （`/api/company/{id}/sbl-history`，TWSE SBL t13sa870）
  - `institutional_monthly_list` → `raw_institutional_net_buy_sell` → `institutional_net_buy_sell`
    （`/api/institutional-net-buy-sell`，TWSE T86 / TPEx dailyTrade）
  - `market_valuation_date_list` → `raw_market_valuation_summary` → `market_valuation_summary`
    （`/api/market-valuation-summary`，TWSE BWIBBU_d 市場彙總，唯一不掛在 `company_basic_info_list` 下的新 `_list`）
  - `company_valuation_monthly_list` → `raw_company_valuation` → `company_valuation`
    （`/api/company-valuation`，TWSE BWIBBU_d 單股展開）
  - `finmind_news_monthly_list` → `raw_finmind_news` → `finmind_news`
    （`/api/company/{id}/news/finmind`，FinMind TaiwanStockNews）
- 遵守 `db/poc/README.md` 既有規則：
  - 規則 14 / 20：MOPS 季度財務分析、財務分析年報皆與既有 FinMind/yfinance 版季/年頻母體分流，各自獨立 `_list`。
  - 規則 11：交易日頻連續資料（外資持股、借券還券、三大法人買賣超、市場估值）與無歷史母體 endpoint 的
    新聞事件資料，PoC 階段依規則精神以「每月一次」as_of 取樣，避免以日為單位過度密集抓取。
  - 規則 16：`sbl_history` / `finmind_news` 陣列攤平一律用 `CROSS JOIN LATERAL` + `COALESCE(..., '[]'::jsonb)`。
  - 型別安全：所有正規化 view 的 JSON 數值欄位一律走 `->>`（text）再 `::NUMERIC` / `custom.parse_iso_date`，
    對齊 v0.0.10 二次補丁已確立的慣例，避免 `cannot cast jsonb null to type numeric`。
  - 欄位盡量與既有 view 命名慣例對齊（`stk_code` / `as_of` / `stock_id` / `market` / `data_date`）。
- **爬取效率調整（為後續大量 cronjob 拉資料鋪路）**：
  - `company_valuation_monthly_list` 改為直接 `CROSS JOIN market_valuation_date_list`（而非各自獨立
    `generate_series`），確保 `/api/company-valuation` 與 `/api/market-valuation-summary` 這兩個共用同一份
    TWSE `BWIBBU_d` 每日 payload（backend 磁碟 cache 以日期為 key）的 endpoint 在同一天觸發，cron 排程對
    上游只需打 1 次，不會因兩個 seed 各自取樣到不同日期而讓上游被打兩次。
  - `foreign_ownership_monthly_list` / `sbl_history_monthly_list` / `institutional_monthly_list` /
    `finmind_news_monthly_list` 的取樣錨點日統一從「每月 1 日」改為「每月 5 日」，降低命中元旦等連續假期、
    白白浪費一次 API 呼叫卻拿到空結果的機率。
- `batch_size.json` 新增 8 個對應 seed 的保守起始 batch size（僅新增鍵值，未修改既有項目）；正式建立
  cronjob 大量拉資料前，應先跑 `Pipeline().probe_all_throughput()` 讓這些值被實測結果覆蓋（見「Data Pipeline
  串接方式」step 6 的新增說明）。
- 驗證：依 `README.md`「Data Pipeline 串接方式」step 1-5 執行 — `docker compose up` → 建立虛擬環境 →
  `Pipeline().create_views()` → `uvicorn app.main:app` → `Pipeline().create_mat_views()` +
  `probe_all_throughput()`，確認新 SQL chain 皆可正常建立 view 且無編譯錯誤；並對每條新 chain 以真實股票
  （2330）與歷史日期執行端到端查詢，確認回傳資料正確（如 `foreign_ownership` 拿到外資持股比、`sbl_history`
  拿到真實還券明細、`market_valuation_summary`/`company_valuation` 拿到一致的市場估值資料）。

### v0.0.10 — 2026-06-30

**Milestone：擴充 PoC SQL 層覆蓋更多 endpoint（yfinance 財報 / 月營收 / 股利 / 產品營收）**

- 不動現有 11 個 `db/poc/*.sql`，新增 13 個 SQL（1 個 `_list.sql` + 6 個 `raw_*` + 6 個 view），完全從現有 view 往下接，並以現有表為欄位 alignment 基準：
  - `financial_month_list`（上游：`company_basic_info`；月頻專屬 `_list.sql`，以每公司 `incorporation_date` 之月首起 `generate_series` 每月一筆 `month_start_date`，供 `raw_monthly_revenue*` 使用；符合 PoC 規則 #11 與 #14「不同時間維度資料應基於不同 `_list.sql`；月營收以公佈日為單位而非日」）
  - `raw_product_revenue` + `product_revenue`（上游：`company_list` → MOPS t05st08；`product_revenue` 將民國年月合成 `report_month DATE`，以 `LEFT JOIN LATERAL ... ON TRUE` 保留公司層 `sales_return`/`total_revenue`，即使 `items` 為 null 也保留一列）
  - `raw_yearly_financials_yfinance` + `financial_yearly_yfinance`（上游：`financial_year_list` → yfinance；欄位 align `financial_quarterly`）
  - `raw_monthly_revenue` + `monthly_revenue`（上游：`financial_month_list` → FinMind 月營收）
  - `raw_monthly_revenue_twse` + `monthly_revenue_twse`（上游：`financial_month_list` → 證交所體系 TWSE/TPEx t187ap05 + MOPS t21sc03；欄位 align `monthly_revenue`）
  - `raw_yearly_dividend` + `yearly_dividend`（上游：`financial_year_list` → FinMind 股利）
  - `raw_yearly_dividend_yfinance` + `yearly_dividend_yfinance`（上游：`financial_year_list` → yfinance；欄位 align `yearly_dividend`）
- 遵守 `db/poc/README.md` 規則 9-14：
  - 規則 11 & 14：新增 `financial_month_list` 讓月頻 raw 有專屬月度 `_list` 上游，避免用 `financial_year_list` 造成過稀。
  - 規則 12：民國年 / 月統一轉為 `DATE`（`make_date(民國年+1911, 月, 1)`），如 `product_revenue.report_month`。
  - 規則 13：所有新 view 皆**移除 WHERE 過濾**，PoC 階段對 raw 母體做 full scan，由下游自行 filter NULL；資料邊界完全由 `_list.sql` 決定。
  - 規則 6（uniqueness）：不使用會破壞唯一性的 self-join；`/company/{id}/value-chain` 由下游直接查 `chain_info` 即可，本 PR 不新增 SQL。
- `raw_*` 可呼叫 `http_get_content`，其餘 view 純 JSON 攤平；non-`_list` 不呼叫 HTTP。
- `db/poc/README.md` 同步詳述每個新 SQL 的欄位中英描述、來源 JSON 路徑、上游 SQL link 跳轉。

#### v0.0.10 追加補丁：事件驅動 `_list` 重構（rule 15）

**背景**：初版 v0.0.10 把 `yearly_dividend*` / `product_revenue` 都掛在規則性時間格點 `_list` 上（`financial_year_list` / `company_list`）。但這兩類資料本質是**事件性資料**：

- 股利：每公司每年 0～數次除息事件，`/dividend?as_of=X` 只回 as_of 前最後一筆 → 用每年 1/1 遍歷會反覆命中同一筆舊事件。
- MOPS 各項產品業務營收：IFRS 後改自願申報,非每公司每月都有,笛卡兒積 (公司 × 月) 遍歷會落到 `last_filed_ym` 產生大量重複、也浪費 API。

**新增 PoC 規則 15**：事件性資料應建立「事件母體 endpoint」作為 `_list` 上游,由資料本身告訴我們哪些日期真正有事件,而非以規則性時間格點採樣。並補 rule 13 例外：`_list.sql` 允許 `WHERE <field> IS NOT NULL` 過濾「不可用事件」。

**Backend 新增 endpoint（不動舊 endpoint,保留 backward compatibility）**：

- `GET /api/company/{stock_id}/dividend/history`（FinMind）與 `/dividend/history/yfinance`：回傳該公司歷史整段除息事件 array（20 年區間全量）。
- `GET /api/product-revenue/filers?ym=&market=`：透過既有 `_fetch_filer_list`（MOPS `ajax_t05st08_all`）回傳該月該市場真正申報「各項產品業務營收」的 co_id 陣列。

**SQL 層改造**：

- 刪除：`raw_yearly_dividend*` / `yearly_dividend*`（規則性年度採樣過時)。
- 新增：`raw_dividend_history*`（每公司一包歷史 events）→ `dividend_event_list*`（攤平出真實除息日,rule 13 例外過濾 NULL）→ `raw_dividend*`（`as_of = cash_ex_dividend_date`）→ `dividend*`（每列 = 一次除息事件）。
- 新增：`product_revenue_filer_scope`（**唯一時間邊界調整點**,PoC 預設近 5 年）→ `raw_product_revenue_filers`（對每 (ym, market) 打 filers endpoint）→ `product_revenue_filer_list`（攤平出 `(stk_code, ym, report_month DATE)` 事件母體）。
- 改造：`raw_product_revenue` 上游改為 `product_revenue_filer_list`,`as_of = date_to_iso(report_month)`（用月首因 IMMUTABLE 限制,MOPS 同月申報 as_of 落月首月末皆鎖同一次申報）;`product_revenue` view 直接沿用 raw 表的 `report_month DATE`,不再從 JSON 民國年月合成。
- 保留（月營收）：`financial_month_list` + `raw_monthly_revenue*` 不動 — 月營收每月都有公佈,規則性格點恰等於事件母體,為 rule 15 的退化特例。
- `db/poc/README.md` 同步：加入 rule 15、rule 13 例外、新增/移除章節、索引更新。

**副作用**：SQL 檔案數量從 13 個新增擴展為 ~20 個新增（含 filer scope/list、event list、history raw 等）。5 年 default 讓初次 load 只需 ~120 次 filer endpoint 呼叫,MOPS 內部有 24h cache;未來全量掃描只需改 `product_revenue_filer_scope` 一處。

#### v0.0.10 二次補丁：yfinance quarterly 拆兩段 + jsonb null 型別安全

**背景**：PoC schema 建完後對每個 view 跑 `SELECT * LIMIT 1` 隱現兩個問題：

- `financial_yearly_yfinance`：`cannot cast jsonb null to type numeric` — 欄位使用 `->`（回 jsonb）後直接 `::NUMERIC`,遇到 jsonb null 就爆。
- `financial_quarterly_yfinance`：`QueryCanceled: statement timeout` — view 內直接對數百個 (stk_code × quarter) 同步發 HTTP,單一 SELECT 包不住。

**修復**：

- 新增 `raw_quarterly_financials_yfinance`（上游 = `financial_quarter_yfinance_list`），把 HTTP 呼叫從 view 內拆出,落實 [`db/poc/README.md`](db/poc/README.md#financial_quarterly) 早已提醒的「兩段式重構」,同時滿足 rule 1 與 rule 9。
- 重寫 `financial_quarterly_yfinance`：上游改為 `raw_quarterly_financials_yfinance`,本 view 不再發 HTTP,只做 JSON 攤平。欄位完全與 `financial_yearly_yfinance` / `financial_quarterly` (FinMind 版) align。
- 修 `financial_yearly_yfinance`：所有 numeric 欄位一律改走 `->>`（text）再 `::NUMERIC`,jsonb null 會安全轉為 SQL NULL。同步拉齊 `financial_quarterly_yfinance` 的型別安全寫法。
- README：`db/poc/README.md` 章節索引新增 32/33/34（`financial_quarter_yfinance_list` / `raw_quarterly_financials_yfinance` / `financial_quarterly_yfinance`）,同步描述型別安全規範。
- FinMind 版 `financial_quarterly` 不動（保留 backward compatibility，但章節提醒已改寫）;若未來 FinMind 版與 yfinance 同樣受 timeout 影響,可以同樣 pattern 拆兩段。

#### v0.0.10 三次補丁：yearly 財報分流 seed（rule 20）

**背景**：`raw_yearly_financials`（FinMind）與 `raw_yearly_financials_yfinance` 兩張於 v0.0.10 完工後共用同一張 `financial_year_list` 作為上游 seed。但兩邊限流差很多：FinMind免費層 300 req/hr、yfinance 每小時可數千次。共用 seed 意味 pop schema 只能以兩邊都能跟上的保守 doubling limit 進度填充，yfinance 的寬鬆限流優勢白白浪費。

**修復**：

- 新增 `db/poc/financial_year_yfinance_list.sql`，內容完全等同 `financial_year_list`。拆兩張的目的不在邏輯差異，而在兩張對應到不同 `pop.<seed>` 空表，可各自以不同 doubling limit 進度填充，互不阻塞。
- 就地改 `db/poc/raw_yearly_financials_yfinance.sql` 上游從 `financial_year_list` 換為 `financial_year_yfinance_list`。與 rule 18 「新增優先於修改」不衝突：PK、欄位、型別均不變，只換 seed 來源，屬 rule 18 末尾定義的「規格完全相容可就地改寫」例外。
- 新增 **rule 20**（db/poc/README.md）：「不同限流 / 不同資料源的同型態 endpoint 要分流」。與 rule 14（時間維度分 list）、rule 15（事件 vs 連續型分 list）並列，形成完整的 `_list.sql` 切分三軸。
- `db/poc/README.md` 章節索引新增 15 (`financial_year_yfinance_list`)，後面項目編號 +1。
- Pipeline 零改動：`seed_tables` 自動掃所有 `_list.sql`，新 seed 自動被 pick up。
- FinMind 版 `raw_yearly_financials` 不動，仍用 `financial_year_list`，保留 backward compatibility。

#### v0.0.10 四次補丁：`chain_info` 升格為 `chain_info_list`（rule 21）

**背景**：`chain_info` 原本是純正規化 view，對 `raw_chain_info.segments` JSONB 做 3 層 `CROSS JOIN LATERAL`（一列 47 鏈 → ~2200 列公司）。pg_ivm 將 view chain 展開時會把下游每個消費者的 lateral 各自重新推算，間接導致 `raw_chain_info` 背後的 `/api/chain/{ic_code}` 上游被反覆呼叫。

**修法**：`chain_info.sql` → `chain_info_list.sql` rename（SQL 內容不變），讓 `pipeline.py` 把它當 seed 物化到 `pop.chain_info_list`。下游 `company_list` 改讀物化後的表，lateral 只在 seed 填充時算一次。

**新規 rule 21**：展開型純 view 若下游多方消費，要物化成 `_list` 切斷 lateral 傳染。完整課體見 [`db/poc/README.md#rule-21`](db/poc/README.md)。

**附帶**：`batch_size.json` 新增 `chain_info_list=1024`（純 JSON 展開，無 API cost，可大跨步）。

#### v0.0.10 五次補丁：月營收分流 seed（rule 20 實例二）

**背景**：`raw_monthly_revenue`（FinMind `/api/company/{stock_id}/revenue`）與 `raw_monthly_revenue_twse`（TWSE OpenAPI t187ap05 + MOPS t21sc03）兩張 raw view 於 v0.0.9 完工後共用同一張 `financial_month_list` 作上游 seed。FinMind 免費層限流 300 req/hr、而 TWSE OpenAPI 無明顯 quota + MOPS t21sc03 內部有 24h server-side cache。共用 seed 意味 pop schema 只能以兩邊都能跟上的保守 doubling limit 進度填充，TWSE/MOPS 的實際時間優勢白白浪費。以 `batch_size=1/min`、~570k 列月營收事件母體估算，共用 seed 共需 ~396 天才能拉齊。

**修法**：新增 `db/poc/financial_month_twse_list.sql`（內容與 `financial_month_list` 完全一致），`raw_monthly_revenue_twse.sql` 上游從 `financial_month_list` 換為 `financial_month_twse_list`。FinMind 版 `raw_monthly_revenue` 上游不變（仍使用 `financial_month_list`）。並於 rule 20 新增命名慣例與例子2，把本次拆分作為規則的可重現實例寫進文檔。

**附帶**：`batch_size.json` 新增 `financial_month_twse_list=4`（初版起點，後續由 `probe_seed_insert_limit` 推升），`financial_month_list` 保持 `1`（FinMind 安全進度）。實際拉齊時間從 ~396 天壓縮到 ~100 天（TWSE 端以 4/tick 起跑，後續 doubling 可再大幅壓縮）。

### v0.0.9 — 2026-06-29

**Milestone：新增「證交所體系」作為「月營收 / YoY / TTM」的首選替代資料源（patch：加入 MOPS 歷史來源，TTM 完全可計算）**

- 保留原 `GET /api/company/{stock_id}/revenue` (FinMind `TaiwanStockMonthRevenue`) 邏輯不變。
- 新增 `GET /api/company/{stock_id}/revenue/twse`，與原 endpoint **input / output spec 完全一致**，上游改為證交所體系雙來源：
  - 「最新一個月」：TWSE / TPEx OpenAPI t187ap05
    - 上市：`https://openapi.twse.com.tw/v1/opendata/t187ap05_L`（JSON）
    - 上櫃：`https://mopsfin.twse.com.tw/opendata/t187ap05_O.csv`（CSV；TPEx OpenAPI 目前無 `_O` JSON 變體）
  - 「歷史月營收」：公開資訊觀測站 (MOPS)，採用 IFRSs 後每月營業收入彙總表 t21sc03。
    - `https://mopsov.twse.com.tw/nas/t21/{sii|otc}/t21sc03_{民國YYY}_{M}_0.html`
    - 以查詢基準月為起點往回推 26 個月，併發抓取（semaphore = 6）並以 24h TTL cache。
- 設計重點：
  - 自動從 basic 表 `market` 欄位決定走 `_L` (sii) 或 `_O` (otc)；拿不到 basic 時兩市場都試。
  - **今月 YoY**：若 t187ap05 拿到且「最新月 == as_of 本月」則直接取其「營業收入-去年同月增減(%)」；其餘狀況由 MOPS 歷史動態計算。
  - **TTM / TTM YoY**：以 MOPS 歷史 last12 / prev12 加總計算，邏輯與 FinMind 版一樣（`ttm = sum(last12)`、`ttm_yoy = (sum(last12) - sum(prev12)) / sum(prev12) × 100`）。
  - **歷史 as_of**：支援以任意 `as_of=YYYY-MM-DD` 查詢過去年份的月營收 / YoY / TTM，不再局限於「最新一個月」。
  - 單位換算：證交所體系「當月營收」為仟元，×1000 對齊 FinMind `revenue`（元）。
  - 來源錯誤接入 v0.0.2 的 SourceError tracking 機制，遵「查不到 → found=False」原則。
- 適用情境：需跳出 FinMind 免費限額 / 需以「官方」源頭供審計溯源時，可改走 `revenue/twse`。
- 驗證（本機）：
  - 2330（上市）與 5483（上櫃）同一 `as_of` 下、`latest_month_value` / `latest_month_yoy_pct` / `ttm_value` / `ttm_yoy_pct` 與 FinMind 版 endpoint **1:1 完全一致**。
  - 例 2330 as_of=2026-06-29：latest_month=2026/05、416,975,163,000 元、YoY=30.09%、TTM=4,261,521,438,000 元、TTM YoY=27.39%。
  - 例 2330 as_of=2023-12-31（歷史）：latest_month=2023/11、206,026,179,000 元、TTM=2,177,996,217,000 元——均與 FinMind 一致。

### v0.0.8 — 2026-06-29

**Milestone：新增 yfinance 為「歷年股息 / 現金殖利率」的替代資料源**

- 保留原 `GET /api/company/{stock_id}/dividend` (FinMind) 邏輯不變。
- 新增 `GET /api/company/{stock_id}/dividend/yfinance`，與原 endpoint **input / output spec 完全一致**，但來源使用 `yfinance.Ticker("{stock_id}.TW" 或 ".TWO").dividends`。
- 設計重點：
  - 自動從 basic 表讀取 `market` 欄位以決定 `.TW` / `.TWO` 後綴。
  - `Ticker.dividends` 回傳「除息日→每股現金股利」 Series，在 source 層就轉為與 FinMind `TaiwanStockDividend` 同欄位 rows，使 service 層 `_pick_dividend` 零分支共用。
  - yfinance 不提供「股票股利」「公告日」「現金股利發放日」：對應欄位為 `null` / 0，endpoint description 中明示。
  - 1 小時 TTL 快取；以 `asyncio.to_thread` 包裝避免阻塞 event loop。
  - 來源錯誤接入 v0.0.2 的 SourceError tracking 機制，遵「查不到 → found=False」原則。
- 適用情境：需跳出 FinMind 免費限額、或需取單一股票的長期股利歷史時，可改走 yfinance 版本。
- 驗證：2330 以 yfinance vs FinMind 同 as_of 比對，現金股利金額 / 除息日等 picked dividend block 主要欄位一致；股票股利為 0（yfinance 不提供）、公告日 / 發放日為 null。

### v0.0.6 — 2026-06-20

**Milestone：新增 yfinance 為 EPS / 淨利 / 營業利潤率的替代資料源**

- 保留原 `GET /api/company/{stock_id}/financials` (FinMind) 邏輯不變。
- 新增 `GET /api/company/{stock_id}/financials/yfinance`，與原 endpoint **input / output spec 完全一致**，但來源使用 `yfinance.Ticker("{stock_id}.TW" 或 ".TWO")` 的 `quarterly_financials`。
- 設計重點：
  - 自動從 basic 表讀取 `market` 欄位以決定 `.TW` / `.TWO` 後綴。
  - yfinance 台股 quarterly 數值已是「單季值」（與 FinMind 同結構），內建限 NaN / 缺值跳過。
  - 複用 service 層原有的 `_build_quarter_map` / `_ttm_value` 計算函式（零分支）。
  - 1 小時 TTL 快取；以 `asyncio.to_thread` 包裝避免阻塞 event loop。
  - 來源錯誤接入 v0.0.2 的 SourceError tracking 機制，遵「查不到 → found=False」原則。
- 驗證：2330.TW 新 endpoint vs FinMind 原 endpoint TTM net_income 誤差 < 1%、營業利潤率幾乎一致 (53.31% 對 53.31%)、revenue_ttm 完全一致。
- yfinance 在台股個別季 EPS 有 NaN 是已知限制，跳過後「不足 4 季」保護會讓 TTM EPS 回 null，以避免誤導。

### v0.0.5 — 2026-06-20

**Milestone：驗證 Perplexity Computer 可作為軟體工程師執行 Github PR 流程**

- 版本號 v0.0.4 → **v0.0.5**。
- 驗證 Perplexity Computer 可獨立完成「建立 feature branch → 編輯檔案 → commit → push → 用 GitHub API 發 PR」全流程。
- 透過安全憑證 vault 以 `jeff-perplexity-bot` 名義操作，PAT 不再經由對話傳遞。

### v0.0.4 — 2026-06-20

**Milestone：與 POC 版本一致性確認 + Github PR-based 開發流程啟用**

- 確認 GitHub repo `app/`、`static/`、`requirements.txt` 與 Perplexity Computer POC 版本逐檔一致（除 `__pycache__` 外無差異）。
- 本機 `uvicorn app.main:app --host 0.0.0.0 --port 5000` 啟動成功，煙霧測試通過：
  - `/api/health` 回報 icchain 已載入 47 條鏈、2199 家公司
  - `/api/search?q=2330` 模糊搜尋正常
  - `/api/company/2330/basic` 取得 TWSE/TPEx 基本資料正常
  - `/api/company/2330?as_of=2024-12-31` 聚合查詢 + 日期回溯正常
  - `/api/company/2330/product-revenue` MOPS 產品比重正常
  - `/api/chain/D000` 產業鏈查詢正常
- 啟用 **Github PR-based 開發流程**：往後對「台灣上市櫃公司查詢平台」的所有異動皆走 feature branch + Pull Request 流程，方便逐次審查 diff。
- README 加入版本紀錄章節與完整 endpoint 列表（補上 per-source endpoint 與 product-revenue endpoint）。

### v0.0.3 — 之前版本

- 加入 `db/` 資料夾：PostgreSQL 同步 schema、views（pg_ivm）、populated plan、原始層 raw 表設計。
- 加入 schema creation、financial statement、pg_ivm extension。
- 強化 not found 穩定性與 log。

### v0.0.2 — 之前版本

- 來源錯誤追蹤機制：每個 endpoint 在源頭（TWSE/TPEx/FinMind/GCIS/MOPS）遭反爬/限流時，回應自動帶 `source_errors` 並將 `found=False`；FastAPI 也會 log 出 status code 與錯誤訊息。
- 主要產品比重支援 `as_of` 日期回溯查詢（MOPS `ajax_t05st08_all` 逐月回溯最近申報期）。
- 產業鏈 segments 改為彈性結構（streams list），不再硬編「上/中/下游」三段。

### v0.0.1 — 初版

- TWSE / TPEx / FinMind / 經濟部商工 API 整合。
- 6 個 per-source endpoint + 1 個聚合 endpoint。
- 櫃買中心產業價值鏈 47 鏈背景擷取與快取。
- 前端（純 HTML/CSS/JS）查詢介面。


# DB Construct Flow

見 [`SETUP.md`](SETUP.md)：(4) `create_views()` → (8) `create_mat_views()` → (9) `probe_all_throughput()` → `setup_schedules()`。

# 持續精進：

執行 verify_questions/README.md 這裡的 AI 指令，可以的話同步思考流程文件哪裡可以寫得更好。每一輪完整的循環就要 git commit push 做一次 CI check (如指令 8 所示) ，讓我做 Review，如果 CI 有失敗的 Check 要進行修復。

持續此循環至少30次。

使用此 mac 指令來避免休眠：`caffeinate -dimsu -t 86400`

# Issues 修復：

開始修復 verify_questions/LEDGER.md 提到的尚未closed 的 Issues。每修復完成一個就要 git commit push 做一次 CI check，如果 CI 有失敗的 Check 要進行修復。

使用此 mac 指令來避免休眠：`caffeinate -dimsu -t 86400`

# 檢核方式精進：

執行一次 verify_questions/README.md 這裡的 AI 指令，可以的話同步思考流程文件 (verify_questions/README.md or verify_questions/DATA_QUALITY_DIMENSIONS.md) 哪裡可以寫得更好，讓前視偏誤的問題可以被系統性的解決。必要的話，拉出一個獨立的系統性流程來解決前視偏誤的問題。

研發完成以後，請發 PR 到 enhance/data_quality 這個分支 (先不要合併，要等我 Review)

以下是一些解決此問題的方法，請你深入研究並理解：

投資資料庫設計上避免前視偏誤的核心，是採用 Point-in-Time（PIT，時間點）架構，確保在歷史任一時間點查詢時，只能取得「當下已經公開且生效」的資料版本，而非事後重編或未來才公布的資訊。 [1] (https://www.tejwin.com/insight/%E4%BB%80%E9%BA%BC%E6%98%AF%E5%89%8D%E8%A6%96%E5%81%8F%E8%AA%A4%EF%BC%9F/), [2] (https://finlab.finance/glossary/look-ahead-bias), [3] (https://today.line.me/tw/v3/article/Oplzrkm)

1. 雙時間戳設計（As-Of Time 與 Valid/Event Time）

• 事件時間（Event / Period Time）：資料所代表的歸屬期間或發生日，例如財報季別（如 2025Q3）、除權息基準日或交易日。
• 生效／公告時間（Known / Publication Time）：市場實際取得該資訊的時間戳，例如財報申報日、重大訊息公告時間或盤後收盤時間。 [1] (https://algolabhk.com/zh-TW/blogs/look-ahead-bias-prevention-guide), [2] (https://today.line.me/tw/v3/article/Oplzrkm), [3] (https://finlab.finance/glossary/look-ahead-bias)
• 查詢原則：回測決策時點 T，僅允許撈取 Known_Time <= T 的紀錄，嚴禁直接以 Period_End_Date 作為可用日期。 [1] (https://finlab.finance/glossary/look-ahead-bias), [2] (https://algolabhk.com/zh-TW/blogs/look-ahead-bias-prevention-guide)

2. 保留歷史版本，不覆寫重編資料

• 財報重編與修正：公司後續重編財報或修正數據時，資料庫應新增一筆具新 Known_Time 的版本紀錄，而非直接 UPDATE 覆蓋舊值。 [1] (https://medium.com/statementdog-engineering/the-common-mistakes-when-backtesting-your-investment-strategies-f7bf1a080d80), [2] (https://today.line.me/tw/v3/article/Oplzrkm)
• 企業行動還原（Splits / Dividends / 減資）：股票分割、減資或配息會改變歷史價格序列。設計上應分開儲存「原始成交／參考價」與「還原權值序列」，並明確記錄還原基準與生效時點，避免用未發生時的除權息調整去影響早期訊號生成。 [1] (https://medium.com/statementdog-engineering/the-common-mistakes-when-backtesting-your-investment-strategies-f7bf1a080d80)

3. 處理不同資料頻率與盤中／盤後邊界

• 頻率對齊：日頻行情、月營收、季報、分析師預估更新頻率不同，需透過「公告日對齊」將低頻資料映射到高頻交易日曆，避免跨期提前引用。 [1] (https://today.line.me/tw/v3/article/Oplzrkm), [2] (https://finlab.finance/glossary/look-ahead-bias)
• 時間精細度：若涉及盤中或收盤價交易，需區分「盤中可取得資訊」與「收盤後才確定的收盤價／法人籌碼」，防止用當日收盤價產生當日交易訊號。 [1] (https://www.tejwin.com/insight/%E4%BB%80%E9%BA%BC%E6%98%AF%E5%89%8D%E8%A6%96%E5%81%8F%E8%AA%A4%EF%BC%9F/), [2] (https://algolabhk.com/zh-TW/blogs/look-ahead-bias-prevention-guide)

4. 避免實體與指數成分股的「事後視角」

• 股票代碼與公司沿革：公司更名、改制或股號變更應以主鍵映射與有效區間管理，避免因代碼異動造成資料錯置或遺漏。 [1] (https://medium.com/statementdog-engineering/the-common-mistakes-when-backtesting-your-investment-strategies-f7bf1a080d80)
• 指數成分股歷史：若回測以特定指數成分股為標的，應記錄成分股「納入日」與「剔除日」，查詢歷史時只取當下在成分股名單內的標的。
實務上若不想自行維護 PIT 邏輯與財報重編版本，可參考具備 PIT 架構的資料服務（如 TEJ台灣經濟新報 或申報日對齊機制的量化資料平台），並搭配嚴謹的回測檢核（如 Mr.Market市場先生 整理的回測防雷要點）。 [1] (https://rich01.com/limitation-of-backtesting/), [2] (https://www.tejwin.com/insight/%E4%BB%80%E9%BA%BC%E6%98%AF%E5%89%8D%E8%A6%96%E5%81%8F%E8%AA%A4%EF%BC%9F/), [3] (https://finlab.finance/glossary/look-ahead-bias), [4] (https://today.line.me/tw/v3/article/Oplzrkm)