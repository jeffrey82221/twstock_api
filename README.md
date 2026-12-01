# 測試指南

測試依模組與執行需求分資料夾；`.github/workflows/test-all.yml` 對每個測試資料夾設有獨立 job，pull request 時都會執行。`tests/conftest.py` 提供共用 fixture，`pytest.ini` 註冊全域 marker。

## 測試資料夾與 workflow jobs

| 資料夾 | 範圍 | PR workflow | 潛在失敗原因（程式碼） | 排障方針 |
| --- | --- | --- | --- | --- |
| `tests/source/` | 資料源解析、轉換、查詢與 cache | `test-source` | parser、欄位映射、日期／單位轉換或 fallback/cache 邏輯錯誤 | 對照 fixture 與來源模組，修正解析或資料處理規則 |
| `tests/endpoint/` | FastAPI route 與 HTTP response | `test-endpoint` | route、參數驗證、錯誤映射或 response schema 不符 | 檢查 `app/main.py` 的 route 和 schema，修正狀態碼或回應欄位 |
| `tests/db_demo/` | db-demo 管理端點及輔助功能 | `test-db-demo` | 認證、OpenAPI 重試、資料庫統計或 job 執行邏輯錯誤 | 沿失敗功能檢查 `db_demo/` 對應模組與依賴邊界 |
| `tests/pipeline/` | Pipeline 初始化行為 | `test-pipeline` | 初始化例外被吞掉，或略過初始化的選項失效 | 檢查 `Pipeline.__init__` 的 `setup_db` 分支與例外傳遞 |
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

`tests/upstream/test_upstream_contracts.py` 驗證 TWSE、TPEx、FinMind、GCIS、MOPS、IC Chain、yfinance、外資持股、法人買賣、OHLCV 與 valuation 的官方 response shape。此測試會連線至上游服務，可能受 rate limit、暫時 outage 或上游資料變動影響；`test-upstream` workflow job 會在每次 PR 自動執行。本機執行方式：

```bash
RUN_UPSTREAM_CONTRACT_TESTS=1 pytest tests/upstream/ -m upstream_contract -q
```

Live contract 應驗證 HTTP status、JSON／CSV／HTML 類型、頂層結構、至少一筆資料及 endpoint 必要欄位；錯誤訊息應包含 URL、dataset／參數、缺少欄位與實際 schema，且不可把 outage、空交易日或 rate limit 誤判為 spec change。

## SQL 測試

新增或修改 `db/poc/*.sql` 前，先閱讀 [`db/poc/README.md`](db/poc/README.md) 的規則；完成後同步更新對應 view 說明。SQL 測試位於 `tests/sql/`，workflow 的 `test-sql` job 會執行整個資料夾：

1. **View 可建立性**（`test_sql_view_creation.py`）：在 pgserver mock database 建立每個 view，確認 SQL 語法與依賴物件。
2. **Table 級 lineage**（`test_sql_table_lineage_consistency.py`）：比對 `pg_tool.get_dependent_views` 的 catalog 結果與 `tools/render_lineagex.py` 的靜態分析結果。
3. **欄位級 lineage**（`test_sql_column_lineage_coverage.py`）：檢查有上游 view 的欄位是否在 LineageX output 中有上游欄位來源。若失敗，調整 SQL 或清楚說明常數／計算欄位等限制，不要壓制錯誤。

可在本機執行全部 SQL 檢查：`pytest tests/sql/ -v`。`tests/live_sql/test_sql_select_one_row.py` 則逐一對 `poc.*` view 執行 `SELECT ... LIMIT 1`，驗證 HTTP 呼叫鏈能取得真實資料；此測試需要 pgsql-http、`host.docker.internal` 指向本機，以及可啟動的 `app/main.py`。workflow 的 `test-live-sql` job 會執行它。

```bash
RUN_POC_VIEW_SELECT_TESTS=1 pytest -m poc_view_select tests/live_sql/ -v
```

新增或修改 SQL 後，需回報三項靜態／mock SQL 檢查的結果與具體 view／欄位；若 SQL 規則有通用變更，請同步更新 `db/poc/README.md`。

## 其他測試模組

- `tests/db_demo/test_db_demo_review_fixes.py`：db-demo 認證、DAG metadata、OpenAPI 重試、row-count snapshot 與 job subprocess 輸出。
- `tests/pipeline/test_pipeline_setup.py`：Pipeline 初始化錯誤傳遞與略過資料庫初始化。
- `tests/pg_tool/test_pg_tool_view_columns.py`：table/view 欄位順序、schema 參數及不存在物件。
- `tests/pg_tool/test_pg_tool_view_dependencies.py`：view 相依關係、遞迴層級、materialized view 與無關物件隔離。

# Data Pipeline 串接測試方式


## (1) 安裝 python 環境

```bash
python3 -m pip install virtualenv
python3 -m virtualenv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
## (2) 執行單元測試

與 CI（`.github/workflows/test-all.yml`）相同的測試項目：

```bash
source .venv/bin/activate

# 離線測試（不需網路）
pytest tests/db_demo/ -q
pytest tests/source/ -q
pytest tests/endpoint/ -q
pytest tests/pipeline/ -q
pytest tests/pg_tool/ -q

# SQL 測試：需要 host.docker.internal 指向本機（只需設定一次）
grep -q "host.docker.internal" /etc/hosts || \
  sudo sh -c 'echo "127.0.0.1 host.docker.internal" >> /etc/hosts'
pytest tests/sql/ -q

# Live 端對端測試：會自動在背景啟動 app/main.py (port 5002) 並實際呼叫外部資料來源，較慢
RUN_POC_VIEW_SELECT_TESTS=1 pytest tests/live_sql/ -vv

# 上游官方 API 回應格式契約測試（需網路）
RUN_UPSTREAM_CONTRACT_TESTS=1 pytest tests/upstream/ -m upstream_contract -q
```

## (3) 啟動資料庫

```bash
cd db_start
docker compose up
```

## (4) 建立 poc 資料流

```python
from pipeline import Pipeline
p = Pipeline()
p.create_views()
```

透過 create views 確認 SQL 語法皆正確且可運行。


## (5) 啟動資料抓取 API

```bash
source .venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 5002
```

## (6) 建立 Postgres MCP

把 `server.py`（FastMCP，唯讀）註冊成 Claude Code 的 MCP server，讓 Claude 在開發 pipeline 時可以直接查 schema、view 欄位與資料內容。Claude Code 會用 stdio 自己啟動這個 server，不必另外開 port 或常駐 process。

前置條件：已完成步驟 (1) 的 `.venv`，且步驟 (3) 的資料庫正在執行（`server.py` 透過 `pg_tool.py` 連 `postgresql://postgres:postgres@localhost:5432/app_db`）。

**1. 註冊 MCP（在專案根目錄執行，只需做一次）**

```bash
claude mcp add --scope local twstock-db -e DB_MAX_ROWS=1000 -- \
  "$(pwd)/.venv/bin/fastmcp" run "$(pwd)/server.py:mcp"
```

- `--scope local`：只對「你本機的這個專案目錄」生效，設定寫在 `~/.claude.json`，不會進 git。
- `fastmcp run server.py:mcp` 預設使用 stdio transport；`python server.py` 效果相同。需要用 HTTP 提供服務時，改執行 `MCP_TRANSPORT=http PORT=8000 python server.py`。
- `DB_MAX_ROWS` 是 `select` tool 的預設回傳筆數（單次上限 10000）。

**2. 確認連線**

```bash
claude mcp get twstock-db   # 應顯示 Status: ✔ Connected
```

在這個專案目錄啟動 Claude Code（CLI 或 VSCode 開啟此 workspace）後，輸入 `/mcp` 也能看到 `twstock-db` 已連線。若顯示失敗，先檢查 `docker ps` 裡的 `postgres-db` 是否為 healthy。

**3. 可用的 tools**

| Tool | 用途 |
| --- | --- |
| `list_schemas` | 列出所有非系統 schema（如 `poc`、`pop`、`custom`、`cron`） |
| `list_tables(schema)` | 列出 schema 內的 table / view |
| `describe_table(table_name, schema)` | 欄位名稱、型別、nullable、default |
| `select(sql, limit)` | 執行單一 `SELECT` / `WITH` 查詢；含 DML/DDL 關鍵字或 `;` 的查詢會被拒絕 |

爬取控制（`pop` 的 seed table `*_list` 由 pg_cron 每 `period_seconds` 從 `hidden` 灌 `row_cnt` 筆，下游 IMMV 隨之呼叫 API；排程沿用 `Pipeline.schedule_seed_table_refresh`，與步驟 (9) 的 `setup_schedules` 是同一組 job）：

| Tool | 用途 |
| --- | --- |
| `crawl_status(lookback_minutes)` | 每個 seed table 的排程、pop 筆數、時間窗內成功/失敗次數、新增筆數與每小時速率、最後錯誤 |
| `crawl_runs(table, limit, only_failed)` | 某個 seed table 最近的 cron 執行紀錄 |
| `crawl_pop_tables()` | `pop` 每張 seed table 與下游 IMMV 的實際筆數 |
| `crawl_recommendations()` | 讀取 `throughput_config.json` / `batch_size.json` 的量測建議值 |
| `crawl_backlog(table, row_cnt)` | 該 seed 還剩多少待爬，以及每次 cron tick 選列（hidden EXCEPT pop）的 DB 成本 |
| `http_stats(minutes)` | 各 endpoint 實際請求數、重複請求（同 URL 打多次）、2xx/404/5xx、平均耗時與 cache 筆數 |
| `pop_raw_quality()` | 各 `raw_*` 的可用率（NULL / found=false 比例與 source 分佈），找出白爬的資料 |
| `crawl_set_schedule(table, period_seconds, row_cnt)` | **寫入**：建立或更新該表的爬取排程 |
| `crawl_pause(table)` | **寫入**：停止該表的爬取排程（已灌的資料保留） |
| `crawl_delete_rows(table, filters, dry_run)` | **寫入**（`dry_run=false` 時）：刪除符合條件的 seed 列以便重爬；先把已存的回應 pin 進 `http_cache`，並驗證下游 IMMV 沒留下孤兒列，否則 rollback。原理與實測見 [`verify_questions/README.md` §10.3](verify_questions/README.md#103-重爬工具與實測2026-11-25指令-0) |
| `http_cache_evict(url_like, dry_run)` | **寫入**（`dry_run=false` 時）：清掉 URL 符合 LIKE 樣式的 `job_control.http_cache`（樣式須含 `/api/` 與股票代號或日期） |

Schema 維護（改完 `db/poc/*.sql` 後使用；對應 `Pipeline.create_views` / `pop_definition_drift` / `update_mat_views`）：

| Tool | 用途 |
| --- | --- |
| `poc_rebuild_views()` | **寫入**：整個重建 poc schema 的 view（poc 不存資料，可安全重建） |
| `pop_check_definitions(names, only_drifted)` | 比對 pop 物件與目前 SQL：`ok` / `changed` / `missing` / `invalid_sql` |
| `pop_update_mat_views(names, dry_run)` | 只更新有變動的 pop 物件；預設 `dry_run=true` 只列計畫。seed 只換 `hidden` view、資料保留；IMMV 以 DROP + `create_immv` 重建（會對既有 seed rows 重打 API） |

**4. 使用範例（直接對 Claude 說）**

- 「列出 poc schema 所有 view，並說明 `financial_quarterly_yfinance` 的欄位」
- 「看一下目前爬取狀況，失敗率高的 list table 把 row_cnt 調小」
- 「`company_list` 爬完了嗎？爬完就把它的排程停掉」
- 「`pop` 裡每張 materialized view 各有幾筆資料？」

注意：`poc.raw_*` 等 view 在 SELECT 時會透過 `custom.http_get_content` 呼叫步驟 (7) 的 API（port 5002）。API 沒啟動時查詢會拿到 NULL 或失敗；即使 API 有啟動，查詢也可能很慢。看資料內容時優先查 `pop` 的 materialized view，查 `poc` view 時務必帶小的 `limit`。

**安全性說明**：`crawl_set_schedule` / `crawl_pause` 會修改 `cron.job`；`crawl_insert_filtered`、`crawl_delete_rows`、`http_cache_evict`、`pop_update_mat_views` 在 `dry_run=false` 時會寫入，`poc_rebuild_views` 會重建 poc schema；其餘 tool 唯讀。`select` 的唯讀保護只靠 `server.py` 的 SQL 白名單，連線本身用的是 `postgres` superuser，也沒有 statement timeout 或 connection pool。因此只適合本機開發使用，不要對外開放或指向正式資料庫。

**移除**：`claude mcp remove twstock-db -s local`



## (7) 欄位血緣分析

```bash
python tools/render_lineagex.py
```

使用血緣分析工具，觀察產出的column level lineage (`data/lineagex/output.json`) 是否有新增的 SQL 沒有上，或 column 沒有上游 column 的狀況，有的話請剖析原因並調整 SQL 寫法來避免。

這能幫助資料庫內容的理解。


## (8) 實測 pop 實體資料流 爬取速度 

建立 incrementally 更新的 materialized view 並開始嘗試 insert 資料

```python
from pipeline import Pipeline
p = Pipeline()
p.create_mat_views()
p.probe_all()
```

## (9) 建立資料爬取 Cronjobs

```python
from pipeline import Pipeline
p = Pipeline()
p.probe_all_throughput()
p.setup_schedules()
```

## (10) 資料爬取狀況監測網頁

```bash
source .venv/bin/activate
uvicorn db_demo.main:app --host 0.0.0.0 --port 5100
```

> **新增 seed 上線前的檢查**：新的 `_list.sql`（例如 v0.0.11 新增的 8 個）第一次要正式讓 cronjob
> 大量拉資料前，務必先跑過 step (7) 的 `probe_all_throughput()`（或針對單一新 seed 呼叫
> `p.probe_seed_insert_throughput(table=<seed_name>)`），讓 `throughput_config.json` 有實測出的
> `(period_seconds, row_cnt)`；否則 `setup_schedules()` 只會退回使用 `batch_size.json` 裡的保守猜測值
> 或呼叫端傳入的預設值，長期跑下可能過度保守（回填太慢）或過度激進（觸發上游 rate limit）。
>
> 排程建立後可用 `p.prune_and_report_seed_cron_jobs()` 檢查各 seed 最近一段時間的實際 insert 量，
> 找出「已回填完畢、cron 一直 insert 0 列」的 seed 並自動 unschedule，避免空轉浪費排程資源。

## (11) MCP 資料分析測試


**前置條件**

- 步驟 (3) 的 Postgres 正在執行，步驟 (5) 的 API（port 5002）已啟動
- 步驟 (6) 已註冊 MCP，`claude mcp get twstock-db` 顯示 `✔ Connected`
- 步驟 (8) 已跑過 `create_mat_views()`，`pop` schema 已存在

以下每一步都是在此專案目錄的 Claude Code 對話中輸入的 prompt。請依序執行：後面的步驟會用到前面步驟的狀態。


**Test 1：Backlog 量測（唯讀，對應 `Pipeline._build_seed_insert_sql`）**

> 用 `crawl_backlog` 量測 `company_valuation_monthly_list` 和 `finmind_news_monthly_list` 還剩多少待爬，以及每次 tick 選列要花多少 ms。

- 預期呼叫：`crawl_backlog` 兩次
- 通過條件：回傳 `pop_rows`、`pending`、`tick_select_ms`；`pending` 約等於 `hidden` 筆數減去 `pop` 筆數。可另外請 Claude 用 `select` 驗算：`SELECT count(*) FROM hidden.company_valuation_monthly_list`

**Test 2：條件式優先爬取（dry run → 實際寫入）**

> 我想分析台積電（2330）最近的新聞。先用 `crawl_insert_filtered` 對 `finmind_news_monthly_list` 以 `{"stk_code": "2330"}` 做 dry run，告訴我待爬筆數和預設的排序欄位；確認沒問題後用 `row_cnt=3`、`dry_run=false` 實際 insert，然後好了以後幫我找出2330最新新聞。


**Test 3：端到端資料分析**

> 我想比較 2330 和 2317 最近 12 個月的估值變化。請先確認 `pop.company_valuation` 有沒有這兩檔的資料；不夠的話用 `crawl_insert_filtered` 對 上游資料做補爬，爬完後用 `select` 查出兩檔每月的本益比（`per`）、殖利率（`dividend_yield_pct`）、股價淨值比（`pbr`），並整理成表格。最後用 `pop_raw_quality` 告訴我 `raw_company_valuation` 的可用率。


- 這一步驗證 MCP 的主要使用情境：AI 分析時發現資料不足，只優先爬取與問題相關的列，不必等 cron 依序輪到
- 取樣日（每月 5 日）遇到週末或休市日時，`/api/company-valuation` 會回溯到最近交易日，所以每個月都應該有值，並以 `data_date` 標示實際交易日（例如 2026-09-05 是週六，實際資料日為 2026-09-04）。`raw_company_valuation` 若仍有 NULL，表示上游失敗（HTTP 502），不是非交易日造成的。


**Test 4：端到端資料分析**

> 我想比較 2330 和 2317 最近 7 天的 K-line data。

It must include columns ['open', 'high', 'low', 'close']. volume and amount are optional.

先確認哪個 pop 裡面的表適合做此研究，然後觀察資料是否已入庫，
沒有的話用 `crawl_insert_filtered` 來補資料。



# TWStock Query · 台灣上市櫃公司查詢平台

> **Version: v0.0.11**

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


# DB Contruct Flow 

1. Create POC Views `Pipeline().create_view()`

2. Create Materialized Views `Pipeline().create_mat_view()`

3. Probe Limit Count `Pipeline().probe_all_throughput()`

4. Setup 1 minute Schedules `Pipeline().setup_schedules()`


# 持續精進：

執行 verify_questions/README.md 這裡的 AI 指令，可以的話同步思考流程文件哪裡可以寫得更好。每一輪完整的循環就要 git commit push 做一次 CI check (如指令 8 所示) ，讓我做 Review，如果 CI 有失敗的 Check 要進行修復。

持續此循環至少30次。

使用此 mac 指令來避免休眠：`caffeinate -dimsu -t 86400`

# Issues 修復：

開始修復 verify_questions/LEDGER.md 提到的尚未closed 的 Issues。每修復完成一個就要 git commit push 做一次 CI check，如果 CI 有失敗的 Check 要進行修復。

使用此 mac 指令來避免休眠：`caffeinate -dimsu -t 86400`

# 檢核方式精進：

執行一次 verify_questions/README.md 這裡的 AI 指令，可以的話同步思考流程文件 (verify_questions/README.md or verify_questions/DATA_QUALITY_DIMENSIONS.md) 哪裡可以寫得更好，讓前視偏誤的問題可以被系統性的解決。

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
如果你想進一步落地，可以告訴我：
• 你打算儲存的資料類型（例如台股／美股日K、財報、籌碼、新聞或另類數據）
• 預計使用的資料庫系統（例如 PostgreSQL、TimescaleDB、ClickHouse 或 Parquet 檔案湖）
我可以幫你設計對應的 資料表 Schema 與 PIT 查詢 SQL 範例。
