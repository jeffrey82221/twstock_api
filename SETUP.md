# SETUP：從零建立本機環境

本文件說明如何從空的 Docker（沒有 container、沒有 volume）建立 Postgres，以及 `poc`、`pop`、`hidden` 三個 schema，再接上 API、MCP、排程與監測頁。步驟編號 (1)–(11) 會被 [`verify_questions/README.md`](verify_questions/README.md) 與 issue 引用（例如「步驟 (3)(5)(6)(8)」），所以不要重新編號。

2026-12-05 在清空 Docker 的狀態下照本文件跑過一次：步驟 (1)、(3)、(4)、(5)、(6)、(8) 全部成功，結果見各步驟的「驗證」。

## 總覽

| schema | 是什麼 | 由誰建立 |
| --- | --- | --- |
| `custom`、`job_control` | HTTP 呼叫函式、`http_cache`／`http_log`／`http_config`／`fetch_record` | `db/setting.sql`；`Pipeline()` 初始化時自動執行 |
| `poc` | 研發層：每個 `db/poc/*.sql` 一個 view，SELECT 時才打 API，不存資料 | 步驟 (4) `create_views()` |
| `pop` | 生產層：`*_list` seed table（逐步 insert）＋下游 IMMV（pg_ivm，insert 時打 API 並把結果存下來） | 步驟 (8) `create_mat_views()` |
| `hidden` | 每個 seed 的「母體」view；cron／`crawl_insert_filtered` 從這裡挑還沒進 `pop` 的列 insert 到 `pop.<seed>` | 步驟 (8) `create_mat_views()` |

最短路徑（只要資料庫結構，不爬資料）：

```bash
python3 -m virtualenv .venv && .venv/bin/pip install -r requirements.txt      # (1)
(cd db_start && docker compose up -d --build)                                 # (3)
.venv/bin/python -c "from pipeline import Pipeline; Pipeline().create_views()"     # (4) poc
.venv/bin/python -c "from pipeline import Pipeline; Pipeline().create_mat_views()" # (8) pop + hidden
```

之後要爬資料時再做 (5) API、(9) 排程。要讓 Claude 查資料庫時做 (6)。

前置條件：

- Docker Desktop 正在執行。
- Python 3.11（與 CI 相同）。
- macOS：`/etc/hosts` 要有 `127.0.0.1 host.docker.internal`（SQL 測試與部分工具從主機連這個名稱，見步驟 (2)）。container 內的 `host.docker.internal` 由 Docker Desktop 解析，指向主機上 port 5002 的 API。

## (1) 安裝 python 環境

```bash
python3 -m pip install virtualenv
python3 -m virtualenv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

驗證：`ls .venv/bin | grep -E 'uvicorn|fastmcp|pytest'` 三個都在。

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

`tests/sql/` 用 pgserver 開一個臨時 DB，不碰步驟 (3) 的資料庫。記憶體不足時 pgserver 會被 macOS 砍掉（`initdb: program "postgres" is needed` 或 `pg_ctl ... died with SIGKILL`），等記憶體恢復再跑。

## (3) 啟動資料庫

```bash
cd db_start
docker compose up -d --build
```

- 第一次會 build `postgres_http_db` image（Postgres＋`http`、`pg_ivm`、`pg_cron` extension），約 1–2 分鐘。
- `-d` 在背景執行；不加 `-d` 會占住終端機，關掉就停。
- 資料存在 docker volume `db_start_pgdata`。`docker compose down` 會保留資料；`docker compose down -v` 或刪 volume 才會清空，清空後要從步驟 (4) 重來。
- pgAdmin 在 http://localhost:5050（`admin@example.com`／`yourpassword`）。

驗證：等 container 變成 healthy 再往下做。

```bash
until docker ps --filter name=postgres-db --filter health=healthy -q | grep -q .; do sleep 3; done
docker exec postgres-db psql -U postgres -d app_db -Atc "SELECT extname, extversion FROM pg_extension ORDER BY 1"
# http 1.7、pg_cron 1.6、pg_ivm 1.17、plpgsql 1.0
```

## (4) 建立 poc 資料流

```python
from pipeline import Pipeline
p = Pipeline()      # 會先執行 db/setting.sql：建立 custom、job_control 與 extension
p.create_views()    # DROP SCHEMA poc CASCADE 後依 DAG 順序重建所有 view
```

透過 create views 確認 SQL 語法皆正確且可運行。建立 view 不會打 API，所以不需要先啟動步驟 (5)。

驗證：`poc` 的 view 數等於 `db/poc/*.sql` 的檔數（2026-12-05 為 70；2026-12-20 v0.0.12 加 TAIFEX 後為 73；2026-12-24 v0.0.13 加 MOPS 重大訊息後為 76；2026-12-25 v0.0.14 加登記工廠名錄後為 79；2026-12-26 v0.0.15 加美國殖利率與 WTI 後為 82；v0.0.17 加臺指 VIX 試算值後為 85；v0.0.18 加美國 HS4 進出口後為 88；v0.0.19 加 UN Comtrade 後為 92；v0.0.20 加歐噴公告歷史庫後為 96；v0.0.21 加 SEC EDGAR 後為 103；v0.0.23 加 SEC 申報文字後為 112；v0.0.24 加公司登記歷史後為 117；v0.0.25 加 Finnhub 美股新聞後為 121；v0.0.26 加 SEC 年報後為 127；v0.0.27 加美股日線與估值後為 134；2027-01-02 加美股歷史日線、S&P 500 成分股財報與全上市清單後為 148）。

```bash
ls db/poc/*.sql | wc -l
docker exec postgres-db psql -U postgres -d app_db -Atc \
  "SELECT count(*) FROM pg_views WHERE schemaname = 'poc'"
```

## (5) 啟動資料抓取 API

```bash
source .venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 5002
```

驗證：`curl -s -o /dev/null -w '%{http_code}\n' http://localhost:5002/api/health` 回 `200`。

`poc` view 的 SELECT、`pop` seed 的 insert（含刪除，見 [`verify_questions/README.md` §10.3](verify_questions/README.md#103-重爬工具與實測2026-11-25指令-0)）都會從 container 內打 `http://host.docker.internal:5002`。API 沒啟動時這些操作會失敗，不會寫入。上游失敗（5xx、逾時）的 seed 列也不會寫入，會記在 `job_control.seed_failure` 稍後自動重試；重建 IMMV（`pop_update_mat_views`）會先讀完全部回應才換表，有失敗就保留舊表並列出網址。

## (6) 建立 Postgres MCP

把 `server.py`（FastMCP，唯讀）註冊成 Claude Code 的 MCP server，讓 Claude 在開發 pipeline 時可以直接查 schema、view 欄位與資料內容。Claude Code 會用 stdio 自己啟動這個 server，不必另外開 port 或常駐 process。

前置條件：已完成步驟 (1) 的 `.venv`，且步驟 (3) 的資料庫正在執行（`server.py` 透過 `pg_tool.py` 連 `postgresql://postgres:postgres@localhost:5432/app_db`）。

**1. 註冊 MCP（在專案根目錄執行，只需做一次）**

```bash
claude mcp add --scope local twstock-db -e DB_MAX_ROWS=1000 -- \
  "$(pwd)/.venv/bin/fastmcp" run "$(pwd)/server.py:mcp"
```

- `--scope local`：只對「你本機的這個專案目錄」生效，設定寫在 `~/.claude.json`，不會進 git。重建 `.venv` 不必重新註冊（路徑相同）；刪掉 `~/.claude.json` 的專案設定才要。
- `fastmcp run server.py:mcp` 預設使用 stdio transport；`python server.py` 效果相同。需要用 HTTP 提供服務時，改執行 `MCP_TRANSPORT=http PORT=8000 python server.py`。
- `DB_MAX_ROWS` 是 `select` tool 的預設回傳筆數（單次上限 10000）。

**2. 確認連線**

```bash
claude mcp get twstock-db   # 應顯示 Status: ✔ Connected
```

在這個專案目錄啟動 Claude Code（CLI 或 VSCode 開啟此 workspace）後，輸入 `/mcp` 也能看到 `twstock-db` 已連線。若顯示失敗，先檢查 `docker ps` 裡的 `postgres-db` 是否為 healthy。

註冊後要**開新的 Claude Code session** 才會載入 tool；已經在跑的 session 可以直接呼叫 `server.py` 的函式，結果相同：

```bash
.venv/bin/python -c "import server; print(server.select('SELECT count(*) FROM pop.company_list'))"
```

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
| `crawl_insert_filtered(table, filters, row_cnt, order_by, dry_run, timeout_seconds)` | **寫入**（`dry_run=false` 時）：只 insert 符合條件的 seed 列，用於按需補爬 |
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

注意：`poc.raw_*` 等 view 在 SELECT 時會透過 `custom.http_get_content` 呼叫步驟 (5) 的 API（port 5002）。API 沒啟動時查詢會拿到 NULL 或失敗；即使 API 有啟動，查詢也可能很慢。看資料內容時優先查 `pop` 的 materialized view，查 `poc` view 時務必帶小的 `limit`。

**安全性說明**：`crawl_set_schedule` / `crawl_pause` 會修改 `cron.job`；`crawl_insert_filtered`、`crawl_delete_rows`、`http_cache_evict`、`pop_update_mat_views` 在 `dry_run=false` 時會寫入，`poc_rebuild_views` 會重建 poc schema；其餘 tool 唯讀。`select` 的唯讀保護只靠 `server.py` 的 SQL 白名單，連線本身用的是 `postgres` superuser，也沒有 statement timeout 或 connection pool。因此只適合本機開發使用，不要對外開放或指向正式資料庫。

**移除**：`claude mcp remove twstock-db -s local`

## (7) 欄位血緣分析

```bash
python tools/render_lineagex.py
```

使用血緣分析工具，觀察產出的column level lineage (`data/lineagex/output.json`) 是否有新增的 SQL 沒有上，或 column 沒有上游 column 的狀況，有的話請剖析原因並調整 SQL 寫法來避免。

這能幫助資料庫內容的理解。

## (8) 建立 pop 與 hidden（實測 pop 實體資料流爬取速度）

建立 incrementally 更新的 materialized view：

```python
from pipeline import Pipeline
p = Pipeline()
p.create_mat_views()   # 建立 pop 的 seed table（空表＋主鍵）、pop 的 IMMV、hidden 的母體 view
```

- `create_mat_views()` 不打 API：seed table 是空的，IMMV 建立時沒有列可算。
- 已存在的 `pop` 物件會略過，只有 seed 的 `hidden` view 會重建，所以重跑不會清資料。要整個重建時用 `create_mat_views(recreate=True)`：會 DROP `pop` 與 `hidden`，**所有已爬的資料都會消失**，先照 [`verify_questions/README.md` §10.6](verify_questions/README.md#106-整個資料庫重建使用者要求時) 備份。

驗證：

```bash
docker exec postgres-db psql -U postgres -d app_db -Atc "
SELECT n.nspname, count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname IN ('poc','pop','hidden') AND c.relkind IN ('r','v','m') GROUP BY 1 ORDER BY 1"
# 2026-12-05：hidden 27（= db/poc/*_list.sql 檔數）、poc 70、pop 70（seed 27 + IMMV 43）
# 2026-12-20（v0.0.12 TAIFEX）：hidden 28、poc 73、pop 73（seed 28 + IMMV 45）
# 2026-12-24（v0.0.13 MOPS 重大訊息）：hidden 29、poc 76、pop 76（seed 29 + IMMV 47）
# 2026-12-25（v0.0.14 登記工廠名錄）：hidden 30、poc 79、pop 79（seed 30 + IMMV 49）
# 2026-12-26（v0.0.15 美國殖利率與 WTI）：hidden 31、poc 82、pop 82（seed 31 + IMMV 51）
# 2026-12-26（v0.0.17 臺指 VIX 試算值）：hidden 32、poc 85、pop 85（seed 32 + IMMV 53）
# 2026-12-26（v0.0.18 美國 HS4 進出口）：hidden 33、poc 88、pop 88（seed 33 + IMMV 55）
# 2026-12-26（v0.0.19 UN Comtrade）：hidden 34、poc 92、pop 92（seed 34 + IMMV 58）
# 2026-12-26（v0.0.20 歐噴公告歷史庫）：hidden 35、poc 96、pop 96（seed 35 + IMMV 61）
# 2026-12-26（v0.0.21 SEC EDGAR）：hidden 36、poc 103、pop 103（seed 36 + IMMV 67）
# 2026-12-27（v0.0.23 SEC 申報文字）：hidden 38、poc 112、pop 112（seed 38 + IMMV 74）
# 2026-12-27（v0.0.24 歐噴公司登記歷史）：hidden 39、poc 117、pop 117（seed 39 + IMMV 78）
# 2026-12-27（v0.0.25 Finnhub 美股新聞）：hidden 40、poc 121、pop 121（seed 40 + IMMV 81）
# 2026-12-27（v0.0.26 SEC 年報）：hidden 41、poc 127、pop 127（seed 41 + IMMV 86）
# 2026-12-28（v0.0.27 美股日線與估值）：hidden 42、poc 134、pop 134（seed 42 + IMMV 92）
# 2027-01-02（美股歷史日線、S&P 500 成分股財報、美股全上市清單）：hidden 46、poc 148、pop 148（seed 46 + IMMV 102）

.venv/bin/python -c "
from collections import Counter; from pipeline import Pipeline
print(Counter(d['status'] for d in Pipeline().pop_definition_drift()))"
# Counter({'ok': 70})：pop 定義與 db/poc 的 SQL 一致（v0.0.12 起 73、v0.0.13 起 76、v0.0.14 起 79、v0.0.15 起 82、v0.0.17 起 85、v0.0.18 起 88、v0.0.19 起 92、v0.0.20 起 96、v0.0.21 起 103、v0.0.23 起 112、v0.0.24 起 117、v0.0.25 起 121、v0.0.26 起 127、v0.0.27 起 134）
```

接著開始試著 insert 資料，量測每張 seed 一次能 insert 幾列（需要步驟 (5) 的 API）：

```python
p.probe_all()
```

`probe_all()` 會真的 insert seed 列並打上游 API（含 FinMind 額度），但跳過 `pipeline.ON_DEMAND_SEEDS`（見步驟 (9)）。只想按需補特定股票時，改用 MCP `crawl_insert_filtered`（[`verify_questions/README.md` §8](verify_questions/README.md#8-補爬規則crawl_insert_filtered)）。

## (9) 建立資料爬取 Cronjobs

```python
from pipeline import Pipeline
p = Pipeline()
p.probe_all_throughput()
p.setup_schedules()
```

> **新增 seed 上線前的檢查**：新的 `_list.sql`（例如 v0.0.11 新增的 8 個）第一次要正式讓 cronjob
> 大量拉資料前，務必先跑過 `probe_all_throughput()`（或針對單一新 seed 呼叫
> `p.probe_seed_insert_throughput(table=<seed_name>)`），讓 `throughput_config.json` 有實測出的
> `(period_seconds, row_cnt)`；否則 `setup_schedules()` 只會退回使用 `batch_size.json` 裡的保守猜測值
> 或呼叫端傳入的預設值，長期跑下可能過度保守（回填太慢）或過度激進（觸發上游 rate limit）。
>
> 排程建立後可用 `p.prune_and_report_seed_cron_jobs()` 檢查各 seed 最近一段時間的實際 insert 量，
> 找出「已回填完畢、cron 一直 insert 0 列」的 seed 並自動 unschedule，避免空轉浪費排程資源。

**期交所資料不排程**（`pipeline.MANUAL_SEEDS`：`taifex_derivatives_day_list`、`taiwan_vix_estimate_day_list`，使用者 2026-12-26 決定）。缺的日子需要時用 `crawl_insert_filtered` 補，由 FinMind 提供；見 [`db/poc/README.md`](db/poc/README.md#taifex_derivatives_day_list)。

**UN Comtrade 不排程，需要時手動下載**（`pipeline.MANUAL_SEEDS`：`comtrade_change_list`）。先設定 `COMTRADE_API_KEY`（環境變數或 `envs/.env`），執行 `tools/comtrade_fetch.py` 看計畫，加 `--download` 下載，再補 seed；做法見 [`db/poc/README.md`](db/poc/README.md#comtrade_change_list)。資料存在 `~/.local/share/twstock_api/comtrade`（可用 `COMTRADE_DIR` 改），上游不留舊版本，不要當快取清掉。資料只限內部使用，不得對外散布。

**SEC EDGAR 不排程，需要時手動下載**（`pipeline.MANUAL_SEEDS`：`sec_update_list`）。先設定 `SEC_USER_AGENT`（聯絡用 email，環境變數或 `envs/.env`），執行 `tools/sec_update.py` 看請求數，加 `download` 下載，再補 seed；做法見 [`db/poc/README.md`](db/poc/README.md#sec_update_list)。資料存在 `~/.local/share/twstock_api/sec_edgar`（可用 `SEC_EDGAR_DIR` 改），裡面有取得日與舊的公司基本資料，不要當快取清掉。S&P 500 成分股的財報用 `download --sp500` 下載，再補 `sp500_company_version_list` 與 `sec_update_list`。

**SEC 申報文字也要手動下載**（同在 `pipeline.MANUAL_SEEDS`：`sec_text_update_list`、`sec_tw_alias_list`）。`download` 之後依序執行 `tools/sec_update.py aliases`、`mentions`、`agreements`，再補這兩個 seed；請求數、時間與做法見 [`db/poc/README.md`](db/poc/README.md#sec_text_update_list)。中斷後重跑會接續。

**SEC 年報的業務說明與子公司名單也要手動下載**（同在 `pipeline.MANUAL_SEEDS`：`sec_annual_update_list`）。`download` 之後執行 `tools/sec_update.py annual`，再補這個 seed。第一次約 14,700 次請求、2 小時；中斷後重跑會接續。做法見 [`db/poc/README.md`](db/poc/README.md#sec_annual_update_list)。

**Finnhub 美股新聞不排程，需要時手動下載**（`pipeline.MANUAL_SEEDS`：`finnhub_news_update_list`）。先設定 `FINNHUB_API_KEY`（環境變數或 `envs/.env`），執行 `tools/finnhub_update.py` 看還缺多少天，再用 `download <代號…>` 下載、補 seed；做法見 [`db/poc/README.md`](db/poc/README.md#finnhub_news_update_list)。**上游只有約 1 年歷史，不定期更新的話，超過 1 年的缺口補不回來。** 資料存在 `~/.local/share/twstock_api/finnhub_news`（可用 `FINNHUB_NEWS_DIR` 改），限個人使用，不得散布資料或衍生結果；訂閱結束時執行 `tools/finnhub_update.py purge --yes` 全部刪除。

**美股日線與估值不排程，需要時手動更新**（`pipeline.MANUAL_SEEDS`：`us_stock_update_list`）。先執行 `tools/sec_update.py download`，再執行 `tools/us_price_update.py download`（約 7 分鐘），最後補 seed；做法見 [`db/poc/README.md`](db/poc/README.md#us_stock_update_list)。資料來自 Yahoo Finance，只供自己的研究，不得散布。

**美股全上市清單應該每天下載，但預設沒有啟用**（`pipeline.MANUAL_SEEDS`：`us_listed_check_list`）。SEC 不保留舊版本，漏掉的日子補不回來；啟用步驟見 [`db/poc/README.md`](db/poc/README.md#us_listed_check_list)。快照存在 `~/.local/share/twstock_api/us_listed`（可用 `US_LISTED_DIR` 改），不是快取。

**登記工廠名錄不排程，每月手動保存一份**（`pipeline.MANUAL_SEEDS`：`factory_registry_snapshot_list`）。上游只有現況，漏掉的月份之後補不回來；做法見 [`db/poc/README.md`](db/poc/README.md#factory_registry_snapshot_list)。快照存在 `~/.local/share/twstock_api/factory_registry`（可用 `FACTORY_REGISTRY_DIR` 改），不是快取，刪掉就無法重新下載，換電腦時要一起搬。

**讀 `mopsov.twse.com.tw` 的 6 個 seed 不排程、不測速**（`pipeline.ON_DEMAND_SEEDS`）：`financial_analysis_year_list`、`financial_month_twse_list`、`market_material_info_day_list`、`mops_quarterly_financials_quarter_list`、`product_revenue_filer_list`、`product_revenue_filer_scope_list`。該網站的 robots.txt 禁止自動擷取，所以只在研究需要時用 MCP `crawl_insert_filtered` 補，範圍由研究決定，可以是全市場與長期歷史；所有 mopsov 請求共用至少 3 秒的間隔，已存的不重抓；範圍大時先用 `tools/mopsov_prefetch.py` 下載頁面，再寫入資料庫（指令見 [§8.4](verify_questions/README.md#84-mopsov-只按需爬取)；舊版放在 `/tmp` 的頁面用 `tools/mopsov_prefetch.py import-cache` 複製過來）；資料只放本機資料庫，不進 repo；遇到驗證碼或封鎖就停下回報，不繞過。完整規則見 [`verify_questions/README.md` §8.4](verify_questions/README.md#84-mopsov-只按需爬取)。

**歐噴公告歷史庫也不排程、不測速**（同在 `pipeline.ON_DEMAND_SEEDS`：`openfun_material_info_day_list`）。它不連 mopsov，但內容是 MOPS 公告，同樣只在研究需要時補、只存本機。需要 `OPENFUN_TOKEN`（放在 `envs/.env`）；做法見 [`db/poc/README.md`](db/poc/README.md#openfun_material_info_day_list)。

**歐噴公司登記歷史也不排程，需要時手動補**（`pipeline.MANUAL_SEEDS`：`openfun_company_list`）。同樣需要 `OPENFUN_TOKEN`，每家公司一次請求；做法見 [`db/poc/README.md`](db/poc/README.md#openfun_company_list)。

**爬取失敗會自己重試**：cron 每次呼叫 `custom.insert_seed`，逐列寫入。上游失敗的列整列退回並記在 `job_control.seed_failure`，10 分鐘後重試，之後每次等 4 倍、最多 1 天；連續失敗 3 列就結束這一次，不會一直打已經封鎖或額度用完的上游。用 MCP `crawl_status` 看 `rows_waiting_retry` 和 `last_row_error`。**從舊版升級**：執行 `Pipeline()`（套用 `db/setting.sql`）後重跑一次 `setup_schedules()`，舊的 cron 指令才會換掉；否則舊指令仍會把失敗存成 NULL。

`setup_schedules()` 只是不再建立這些排程，不會移除以前建的 cron job。升級後用 MCP `crawl_status` 檢查一次，還有的話以 `crawl_pause` 停掉。

排程會持續消耗 FinMind 額度（免費層 300 req/hr）。和 `verify_questions` 的按需補爬共用額度，見 [`verify_questions/README.md` §8.3](verify_questions/README.md#83-預算與護欄)。主機睡眠時 Docker 會暫停，cron 也會停。

## (10) 資料爬取狀況監測網頁

```bash
source .venv/bin/activate
uvicorn db_demo.main:app --host 0.0.0.0 --port 5100
```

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

## (12) 建庫後的品質檢查

爬到一個段落，或重建 IMMV 之後，執行下面三個檢查。都是唯讀，不會打上游。

還有哪些列在等重試、原因是什麼：

```bash
docker exec postgres-db psql -U postgres -d app_db -c "SELECT seed, count(*) AS waiting, max(attempts) AS attempts, max(left(error, 80)) AS error FROM job_control.seed_failure GROUP BY 1 ORDER BY 2 DESC"
```

有沒有失敗被存成空值（只有舊版的 cron 或手動 `refresh_immv` 會造成；有的話依 [`verify_questions/README.md` §10.5](verify_questions/README.md#105-上游失敗被凍結retry_failedpy) 重爬）：

```bash
python verify_questions/retry_failed.py
```

有沒有用到當時還不知道的資料（前視偏誤）：

```bash
python verify_questions/pit_audit.py
```

想看數值本身對不對，用 `python verify_questions/run_checks.py Q164` 這類指令重跑 `verify_questions/questions/` 的題卡；`pop_tables` 是空的表會列為無法比對，不算失敗。

## 從空資料庫開始時要注意

- 空的 `pop` 裡所有 seed 都是 0 列。主題 seed 的母體來自上游 seed（`listed_company_list` → `company_list` → `company_basic_info_list` → 各主題 seed），要由上往下補，否則主題 seed 的 dry run 會是 `pending_matching = 0`。依賴鏈見 [`verify_questions/README.md` §8.1](verify_questions/README.md#81-seed-依賴鏈)。
- `job_control.fetch_record`（第一次抓取時間）也是空的。之後的 PIT 稽核 K3 會從這次重建開始重新累計「即時／回填」比例。
