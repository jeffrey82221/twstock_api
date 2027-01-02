# db/poc — PoC SQL 說明

> 整體 db / pipeline 設計理念請見 [`db/README.md`](../README.md)。本目錄是其中 `poc` schema（研發層）的實作。

## 規則

> 規則分五組：語法層、`_list.sql` 角色、資料邊界與事件母體、正規化與欄位處理、執行環境相容性（pop schema / pg_ivm / seed pattern）。規則編號保留歷史順序以便追溯 commit 討論，新規則排在尾端（rule 17, 18, 20）。

### 語法層

1. 非 `_list` 結尾的 SQL **禁止** 使用 mutable 操作（例如 `::DATE`, `http_get`）。
2. `_list` 結尾的 SQL **不可** 呼叫 `http_get_content`。
    - **例外：DAG 根節點 seed**。不引用 `{{ schema }}`、沒有任何上游的 `_list`（rule 8 的「純上游 seed」，目前只有 `chain_list` 打 `/chains`）可以呼叫一次 endpoint 取得實體清單——它沒有其他資料來源，改成 `raw_` 也還是需要一張上游 `_list`。條件：只打一個不帶參數的 URL（不隨列數放大），且排程頻率低（`chain_list` 為每日一次；URL 另有 `job_control.http_cache` 命中）。有上游的 `_list` 一律不可呼叫，應改讀已物化的上游表（例：`company_list` 讀 `chain_info_list`，不自己打 `/api/chain/*`）。
3. 若需要 mutable 邏輯或型別轉換,請封裝為 immutable function 放在 `db/setting.sql`。
4. 每個 PoC SQL 對應一個 table/view。

### `_list.sql` 角色

5. `_list` 表把資料模型的實體（chain、company、quarter…）落到一張慢慢增長的表,下游 view 透過
incremental materialized view 建構,可以與 `_list` 表同步擴充資料,避免一次性大量發查 API。
6. 每張表的 rows 都必須是唯一的。
7. `_list.sql` 的欄位即為下游 view 的 primary key。
8. **`_list.sql` = seed table**。所有會被 pop schema 逐步 `LIMIT` 增量填充的表都以 `_list.sql` 結尾命名；判斷是否有上游只要檢查檔內是否引用 `{{ schema }}`：
    - **沒引用 `{{ schema }}`** → 純上游 seed，從 endpoint / 日期產生器看起（例：`chain_list` 直接打 `/chains`、`financial_quarter_yfinance_list` 只靠 date generator）。【例外】含 `{{ schema }}` 但檔名不含 `_list` 的 seed，必要時需改名（已發生：`product_revenue_filer_scope` → `product_revenue_filer_scope_list`）。
    - **引用 `{{ schema }}`** → 上游來自其他 poc 表（例：`company_list` 上游是 `chain_info_list`、`dividend_event_list` 上游是 `raw_dividend_history`）；這種 `_list` 是「事件攤平母體」，仍屬 seed table 角色，仍必須以 `_list.sql` 命名。
    - `pipeline.py` 的 `seed_tables` 掃描所有 `_list.sql` 對應到 `pop.<name>` 空表，供 PoC 驗證期逐步增量填充使用（填充節奏 SOP 見頂層 [`README.md#LIMIT COUNT 選取`](../../README.md#memo)）。
9. `raw_` 開頭的SQL用途是抓取 app/main.py 的 endpoint API return 結果
11. `raw_` 開頭的SQL,需搭配一個 `_list.sql`作為上游,`_list.sql` 的邏輯要能指定 endpoint 的 API calling 可以遍歷所有 endpoint function 可能的 input ,但請避免重複的結果抓取。(e.g., 雖然「月營收」可以以日為單位去 call,但沒有必要在時間軸上這麼密集的抓取資料,最好只針對公佈日去抓取資料)

### 資料邊界與事件母體

13. 避免使用 WHERE 條件,讓 POC 階段會 full scan 整個上游表,應透過對 endpoint 的資料源的理解,從 相關 endpoint 找出資料邊界,融入到 `_list.sql` 表的邏輯中,讓下游的 `raw_` 表資料爬取可以有合理的起始點。
    - **時間格點的邊界用產生器本身表達，不要「多產生再 WHERE 篩」**。例：季末日用 `generate_series(<對齊到季末月的起點>, CURRENT_DATE, INTERVAL '3 months')`，不要逐月展開再 `WHERE EXTRACT(MONTH ...) IN (3,6,9,12)`。`hidden.<seed>` 在每次 cron tick 都會整張重算再 EXCEPT，多產生的列就是每 tick 的額外成本（`mops_quarterly_financials_quarter_list` 實測 16.2ms → 3.8ms，輸出相同）。可用 MCP `crawl_backlog` 量每 tick 的選列成本。
    - **邊界要對齊資料源實際覆蓋，並用資料驗證**。`_list` 起點早於資料源實際可得日期時，每一列都是必定作廢的 API 呼叫（下游 raw 為 NULL / found=false 或內容全空）。上線後用 MCP `pop_raw_quality` 檢查各 raw 的可用率。
    - **例外**：`_list.sql` 允許 `WHERE <field> IS NOT NULL` 過濾「不可用事件」（例：某事件 key 為 NULL 的歷史列）,因為此類列對下游 `as_of` API 呼叫無意義。這屬資料品質層清理,不算隱藏 raw 母體邊界。但在動用本例外前,先見 **rule 17**— 優先換一個不會 NULL 的事件 key，而不是用 WHERE 掃掉 NULL 列。
14. 不同時間維度的資料,如 monthly, yearly, quarterly 資料,應基於不同的 `_list.sql` 來設定母體範圍
15. **事件性資料應建立事件層 endpoint 作為 `_list` 母體。** 當資料本質為離散事件（股利除息、產品營收自願申報）而非連續時間序列時：
    - **禁止**用規則性時間格點（每月月首、每年年初）作為 `_list` 母體,因為 as_of endpoint 只會回「該日期前最後一筆」,對格點採樣會產生大量重複命中的舊事件,浪費 API 也讓下游看到冗餘 rows。
    - 應在 `app/main.py` 新增「事件母體」endpoint（例：`/dividend/history` 回整段除息歷史 events array、`/product-revenue/filers?ym=&market=` 回該月該市場真正申報的公司清單）。
    - `_list.sql` 透過該事件母體 endpoint 產出「實際有事件的 (stk_code, event_date)」,下游 `raw_*` 只對真正有事件的 (id, date) 呼叫 as_of endpoint。
    - Rule 11 的「避免重複」本質是「不對沒事件的日期打 API」;規則性格點只是規則 15 的特例（月營收每月都公佈,格點恰等於事件母體）。

### 正規化與欄位處理

非 `raw_` 、非 `_list.sql` 的 view 定位為「將 raw JSON 攤平成強型列的正規化層」，下列規則針對這層。

10. 非 `raw_`、非 `_list.sql` 的 sql 目的是做 JSON 內容的欄位正規化，請以資料可用性來決定如何整理資料。
12. 請把民國年月日整合成西元年月日（以 DATE 來存）。

### 執行環境相容性（pop schema / pg_ivm / seed pattern / LineageX 靜態解析）

poc schema 的 SQL 會經 `pipeline.py` 展開成 pop schema 的 [pg_ivm](https://github.com/sraoss/pg_ivm) incremental materialized view。因此 poc SQL 除了「邏輯正確」還要同時滿足「pg_ivm 相容」、「seed pattern 相容」，以及「LineageX 靜態解析相容」（rule 22）。

16. **只用 INNER JOIN 與 CROSS JOIN**。pg_ivm 不支援 `LEFT / RIGHT / FULL OUTER JOIN`，連 `LEFT JOIN LATERAL` 也不行。攤平 JSON array 時若要保留空 array 的父列，請在上游 raw view 內以 `COALESCE(json_field, '[]'::jsonb)` 保證非空，再用 `INNER JOIN LATERAL jsonb_array_elements(...)` 或 `CROSS JOIN LATERAL jsonb_array_elements(...)` 攤平，不要用 `LEFT JOIN LATERAL`。
    - 同理避免：window functions、`DISTINCT`（除非上游本身無重複，可省略）、`GROUP BY`、WHERE 內的 subquery、CTE（WITH clause）。若邏輯必須用到，請看能否推到上游 `raw_` 表或包成 `db/setting.sql` 的 immutable function。
17. **事件 key 選擇 (取代 rule 13 例外的默認作法)**。當事件層 endpoint 回傳多個候選日期欄位（如 `/dividend/history` 回 `cash_ex_dividend_date` / `stock_ex_dividend_date` / `reference_date` / `announcement_date`），`_list.sql` 攤平事件的 key 必須選「所有已知歷史列都非 NULL」的欄位（如 `reference_date`），不要選「少數為 NULL」的欄位（如 `cash_ex_dividend_date` — 只有股票股利、無現金股利的年份為 NULL）。
    - 判斷方式：先 sample 歷史 event 統計每個候選欄位的 NULL 率；NULL 率 = 0% 的欄位優先。
    - 若所有候選都偶有 NULL，才動用 rule 13 例外的 `WHERE <key> IS NOT NULL`，並在 SQL 註解說明原因。
18. **SQL 演進策略：保護 pop schema 累積的資料，新增優先於修改**。pop schema 已累積的 raw / 正規化 view 背後都代表實際投於 API 抽取的時間與額度，既有資料實際上非常寶貴。
    - **不可在正常 refresh 時 `DROP SCHEMA pop CASCADE`**。任何 refresh 流程都必須用 `CREATE SCHEMA IF NOT EXISTS pop` 與 `CREATE TABLE IF NOT EXISTS pop.<seed>`。真的要從零重建時走顯式 `recreate=True` 開關（見 [`pipeline.py: create_mat_views()`](../../pipeline.py)）。
    - **新版 SQL 優先「新增另一張」，不要就地改寫既有 SQL**。若新推行的 SQL 會導致 view 欄位規格變動（新增 / 刪除 / 重命名欄位、換上游 endpoint、換 primary key），優先新增一張新名稱的 SQL（如 `<name>_v2.sql` / `<name>_yfinance.sql`）並讓新舊兩張並行一段日子，避免 pop 表因 schema drift 被 drop 重建、重新抽一次 API。只有在規格完全相容（同 primary key、只修 bug 不改欄位）或與使用方確認舊張可棄時，才就地改寫既有 SQL。
20. **不同限流 / 不同資料源的同型態 endpoint 要分流**。當同一資料層（如年頻財報、除息事件）同時有多個上游資料源實作（FinMind vs yfinance、公開資訊觀測站 vs 商業 API），各實作的限流（rate limit / daily quota）差異很大時，兩邊不可共用同一張 `_list.sql` / `pop.<seed>` 空表，否則快的那邊會被慢的那邊拖累。
    - **作法**：拆成兩張 `_list.sql`，內容可以完全相同（如 `financial_year_list` 與 `financial_year_yfinance_list`，或 `financial_month_list` 與 `financial_month_twse_list`），重點不在邏輯差異，而在兩張對應到獨立 `pop.<seed>` 空表，可各自以不同 doubling limit 進度填充。下游 `raw_*` view 對應換到新 seed。
    - **命名慣例**：保留原名給「默認或原始資料源」（路徑上常為 FinMind），新增另一張以資料源名稱作尾綴（`_yfinance_list`、`_twse_list`），對應的 raw view 也沿用同尾綴，以便 diff 最小並保留既有下游不動。
    - **例子1**：`financial_year_list` (FinMind、300 req/hr) vs `financial_year_yfinance_list` (yfinance、每小時數千次)。yfinance 可先拉高 LIMIT 快速拉齊，FinMind 保守進度，兩邊互不阻塞。
    - **例子2**：`financial_month_list` (FinMind `/api/company/{stock_id}/revenue`、300 req/hr) vs `financial_month_twse_list` (TWSE OpenAPI + MOPS t21sc03、TWSE OpenAPI 無明顯 quota + MOPS 內部有 24h cache，實際寬鬆很多)。月頻資料母體實際上非常大（~1900 家 × 每家實際上市以來月份），共用 seed 時 FinMind 建議保守值 1/tick 會拉低 TWSE 端進度；拆分後 TWSE 端可獨立以 4/tick（初版，後續 probe）壓縮拉齊時間。
    - **例子3**：`company_list`（TWSE OpenAPI `raw_company_info`；yfinance `raw_dividend_history_yfinance` 原本也在此，I015 起兩條股利路徑都改讀 `company_basic_info_list`）vs `company_finmind_list`（FinMind `raw_dividend_history`）。共用時實測：`company_list` 以 36 家/分推進，FinMind 約 100 次後回 402 "Requests reach the upper limit"，之後每家公司的 `raw_dividend_history` 都被固定成 found=false 空列（seed 已插入、IMMV 不會再重抓），一輪下來 154/454 列作廢。拆分後 `company_finmind_list` 只讀 `pop.company_basic_info_list`（上市櫃，I015），以 ≤ 300/hr 獨立排程。
    - **判斷方式**：一張 `_list` 的直接下游 `raw_*` 若打到兩個以上不同限流的資料源，就該拆；可用 MCP `pop_raw_quality` 看各 raw 的 found=false 比例、`http_stats` 看各 endpoint 請求量確認。
    - Rule 20 與 rule 14、rule 15 相輔：rule 14 讓不同時間維度分 `_list`（monthly / yearly / quarterly）；rule 15 讓事件性 vs 連續型資料分 `_list`；rule 20 讓不同上游實作分 `_list`。
21. **展開型純 view 若下游多方消費，要物化成 `_list` 切斷 lateral 傳染**。當一張 view 用 `CROSS JOIN LATERAL jsonb_array_elements(...)` 把 `raw_*` 的 JSONB 攤成多列（一列變 N 列的 fan-out），且有**多張下游** view 直接讀它，pg_ivm 展開整條 SQL 時每個下游都會各自把 lateral 重新算一遍。若那條 lateral 鏈上游是 `raw_*`（背後掛 `http_get_content`），每次下游 refresh 都會**間接**觸發上游 endpoint 重複被呼叫（即使 `raw_*` 已經是 mat view，pg_ivm 對 view chain 的展開行為仍會把整條路徑作為單一表達式重新推算，導致效能崩塌）。
    - **判斷方式**：非 `raw_`、非 `_list` 的展開 view 若被 ≥ 2 張下游引用，或該 view 本身的 fan-out 倍率高（一列 → 幾十/幾百列），就應該把它改造成 `_list`。
    - **作法**：把該純 view rename 成 `<name>_list.sql`（內容不變），讓 `pipeline.py` 的 `seed_tables` 掃描時自動把它當 seed，物化成 `pop.<name>_list` 表。下游 view 從此讀 pop 表而非 lateral 展開的臨時結果。
    - **例子**：`chain_info.sql` → `chain_info_list.sql`。`raw_chain_info` 每列（47 條鏈）經三層 `CROSS JOIN LATERAL` 攤成 ~2200 列公司清單。下游 `company_list` 對它 `SELECT DISTINCT`，若走純 view chain，等於每次 refresh 都把 47 鏈的 JSON 展開一次；改成 `_list` 後 `company_list` 直接讀 `pop.chain_info_list` 表，lateral 只在 seed 物化時算一次。
    - **與 rule 8 的差別**：rule 8 的 `_list` 是「事件母體 seed」（chain_list / dividend_event_list…）；rule 21 的 `_list` 是「展開結果 seed」（原本是純正規化 view，只是因為多方消費 + 高 fan-out 而被升格）。命名慣例一致（都以 `_list.sql` 結尾）。
    - **與 rule 18 的關係**：rule 18 要求 SQL 演進時盡量「新增另一張」而非就地改寫；但 rename 是 schema-level 的 identity 變化，pop 表本來就要重建，屬於 rule 18 允許的「規格完全變」情境（此時舊 pop 表可安全 drop 因為它不對應任何 API 抽取成本，僅是 JSON 展開）。
22. **JSON 路徑運算子 `->`/`->>` 若包在函式呼叫裡，巢狀路徑的第一步要加括號，確保 LineageX 血緣分析工具（`tools/render_lineagex.py`）能正確追蹤上游欄位。**
    - **成因**：LineageX 底層用 `sqlglot` 把 SQL 解析成 AST，再抓出每個輸出欄位表達式裡的所有 `Column` 節點當作上游欄位。當一段巢狀 JSON 路徑（先 `->` 再 `->>`，例：`col->'row'->>'key'`）的**最外層（最左邊）運算子是單箭頭 `->`**，且整段表達式被包在**任何函式呼叫**的參數裡（不論是 `custom.parse_iso_date(...)` 這類自訂函式，還是任何 built-in 函式），`sqlglot` 的語法解析器會把 `col -> 'row'` 誤判成其他 SQL 方言的「lambda 參數箭頭」語法（例如 `list_transform` 之類高階函式的 `x -> expr`），導致 `col` 完全不會被解析成 `Column` 節點。LineageX 因此回報這個輸出欄位「沒有任何上游欄位」——即使該 view 透過 `pg_tool.get_dependent_views` 反查明顯有上游 view，也會被     `tests/sql/test_sql_column_lineage_coverage.py` 標記出來。
    - **觸發條件**：只有「巢狀路徑最外層是單箭頭 `->`」+「整段包在函式呼叫參數裡」同時成立才會誤判。只用 `->>` 銜接（不論巢狀幾層）不會有此問題；不包在函式呼叫裡（例如直接 `col->'row'->>'key' AS x`，或包在 `(...)::NUMERIC` 型別轉換裡）也不會有此問題——這兩種都能被 `sqlglot` 正確解析。
    - **作法**：把巢狀路徑的第一步明確加括號，例如 `custom.parse_iso_date((col->'row')->>'key')`。PostgreSQL 的 `->`/`->>` 本身是左結合，加括號不會改變執行結果，純粹是幫助 `sqlglot` 的解析器正確辨識成 JSON 取值運算而非 lambda 語法。
    - **驗證方式**：改完後執行 `python tools/render_lineagex.py`    （或執行 `pytest tests/sql/test_sql_column_lineage_coverage.py`），確認該欄位在 `output.json` 有非空的 direct source。
    - **已知案例**：`institutional_net_buy_sell.sql` 的 `trade_date`、`foreign_ownership.sql` 的 `last_change_date`，兩者原寫法都是 `custom.parse_iso_date(col->'row'->>'key')`，改成 `custom.parse_iso_date((col->'row')->>'key')` 後修正。

## Seed 填滿時間 · 存放空間估算

> 本章數字由 [`scripts/estimate_seed_fill_and_storage.py`](scripts/estimate_seed_fill_and_storage.py) 從 live DB 實測產生（取代舊版「1,900 家 × 300 月」之類的假設值）。母體邊界見各 `_list.sql`（rule 13 對齊資料源實際覆蓋後的版本）。

### mopsov 只按需爬取

`mopsov.twse.com.tw` 的 robots.txt 對一般程式是 `Disallow: /`。讀它的 6 個 seed 列在 `pipeline.ON_DEMAND_SEEDS`：`financial_analysis_year_list`、`financial_month_twse_list`、`market_material_info_day_list`、`mops_quarterly_financials_quarter_list`、`product_revenue_filer_list`、`product_revenue_filer_scope_list`。

- 不排程；研究需要時才用 `crawl_insert_filtered` 指名補爬，範圍由研究決定，可以是全市場與長期歷史，已存的不重抓。`setup_schedules()`、`probe_all()`、`probe_all_throughput()`、`create_mat_views(test_insert=True)`、`check_view_run_speed()` 都會跳過這些 seed。
- 所有 mopsov 請求（跨模組、跨程序）共用至少 3 秒的間隔，頁面存在 `~/.cache/twstock_api/mopsov`（`app/mopsov_client.py`）。
- 範圍大時先下載、再寫入：`tools/mopsov_prefetch.py <種類> --from … --to … --download`，完成後才 insert seed。先 insert 的話，缺頁太多的列會得到 HTTP 503，raw 欄凍結成 NULL，要用 `retry_failed.py --apply <raw view>` 重爬。流程見 [verify_questions §8.4](../../verify_questions/README.md#84-mopsov-只按需爬取)。
- 資料只放本機資料庫，不進 repo（測試、文件、問題卡都不放）。
- 遇到驗證碼或封鎖就停下回報，不繞過。
- 新增讀 mopsov 的 view 時，把上游 seed 加進 `ON_DEMAND_SEEDS`（`tests/pipeline/test_on_demand_seeds.py` 會檢查）。
- 改這些 view 的 SQL 會讓 `update_mat_views` 對已爬的列重打 mopsov：先看 `dry_run` 的列數，只改正規化 SQL 時用 `pin_seed_responses`（[verify_questions §10.5](../../verify_questions/README.md#105-上游失敗被凍結retry_failedpy)）。

歐噴 OpenFun 的 `openfun_material_info_day_list` 也列在 `ON_DEMAND_SEEDS`：不連 mopsov，但內容是 MOPS 公告，同樣不排程、只存本機（見該節）。

### 估算方法

- **母體列數**：直接 count `hidden.<seed>`（= 目前 SQL 定義下的母體）。依賴 `company_basic_info_list` 的 seed 在 hidden 中只看得到已爬到的公司，因此乘上「估計公司數 ÷ 已爬公司數」換算全量；估計公司數 = `chain_info_list` 的 DISTINCT `stk_code`（全量 2,250 家）× 基本資料可得率（約 83%，其餘公司 TWSE/TPEx OpenAPI 查無資料）。事件型 seed（`dividend_event_*`、`financial_quarter_yfinance_list`）以「已爬上游公司數」同理換算。
- **已爬列數**：`hidden ∩ pop`，只計仍落在新母體內的列（改邊界前爬過、已不在母體內的舊列不算進度）。
- **速率**：名目值讀 `cron.job` 的排程與 `LIMIT`；「估算採用」為觀察窗口內實際新增列數換算的 rows/hr（本表窗口 = IMMV 重複呼叫修正後的 15 分鐘，10:43–10:58 UTC）（取與名目的較小值），分母只計窗口內**實際有 cron 執行的分鐘**——主機睡眠時 Docker VM 暫停、cron 不會跑，睡眠空檔不計入。
- **存放**：seed 已爬 ≥ 50 列時，以「該 seed 下游所有 pop 表（raw_* + 正規化 IMMV，直到下一個 seed）的 `pg_total_relation_size` ÷ seed 已爬列數」為每列實測成本（含 TOAST、索引）；不足 50 列標「推估」，以相近 endpoint 的實測值代入。
- **含上游填滿**：下游 seed 最快也要等上游填滿，取自身與所有上游 seed 的最大值。
- 填滿時間是「主機持續運作」下的時間；主機睡眠期間爬取暫停，實際日曆時間會更長。

### 各 seed 填滿時間與空間估算總表

> 量測時間：2026-11-23 18:58；全量公司 2,250 家，基本資料可得率 82.6%（估計 1,859 家）。

| seed | 上游資料源 | 母體（全量估計） | 已爬 | 排程 | rows/hr（名目 → 估算採用） | tick 失敗率 | 自身填滿 | 含上游填滿 | 每列存放 | 填滿後存放 |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `financial_year_list` | FinMind | 56,442 | 86 | 1 列 / 60s | 60 → 56（實測） | 0% | 41.7 天 | 41.7 天 | 1.2 KB（實測） | 87.2 MB |
| `institutional_monthly_list` | TWSE T86 / TPEx | 269,010 | 387 | 3 列 / 20s | 540 → 394（實測） | 8% | 28.4 天 | 28.4 天 | 677.4 B（實測） | 255.2 MB |
| `financial_month_twse_list` | TWSE OpenAPI + MOPS t21sc03 | 368,877 | 319 | 5 列 / 20s | 900 → 619（實測） | 8% | 24.8 天 | 24.8 天 | 898.8 B（實測） | 433.6 MB |
| `ohlcv_monthly_list` | TWSE STOCK_DAY / TPEx | 300,941 | 710 | 3 列 / 10s | 1,080 → 799（實測） | 12% | 15.7 天 | 15.7 天 | 3.4 KB（實測） | 1.0 GB |
| `mops_quarterly_financials_quarter_list` | MOPS t163sb06/04 | 100,969 | 241 | 2 列 / 20s | 360 → 292（實測） | 11% | 14.3 天 | 14.3 天 | 1.1 KB（實測） | 134.2 MB |
| `product_revenue_filer_list` | MOPS t05st08 | 15,045 | 142 | 1 列 / 30s | 120 → 105（實測） | 7% | 5.9 天 | 5.9 天 | 1.8 KB（實測） | 29.8 MB |
| `company_valuation_monthly_list` | TWSE BWIBBU_d（與上列共用日 cache） | 187,287 | 1,232 | 5 列 / 10s | 1,800 → 1,331（實測） | 14% | 5.8 天 | 5.8 天 | 804.7 B（實測） | 169.6 MB |
| `financial_analysis_year_list` | MOPS t51sb02 | 27,505 | 217 | 2 列 / 20s | 360 → 322（實測） | 4% | 3.5 天 | 3.5 天 | 1.7 KB（實測） | 55.5 MB |
| `dividend_event_yfinance_list` | yfinance | 22,372 | 321 | 3 列 / 20s | 540 → 461（實測） | 9% | 47.8 小時 | 47.8 小時 | 918.7 B（實測） | 25.6 MB |
| `company_finmind_list` | FinMind | 2,250 | 472 | 1 列 / 20s | 180 → 158（實測） | 5% | 11.3 小時 | 11.3 小時 | 1.5 KB（實測） | 3.7 MB |
| `financial_quarter_yfinance_list` | yfinance | 5,612 | 631 | 3 列 / 10s | 1,080 → 821（實測） | 13% | 6.1 小時 | 6.1 小時 | 895.8 B（實測） | 5.8 MB |
| `company_list` | TWSE/TPEx OpenAPI + 經濟部 + yfinance | 2,250 | 914 | 4 列 / 20s | 720 → 540（實測） | 18% | 2.5 小時 | 2.5 小時 | 4.1 KB（實測） | 9.5 MB |
| `company_basic_info_list` | —（純 SQL 正規化） | 1,859 | 755 | 100 列 / 10s | 36,000 → 446（實測） | 0% | 2.5 小時 | 2.5 小時 | — | 1.3 MB |
| `financial_year_yfinance_list` | yfinance | 1,859 | 565 | 3 列 / 10s | 1,080 → 799（實測） | 14% | 1.6 小時 | 2.5 小時 | 859.8 B（實測） | 1.8 MB |
| `product_revenue_filer_scope_list` | MOPS ajax_t05st08_all | 122 | 122 | — | — | — | 0 分 | 0 分 | 1.6 KB（實測） | 224.0 KB |
| `chain_list` | IC 產業鏈 | 47 | 47 | 8 列 / 86400s | 0 | — | 0 分 | 0 分 | 1000.0 B（推估） | 50.5 KB |
| `market_valuation_date_list` | TWSE BWIBBU_d | 115 | 115 | 32 列 / 60s | 1,920 | 0% | 0 分 | 0 分 | 1.0 KB（實測） | 141.3 KB |
| `chain_info_list` | —（純 SQL 展開） | 6,889 | 6,889 | — | — | — | 0 分 | 0 分 | — | 1.7 MB |
| `dividend_event_list` | FinMind | 24,769 | 41 | — | — | — | 未排程 | 未排程 | 900.0 B（推估） | 23.6 MB |
| `sbl_history_monthly_list` | TWSE t13sa870 | 362,947 | 50 | — | — | — | 未排程 | 未排程 | 819.2 B（實測） | 510.4 MB |
| `foreign_ownership_monthly_list` | TWSE MI_QFIIS | 372,217 | 2 | — | — | — | 未排程 | 未排程 | 900.0 B（推估） | 355.0 MB |
| `financial_month_list` | FinMind | 522,155 | 0 | — | — | — | 未排程 | 未排程 | 900.0 B（推估） | 498.0 MB |
| `finmind_news_monthly_list` | FinMind | 157,975 | 95 | — | — | — | 未排程 | 未排程 | 13.6 KB（實測） | 2.1 GB |

**填滿後 pop 總存放估計**：約 5.7 GB（目前實際 16.7 MB）

- `finmind_news_monthly_list`（95 列）與 `dividend_event_list`（41 列）沒有 cron 排程，pop 內的列為排程以外寫入；`finmind_news` 每月平均約 20 則新聞，每 seed 列實測約 13.6 KB，是填滿後存放的最大項（約 2.1 GB）。

### 排程與限流配置（2026-11-23）

所有排程經 MCP `crawl_set_schedule` 設定。原則：每個上游資料源的總請求量留安全餘裕；backend 有磁碟 / 記憶體 cache 的來源（每列幾乎不打上游）可以開快，每列必打一次上游的來源依限流壓速。

| 上游 | 已知限流 | backend cache 粒度 | 使用的 seed（列 / 秒） | 上游請求量估計 |
| --- | --- | --- | --- | --- |
| FinMind（免費層、無 token） | 300 req/hr，超過回 402 且該列被固定成 found=false | 1 小時，key 含 as_of 窗口 → 每列 1 次 | `company_finmind_list` 1/20s、`financial_year_list` 1/60s | 240/hr（留 20%） |
| TWSE www.twse.com.tw | 非官方：約每 5 秒 3 次，超過會暫時封 IP | STOCK_DAY / tradingStock 已結束月份磁碟 cache；BWIBBU_d / T86 依日期磁碟 cache | `ohlcv_monthly_list` 3/10s、`company_valuation_monthly_list` 5/10s、`institutional_monthly_list` 3/20s、`foreign_ownership_monthly_list` 2/20s、`sbl_history_monthly_list` 1/20s | 約 10/min（日 K 每列 1 次；修正前因 IMMV 重複呼叫每列 2 次） |
| MOPS（mopsov） | 無公開保證，過頻會回「查詢過於頻繁」 | 所有請求共用 ≥ 3 秒間隔；頁面依（市場, 期間）存磁碟，定案後長期保存 | `mops_quarterly_*` 2/20s、`financial_analysis_year_list` 2/20s、`financial_month_twse_list` 5/20s、`product_revenue_filer_list` 1/30s | cache 暖後每分鐘個位數 |
| yfinance | 寬鬆 | 無 | `financial_year_yfinance_list` 3/10s、`financial_quarter_yfinance_list` 3/10s、`dividend_event_yfinance_list` 3/20s | 約 40/min |

**刻意不排程**：

- `financial_month_list`、`dividend_event_list`、`finmind_news_monthly_list`（FinMind）：免費層額度已被上表用滿。`dividend_event_list` 可在 `company_finmind_list` 爬完（約 17 小時）後接手它的額度；`financial_month_list` 52 萬列在免費層需 70 天以上，且資料與 `financial_month_twse_list` 重疊，建議申請 FinMind token（600 req/hr）後再開。
- ~~`foreign_ownership_monthly_list`、`sbl_history_monthly_list`~~ 已於 2026-11-23 修正並重新排程。原本 backend 回溯沒有上限（MI_QFIIS 逐日回溯到 2004-02-11、SBL 以 31 日視窗回溯到 2005-01-28），seed 第一列又常落在掛牌前，一列可能打上千次 TWSE（實測 20 分鐘累積 1,694 個 MI_QFIIS 日檔）而暫停。已修正：backend 預設最多回溯 31 天（`max_lookback_days`，endpoint 可調）、MI_QFIIS 遇到「有資料但無該股」的交易日即停（上櫃股不再白打）；seed 起點改為「掛牌日之後第一個 5 日」（舊版 412 / 377 列落在掛牌前、379 列早於 SBL_MIN_DATE）。 修正後 5 分鐘實測：外資持股約 1.4 次 MI_QFIIS / 列（日檔跨股共用，會隨進度下降）、借券剛好 1 次 t13sa870 / 列，tick 失敗率 0–7%。

### 對作業方針的意義

1. **IMMV 重複呼叫已修正（2026-11-23），tick 失敗率從 30–70% 降到 4–18%**。原因：`pipeline._get_matview_select_sqls` 把非 seed 上游內嵌進每個 IMMV，http 呼叫被展開到每個欄位參照與每個 delta 分支；pg_ivm 以固定 snapshot 跑維護查詢，函式剛寫進 `job_control.http_cache` 的列在同一次維護中看不到，同一 URL 在一個 tick 內被打上百次（實測 `1604/business-items` 20 秒內 140+ 次），把本機 API 的 CPU 打滿（8 核 load 約 12），大量 tick 因連線逾時整批回滾。修正：
    - `custom.http_get_content_logged` 加上交易內記憶（transaction-local GUC，不受 MVCC snapshot 影響）：每 URL 請求數 10.2 → 1.84，總請求數約降為 1/3。
    - 剩下的 2 倍來自 `raw_X` 與正規化 `X` 兩個 IMMV 各呼叫一次（pg_ivm 每個 IMMV 維護結束會還原 GUC），多半命中 backend cache；唯一沒有 backend cache 的逐股月 K（TWSE STOCK_DAY / TPEx tradingStock）已加上「已結束月份」的磁碟 cache，第二次呼叫不再打上游。
    - 結果：實測速率達名目的 70–90%（修正前 1/3–1/2）；`financial_month_twse_list` 113 → 25 天、`ohlcv_monthly_list` 32 → 16 天、`company_valuation_monthly_list` 16 → 6 天。
2. **目前最長的是 FinMind `financial_year_list`（約 42 天）**，受 60 req/hr 配額限制。`company_finmind_list` 約 11 小時後爬完，可把它的 180 req/hr 轉給 `financial_year_list` / `dividend_event_list`。
3. **TWSE 系列（三大法人 28 天、月營收 25 天、日 K 16 天）仍有加速空間**：零筆 402 / 429，且日 K 修正後每列只打一次 TWSE，實際請求量約為原本的一半，可逐步調高 `ohlcv_monthly_list` / `institutional_monthly_list` 的 row_cnt 並觀察 `http_stats` 與 `[source-error]`。
4. **`foreign_ownership_monthly_list` / `sbl_history_monthly_list` 已恢復**（回溯上限修正後，見上節）。以 2 / 1 列每 20 秒保守起步，母體約 37 萬 / 36 萬列，此速率下各需約 40 天以上；TWSE 總量仍有餘裕，可觀察 `[source-error]` 後逐步調高。
5. **存放面**：填滿後約 5.7 GB，`finmind_news`（約 2.1 GB）與日 K（約 1 GB）為大宗，對 SSD 不是問題。
6. **主機睡眠會暫停爬取**（Docker VM 隨之暫停），表中填滿時間為主機持續運作下的估計；長時間爬取建議 `caffeinate -s`。

### 重新估算

```bash
# repo root；ESTIMATE_OBSERVE_MINUTES 為實測速率窗口（預設 30 分）
ESTIMATE_OBSERVE_MINUTES=60 .venv/bin/python db/poc/scripts/estimate_seed_fill_and_storage.py
```

## 章節索引

1. [chain_list](#chain_list)
2. [raw_chain_info](#raw_chain_info)
3. [chain_info_list](#chain_info_list)
4. [company_list](#company_list)
5. [product_revenue_filer_scope_list](#product_revenue_filer_scope_list)
6. [raw_product_revenue_filers](#raw_product_revenue_filers)
7. [product_revenue_filer_list](#product_revenue_filer_list)
8. [raw_product_revenue](#raw_product_revenue)
9. [product_revenue](#product_revenue)
10. [raw_company_info](#raw_company_info)
11. [company_basic_info_list](#company_basic_info_list)
11a. [company_finmind_list](#company_finmind_list)
12. [company_business_items](#company_business_items)
13. [financial_year_list](#financial_year_list)
14. [raw_yearly_financials](#raw_yearly_financials)
15. [financial_year_yfinance_list](#financial_year_yfinance_list)
16. [raw_yearly_financials_yfinance](#raw_yearly_financials_yfinance)
17. [financial_yearly_yfinance](#financial_yearly_yfinance)
18. [financial_month_list](#financial_month_list)
19. [raw_monthly_revenue](#raw_monthly_revenue)
20. [monthly_revenue](#monthly_revenue)
21. [financial_month_twse_list](#financial_month_twse_list)
22. [raw_monthly_revenue_twse](#raw_monthly_revenue_twse)
23. [monthly_revenue_twse](#monthly_revenue_twse)
24. [raw_dividend_history](#raw_dividend_history)
25. [raw_dividend_history_yfinance](#raw_dividend_history_yfinance)
26. [dividend_event_list](#dividend_event_list)
27. [dividend_event_yfinance_list](#dividend_event_yfinance_list)
28. [raw_dividend](#raw_dividend)
29. [dividend](#dividend)
30. [raw_dividend_yfinance](#raw_dividend_yfinance)
31. [dividend_yfinance](#dividend_yfinance)
32. [financial_quarter_list](#financial_quarter_list)
33. [financial_quarterly](#financial_quarterly)
34. [financial_quarter_yfinance_list](#financial_quarter_yfinance_list)
35. [raw_quarterly_financials_yfinance](#raw_quarterly_financials_yfinance)
36. [financial_quarterly_yfinance](#financial_quarterly_yfinance)
37. [ohlcv_monthly_list](#ohlcv_monthly_list)
38. [raw_ohlcv_monthly](#raw_ohlcv_monthly)
39. [ohlcv_daily](#ohlcv_daily)
40. [mops_quarterly_financials_quarter_list](#mops_quarterly_financials_quarter_list)
41. [raw_mops_quarterly_financials](#raw_mops_quarterly_financials)
42. [mops_quarterly_financials](#mops_quarterly_financials)
43. [financial_analysis_year_list](#financial_analysis_year_list)
44. [raw_financial_analysis](#raw_financial_analysis)
45. [financial_analysis](#financial_analysis)
46. [foreign_ownership_monthly_list](#foreign_ownership_monthly_list)
47. [raw_foreign_ownership](#raw_foreign_ownership)
48. [foreign_ownership](#foreign_ownership)
49. [sbl_history_monthly_list](#sbl_history_monthly_list)
50. [raw_sbl_history](#raw_sbl_history)
51. [sbl_history](#sbl_history)
52. [institutional_monthly_list](#institutional_monthly_list)
53. [raw_institutional_net_buy_sell](#raw_institutional_net_buy_sell)
54. [institutional_net_buy_sell](#institutional_net_buy_sell)
55. [market_valuation_date_list](#market_valuation_date_list)
56. [raw_market_valuation_summary](#raw_market_valuation_summary)
57. [market_valuation_summary](#market_valuation_summary)
58. [company_valuation_monthly_list](#company_valuation_monthly_list)
59. [raw_company_valuation](#raw_company_valuation)
60. [company_valuation](#company_valuation)
61. [finmind_news_monthly_list](#finmind_news_monthly_list)
62. [raw_finmind_news](#raw_finmind_news)
63. [finmind_news](#finmind_news)
64. [taifex_derivatives_day_list](#taifex_derivatives_day_list)
65. [raw_taifex_derivatives](#raw_taifex_derivatives)
66. [taifex_derivatives_daily](#taifex_derivatives_daily)
67. [market_material_info_day_list](#market_material_info_day_list)
68. [raw_market_material_info](#raw_market_material_info)
69. [material_info](#material_info)
70. [factory_registry_snapshot_list](#factory_registry_snapshot_list)
71. [raw_factory_registry](#raw_factory_registry)
72. [listed_company_factory](#listed_company_factory)
73. [us_macro_change_list](#us_macro_change_list)
74. [raw_us_macro](#raw_us_macro)
75. [us_macro_daily](#us_macro_daily)
76. [taiwan_vix_estimate_day_list](#taiwan_vix_estimate_day_list)
77. [raw_taiwan_vix_estimate](#raw_taiwan_vix_estimate)
78. [taiwan_vix_estimate](#taiwan_vix_estimate)
79. [us_trade_change_list](#us_trade_change_list)
80. [raw_us_trade](#raw_us_trade)
81. [us_trade_hs4_monthly](#us_trade_hs4_monthly)
82. [comtrade_change_list](#comtrade_change_list)
83. [raw_comtrade](#raw_comtrade)
84. [comtrade_dataset](#comtrade_dataset)
85. [comtrade_trade](#comtrade_trade)
86. [openfun_material_info_day_list](#openfun_material_info_day_list)
87. [raw_openfun_material_info](#raw_openfun_material_info)
88. [openfun_material_info](#openfun_material_info)
89. [openfun_material_info_day](#openfun_material_info_day)
90. [sec_update_list](#sec_update_list)
91. [raw_sec_company](#raw_sec_company)
92. [raw_sec_filing](#raw_sec_filing)
93. [raw_sec_financial](#raw_sec_financial)
94. [sec_company](#sec_company)
95. [sec_filing](#sec_filing)
96. [sec_financial](#sec_financial)
97. [openfun_company_list](#openfun_company_list)
98. [raw_openfun_company](#raw_openfun_company)
99. [openfun_company](#openfun_company)
100. [openfun_company_version](#openfun_company_version)
101. [openfun_company_board_seat](#openfun_company_board_seat)
102. [sec_event](#sec_event)
103. [sec_text_update_list](#sec_text_update_list)
104. [raw_sec_tw_mention](#raw_sec_tw_mention)
105. [raw_sec_agreement](#raw_sec_agreement)
106. [raw_sec_filing_scan](#raw_sec_filing_scan)
107. [sec_tw_mention](#sec_tw_mention)
108. [sec_agreement](#sec_agreement)
109. [sec_filing_scan](#sec_filing_scan)
110. [sec_tw_alias_list](#sec_tw_alias_list)
111. [finnhub_news_update_list](#finnhub_news_update_list)
112. [raw_finnhub_news](#raw_finnhub_news)
113. [finnhub_news](#finnhub_news)
114. [finnhub_news_day](#finnhub_news_day)
115. [sec_annual_update_list](#sec_annual_update_list)
116. [raw_sec_business](#raw_sec_business)
117. [raw_sec_subsidiary](#raw_sec_subsidiary)
118. [sec_business](#sec_business)
119. [sec_subsidiary_exhibit](#sec_subsidiary_exhibit)
120. [sec_subsidiary](#sec_subsidiary)
121. [us_stock_update_list](#us_stock_update_list)
122. [raw_us_stock_price](#raw_us_stock_price)
123. [raw_us_stock_valuation](#raw_us_stock_valuation)
124. [us_stock_daily](#us_stock_daily)
125. [us_stock_coverage](#us_stock_coverage)
126. [us_stock_valuation_daily](#us_stock_valuation_daily)
127. [us_stock_valuation_basis](#us_stock_valuation_basis)
128. [us_history_update_list](#us_history_update_list)
129. [raw_us_history_price](#raw_us_history_price)
130. [us_history_daily](#us_history_daily)
131. [us_history_security](#us_history_security)
132. [sp500_update_list](#sp500_update_list)
133. [raw_sp500](#raw_sp500)
134. [sp500_membership](#sp500_membership)
135. [sp500_change](#sp500_change)
136. [sp500_company_version_list](#sp500_company_version_list)
137. [raw_sp500_company](#raw_sp500_company)
138. [sp500_company](#sp500_company)
139. [sec_financial_missing](#sec_financial_missing)
140. [us_listed_check_list](#us_listed_check_list)
141. [raw_us_listed_check](#raw_us_listed_check)
142. [us_listed_check](#us_listed_check)
143. [us_listed_change](#us_listed_change)

---

## v0.0.11 — 補齊 8 個先前未被 PoC SQL 覆蓋的 endpoint

> 完全遵守「不動既有 sqls，僅新增」原則。以下 8 條新 chain 各自 `_list → raw_ → 正規化 view` 三段式，
> 上游全部掛在既有 `company_basic_info_list`（或全新的最上層 `_list`，市場層級 endpoint）之下。

| Endpoint | `_list.sql`（seed） | `raw_*.sql` | 正規化 view |
| --- | --- | --- | --- |
| `GET /company/{id}/quarterly-financials`（MOPS t163sb06+t163sb04） | [mops_quarterly_financials_quarter_list](#mops_quarterly_financials_quarter_list) | [raw_mops_quarterly_financials](#raw_mops_quarterly_financials) | [mops_quarterly_financials](#mops_quarterly_financials) |
| `GET /v1/fundamentals/financial-analysis`（MOPS t51sb02，年報） | [financial_analysis_year_list](#financial_analysis_year_list) | [raw_financial_analysis](#raw_financial_analysis) | [financial_analysis](#financial_analysis) |
| `GET /company/{id}/foreign-ownership`（TWSE MI_QFIIS） | [foreign_ownership_monthly_list](#foreign_ownership_monthly_list) | [raw_foreign_ownership](#raw_foreign_ownership) | [foreign_ownership](#foreign_ownership) |
| `GET /company/{id}/sbl-history`（TWSE SBL t13sa870） | [sbl_history_monthly_list](#sbl_history_monthly_list) | [raw_sbl_history](#raw_sbl_history) | [sbl_history](#sbl_history) |
| `GET /institutional-net-buy-sell`（TWSE T86 / TPEx dailyTrade） | [institutional_monthly_list](#institutional_monthly_list) | [raw_institutional_net_buy_sell](#raw_institutional_net_buy_sell) | [institutional_net_buy_sell](#institutional_net_buy_sell) |
| `GET /market-valuation-summary`（TWSE BWIBBU_d，市場彙總） | [market_valuation_date_list](#market_valuation_date_list) | [raw_market_valuation_summary](#raw_market_valuation_summary) | [market_valuation_summary](#market_valuation_summary) |
| `GET /company-valuation`（TWSE BWIBBU_d，單股展開） | [company_valuation_monthly_list](#company_valuation_monthly_list) | [raw_company_valuation](#raw_company_valuation) | [company_valuation](#company_valuation) |
| `GET /company/{id}/news/finmind`（FinMind TaiwanStockNews） | [finmind_news_monthly_list](#finmind_news_monthly_list) | [raw_finmind_news](#raw_finmind_news) | [finmind_news](#finmind_news) |
| `GET /market-derivatives-summary`（TAIFEX TX / TXO / 三大法人，v0.0.12） | [taifex_derivatives_day_list](#taifex_derivatives_day_list) | [raw_taifex_derivatives](#raw_taifex_derivatives) | [taifex_derivatives_daily](#taifex_derivatives_daily) |
| `GET /taiwan-vix-estimate`（臺指 VIX 試算值，非官方，v0.0.17） | [taiwan_vix_estimate_day_list](#taiwan_vix_estimate_day_list) | [raw_taiwan_vix_estimate](#raw_taiwan_vix_estimate) | [taiwan_vix_estimate](#taiwan_vix_estimate) |
| `GET /us-trade/changes`（美國 HS4 進出口，普查局，v0.0.18） | [us_trade_change_list](#us_trade_change_list) | [raw_us_trade](#raw_us_trade) | [us_trade_hs4_monthly](#us_trade_hs4_monthly) |
| `GET /market-material-information`（MOPS 重大訊息 t05st02，v0.0.13） | [market_material_info_day_list](#market_material_info_day_list) | [raw_market_material_info](#raw_market_material_info) | [material_info](#material_info) |
| `GET /market-material-information/openfun`（歐噴公告歷史庫，v0.0.20） | [openfun_material_info_day_list](#openfun_material_info_day_list) | [raw_openfun_material_info](#raw_openfun_material_info) | [openfun_material_info](#openfun_material_info)、[openfun_material_info_day](#openfun_material_info_day) |
| `GET /company/{stock_id}/registration/versions`（歐噴公司登記歷史，v0.0.24） | [openfun_company_list](#openfun_company_list) | [raw_openfun_company](#raw_openfun_company) | [openfun_company](#openfun_company)、[openfun_company_version](#openfun_company_version)、[openfun_company_board_seat](#openfun_company_board_seat) |

**設計取捨**：

- 除 `mops_quarterly_financials_quarter_list`（季頻，rule 14）與 `financial_analysis_year_list`（年頻，rule 20 分流）外，
  其餘 6 條皆是「交易日頻連續資料」或「無歷史母體 endpoint 的事件資料」，PoC 階段依 rule 11 精神以**每月一次**
  as_of 取樣（而非逐日），對有 as_of 回溯 fallback 的 endpoint（foreign-ownership、sbl-history）此取樣完全不遺漏
  代表性資料；對無 fallback 的 endpoint（institutional-net-buy-sell、market-valuation-summary、company-valuation、
  news/finmind）則是 PoC 範圍內的代表性抽樣（未來如需提高密度，可額外新增「事件母體」endpoint 走完整 rule 15）。
- **爬取效率（cronjob 大量拉資料前的重點）**：
  - `company_valuation_monthly_list` 改為直接 `CROSS JOIN` [market_valuation_date_list](#market_valuation_date_list)
    （而非各自獨立 `generate_series`），確保 `/api/company-valuation` 與 `/api/market-valuation-summary` 這兩個
    共用同一份 TWSE `BWIBBU_d` 每日 payload（backend 磁碟 cache 以日期為 key）的 endpoint，**在同一天觸發**，
    讓 cron 排程實際只需對上游打 1 次（backend cache hit），而非兩個 seed 各自取樣到不同日期造成雙倍上游成本。
  - `foreign_ownership_monthly_list` / `sbl_history_monthly_list` / `institutional_monthly_list` /
    `finmind_news_monthly_list` 的取樣錨點日一律從「每月 1 日」改為「每月 5 日」，與 `market_valuation_date_list`
    對齊慣例；對沒有 as_of 回溯 fallback 的 endpoint（institutional-net-buy-sell、news/finmind）可降低命中元旦等
    連續假期、白白浪費一次 API 呼叫卻拿到空結果的機率，長期大量 cron 拉取時可省下的無效呼叫比例更明顯。
- `market_valuation_date_list` 是本次唯一「不依賴 `company_basic_info_list`」的新 `_list`，因為
  `/api/market-valuation-summary` 是市場層級彙總（無 `stock_id` 參數）；`company_valuation_monthly_list` 反過來
  依賴它取得日期集合（見上方爬取效率說明）。
- `sbl_history` / `finmind_news` 的正規化 view 需攤平陣列（`records[]` / `items[]`），依 rule 16 使用
  `CROSS JOIN LATERAL` + `COALESCE(..., '[]'::jsonb)`，found=false 或空陣列的月份自然攤平 0 列。
- 所有新增正規化 view 的 JSON 存取一律使用 `->>`（text 抽取）再視需要 `::NUMERIC` / `custom.parse_iso_date`，
  對齊既有 `financial_yearly_yfinance` / `financial_quarterly_yfinance` 已確立的型別安全慣例（避免
  `cannot cast jsonb null to type numeric`）。
- `market_valuation_summary` 未攤平 `sample_constituents` 明細陣列（PoC 範圍聚焦市場彙總指標）；
  需要成分股層級明細請改用逐股 `company_valuation`。

---

## mops_quarterly_financials_quarter_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **HTTP API endpoint**：無（純 SQL 展開，以 3 個月步長直接產生季末日）
- 對應 [`/api/company/{stock_id}/quarterly-financials`](../../app/main.py) MOPS t163sb06 + t163sb04。
- 設計理念（rule 14, 20）：季頻獨立 `_list`，不與既有 FinMind/yfinance 版季度母體混用（不同資料源分流）。
- 設計理念（rule 13）：起點對齊到設立日所在季的季末月、步長 3 個月，不再逐月展開後用 WHERE 篩季末月（輸出相同，hidden 每 tick 少算 2/3 的列）。
- **Point-in-time（2026-11-25，verify_questions I002）**：下游以 `as_of_date`（該季法定公告期限）呼叫 endpoint，endpoint 只回當天已公開的季度，所以每列恰好是 `quarter_end` 那一季且當時已公告。期限：Q1 5/15、Q2 8/31（金融業期限；一般公司 8/14 已公告）、Q3 11/14、Q4 隔年 3/31（`app/pit.py`）；上市金控的 Q1／Q3 是 5/30、11/29（2026-11-30，verify_questions I019：用 45 天取樣時金控的 Q3 還沒到期，凍結成重複的 Q2）。金控代號在 SQL 與 `app/pit.py FINANCIAL_HOLDING_CODES` 各寫一次，`tests/sql/test_pit_holding_codes_in_sync.py` 檢查兩邊相同。未到期限的季度不產生（`WHERE as_of_date <= CURRENT_DATE`，rule 13 資料邊界）。舊版以季末日取樣，每列都拿到當天尚未公告的當季（Q002 C4 73/73 違規）。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `quarter_end` | DATE | 該季最後一日（3/6/9/12 月月末） | `generate_series(..., INTERVAL '3 months')` |
| `as_of_date` | DATE | 該季財報的法定公告期限（下游 endpoint 的 as_of） | 由 `quarter_end` 計算 |

---

## raw_mops_quarterly_financials

- **上游 SQL**：[mops_quarterly_financials_quarter_list](#mops_quarterly_financials_quarter_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/quarterly-financials?as_of={as_of_date}`
  - 上游：MOPS `ajax_t163sb06`（營益分析彙總）+ `ajax_t163sb04`（綜合損益表）

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `mops_quarterly_financials_quarter_list.stk_code` |
| `quarterly_financials` | JSONB | endpoint 回傳整包 JSON | `custom.http_get_content(url)` |
| `as_of` | DATE | 查詢基準日（= 該季公告期限 `as_of_date`） | `mops_quarterly_financials_quarter_list.as_of_date` |

---

## mops_quarterly_financials

- **上游 SQL**：[raw_mops_quarterly_financials](#raw_mops_quarterly_financials)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位 align `MopsQuarterlyFinancialsResponse` + `MopsQuarterlyFinancialsData`。
- **數值為單季**（2026-11-25 修正，verify_questions I001）：MOPS t163sb06／t163sb04 是年初至今累計，endpoint 的 `data` 已換算成單季（Q2–Q4 = 本季累計 − 前一季累計，比率先還原成金額再相減）；原始累計值在 raw JSON 的 `data_ytd`。
- 金融業不在 t163sb06，只有 `eps`，營收與比率為 NULL（I009）。
- 主鍵 `as_of` 取 raw 的 seed 日期（該季公告期限），不取回應 JSON（rule 7，I004）。
- Point-in-time（I002）：`data_date` = 季末日、`available_date` = 法定公告期限，endpoint 保證 `available_date <= as_of`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_mops_quarterly_financials.stk_code` |
| `as_of` | DATE | 查詢基準日（seed 公告期限日） | `raw_mops_quarterly_financials.as_of` |
| `stock_id` | TEXT | 股票代號 | `quarterly_financials.stock_id` |
| `company_name` | TEXT | 公司名稱 | `quarterly_financials.company_name` |
| `market` | TEXT | `sii` / `otc` | `quarterly_financials.market` |
| `data_date` | DATE | 實際季度結束日 | `quarterly_financials.data_date` |
| `available_date` | DATE | 該季財報的法定公告期限（≤ `as_of`） | `quarterly_financials.available_date` |
| `fiscal_year` | NUMERIC | 財報西元年度 | `quarterly_financials.fiscal_year` |
| `quarter` | NUMERIC | 財報季度 1~4 | `quarterly_financials.quarter` |
| `revenue_millions` | NUMERIC | 單季營業收入（百萬元） | `quarterly_financials.data.revenue_millions` |
| `gross_margin_pct` | NUMERIC | 毛利率 (%) | `quarterly_financials.data.gross_margin_pct` |
| `operating_margin_pct` | NUMERIC | 營業利益率 (%) | `quarterly_financials.data.operating_margin_pct` |
| `pretax_margin_pct` | NUMERIC | 稅前純益率 (%) | `quarterly_financials.data.pretax_margin_pct` |
| `net_margin_pct` | NUMERIC | 稅後純益率 (%) | `quarterly_financials.data.net_margin_pct` |
| `eps` | NUMERIC | 單季基本每股盈餘（元） | `quarterly_financials.data.eps` |

---

## financial_analysis_year_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **HTTP API endpoint**：無（純 SQL `generate_series` 整數年）
- 對應 [`/api/v1/fundamentals/financial-analysis`](../../app/main.py) MOPS t51sb02。
- 設計理念（rule 20）：年頻但資料源為 MOPS（非 FinMind/yfinance），獨立分流，避免與
  `financial_year_list` / `financial_year_yfinance_list` 混用同一 seed。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `year` | INT | 查詢西元年（≥ 2012） | `generate_series(GREATEST(incorporation_year, 2012), year(今天 − 4 個月) − 1)`：年報隔年才公布，每年 5 月起才納入前一年度（I008） |

---

## raw_financial_analysis

- **上游 SQL**：[financial_analysis_year_list](#financial_analysis_year_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/v1/fundamentals/financial-analysis?stock_id={stk_code}&year={year}`
  - 上游：MOPS 財務分析彙整表 `t51sb02`

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `financial_analysis_year_list.stk_code` |
| `year` | INT | 查詢西元年 | `financial_analysis_year_list.year` |
| `financial_analysis` | JSONB | endpoint 回傳整包 JSON | `custom.http_get_content(url)` |

---

## financial_analysis

- **`available_date`（PIT，verify_questions I032）**：`custom.annual_report_available_date(year)`＝隔年 3/31（年報期限）。`year` 是事件鍵；查詢以 `available_date ≤ T` 篩選。

- **上游 SQL**：[raw_financial_analysis](#raw_financial_analysis)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位 align `FinancialAnalysisResponse` + `FinancialAnalysisData`（t51sb02 21 欄財務比率）。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_financial_analysis.stk_code` |
| `year` | INT | 財報西元年度 | `raw_financial_analysis.year` |
| `stock_id` | TEXT | 股票代號 | `financial_analysis.stock_id` |
| `reason` | TEXT | `found=false` 原因 | `financial_analysis.reason` |
| `company_name` | TEXT | 公司名稱 | `financial_analysis.data.company_name` |
| `market` | TEXT | `sii` / `otc` | `financial_analysis.data.market` |
| `debt_ratio` … `cash_reinvestment_ratio` | NUMERIC | t51sb02 其餘 19 個財務比率欄位（**公司自填、未經查核**，原樣保留） | `financial_analysis.data.*` |
| `debt_ratio_audited`、`current_ratio_audited`、`roe_audited`、`pretax_profit_to_capital_ratio_audited`、`net_profit_margin_audited`、`eps_audited` | NUMERIC | 用會計師查核過的年報彙總表（t163sb04 綜合損益表、t163sb05 資產負債表，Q4）依證券發行人財務報告編製準則重算（合併口徑；ROE 用本年與上年年底權益平均；EPS 是損益表的基本每股盈餘）。不適用時 NULL（金融業沒有流動比率、營業收入）。**決策請用這幾欄** | `financial_analysis.data.<欄位>_audited` |
| `audited_status` | TEXT | `ok`＝查核財報有這家；`not_filed`＝MOPS 有回應但查核財報沒有這家（`_audited` 欄為 NULL） | `financial_analysis.data.audited_status` |
| `audited_mismatch_fields` | JSONB | 自填值和查核值差超過捨入的欄位名稱陣列（EPS 差 > 0.005 元；比率差 > max(0.02 個百分點, 查核值的 1%)） | `financial_analysis.data.audited_mismatch_fields` |
| `eps_matches_audited` | BOOLEAN | 自填 EPS 是否等於查核的基本 EPS；任一邊缺值時 NULL | `financial_analysis.data.eps_matches_audited` |

- **自填 vs 查核（verify_questions I041、I046，2026-12-07）**：t51sb02 是公司自行申報的財務分析表，MOPS 不驗算、沒有查核。114 年全市場比對：263／1,971 家至少一個比率和查核財報差 > 1%（填稀釋 EPS、面額換算、母公司口徑、單位差 100 倍、正負號相反）。所以自填欄原樣保留，另外並列查核欄與不一致清單。endpoint 下載查核財報失敗時回 502（不快取、重試），不會產生查核欄空白的列。
- **rule 18**：這次就地附加欄位，不另開 `_v2`：既有列的 raw JSON 沒有查核值，本來就要全部重爬（2026-12-07 時 23 列）；並行一張舊表只會繼續提供未經查核的值。

---

## foreign_ownership_monthly_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **已下市公司（I034 方案 A，2026-12-03）**：另以 `UNION ALL` 讀 [delisted_company_list](#delisted_company_list)，取樣日從 2017-05-05 起、到終止日前（`LEAST(上限, delisting_date - 1)`）。上游沒有上市日，所以一律從 2017-05-05 起；上市日晚於起點的公司，上市前的列會回 found=false。backend 在現行清單查不到時改查已下市名單（`app/delisted_source.py`）。 **下市後仍留在 `company_basic_info_list` 的公司**（該表只增不減）：現行分支同樣停在終止日前一天，掛牌日到終止日的列不變（I062）。
- **HTTP API endpoint**：無（純 SQL `generate_series`）
- 對應 [`/api/company/{stock_id}/foreign-ownership`](../../app/main.py) 上市 TWSE MI_QFIIS／上櫃 TPEx qfii（I006）。
- 設計理念（rule 11, 15 退化特例）：交易日頻連續資料 + 有回溯 fallback，每月一次取樣即可。
- 邊界（rule 13）：上櫃股起點下限 2007-05-05（TPEx qfii 實測最早有資料日 2007-05-02），上市股 2004-02-05。
- 爬取效率：取樣錨點日固定在每月 5 日（而非 1 日），降低命中元旦等長假的機率。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `month_start_date` | DATE | 每月 5 日（從 `GREATEST(掛牌日之後第一個 5 日, 2004-02-05；上櫃 2007-05-05)` 起；2004-02 那列改用下限 2004-02-11） | `generate_series(...)` |

---

## raw_foreign_ownership

- **上游 SQL**：[foreign_ownership_monthly_list](#foreign_ownership_monthly_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/foreign-ownership?as_of={month_start_date}`
  - 上游：上市 TWSE 外資及陸資投資持股統計 `MI_QFIIS`；上櫃 TPEx 僑外資及陸資持股比例 `qfii`（無陸資上限與異動日期，對應欄位為 NULL）

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `foreign_ownership_monthly_list.stk_code` |
| `foreign_ownership` | JSONB | endpoint 回傳整包 JSON | `custom.http_get_content(url)` |
| `as_of` | DATE | 查詢基準日 | `foreign_ownership_monthly_list.month_start_date` |

---

## foreign_ownership

- **上游 SQL**：[raw_foreign_ownership](#raw_foreign_ownership)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位 align `ForeignOwnershipResponse` + `ForeignOwnershipRow`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_foreign_ownership.stk_code` |
| `as_of` | DATE | 查詢基準日 | `foreign_ownership.as_of` |
| `stock_id` | TEXT | 股票代號 | `foreign_ownership.stock_id` |
| `data_date` | DATE | 實際資料日期（可能早於 as_of） | `foreign_ownership.data_date` |
| `stock_name` | TEXT | 證券名稱 | `foreign_ownership.row.stock_name` |
| `issued_shares` … `china_investment_limit_ratio_pct` | NUMERIC | `ForeignOwnershipRow` 其餘數值欄位 | `foreign_ownership.row.*` |
| `change_reason` | TEXT | 與前日異動原因 | `foreign_ownership.row.change_reason` |
| `last_change_date` | DATE | 最近一次申報異動日期 | `foreign_ownership.row.last_change_date` |

---

## sbl_history_monthly_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **已下市公司（I034 方案 A，2026-12-03）**：另以 `UNION ALL` 讀 [delisted_company_list](#delisted_company_list)，取樣日從 2017-05-05 起、到終止日前（`LEAST(上限, delisting_date - 1)`）。上游沒有上市日，所以一律從 2017-05-05 起；上市日晚於起點的公司，上市前的列會回 found=false。backend 在現行清單查不到時改查已下市名單（`app/delisted_source.py`）。 **下市後仍留在 `company_basic_info_list` 的公司**（該表只增不減）：現行分支同樣停在終止日前一天，掛牌日到終止日的列不變（I062）。
- **HTTP API endpoint**：無（純 SQL `generate_series`）
- 對應 [`/api/company/{stock_id}/sbl-history`](../../app/main.py) TWSE SBL t13sa870。
- 設計理念（rule 11, 15 退化特例）：backend 以 31 日視窗（`[as_of − 30, as_of]`）回溯，每月取樣一次，不打過密日期。相鄰取樣只差 28–31 天，視窗會重疊 1–3 天；重疊日的紀錄由下游 [sbl_history](#sbl_history) 濾掉（verify_questions I017）。
- 爬取效率：取樣錨點日固定在每月 5 日，與其餘新增 monthly seed 慣例一致。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `month_start_date` | DATE | 每月 5 日（從 `GREATEST(掛牌日之後第一個 5 日, 2005-02-05)` 起） | `generate_series(...)` |

---

## raw_sbl_history

- **上游 SQL**：[sbl_history_monthly_list](#sbl_history_monthly_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/sbl-history?as_of={month_start_date}`
  - 上游：TWSE 借券歷史還券明細 `t13sa870`

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `sbl_history_monthly_list.stk_code` |
| `sbl_history` | JSONB | endpoint 回傳整包 JSON（含 `records[]`） | `custom.http_get_content(url)` |
| `as_of` | DATE | 查詢基準日 | `sbl_history_monthly_list.month_start_date` |

---

## sbl_history

- **上游 SQL**：[raw_sbl_history](#raw_sbl_history)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位 align `SblHistoryResponse` + `SblHistoryRecord`；`CROSS JOIN LATERAL` 攤平 `records[]`。
- 去重（verify_questions I017）：只保留 `completion_date > as_of − 1 個月` 的紀錄，讓每筆還券紀錄只歸屬一個 as_of（上游視窗重疊造成的重複，2026-11-27 實測 296 列）。WHERE 是單純比較、沒有 subquery，符合 rule 16。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_sbl_history.stk_code` |
| `as_of` | DATE | 查詢基準日 | `sbl_history.as_of` |
| `stock_id` | TEXT | 股票代號 | `sbl_history.stock_id` |
| `data_date` | DATE | 實際找到的最近完成還券日期 | `sbl_history.data_date` |
| `transaction_date` | DATE | 借券成交日期 | `sbl_history.records[].transaction_date` |
| `stock_name` | TEXT | 證券名稱 | `sbl_history.records[].stock_name` |
| `transaction_type` | TEXT | 交易方式 | `sbl_history.records[].transaction_type` |
| `quantity_lots` | NUMERIC | 成交數量 | `sbl_history.records[].quantity_lots` |
| `fee_rate_pct` | NUMERIC | 成交費率 (%) | `sbl_history.records[].fee_rate_pct` |
| `completion_close_price` | NUMERIC | 完成還券日收盤價 | `sbl_history.records[].completion_close_price` |
| `completion_date` | DATE | 完成還券日期 | `sbl_history.records[].completion_date` |
| `lending_days` | NUMERIC | 借券天數 | `sbl_history.records[].lending_days` |

---

## institutional_monthly_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **已下市公司（I034 方案 A，2026-12-03）**：另以 `UNION ALL` 讀 [delisted_company_list](#delisted_company_list)，取樣日從 2017-05-05 起、到終止日前（`LEAST(上限, delisting_date - 1)`）。上游沒有上市日，所以一律從 2017-05-05 起；上市日晚於起點的公司，上市前的列會回 found=false。backend 在現行清單查不到時改查已下市名單（`app/delisted_source.py`）。 **下市後仍留在 `company_basic_info_list` 的公司**（該表只增不減）：現行分支同樣停在終止日前一天，掛牌日到終止日的列不變（I062）。
- **HTTP API endpoint**：無（純 SQL `generate_series`）
- 對應 [`/api/institutional-net-buy-sell`](../../app/main.py) TWSE T86 / TPEx dailyTrade。
- 設計理念（rule 11）：交易日頻連續資料、無回溯 fallback，PoC 每月一次代表性取樣。
- 爬取效率：本 endpoint 無 fallback，取樣錨點日固定在每月 5 日以降低命中假日、拿到空結果的機率。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `month_start_date` | DATE | 每月 5 日（從 `GREATEST(listing_date, 2012-05-02；上櫃 2014-12-01)` 起，TPEx 更早的日子只回空表，I084） | `generate_series(...)` |

---

## raw_institutional_net_buy_sell

- **上游 SQL**：[institutional_monthly_list](#institutional_monthly_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/institutional-net-buy-sell?stk_code={stk_code}&date={month_start_date}`
  - 上游：TWSE 三大法人買賣超日報 `T86` / TPEx `dailyTrade`

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `institutional_monthly_list.stk_code` |
| `institutional_net_buy_sell` | JSONB | endpoint 回傳整包 JSON | `custom.http_get_content(url)` |
| `as_of` | DATE | 查詢基準日 | `institutional_monthly_list.month_start_date` |

---

## institutional_net_buy_sell

- **上游 SQL**：[raw_institutional_net_buy_sell](#raw_institutional_net_buy_sell)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位 align `InstitutionalNetBuySellResponse` + `InstitutionalNetBuySellRow`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_institutional_net_buy_sell.stk_code` |
| `as_of` | DATE | 查詢基準日（seed 取樣日；回應失敗時仍有值，I004）。實際交易日見 `trade_date` | `raw_institutional_net_buy_sell.as_of` |
| `market` | TEXT | `上市` / `上櫃` | `institutional_net_buy_sell.market` |
| `trade_date` | DATE | 明細所屬交易日 | `institutional_net_buy_sell.row.trade_date` |
| `stock_name` | TEXT | 股票簡稱 | `institutional_net_buy_sell.row.stock_name` |
| `foreign_investors_net_buy_sell` … `total_institutional_net_buy_sell` | NUMERIC | `InstitutionalNetBuySellRow` 其餘買賣超股數欄位 | `institutional_net_buy_sell.row.*` |

---

## market_valuation_date_list

- **上游 SQL**：無（最上層 `_list`）
- **HTTP API endpoint**：無（純 SQL `generate_series`）
- 對應 [`/api/market-valuation-summary`](../../app/main.py) TWSE BWIBBU_d（市場層級彙總，無 stock_id 維度）。
- 設計理念（rule 11）：單日全市場彙總、無回溯 fallback，PoC 每月一次（每月 5 日）代表性取樣。
- **邊界（rule 13）**：起點 2017-05-05。TWSE BWIBBU_d 雖自 2005-09-02 起有資料，但 2017-04-05 以前 payload 只有 5 欄（無收盤價），backend 依 8 欄格式解析而失敗；實測 pop 2017-05 以前 139 列全部 NULL。backend 支援舊格式後可往回調，並同步調整 [company_valuation_monthly_list](#company_valuation_monthly_list)。
- **已知限制**：5 日落在週末 / 假日時無回溯，2017-05 以後約 1/3 列為 NULL，需 backend 加回溯才能解。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `valuation_date` | DATE | 每月 5 日（從 2017-05-05 起） | `generate_series(...)` |

---

## raw_market_valuation_summary

- **上游 SQL**：[market_valuation_date_list](#market_valuation_date_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/market-valuation-summary?date={valuation_date}&sample_size=5`
  - 上游：TWSE 收盤後個股本益比、殖利率及股價淨值比 `BWIBBU_d`

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `valuation_date` | DATE | 查詢日 | `market_valuation_date_list.valuation_date` |
| `market_valuation_summary` | JSONB | endpoint 回傳整包 JSON | `custom.http_get_content(url)` |

---

## market_valuation_summary

- **上游 SQL**：[raw_market_valuation_summary](#raw_market_valuation_summary)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位 align `MarketValuationSummaryResponse` + `MarketValuationSummary`（彙總層級，未含 `sample_constituents` 明細）。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `valuation_date` | DATE | 查詢日 | `raw_market_valuation_summary.valuation_date` |
| `as_of` | DATE | 查詢日（= seed `valuation_date`，I004） | `raw_market_valuation_summary.valuation_date` |
| `market_scope` | TEXT | 市場範圍描述 | `market_valuation_summary.market_scope` |
| `calculation_method` | TEXT | 計算方法標記 | `market_valuation_summary.calculation_method` |
| `total_market_cap` … `excluded_no_shares` | NUMERIC | `MarketValuationSummary` 其餘 16 個彙總欄位 | `market_valuation_summary.summary.*` |

---

## delisted_company_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `listed_company_list`）
- **HTTP API endpoint**：[`/api/companies/delisted`](../../app/main.py)（TWSE OpenAPI `suspendListingCsvAndHtml`＋TPEx `company/deListed`，`app/delisted_source.py`）
- **用途**（verify_questions I034 方案 A，存活者偏差）：已下市、不在現行清單的公司。`company_valuation_monthly_list`、`ohlcv_monthly_list`、
  `institutional_monthly_list`、`sbl_history_monthly_list`、`foreign_ownership_monthly_list` 以 `UNION ALL` 讀它，為已下市公司產生 2017-05 起到終止日前的取樣列。
- **沒有接的 seed**：MOPS 系列（月營收彙總、季報、財務分析、產品營收、基本資料）上游已移除終止公開發行的公司（I034 實測），
  FinMind 系（營收、股利）對下市股不完整，yfinance 沒有下市股——都不為已下市公司產生列。
- **限制**：上游沒有上市日與產業別；代號會重複使用（現行公司優先）。endpoint 任一市場筆數低於下限（上市 200、上櫃 300）回 503。
- **設計理念（rule 6 / 7）**：`stk_code` 唯一，與 `company_basic_info_list` 不重疊（endpoint 排除現行上市櫃）。
- **現行名單的更新（I081）**：seed 只新增、不更新。公司上市、改名或下市後，用 MCP tool `company_refresh`（先 dry run）更新 `listed_company_list`，
  並重新載入基本資料缺少或名稱不同的公司（`company_list` 與 `company_basic_info_list` 兩層都要）。建議每月一次。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `companies[].stk_code` |
| `company_name` | TEXT | 公司名稱（終止名單上的名稱） | `companies[].company_name` |
| `market` | TEXT | 終止前最後的市場別（上市／上櫃） | `companies[].market` |
| `delisting_date` | DATE | 終止上市／上櫃日 | `custom.parse_iso_date(companies[].delisting_date)` |

---

## company_valuation_monthly_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **已下市公司（I034 方案 A，2026-12-03）**：另以 `UNION ALL` 讀 [delisted_company_list](#delisted_company_list)，取樣日從 2017-05-05 起、到終止日前（`LEAST(上限, delisting_date - 1)`）。上游沒有上市日，所以一律從 2017-05-05 起；上市日晚於起點的公司，上市前的列會回 found=false。backend 在現行清單查不到時改查已下市名單（`app/delisted_source.py`）。 **下市後仍留在 `company_basic_info_list` 的公司**（該表只增不減）：現行分支同樣停在終止日前一天，掛牌日到終止日的列不變（I062）。
- **HTTP API endpoint**：無（純 SQL `generate_series`）
- 對應 [`/api/company-valuation`](../../app/main.py) 上市 TWSE BWIBBU_d／上櫃 TPEx peQryDate + dailyQuotes（單股展開；上櫃 2026-11-25 起支援，I005）。
- **爬取效率**：取樣日格點與 [market_valuation_date_list](#market_valuation_date_list) **完全相同**（起點 2017-05-05、每月 5 日），
  兩個 endpoint 共用同一份 TWSE `BWIBBU_d` 每日 payload（backend 依日期磁碟 cache），對齊取樣日期後
  同一天只會打上游 1 次。若調整 `market_valuation_date_list` 的起點，這裡要同步改。
- **設計理念（rule 13）**：掛牌日邊界直接寫進 `generate_series` 起點（`GREATEST(2017-05-05, 掛牌日當月 5 日；掛牌日晚於 5 日則下月 5 日)`），
  不再 `CROSS JOIN` 全部日期後用 `WHERE valuation_date >= listing_date` 篩。輸出與舊版相同（實測 85,555 列，雙向 `EXCEPT ALL` 皆 0）。
  `WHERE listing_date IS NOT NULL` 為技術性 guard（rule 13 例外）。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `valuation_date` | DATE | 掛牌後每月 5 日（格點與 `market_valuation_date_list` 相同） | `generate_series(...)` |

---

## raw_company_valuation

- **上游 SQL**：[company_valuation_monthly_list](#company_valuation_monthly_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company-valuation?stock_id={stk_code}&date={valuation_date}`
  - 上游：上市 TWSE `BWIBBU_d`；上櫃 TPEx `peQryDate`（本益比 / 殖利率 / 股價淨值比）+ `dailyQuotes`（收盤價），2007-01-02 起

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_valuation_monthly_list.stk_code` |
| `company_valuation` | JSONB | endpoint 回傳整包 JSON | `custom.http_get_content(url)` |
| `as_of` | DATE | 查詢基準日 | `company_valuation_monthly_list.valuation_date` |

---

## company_valuation

- **上游 SQL**：[raw_company_valuation](#raw_company_valuation)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位 align `CompanyValuationResponse` + `MarketValuationConstituent`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_company_valuation.stk_code` |
| `as_of` | DATE | 查詢日（seed 日期；回應失敗時仍有值，I004） | `raw_company_valuation.as_of` |
| `stock_id` | TEXT | 股票代號 | `company_valuation.stock_id` |
| `reason` | TEXT | `found=false` 原因 | `company_valuation.reason` |
| `calculation_method` | TEXT | 計算方法標記 | `company_valuation.calculation_method` |
| `stock_name` | TEXT | 股票名稱 | `company_valuation.constituent.stock_name` |
| `close_price` … `dps` | NUMERIC | `MarketValuationConstituent` 其餘反推數值欄位 | `company_valuation.constituent.*` |
| `financial_report_period` | TEXT | BWIBBU「財報年/季」（民國，例 `115/2`）：PER／PBR 用的財報基準；上櫃（TPEx peQryDate）2025-01-02 起才有，`115Q3` 正規化成 `115/3`，之前為 NULL（I025、I055） | `company_valuation.constituent.financial_report_period` |
| `dividend_year` | TEXT | 「股利年度」：殖利率用的股利年度（I025） | `company_valuation.constituent.dividend_year` |
| `basis_reference_date` | DATE | 比較基準日：財報季底或之前最近的交易日；沒有財報年/季時為 NULL（I087） | `company_valuation.constituent.basis_reference_date` |
| `shares_change_ratio` | NUMERIC | 當天發行股數 ÷ 基準日發行股數 | `company_valuation.constituent.shares_change_ratio` |
| `shares_status` | TEXT | `ok`、`changed`（差 20% 以上）、`suspect`（官方股數很可能多打或少打一位，市值不可用）、`unknown` | `company_valuation.constituent.shares_status` |
| `per_basis_status` | TEXT | 本益比：`ok`、`shares_changed`、`eps_moved_5x`、`unknown`、`no_value` | `company_valuation.constituent.per_basis_status` |
| `pbr_basis_status` | TEXT | 淨值比：`ok`、`shares_changed`、`unknown`、`no_value` | `company_valuation.constituent.pbr_basis_status` |
| `dividend_yield_basis_status` | TEXT | 殖利率：`ok`、`shares_changed`、`dividend_exceeds_price`、`unknown`、`no_value` | `company_valuation.constituent.dividend_yield_basis_status` |

- **選股前先看 `*_basis_status`（I087）**：公司股數大幅變動後，官方的每股盈餘、每股淨值、每股股利不會同一天換成新股數，比率可能差好幾倍。官方原值不改，`ok` 以外都要先查證。上櫃 2025 年以前沒有財報年/季，一律是 `unknown`。

- **`eps_ttm` 不一定等於公司公告的 EPS（verify_questions I020）**：`eps_ttm` = 收盤價 ÷ TWSE PER。TWSE 的 PER 分母是「近四季稅後淨利（未扣特別股股利）÷（普通股＋特別股股數，即實收資本額 ÷ 10）」，公告的基本 EPS 是「扣掉特別股股利 ÷ 普通股」。沒有特別股的公司兩者相同（2330、2886 比值 1.000），有特別股的金控偏低（2882 0.930–0.948、2881 0.926–0.936、2891 0.979–0.981）。比對 MOPS EPS 時，比值的下限是普通股 ÷（實收資本額 ÷ 10），見 Q010 C2。

---

## finmind_news_daily_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **角色**：seed — FinMind 新聞的逐日母體，每 `(stk_code, news_date)` 一列，GREATEST(上市日, 2021-02-01) 到昨天（I018；更早 FinMind 沒有收錄，I086）。不含今天：當天的新聞還沒收完，insert 當下會凍結成半天。
- **下游**：`raw_finmind_news_daily`（`/api/company/{id}/news/finmind?as_of=news_date`）→ `finmind_news_daily`（欄位同 `finmind_news`）。adapter 依 link 去重（同一 link 留最新的標題版本）。
- **成本**：每列一次 FinMind（免費層 300 req/hr，與其他 FinMind seed 共用）；母體約 1,000 檔 × 2,800 天，只依題目指定股票與窗口補爬，不要整表排程。
- 月取樣的 `finmind_news_monthly_list` 保留；兩張表在每月 5 日重疊、值相同，合併時以 `(stk_code, as_of, link)` 去重。

## finmind_news_monthly_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **HTTP API endpoint**：無（純 SQL `generate_series`）
- 對應 [`/api/company/{stock_id}/news/finmind`](../../app/main.py) FinMind `TaiwanStockNews`。
- 設計理念（rule 15 附註）：新聞為事件/文字資料且無 interpolation、無歷史母體 endpoint，
  PoC 階段每月一次代表性取樣（已知會漏掉大部分無新聞月份，未來可補「新聞歷史」事件母體 endpoint）。
- 爬取效率：本 endpoint 無回溯 fallback，取樣錨點日固定在每月 5 日以降低命中元旦等連續假期的機率。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `month_start_date` | DATE | 每月 5 日（從 `GREATEST(listing_date, 2019-01-01)` 起） | `generate_series(...)` |

---

## raw_finmind_news

- **上游 SQL**：[finmind_news_monthly_list](#finmind_news_monthly_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/news/finmind?as_of={month_start_date}`
  - 上游：FinMind v4 `TaiwanStockNews`

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `finmind_news_monthly_list.stk_code` |
| `finmind_news` | JSONB | endpoint 回傳整包 JSON（含 `items[]`） | `custom.http_get_content(url)` |
| `as_of` | DATE | 查詢基準日 | `finmind_news_monthly_list.month_start_date` |

---

## finmind_news

- **上游 SQL**：[raw_finmind_news](#raw_finmind_news)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位 align `FinMindNewsResponse` + `FinMindNewsItem`；`CROSS JOIN LATERAL` 攤平 `items[]`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_finmind_news.stk_code` |
| `as_of` | DATE | 查詢基準日（seed 日期，I004） | `raw_finmind_news.as_of` |
| `stock_id` | TEXT | 股票代號 | `finmind_news.stock_id` |
| `data_date` | DATE | 實際回傳新聞日期 | `finmind_news.data_date` |
| `news_date` | DATE | 該則新聞發布日期 | `finmind_news.items[].date` |
| `title` | TEXT | 新聞標題 | `finmind_news.items[].title` |
| `source` | TEXT | 新聞來源媒體 | `finmind_news.items[].source` |
| `link` | TEXT | 原始新聞連結 | `finmind_news.items[].link` |

---

## chain_list

- **上游 SQL**：無（最上層 `_list`）
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/chains`
  - 上游網站：[櫃買中心 · 產業價值鏈資訊平台](https://ic.tpex.org.tw/)（沒有官方 JSON API；本服務在 `app/icchain.py::IC_CHAINS` 以常數提供）

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `ic_code` | TEXT | 產業鏈代碼（如 `D000` 半導體、`A300` 電動車、`5300` 人工智慧） | `chains[].ic_code` |
| `ic_name` | TEXT | 產業鏈中文名稱 | `chains[].ic_name` |

---

## raw_chain_info

- **上游 SQL**：[chain_list](#chain_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/chain/{ic_code}`
  - 上游網站：櫃買中心 · 產業價值鏈資訊平台 `https://ic.tpex.org.tw/introduce.php?ic={IC_CODE}`（server-rendered HTML,BeautifulSoup(lxml) 解析）
  - 首次任一查詢觸發背景拉 47 條鏈、落盤至 `data/icchain.json`（TTL 7 天）；僅保留 `<b>本國</b>` 區段

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `ic_code` | TEXT | 產業鏈代碼 | `chain_list.ic_code` |
| `ic_name` | TEXT | 產業鏈中文名稱 | `chain_list.ic_name` |
| `url` | TEXT | 本次呼叫的完整 URL（除錯用） | `'http://.../api/chain/' \|\| ic_code` |
| `segments` | JSONB | endpoint 回傳的整段 JSON（含上中下游樹、`top_code`、`sub_code`、各公司清單） | `custom.http_get_content(url)` |

---

## chain_info_list

- **上游 SQL**：[raw_chain_info](#raw_chain_info)
- **HTTP API endpoint**：無（純 JSONB 展開）
- **角色**：seed（`_list`）。詳見 **rule 21**——因為此 view 對 `raw_chain_info.segments` 做 3 層 `CROSS JOIN LATERAL`（一列 47 鏈 → ~2200 列公司），且下游 `company_list` 是唯二消費者之一。若維持純 view chain，pg_ivm 展開時會把 lateral 重複計算並間接讓 `raw_chain_info` 的 `chain_list` 上游被反覆重掃，等於間接呼叫 47 次 `/api/chain/{ic_code}`。改造成 `_list` 後由 pipeline 物化到 `pop.chain_info_list`，下游只讀該物化表。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `ic_code` | TEXT | 產業鏈代碼 | `segments.segments.ic_code` |
| `ic_name` | TEXT | 產業鏈中文名稱 | `segments.segments.ic_name` |
| `segment_key` | TEXT | 段位代號（`upstream` / `midstream` / `downstream`） | `segments.segments.segments` jsonb_each key |
| `top_code` | TEXT | 該段位下的「主分類」代碼 | `segments.segments.segments[*].top_code` |
| `top_name` | TEXT | 主分類中文名 | `segments.segments.segments[*].top_name` |
| `sub_code` | TEXT | 主分類下的「次分類」代碼 | `segments.segments.segments[*].sub_chains[*].sub_code` |
| `sub_name` | TEXT | 次分類中文名 | `segments.segments.segments[*].sub_chains[*].sub_name` |
| `stk_code` | TEXT | 該次分類下的公司股票代號 | `segments.segments.segments[*].sub_chains[*].companies[*].stk_code` |
| `company_name` | TEXT | 公司名稱 | `segments.segments.segments[*].sub_chains[*].companies[*].name` |

---

## company_list

- **上游 SQL**：[chain_info_list](#chain_info_list)
- **HTTP API endpoint**：無（純 SQL `GROUP BY stk_code`，rule 2）
- **設計理念**：只讀已物化的 `pop.chain_info_list`（rule 21），所以 `hidden.company_list` 每次 cron tick 都是純 SQL、不會重打 47 條 `/api/chain/*`。以 `stk_code` 為唯一 key（rule 6），同一公司在不同產業鏈名稱不一致時取 `MIN(company_name)`，避免同代號兩列讓下游 `raw_*` 重複發查。本表是 seed，不經 pg_ivm 展開，`GROUP BY` 不受 rule 16 限制。
- **曾經的寫法**：commit `45ecf3f` 為了讓 poc `LIMIT 1` 不展開全部產業鏈，改成以 recursive CTE 直接呼叫 `/api/chain/*`，違反 rule 2，也讓 pop 的 cron 每 tick 重打 API；現在 API 回應有 `job_control.http_cache`，poc 全展開冷啟動約 0.4 秒，已無此必要。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號（例 `2330`） | `chain_info_list.stk_code` |
| `company_name` | TEXT | 公司名稱（產業鏈樹中的顯示名稱） | `chain_info_list.company_name` |

---

## product_revenue_filer_scope_list

- **上游 SQL**：無外部（純 SQL `generate_series` + `VALUES` 產生時間邊界 × 市場）
- **HTTP API endpoint**：無（是 `_list` seed table,不呼叫 HTTP,rule 2）
- **設計理念（rule 15 支援）**：PoC 階段預設「近 5 年」的 MOPS 產品營收全公司掃描範圍。若未來要擴大到完整歷史,只需修改本檔的 `INTERVAL '5 years'`,此為**唯一時間邊界調整點**,下游 `raw_product_revenue_filers` / `product_revenue_filer_list` / `raw_product_revenue` / `product_revenue` 均自動跟隨擴大。
- **終點（rule 13，I038）**：只到申報期限（次月 10 日，`custom.revenue_available_date`）已過的最近一個月：`date_trunc('month', CURRENT_DATE - 10) - 1 month`。MOPS 申報清單在期限前會隨申報進度變長、未來月份回空清單，而 `raw_product_revenue_filers` 每列只抓一次就凍結；上限若是當月，期限前抓到的部分清單會讓晚申報的公司永遠缺（2026-12-05：11511 上市 13 家、11510 143 家）。同 `ohlcv_current_day_list` 的 `CURRENT_DATE - 1`（I021）：過濾的是「還沒定案的時間」。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `ym` | TEXT | 民國年月 5 碼字串（例 `'11312'` = 民國 113 年 12 月） | `generate_series(now - 5y, 期限已過的最近一個月, '1 month')` 民國化 |
| `market` | TEXT | 市場別（`'sii'` = 上市 / `'otc'` = 上櫃） | `VALUES ('sii'), ('otc')` |

---

## raw_product_revenue_filers

- **上游 SQL**：[product_revenue_filer_scope_list](#product_revenue_filer_scope_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/product-revenue/filers?ym={ym}&market={market}`
  - 上游資料源：[公開資訊觀測站 (MOPS) ajax_t05st08_all](https://mops.twse.com.tw/mops/web/ajax_t05st08_all)（該月該市場所有申報「各項產品業務營收」的公司清單）
- 設計理念（rule 15）：MOPS 各項產品業務營收 IFRS 後改自願申報,非每公司每月都有申報。本 raw 對每 `(ym, market)` 打一次 filers endpoint,取得「真正有申報的 co_id 陣列」,供下游 `product_revenue_filer_list` 攤平為 (co_id × ym) 事件母體。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `ym` | TEXT | 民國年月 5 碼字串 | `product_revenue_filer_scope_list.ym` |
| `market` | TEXT | 市場別 | `product_revenue_filer_scope_list.market` |
| `filers` | JSONB | filers endpoint 回傳整包 JSON（含 `co_ids[]`, `ym`, `market`, `total_count`） | `custom.http_get_content(url)` |

---

## product_revenue_filer_list

- **上游 SQL**：[raw_product_revenue_filers](#raw_product_revenue_filers)
- **HTTP API endpoint**：無（`_list` 不呼叫 HTTP,rule 2）
- 設計理念（rule 15）：product_revenue 屬「事件性資料」— 每公司只在自己申報的月份才有明細。事件母體由 MOPS 該月申報清單決定,非以規則性格點採樣。
- 設計理念（rule 12）：民國年月字串 ym（例 `'11312'`）→ 西元 `DATE` report_month（`2024-12-01`）。
- 設計理念（rule 6）：以 `(stk_code, report_month)` 為唯一 key(同一公司同月僅一次申報)。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號（`filers.co_ids[]` 展開） | `raw_product_revenue_filers.filers.co_ids[]` |
| `ym` | TEXT | 民國年月 5 碼字串 | `raw_product_revenue_filers.ym` |
| `report_month` | DATE | 申報年月（西元,該月 1 日） | `ym` 民國→西元 |

---

## raw_product_revenue

- **上游 SQL**：[product_revenue_filer_list](#product_revenue_filer_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/product-revenue?as_of={report_month}`
  - 上游：[公開資訊觀測站 (MOPS) t05st08「各項產品業務營收統計表」](https://mops.twse.com.tw/mops/web/t05st08)。三步驟 HTTP 流程（描述見 `app/main.py` endpoint）。
- 設計理念（rule 15）：以事件母體 `product_revenue_filer_list` 每列（實際有申報的月份）觸發一次 as_of 呼叫,非笛卡兒積遍歷所有 (公司 × 月)。
- 設計理念（rule 1）：as_of 使用該月月首（`custom.date_to_iso(report_month)`）而非月末,因 `INTERVAL` 位移轉 `DATE` 需要 STABLE cast，違反 IMMUTABLE。MOPS 同月申報 as_of 落在月首或月末都會鎖到同一次申報。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `product_revenue_filer_list.stk_code` |
| `ym` | TEXT | 民國年月 5 碼字串 | `product_revenue_filer_list.ym` |
| `report_month` | DATE | 申報年月（西元,該月 1 日） | `product_revenue_filer_list.report_month` |
| `product_revenue` | JSONB | `/product-revenue?as_of=X` endpoint 回傳整包 JSON（含 `year`, `month`, `company_name`, `items[]`） | `custom.http_get_content(url)` |

---

## product_revenue

- **`available_date`（PIT，verify_questions I032）**：`custom.revenue_available_date(report_month)`＝營收月的次月 10 日。`report_month`（與 raw 呼叫 API 的 as_of）是**事件月**，不是可用日；查詢以 `available_date ≤ T` 篩選。

- **上游 SQL**：[raw_product_revenue](#raw_product_revenue)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位 align `ProductRevenueItem` + `ProductRevenueResponse`。
- 設計理念（rule 15）：raw 表已由事件母體驅動,每列 `(stk_code, report_month)` 都是真實有申報的事件;不需從 JSON 民國年月重新合成 `report_month`。
- 設計理念（rule 13）：不做 WHERE 過濾,以 LEFT JOIN LATERAL 攤平,保留 `items=null` / 空 array 的公司列（產品欄位為 NULL）。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_product_revenue.stk_code` |
| `ym` | TEXT | 民國年月 5 碼字串 | `raw_product_revenue.ym` |
| `report_month` | DATE | 申報年月（西元,該月 1 日） | `raw_product_revenue.report_month` |
| `stock_id` | TEXT | 股票代號（API 規範格式） | `product_revenue.stock_id` |
| `company_name` | TEXT | 公司名稱（由 MOPS 表頭解析得到） | `product_revenue.company_name` |
| `sales_return` | NUMERIC | 減：銷貨退回及折讓金額（新台幣元） | `product_revenue.sales_return` |
| `total_revenue` | NUMERIC | 合計業務營收淨額（新台幣元） | `product_revenue.total_revenue` |
| `rank` | TEXT | 產品序號標籤,例 `(1)`、`(2)`、`其他` | `product_revenue.items[].rank` |
| `name` | TEXT | 產品/業務項目名稱 | `product_revenue.items[].name` |
| `amount` | NUMERIC | 該項目營收金額（新台幣元；原始 HTML 為仟元,已乘以 1000） | `product_revenue.items[].amount` |
| `percentage` | NUMERIC | 該項目佔合計業務營收淨額 + 銷貨退回及折讓的百分比 (%) | `product_revenue.items[].percentage` |

---

## raw_company_info

- **上游 SQL**：[company_list](#company_list)
- **HTTP API endpoint**：兩個 endpoint 並列呼叫
  - `GET http://host.docker.internal:5002/api/company/{stock_id}/basic`
    - 上游：[證券交易所 (TWSE) OpenAPI](https://openapi.twse.com.tw/v1/opendata/t187ap03_L)（上市）+ [櫃買中心 (TPEx) OpenAPI](https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O)（上櫃）,合併並統一欄位、民國年日期轉 `YYYY-MM-DD`、行業代碼轉中文
  - `GET http://host.docker.internal:5002/api/company/{stock_id}/business-items`
    - 上游：[經濟部商工登記公示資料 (GCIS)](https://data.gcis.nat.gov.tw/od/data/api/236EE382-4942-41A9-BD03-CA0709025E7C),以 `tax_id` OData filter 篩出 `Cmp_Business`,並去除「１．」「2.」等序號前綴

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_list.stk_code` |
| `company_name` | TEXT | 公司名稱（傳遞自上層） | `company_list.company_name` |
| `basic` | JSONB | `/basic` endpoint 回傳整包 JSON | `custom.http_get_content('.../basic')` |
| `business_items` | JSONB | `/business-items` endpoint 回傳整包 JSON（含 `categories[]`） | `custom.http_get_content('.../business-items')` |

---

## company_basic_info_list

- **上游 SQL**：[raw_company_info](#raw_company_info)
- **HTTP API endpoint**：無（純 JSON 攤平）
- **角色**：seed（`_list`）— 每檔股票一列。作為多條 `_list` seed（`financial_year_list` / `financial_year_yfinance_list` / `financial_month_list` / `financial_month_twse_list` / `ohlcv_monthly_list`）的共同上游。
- **命名歷史**：poc 層 seed 統一以 `_list` 後綴，原名 `company_basic_info` 已改為 `company_basic_info_list` 以符合此慣例。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號（傳遞自上層） | `raw_company_info.stk_code` |
| `company_name` | TEXT | 公司名稱（傳遞自上層） | `raw_company_info.company_name` |
| `market` | TEXT | 市場別（`上市` / `上櫃`） | `basic.market` |
| `tax_id` | TEXT | 統一編號 | `basic.tax_id` |
| `address` | TEXT | 公司地址 | `basic.address` |
| `website` | TEXT | 官網 URL | `basic.website` |
| `chairman` | TEXT | 董事長姓名 | `basic.chairman` |
| `stock_id` | TEXT | 股票代號（API 規範格式,與 `stk_code` 同步） | `basic.stock_id` |
| `short_name` | TEXT | 公司簡稱 | `basic.short_name` |
| `full_name` | TEXT | 公司全名 | `basic.company_name` |
| `english_name` | TEXT | 公司英文簡稱 | `basic.english_name` |
| `listing_date` | DATE | 上市/上櫃日（`YYYY-MM-DD`,經 `custom.parse_iso_date` 解析） | `basic.listing_date` |
| `industry_code` | TEXT | 產業分類代碼 | `basic.industry_code` |
| `industry_name` | TEXT | 產業分類中文名 | `basic.industry_name` |
| `general_manager` | TEXT | 總經理姓名 | `basic.general_manager` |
| `paid_in_capital` | BIGINT | 實收資本額（純數字才轉,否則 NULL） | `basic.paid_in_capital` |
| `incorporation_date` | DATE | 公司設立日（`YYYY-MM-DD`） | `basic.incorporation_date` |

- **文字欄位已解 HTML 字元參照**（verify_questions I051，2026-12-21）：TWSE `t187ap03_L`、TPEx `mopsfin_t187ap03_O` 把 Big5 以外的罕用字輸出成 `&#21452;` 這類數字字元參照（43 家的董事長、總經理、全名、地址），API 端 `load_basic_table` 用 `html.unescape` 解碼（3714 董事長「某双某」）。
- **上櫃地址是英文**（L0）：TPEx `mopsfin_t187ap03_O` 的 `Address` 903／903 家都是英文地址，上市是中文；`address` 不做跨市場比對。



---

## company_business_items

- **上游 SQL**：[raw_company_info](#raw_company_info)
- **HTTP API endpoint**：無（純 JSON 攤平）

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stock_id` | TEXT | 股票代號 | `business_items.stock_id` |
| `code` | TEXT | 行業分類代碼（敘述條目時為 `null` / 空字串） | `business_items.categories[].code` |
| `desc` | TEXT | 該條業務敘述（已去除「１．」「2.」等前綴） | `business_items.categories[].desc` |

---

## financial_year_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **HTTP API endpoint**：無（純 SQL `generate_series`）
- 以 `GREATEST(custom.trunc_year(incorporation_date), 1992-01-01)` 為起點,`generate_series(..., CURRENT_DATE, INTERVAL '1 year')` 展開出每一個年初
- **邊界（rule 13）**：FinMind `TaiwanStockFinancialStatements` 最早一季為 1991-12-31（2026-11 實測 2330），更早的 as_of 必定回空。`incorporation_date IS NOT NULL` 為技術性 guard。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `year_start_date` | DATE | 公司歷年的 1 月 1 日（從 `GREATEST(設立年, 1992)` 到今年） | `generate_series(GREATEST(trunc_year(incorporation_date), '1992-01-01'), CURRENT_DATE, '1 year')` |

---

## raw_yearly_financials

- **上游 SQL**：[financial_year_list](#financial_year_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/financials?as_of={year_start_date}`
  - 上游：[FinMind v4](https://api.finmindtrade.com/api/v4/data) dataset `TaiwanStockFinancialStatements`（免費 300 req/hr、無需 token）
  - 處理：抓近 5 年 quarterly rows,計算 `EPS / IncomeAfterTaxes / OperatingIncome / Revenue` 的 TTM;不足 4 季的指標回 null

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `financial_year_list.stk_code` |
| `financials` | JSONB | `/financials` endpoint 整包 JSON（含 `eps`, `net_income`, `operating_margin_pct`, `revenue_ttm_from_financial_statements`, `eps.ttm_quarters`, `net_income.ttm_quarters` …） | `custom.http_get_content(url)` |
| `as_of` | DATE | 本筆對應的查詢基準日（即 `year_start_date`） | `financial_year_list.year_start_date` |

---

## financial_year_yfinance_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **HTTP API endpoint**：無（純 SQL）
- **邊界（rule 13，verify_questions I016 方案 A）**：最近已過的年報期限（隔年 3/31），每家公司 1 列；那天要的 4 季就是上一個會計年度。舊版取「今年 1/1」，往前在 Yahoo 窗口內只有 1 季，769 列 TTM 全部 NULL。只在 3/31 到 8/12 產生（I085）：第二季財報 8 月中公布後，Yahoo 就沒有全年要的第一季，之後爬只會永久存下 `found=false`（`outside_yahoo_window`）。其他月份 0 列是正常的。
- **設計理念（rule 20）**：結構同 `financial_year_list`，拆兩張是為了分流爬取（FinMind 與 yfinance 限流不同）。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `year_start_date` | DATE | **as_of 取樣日**＝最近已過的 3/31（欄位名沿用舊 seed，rule 18） | 單元素 `generate_series(GREATEST(期限, trunc_year(incorporation_date)), 期限)` |

## raw_yearly_financials_yfinance

- **上游 SQL**：[financial_year_yfinance_list](#financial_year_yfinance_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/financials/yfinance?as_of={year_start_date}`
  - 上游：yfinance Python Library（Yahoo Finance 非官方 wrapper）。與 FinMind 版同一輸出 spec,限流寬鬆許多、免 token;適合產 PoC 階段對比 / 其他 ad-hoc 研究。
- **分流點（rule 20）**：上游 seed 已從 `financial_year_list` 換為 `financial_year_yfinance_list`，與 `raw_yearly_financials` 從同一張 `financial_year_list` 向下分岐的舊架構不同；兩張 raw view 各自對應獨立 `pop.<seed>` 空表，各自進度填充。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `financial_year_yfinance_list.stk_code` |
| `financials` | JSONB | `/financials/yfinance` endpoint 整包 JSON（結構與 raw_yearly_financials 一致） | `custom.http_get_content(url)` |
| `as_of` | DATE | 本筆對應的查詢基準日 | `financial_year_yfinance_list.year_start_date` |

---

## financial_yearly_yfinance

- **上游 SQL**：[raw_yearly_financials_yfinance](#raw_yearly_financials_yfinance)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位完全與 [financial_quarterly](#financial_quarterly)、[financial_quarterly_yfinance](#financial_quarterly_yfinance) align,只差在資料源 (yfinance vs FinMind) 以及以年度為關鍵。
- 設計理念（規則 13）：不做 WHERE 過濾,保留 raw 母體的所有 rows。
- 型別安全：所有 numeric 欄位一律走 `->>` (回傳 text) 再 `::NUMERIC`,jsonb null 會安全轉為 SQL NULL,避免 `cannot cast jsonb null to type numeric`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_yearly_financials_yfinance.stk_code` |
| `as_of` | DATE | 本筆指標的查詢基準日（seed 日期，I004） | `raw_yearly_financials_yfinance.as_of` |
| `stock_id` | TEXT | 股票代號（API 規範格式） | `financials.stock_id` |
| `eps_ttm` | NUMERIC | EPS TTM | `financials.eps.ttm` |
| `latest_quarter_date` | DATE | 最新可得的單季財報日 | `financials.eps.latest_quarter_date` |
| `latest_quarter_eps` | NUMERIC | 最新單季的 EPS | `financials.eps.latest_quarter_value` |
| `net_income_ttm` | NUMERIC | 稅後淨利 TTM | `financials.net_income.ttm` |
| `latest_quarter_net_income` | NUMERIC | 最新單季稅後淨利 | `financials.net_income.latest_quarter_value` |
| `operating_margin_pct` | NUMERIC | 營業利潤率 (%) | `financials.operating_margin_pct` |
| `revenue_ttm` | NUMERIC | 營收 TTM（取自財報） | `financials.revenue_ttm_from_financial_statements` |

---

## financial_month_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **HTTP API endpoint**：無（純 SQL 產生）
- **服務的下游**：[raw_monthly_revenue](#raw_monthly_revenue)（FinMind 版）
- 設計理念（規則 11, 14, 15）：月營收公布頻率為每月一次（次月 10 日前）,幾乎所有公司每月都有,規則性格點恰等於事件母體 — 為 rule 15 的退化特例。因此仍以「每月一次」的 as_of 遍歷所有月份切片,不必以日為單位密集抓取。
- **邊界（rule 13）**：起點 `GREATEST(成立月 1 日, 2002-02-01)`。FinMind `TaiwanStockMonthRevenue` 最早一筆為 2002-01 營收（date=2002-02-01，2026-11 實測 2330）。`incorporation_date IS NOT NULL` 為技術性 guard。
- **設計理念（規則 20）**：本 seed 專供 FinMind 版 raw_monthly_revenue。TWSE/MOPS 版已於 v0.0.10 五次補丁拆到獨立 seed [financial_month_twse_list](#financial_month_twse_list)。並行拆分目的在避免共用 seed 時慢端（FinMind 免費層 300 req/hr）拖累快端（TWSE OpenAPI + MOPS t21sc03,後者有 24h server-side cache,quota 寬鬆很多）。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `month_start_date` | DATE | 從 `GREATEST(成立月, 2002-02)` 開始、每月 1 日 generate 一列,直到 CURRENT_DATE | `generate_series(...)` |

---

## raw_monthly_revenue

- **上游 SQL**：[financial_month_list](#financial_month_list)（FinMind 專屬 seed）
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/revenue?as_of={month_start_date}`
  - 上游：[FinMind v4](https://api.finmindtrade.com/api/v4/data) dataset `TaiwanStockMonthRevenue`
- 設計理念（規則 14）：月頻資料須有專屬 `_list`（financial_month_list）,不與年頻 dividend / financials 混用同一個 `financial_year_list`。
- 設計理念（規則 20）：TWSE/MOPS 版 [raw_monthly_revenue_twse](#raw_monthly_revenue_twse) 已拆到獨立 seed [financial_month_twse_list](#financial_month_twse_list)，本 raw 以 FinMind quota (300 req/hr = 5/min) 當上限，不被 TWSE/MOPS 的大跨步 batch 推進相互干擾。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `financial_month_list.stk_code` |
| `revenue` | JSONB | `/revenue` endpoint 整包 JSON（含 `latest_month_label`, `latest_month_value`, `latest_month_yoy_pct`, `ttm_value`, `ttm_yoy_pct`） | `custom.http_get_content(url)` |
| `as_of` | DATE | 本筆對應的查詢基準日（即 `month_start_date`） | `financial_month_list.month_start_date` |

---

## monthly_revenue

- **上游 SQL**：[raw_monthly_revenue](#raw_monthly_revenue)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位 align `RevenueResponse`;主鍵顯示規則與 [financial_quarterly](#financial_quarterly) 同 (`stk_code` + `as_of`)
- 設計理念（規則 13）：不做 WHERE 過濾,保留 raw 母體的所有 rows（含 found=false / 值為 null 的列）。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_monthly_revenue.stk_code` |
| `as_of` | DATE | 本筆指標的查詢基準日（seed 日期，I004） | `raw_monthly_revenue.as_of` |
| `stock_id` | TEXT | 股票代號（API 規範格式） | `revenue.stock_id` |
| `latest_month_label` | TEXT | 最近一個月的年/月標籤（例 `2026/04`） | `revenue.latest_month_label` |
| `latest_month_value` | NUMERIC | 最近一個月營收（新台幣元） | `revenue.latest_month_value` |
| `latest_month_yoy_pct` | NUMERIC | 該月年增率 (%) | `revenue.latest_month_yoy_pct` |
| `ttm_value` | NUMERIC | 最近 12 個完整月份營收加總（TTM） | `revenue.ttm_value` |
| `ttm_yoy_pct` | NUMERIC | TTM 營收年增率 (%) | `revenue.ttm_yoy_pct` |

---

## financial_month_twse_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **HTTP API endpoint**：無（純 SQL `generate_series`）
- **服務的下游**：[raw_monthly_revenue_twse](#raw_monthly_revenue_twse)
- **設計理念（規則 20）**：結構同 [financial_month_list](#financial_month_list)（只差資料源下限），拆成兩張目的在於「分流爬取」：`raw_monthly_revenue`（FinMind, 免費層 300 req/hr）與 `raw_monthly_revenue_twse`（TWSE OpenAPI + MOPS t21sc03; TWSE OpenAPI 無明顯 quota、MOPS 內部有 24h server-side cache）對應到不同 `pop.<seed>` 空表，可各自以不同的 batch limit 進度填充。TWSE 端限流寬，可拉高 `batch_size.json` 的 `financial_month_twse_list` 快速拉齊（初版 4/tick，後續由 `probe_seed_insert_limit` 推升），FinMind 端保持 1/tick 不被拖累。
- **邊界（rule 13）**：起點 `GREATEST(成立月 10 日, 2010-01-10)`。MOPS t21sc03 靜態頁最早為上市 民國 98/12、上櫃 民國 99/1，更早月份 404（2026-11 實測）。`incorporation_date IS NOT NULL` 為技術性 guard。
- **Point-in-time（2026-11-25，verify_questions I002）**：取樣日 = 每月 10 日（上月營收的法定公告期限，`app/pit.py`）。endpoint 只回 as_of 當天已到期限的月份，所以每列恰好對應「上個月」，回測不會看到尚未公告的營收；舊版以每月 1 日取樣，會回傳 9 天後才公告的上月營收（Q002 C3 36/36 違規）。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `as_of_date` | DATE | 從 `GREATEST(成立月, 2010-01)` 開始、每月 10 日 generate 一列，直到 CURRENT_DATE | `generate_series(...)` |

---

## raw_monthly_revenue_twse

- **上游 SQL**：[financial_month_twse_list](#financial_month_twse_list)（TWSE 專屬 seed）
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/revenue/twse?as_of={as_of_date}`
  - 上游：證交所體系雙來源。「最新一個月」：[TWSE OpenAPI](https://openapi.twse.com.tw/v1/opendata/t187ap05_L) / [TPEx OpenAPI](https://mopsfin.twse.com.tw/opendata/t187ap05_O.csv) t187ap05;「歷史月營收」：[公開資訊觀測站 MOPS](https://mopsov.twse.com.tw/nas/t21/sii/t21sc03_113_5_0.html) t21sc03 採用 IFRSs 後每月營業收入彙總表。
  - 與 FinMind 版同一輸出 spec,提供「官方」源頭供審計溯源,免 token、免限流。
- 設計理念（規則 20）：與 [raw_monthly_revenue](#raw_monthly_revenue) 分流爬取，各自對應獨立 `pop.<seed>` 空表。本 raw 可以拉高 batch_size 快速拉齊，不受 FinMind 300 req/hr 拖累。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `financial_month_twse_list.stk_code` |
| `revenue` | JSONB | `/revenue/twse` endpoint 整包 JSON（結構與 raw_monthly_revenue 一致） | `custom.http_get_content(url)` |
| `as_of` | DATE | 本筆對應的查詢基準日（即 `as_of_date`，每月 10 日） | `financial_month_twse_list.as_of_date` |

---

## monthly_revenue_twse

- **上游 SQL**：[raw_monthly_revenue_twse](#raw_monthly_revenue_twse)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位完全與 [monthly_revenue](#monthly_revenue) align,只差在資料源（TWSE/MOPS vs FinMind）
- 設計理念（規則 13）：不做 WHERE 過濾,保留 raw 母體的所有 rows。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_monthly_revenue_twse.stk_code` |
| `as_of` | DATE | 本筆指標的查詢基準日（seed 日期，每月 10 日） | `raw_monthly_revenue_twse.as_of` |
| `stock_id` | TEXT | 股票代號（API 規範格式） | `revenue.stock_id` |
| `latest_month_label` | TEXT | as_of 當天已公告的最近一個月的年/月標籤（例 `2026/04`） | `revenue.latest_month_label` |
| `data_date` | DATE | 該營收月份的月底 | `revenue.data_date` |
| `available_date` | DATE | 該月營收的法定公告期限（次月 10 日），一定 ≤ `as_of`（I002） | `revenue.available_date` |
| `latest_month_value` | NUMERIC | 最近一個月營收（新台幣元） | `revenue.latest_month_value` |
| `latest_month_yoy_pct` | NUMERIC | 該月年增率 (%) | `revenue.latest_month_yoy_pct` |
| `ttm_value` | NUMERIC | 最近 12 個完整月份營收加總（TTM） | `revenue.ttm_value` |
| `ttm_yoy_pct` | NUMERIC | TTM 營收年增率 (%) | `revenue.ttm_yoy_pct` |

---

## company_finmind_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **HTTP API endpoint**：無（純 SQL，內容與 `company_basic_info_list` 的上市櫃公司相同）
- **設計理念（rule 20 例子3）**：FinMind 專用的公司 seed，只餵 `raw_dividend_history`，讓 FinMind 以 ≤ 300 req/hr 獨立排程，不被 `company_list`（TWSE / yfinance 速度）拖進限流。只讀 `pop.company_basic_info_list`，所以進度永遠落在 `company_list` 之後。
- **只取上市櫃（I015）**：`company_list` 是產業鏈公司全集，含興櫃／已下市代號。資料庫的分析母體是目前上市櫃公司，股利歷史也對齊同一個母體。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `company_name` | TEXT | 公司名稱 | `company_basic_info_list.company_name` |

---

## raw_dividend_history

- **上游 SQL**：[company_finmind_list](#company_finmind_list)（rule 20：FinMind 專用 seed）
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/dividend/history`
  - 上游：[FinMind v4](https://api.finmindtrade.com/api/v4/data) dataset `TaiwanStockDividend`（20 年區間全量）
- 設計理念（rule 15）：股利是「事件性資料」— 每公司每年 0~數次除息事件。對 (公司 × 每年年初) 打 `/dividend?as_of=X` 只會回 as_of 前最後一筆,多年查詢會產生大量重複命中。本 raw 每公司一次撈整包歷史 events array,作為下游 `dividend_event_list` 的來源母體。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_finmind_list.stk_code` |
| `dividend_history` | JSONB | `/dividend/history` endpoint 整包 JSON（含 `stock_id`, `total_events`, `events[]`）;每個 event 為 `DividendSection` 結構 | `custom.http_get_content(url)` |

---

## raw_dividend_history_yfinance

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)（只取上市櫃，I015：興櫃／已下市代號在 Yahoo 沒有股利歷史，實測 187 檔全部 0 筆）
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/dividend/history/yfinance`
  - 上游：yfinance Python Library — `Ticker.dividends`（整段歷史）
- 與 `raw_dividend_history` (FinMind 版) 結構完全一致,純資料源替代版。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `dividend_history` | JSONB | `/dividend/history/yfinance` endpoint 整包 JSON（結構與 raw_dividend_history 一致） | `custom.http_get_content(url)` |

---

## dividend_event_list

- **上游 SQL**：[raw_dividend_history](#raw_dividend_history)
- **HTTP API endpoint**：無（`_list` 不呼叫 HTTP,rule 2）
- 用途：作為 `raw_dividend` 的上游母體 — 攤平該公司歷史所有股利事件 `reference_date`。
- 設計理念（rule 15）：股利屬「事件性資料」,事件母體由資料本身告訴我們（哪些日期真正有事件）,而非以規則性時間格點採樣。
- 設計理念（rule 17）：事件 key 選 `reference_date`（歷史列皆非 NULL），不選 `cash_ex_dividend_date`（純股票股利年份為 NULL），因此不需要 `WHERE ... IS NOT NULL`。
- 設計理念（rule 6）：以 `(stk_code, reference_date)` 為唯一 key。SQL 不另外去重，依賴上游 events 同公司同 `reference_date` 不重複（實測 pop 3,709 筆 events 重複 0、NULL 0）。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_dividend_history.stk_code` |
| `reference_date` | DATE | 股利事件基準日（本次事件的 as_of） | `dividend_history.events[].reference_date` |

---

## dividend_event_yfinance_list

- **上游 SQL**：[raw_dividend_history_yfinance](#raw_dividend_history_yfinance)
- **HTTP API endpoint**：無
- 與 [dividend_event_list](#dividend_event_list) 同結構、同意圖;差別在資料源。用途：作為 `raw_dividend_yfinance` 的上游母體。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_dividend_history_yfinance.stk_code` |
| `reference_date` | DATE | 股利事件基準日 | `dividend_history.events[].reference_date` |

---

## raw_dividend

- **上游 SQL**：[dividend_event_list](#dividend_event_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/dividend?as_of={reference_date}`
  - 上游：[FinMind v4](https://api.finmindtrade.com/api/v4/data) dataset `TaiwanStockDividend`（透過 `_pick_dividend` 取 as_of 前最後一筆）
- 設計理念（rule 15）：以事件母體「該公司歷史真正的股利事件日」作為 as_of 遍歷。每筆 `(stk_code, reference_date)` 打一次 `/dividend?as_of=reference_date`,每次命中的就是「該次股利事件對應的明細」— 不會落到重複的 last_dividend,也不會浪費 API 打沒事件的日期。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `dividend_event_list.stk_code` |
| `dividend` | JSONB | `/dividend?as_of=X` endpoint 整包 JSON（含 `dividend.{year, reference_date, cash_dividend, stock_dividend, cash_ex_dividend_date, cash_payment_date, stock_ex_dividend_date, announcement_date}`） | `custom.http_get_content(url)` |
| `as_of` | DATE | 本筆對應的查詢基準日（即 `reference_date`） | `dividend_event_list.reference_date` |

---

## dividend

- **上游 SQL**：[raw_dividend](#raw_dividend)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位 align `DividendSection`;主鍵顯示規則與 [financial_quarterly](#financial_quarterly) 同 (`stk_code` + `as_of`)。每列 = 該公司歷史某次除息事件對應的股利明細。
- 設計理念（rule 15）：每列對應歷史一次真實股利事件（by `reference_date`）,非規則性時間格點採樣。
- 設計理念（rule 13）：不做 WHERE 過濾,保留 raw 母體所有 rows。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_dividend.stk_code` |
| `as_of` | DATE | 本筆股利事件的除息日（seed 日期，I004） | `raw_dividend.as_of` |
| `stock_id` | TEXT | 股票代號（API 規範格式） | `dividend.stock_id` |
| `dividend_year` | TEXT | 股利所屬年度 (FinMind 原始 `year`) | `dividend.dividend.year` |
| `reference_date` | DATE | 本服務挑選使用的「除息日 ≤ as_of」基準日 | `dividend.dividend.reference_date` |
| `cash_dividend` | NUMERIC | 每股現金股利 (元) | `dividend.dividend.cash_dividend` |
| `stock_dividend` | NUMERIC | 每股股票股利 (元) | `dividend.dividend.stock_dividend` |
| `cash_ex_dividend_date` | DATE | 現金股利除息交易日 | `dividend.dividend.cash_ex_dividend_date` |
| `cash_payment_date` | DATE | 現金股利發放日 | `dividend.dividend.cash_payment_date` |
| `stock_ex_dividend_date` | DATE | 股票股利除權交易日 | `dividend.dividend.stock_ex_dividend_date` |
| `announcement_date` | DATE | 股利公告日 | `dividend.dividend.announcement_date` |

---

## raw_dividend_yfinance

- **上游 SQL**：[dividend_event_yfinance_list](#dividend_event_yfinance_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/dividend/yfinance?as_of={reference_date}`
  - 上游：yfinance Python Library — `Ticker.dividends`
- 與 `raw_dividend` (FinMind 版) 結構完全一致,純資料源替代版。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `dividend_event_yfinance_list.stk_code` |
| `dividend` | JSONB | `/dividend/yfinance?as_of=X` endpoint 整包 JSON（結構與 raw_dividend 一致） | `custom.http_get_content(url)` |
| `as_of` | DATE | 本筆對應的查詢基準日（即 `reference_date`） | `dividend_event_yfinance_list.reference_date` |

---

## dividend_yfinance

- **上游 SQL**：[raw_dividend_yfinance](#raw_dividend_yfinance)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位完全與 [dividend](#dividend) align,只差在資料源（yfinance vs FinMind）。
- `cash_dividend`：Yahoo 的 `Ticker.dividends` 會依之後的配股（記為 split）往回調低；endpoint 已用 `Ticker.splits` 還原成當年實際配發金額（I003）。沒有 split 紀錄的其他還原調整（例：2882 2021–2022，比值 1.0157）無法反推，**實際配發金額以 [dividend](#dividend)（FinMind）為準**。`stock_dividend` / `cash_payment_date` / `stock_ex_dividend_date` / `announcement_date` 上游 endpoint 已回 null/0,此處保留同 schema。
- 設計理念（rule 15）：每列對應歷史一次真實股利事件（by `reference_date`）。
- 設計理念（rule 13）：不做 WHERE 過濾,保留 raw 母體所有 rows。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_dividend_yfinance.stk_code` |
| `as_of` | DATE | 本筆股利事件的除息日（seed 日期，I004） | `raw_dividend_yfinance.as_of` |
| `stock_id` | TEXT | 股票代號（API 規範格式） | `dividend.stock_id` |
| `dividend_year` | TEXT | 股利所屬年度 | `dividend.dividend.year` |
| `reference_date` | DATE | 「除息日 ≤ as_of」基準日 | `dividend.dividend.reference_date` |
| `cash_dividend` | NUMERIC | 每股現金股利 (元) | `dividend.dividend.cash_dividend` |
| `stock_dividend` | NUMERIC | 每股股票股利 (yfinance 不提供,為 0) | `dividend.dividend.stock_dividend` |
| `cash_ex_dividend_date` | DATE | 現金股利除息交易日 | `dividend.dividend.cash_ex_dividend_date` |
| `cash_payment_date` | DATE | 現金股利發放日 (yfinance 不提供,為 null) | `dividend.dividend.cash_payment_date` |
| `stock_ex_dividend_date` | DATE | 股票股利除權交易日 (yfinance 不提供,為 null) | `dividend.dividend.stock_ex_dividend_date` |
| `announcement_date` | DATE | 股利公告日 (yfinance 不提供,為 null) | `dividend.dividend.announcement_date` |

---

## financial_quarter_list

- **上游 SQL**：[raw_yearly_financials](#raw_yearly_financials)
- **HTTP API endpoint**：無（純 JSONB 展開）

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_yearly_financials.stk_code` |
| `quater` | DATE | 該季最後一日（如 `2024-12-31`、`2024-09-30`） | `financials.eps.ttm_quarters[] ∪ financials.net_income.ttm_quarters[]` |

> 註：欄位名 `quater` 保留現有拼字（原 SQL 即如此）,未來如需改為 `quarter` 請同步調整下游。

---

## financial_quarterly

- **上游 SQL**：[financial_quarter_list](#financial_quarter_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/financials?as_of={quarter}`
  - 上游：FinMind v4 `TaiwanStockFinancialStatements`

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `financial_quarter_list.stk_code` |
| `as_of` | DATE | 本筆指標的查詢基準日（傳入的季別） | `financials.as_of` |
| `stock_id` | TEXT | 股票代號（API 規範格式） | `financials.stock_id` |
| `eps_ttm` | NUMERIC | EPS TTM（最近 4 季 EPS 加總;不足 4 季 null） | `financials.eps.ttm` |
| `latest_quarter_date` | DATE | 最新可得的單季財報日 | `financials.eps.latest_quarter_date` |
| `latest_quarter_eps` | NUMERIC | 最新單季的 EPS 值 | `financials.eps.latest_quarter_value` |
| `net_income_ttm` | NUMERIC | 稅後淨利 TTM | `financials.net_income.ttm` |
| `latest_quarter_net_income` | NUMERIC | 最新單季稅後淨利 | `financials.net_income.latest_quarter_value` |
| `operating_margin_pct` | NUMERIC | 營業利潤率（%）= `OperatingIncome(TTM) / Revenue(TTM) × 100` | `financials.operating_margin_pct` |
| `revenue_ttm` | NUMERIC | 營收 TTM（取自財報;月營收 TTM 請另用 `/api/company/{id}/revenue`） | `financials.revenue_ttm_from_financial_statements` |

> 篩選：僅保留 `financials.eps.ttm <> null` 的 row（過濾掉 FinMind 不足 4 季的舊年代）。
> 注意：本檔在 view 內呼叫 `custom.http_get_content`,與規則 #1 有衝突,未來建議改為 `raw_financial_quarterly` + 衍生 view 兩段式。yfinance 版已完成拆分,請見下方 `raw_quarterly_financials_yfinance` + `financial_quarterly_yfinance`。

---

## financial_quarter_yfinance_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)（2026-12-01 前是 `raw_yearly_financials_yfinance` 的 `ttm_quarters`）
- **HTTP API endpoint**：無（純 SQL）
- **設計（verify_questions I016 方案 A）**：Yahoo `quarterly_financials` 只保留最近約 5 季。舊版以季末日當 as_of：季末當天該季未公告、更早的季又滾出窗口，1,331 列 TTM 全部 NULL 並凍結成 found=true。改成「**最近已過的公告期限**」（Q1 5/15、Q2 8/31、Q3 11/14、Q4 隔年 3/31，與 `_yf_expected_quarter` 的 financial=True 安全界一致），期限 ≤ 今天且 > 今天 − 150 天，每家最多 2 列；那天要的 4 季都還在 Yahoo 窗口內，爬到的是 PIT 正確的快照。隨時間滾動，已爬的舊列留在 pop。
- **注意**：期限過後要在 2 個期限內爬到，否則滾出母體。Yahoo 對多數台股沒有單獨的 Q4 EPS，EPS TTM 仍常是 NULL（API 回 `found=false`、`reason: eps_not_reported_on_yahoo`；淨利、營收 TTM 有值）。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `quater` | DATE | **as_of 取樣日**＝該季的公告期限（欄位名沿用舊 seed，rule 18） | 近 15 個月的季末日 → 期限（CASE），篩近 150 天 |

## raw_quarterly_financials_yfinance

- **上游 SQL**：[financial_quarter_yfinance_list](#financial_quarter_yfinance_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stock_id}/financials/yfinance?as_of={quarter}`
  - 上游：yfinance Python Library（Yahoo Finance）。與 FinMind 版同一輸出 spec,免 token、限流寬鬆。
- 設計理念（規則 1, 9）：把 HTTP 呼叫從 view 內攤平拆出來,避免下游 `financial_quarterly_yfinance` 在單一 SELECT 中觸發數百次同步 HTTP 造成 `statement_timeout`。這也是 [financial_quarterly](#financial_quarterly) 章節提到的「兩段式重構」在 yfinance 版的落實。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `financial_quarter_yfinance_list.stk_code` |
| `financials` | JSONB | `/financials/yfinance` endpoint 整包 JSON（結構與 raw_yearly_financials_yfinance 一致） | `custom.http_get_content(url)` |
| `as_of` | DATE | 本筆對應的查詢基準日（即 `quater`） | `financial_quarter_yfinance_list.quater` |

---

## financial_quarterly_yfinance

- **上游 SQL**：[raw_quarterly_financials_yfinance](#raw_quarterly_financials_yfinance)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 欄位完全與 [financial_quarterly](#financial_quarterly)、[financial_yearly_yfinance](#financial_yearly_yfinance) align,只差在資料源 (yfinance vs FinMind) 以及以季底為關鍵。
- 設計理念（規則 13）：不做 WHERE 過濾,保留 raw 母體的所有 rows。
- 型別安全：所有 numeric 欄位一律走 `->>` (回傳 text) 再 `::NUMERIC`,jsonb null 會安全轉為 SQL NULL,避免 `cannot cast jsonb null to type numeric`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_quarterly_financials_yfinance.stk_code` |
| `as_of` | DATE | 本筆指標的查詢基準日（seed 日期，I004） | `raw_quarterly_financials_yfinance.as_of` |
| `stock_id` | TEXT | 股票代號（API 規範格式） | `financials.stock_id` |
| `eps_ttm` | NUMERIC | EPS TTM | `financials.eps.ttm` |
| `latest_quarter_date` | DATE | 最新可得的單季財報日 | `financials.eps.latest_quarter_date` |
| `latest_quarter_eps` | NUMERIC | 最新單季的 EPS | `financials.eps.latest_quarter_value` |
| `net_income_ttm` | NUMERIC | 稅後淨利 TTM | `financials.net_income.ttm` |
| `latest_quarter_net_income` | NUMERIC | 最新單季稅後淨利 | `financials.net_income.latest_quarter_value` |
| `operating_margin_pct` | NUMERIC | 營業利潤率 (%) | `financials.operating_margin_pct` |
| `revenue_ttm` | NUMERIC | 營收 TTM（取自財報） | `financials.revenue_ttm_from_financial_statements` |

---

## ohlcv_monthly_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)
- **已下市公司（I034 方案 A，2026-12-03）**：另以 `UNION ALL` 讀 [delisted_company_list](#delisted_company_list)，取樣日從 2017-05-01（月初；上限仍是上個月） 起、到終止日前（`LEAST(上限, delisting_date - 1)`）。上游沒有上市日，所以一律從 2017-05-01（月初；上限仍是上個月） 起；上市日晚於起點的公司，上市前的列會回 found=false。backend 在現行清單查不到時改查已下市名單（`app/delisted_source.py`）。已下市公司的 `listing_date` 填補爬起點 2017-05-01（不是真的上市日；`crawl_insert_filtered` 要求 seed 每欄非 NULL，下游沒有用它做邏輯）。 **下市後仍留在 `company_basic_info_list` 的公司**（該表只增不減）：現行分支同樣停在終止日前一天，掛牌日到終止日的列不變（I062）。
- **HTTP API endpoint**：無（純 SQL `generate_series`）
- **角色**：seed（`_list`）— 每 `(stk_code, month_start_date)` 一列，作為 `/api/ohlcv` 事件母體。上市 + 上櫃 **統一在同一張 seed**，不再分流（v3 曾經拆為 `ohlcv_daily_twse_list` / `ohlcv_daily_tpex_list` 兩張，v4 已合併）。
- **設計理念（rule 15 · 母體大小）**：從 `GREATEST(listing_date 所屬月, 2010-02-01)` 起，月粒度 `generate_series` 到**上個月**（`CURRENT_DATE − 1 month`；verify_questions I021，2026-12-01）。~1900 檔（上市 + 上櫃）× 平均 12 年 × 12 月 ≈ 270k 列 seed 上限。
- **設計理念（rule 20 · 資料源分流）**：seed 層**不做**分流。backend `/api/ohlcv` 統一 endpoint 內部依 `company_basic_info_list.market` 分發到 TWSE STOCK_DAY 或 TPEx tradingStock 上游，分流已下沉到 backend 層。單一 `batch_size.json` → `ohlcv_monthly_list` 條目控制 refresh 節奏。
- **設計理念（rule 6 · rows 唯一）**：`(stk_code, month_start_date)` 天然唯一 — `generate_series` step `INTERVAL '1 month'` 且起點為月初。
- **設計理念（rule 13）**：`listing_date IS NOT NULL` 為技術性 guard（`GREATEST` 會忽略 NULL），非業務過濾。
- **起點 2010-02-01（commit 614005c）**：backend 對上市股 `from < 2010-01-04`（STOCK_DAY hard block）會改走 MI_INDEX 逐日全市場 payload（每月 ~20 次呼叫）；起點設在 2010-02-01 讓所有月份都走 STOCK_DAY 一月一次。代價是 2004-02 ~ 2010-01 不在母體內；要補齊時把下限改回 `2004-02-01`（backend 已支援）。
- **每月觸發機制（I021 後）**：每月 1 日上界推進到剛結束的月份 → 每檔多一列 → INSERT 時該月已結束，拉到的是完整的一個月。原本上界是 `CURRENT_DATE`，當月那一列 insert 當天就凍結、缺之後的交易日（I021：2026-11 的 15 列停在 11-25／11-27）。
- **當月日 K**：由 [ohlcv_current_day_list](#ohlcv_current_day_list) → `raw_ohlcv_current_day` → `ohlcv_daily_current` 逐日補（rule 14 時間粒度、rule 20 更新節奏不同，各自一張 `_list`）。

## ohlcv_current_day_list

- **上游 SQL**：[company_basic_info_list](#company_basic_info_list)、[delisted_company_list](#delisted_company_list)（已下市公司從終止日起不產生列，I062）
- **角色**：seed — 起點取「當月 1 號」與「7 天前」較早者，到昨天，週一到週五、掛牌日之後，每 `(stk_code, trade_date)` 一列（verify_questions I021）。每一列都是已收盤的日子，insert 後凍結不會缺資料。7 天回看讓月初也有列（只看當月時每月 1 號會是空的，live view 測試失敗）。與 `ohlcv_monthly_list` 重疊的日子：上市值相同；上櫃價格相同，但成交量／成交金額／筆數口徑不同（下方「查詢」，I044）。
- **下游**：`raw_ohlcv_current_day` 打 `/api/ohlcv?from=D&to=D`（單日 → backend `per_day_market`，同一天的全市場 TWSE MI_INDEX／TPEx dailyQuotes 磁碟快取、所有股票共用：每個交易日每個市場約 1 次上游呼叫）→ `ohlcv_daily_current`（欄位同 `ohlcv_daily`）。
- **查詢**：要「歷史＋當月」時以歷史表為準，當月表只補歷史表沒有的日子（anti-join），**不要用 `UNION` 去重**：
  ```sql
  SELECT * FROM pop.ohlcv_daily
  UNION ALL
  SELECT c.* FROM pop.ohlcv_daily_current c
  WHERE NOT EXISTS (SELECT 1 FROM pop.ohlcv_daily d WHERE d.stk_code = c.stk_code AND d.trade_date = c.trade_date)
  ```
  上櫃兩條路徑的成交量口徑不同（I044）：當月表走 TPEx dailyQuotes，成交股數／金額／筆數**含鉅額交易**、單位股／元；歷史表走 TPEx tradingStock，**不含鉅額交易**、單位張／仟元（×1000 後捨入到千股、千元）。月份結束後同一天兩張表的上櫃成交量會不同（2026-11-30：3105 +3,008 股、5347 +23,593、6488 +11,131，差額 = 當天鉅額交易），`UNION` 會留下兩列。上市（MI_INDEX vs STOCK_DAY）兩條路徑口徑相同。同一檔的上櫃成交量序列在月份交界會換口徑（上月不含、當月含鉅額），量能指標要注意。不能做成 view：pg_ivm 不支援 UNION（rule 16）。國定假日的列回空 rows（0 筆），不是失敗。
- **傳遞欄位**：SELECT 出 `listing_date`，向下游 `raw_ohlcv_monthly` 傳遞（未來若需以 listing_date 為條件過濾早於上市日的空月，可在下游使用）。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `company_basic_info_list.stk_code` |
| `month_start_date` | DATE | 該月第一日（西元） | `generate_series(GREATEST(month_of(listing_date), '2010-02-01'), CURRENT_DATE, INTERVAL '1 month')` |
| `listing_date` | DATE | 上市/上櫃日 | `company_basic_info_list.listing_date` |

---

## raw_ohlcv_monthly

- **上游 SQL**：[ohlcv_monthly_list](#ohlcv_monthly_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/ohlcv?stk_code={stk_code}&from={month_start}&to={month_end}`
  - 上游 endpoint：twstock_api 統一 `/api/ohlcv`（於 `app/main.py` 定義）— backend 依 `company_basic_info_list.market` 判別後分發到 [TWSE 證交所 · 個股日成交資訊 STOCK_DAY](https://www.twse.com.tw/zh/trading/historical/stock-day.html) 或 [TPEx 櫃買中心 · 個股日成交資訊 tradingStock](https://www.tpex.org.tw/zh-tw/mainboard/trading/info/mi-pricing.html)（per-stock-per-month）。
  - Backend 策略：`range_days > 7` 走 `per_stock_month`，一次呼叫上游拿整月日 K（~20 個交易日）；`range_days ≤ 7` 走 `per_day_market`，走 MI_INDEX / dailyQuotes 全市場 payload + 磁碟 cache（seed 打的月範圍固定 ~28~31 天，實際永遠走 `per_stock_month`）。
  - 為何走 `/api/ohlcv` 而非直接打 TWSE / TPEx：backend 已把 TPEx「張 / 仟元」單位對齊「股 / 元」、把民國年轉西元、把「漲跌方向 + 漲跌價差」合成 signed `change`；raw 層與 normalized 層 SQL 大幅簡化，且 TWSE / TPEx 兩市場共享同一 endpoint（未來若上游 URL 變動只需改 backend）。
- **設計理念（rule 9 · one payload per event）**：一個 `(stk_code, month_start_date)` = 一列 payload；範圍為「該月 1 號 → 當月月底」（`custom.month_end(month_start_date)`）。
- **設計理念（rule 1 / 3）**：URL 組合僅使用 IMMUTABLE building blocks（月底用 `db/setting.sql` 的 `custom.month_end`，不用 `::DATE` cast）；HTTP 呼叫走 `custom.http_get_content`。
- **payload 空回情境**：`found=false`（stk_code 不在 `company_basic_info_list`）或該月無交易日 → `rows=[]`，正規化層 `CROSS JOIN LATERAL` 自然攤平 0 列。
- **payload 結構（供下游正規化參考）**：backend 已把單位對齊到「股 / 元」，欄位命名與市場無關：
  ```
  { found: true, stk_code: '5483', market: '上櫃',
    from_date: '2024-01-01', to_date: '2024-01-31',
    strategy: 'per_stock_month',
    rows: [{ trade_date: '2024-01-02', stk_code: '5483',
             open: 196.0, high: 201.0, low: 193.5, close: 201.0,
             volume: 6832000.0, trade_value: 1344589000.0,   -- TPEx 已由 backend ×1000
             transaction_count: 3436.0, change: 5.0 }, ...],
    source: 'TPEx tradingStock (per-stock-per-month)' }
  ```

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `ohlcv_monthly_list.stk_code` |
| `month_start_date` | DATE | 該月第一日 | `ohlcv_monthly_list.month_start_date` |
| `ohlcv` | JSONB | 該股該月日 K JSON | `custom.http_get_content('/api/ohlcv?stk_code=X&from=Y&to=Z')` |
| `listing_date` | DATE | 上市/上櫃日（透傳） | `ohlcv_monthly_list.listing_date` |

---

## ohlcv_daily

- **上游 SQL**：[raw_ohlcv_monthly](#raw_ohlcv_monthly)
- **HTTP API endpoint**：無（純 JSONB 攤平）
- **設計理念（rule 16 · pg_ivm 相容）**：只用 `CROSS JOIN LATERAL custom.jsonb_array_elements(ohlcv->'rows')` 攤平陣列成逐日一列。使用 `custom.jsonb_array_elements`（IMMUTABLE + PARALLEL SAFE wrapper，定義於 `db/setting.sql`）而非原生 `jsonb_array_elements`（STABLE + non-PARALLEL SAFE），以維持 pg_ivm 增量物化相容與 parallel query 可用性。
- **設計理念（rule 12 · 民國年 → 西元）**：`/api/ohlcv` 已由 backend 統一轉為西元 ISO `'YYYY-MM-DD'`；normalized 層直接 `custom.parse_iso_date(item->>'trade_date')`，不再需要 `make_date + SUBSTRING` 展開民國年。
- **設計理念（rule 13）**：不做過濾；`found=false` 或 `rows=[]` 天然攤平 0 列。
- **NULL-safe**：`COALESCE(ohlcv->'rows', '[]'::jsonb)` 防 payload 缺 `rows` key。
- **上市 + 上櫃 UNION**：v4 之後 TWSE / TPEx 已合併同一張 view — 沒有 `market='sii'|'otc'` 分流，也不需要下游 UNION 兩個 view。判定市場請 JOIN `company_basic_info_list.market`。
- **數字欄位處理**：backend 已把千分位逗號剝除、把 signed `+`/`-` 前綴合入 `change`、把 TPEx 單位對齊「股 / 元」，SQL 只需 `::NUMERIC` CAST。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `trade_date` | DATE | 交易日期（西元） | `rows[*].trade_date` |
| `stk_code` | TEXT | 股票代號 | `rows[*].stk_code` |
| `open` | NUMERIC | 開盤價 | `rows[*].open` |
| `high` | NUMERIC | 最高價 | `rows[*].high` |
| `low` | NUMERIC | 最低價 | `rows[*].low` |
| `close` | NUMERIC | 收盤價 | `rows[*].close` |
| `volume` | NUMERIC | 成交股數 | `rows[*].volume` |
| `trade_value` | NUMERIC | 成交金額（元） | `rows[*].trade_value` |
| `transaction_count` | NUMERIC | 成交筆數 | `rows[*].transaction_count` |
| `change` | NUMERIC | 漲跌（signed） | `rows[*].change` |

---

## taifex_derivatives_day_list

- **上游 SQL**：無（最上層 `_list`，純 `generate_series`）
- **HTTP API endpoint**：無
- 對應 [`/api/market-derivatives-summary`](../../app/main.py)（TAIFEX 臺股期貨 TX、臺指選擇權 TXO、三大法人；市場層級，無 stock_id）。
- **設計理念（rule 11 / 15）**：Put/Call 比、期貨未平倉是逐交易日的擇時訊號，每個交易日都是事件，格點 = 週一到週五。backend 每天向期交所 OpenAPI 抓一次 5 張表；補歷史時向 FinMind 按月抓並快取（選擇權每月 3 次），一個月約 21 列打 6 次。
- **邊界（rule 13）**：`1998-07-21`（TX 第一個交易日）到 `CURRENT_DATE − 1`（當天的 Put/Call 比與三大法人下午才公布，insert 即凍結，I021 同型）。週末以 `WHERE ISODOW < 6` 排除（同 `ohlcv_current_day_list`），但 85 個週末交易日列在產生器的常數清單裡（verify_questions I053，2026-12-21）：1998 ～ 2000 年隔週六交易 62 天、2006 ～ 2018 年補行上班日週六交易 23 天（最後一次 2018-12-22；2019 年起補行上班日不交易）。`ohlcv_current_day_list` 同寫法但只產生當月，交易所若再開週六盤要一起改。國定假日仍有一列：raw 以 `max_lookback_days=0` 呼叫，回 404 → NULL，不會把前一交易日重複算一次。
- **三大法人起始日**：`2018-06-05`（FinMind 的第一天，之後每個交易日都有），固定不移動；更早的列三大法人欄為 NULL、`institutional_status = 'outside_window'`。2026-12-26 以前的列是舊規則「交易日前三年」寫入的，補法見 [raw_taifex_derivatives](#raw_taifex_derivatives)。
- **不排程**（`pipeline.MANUAL_SEEDS`，使用者 2026-12-26 決定）：`setup_schedules()` 會跳過。缺的日子需要時用 `crawl_insert_filtered` 補（例：`filters={"trade_date": ["2026-12-21", "2026-12-22"]}`），由 FinMind 提供。超過最近約 19 個交易日才補的日子沒有期交所公布的 Put/Call 比（`txo_put_*`、`txo_call_*`、`txo_pc_*` 為 NULL），本服務計算的 `txo_quotes_*`、`txo_pcr_*` 仍有值。
- **填滿估計**：母體約 7,400 列（1998-07 起的平日）。`batch_size.json` 起始 21 列 / tick（約一個月，冷快取打 5 次 TAIFEX、選擇權一個月約 13 MB、7 秒）；全量約 340 個月、2,000 次 FinMind 請求；本服務每小時最多用 120 次，從零填滿約需 17 小時。每列存放推估約 3–4 KB（raw JSON 實測回應約 3.5 KB），填滿後約 25–30 MB。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `trade_date` | DATE | 平日（從 1998-07-21 起到昨天） | `generate_series(...)` |

---

## raw_taifex_derivatives

- **上游 SQL**：[taifex_derivatives_day_list](#taifex_derivatives_day_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/market-derivatives-summary?date={trade_date}&max_lookback_days=0`
  - 上游：期交所 OpenAPI（最新一日）→ FinMind（其他日期）→ 期交所網站下載（預設關閉）。每張表實際來源在 JSON 的 `sources`：`futures`、`options_quotes`、`pcr`、`institutional_futures`、`institutional_options`；沒有 `sources` 的列（2026-12-26 以前）都來自網站下載。
  - **舊列不要刪掉重爬**：2026-12-18 以前的列有期交所公布的 Put/Call 比，FinMind 沒有這張表，重爬會變成 NULL（OpenAPI 只涵蓋最近約 19 個交易日）。
  - **補 2018-06-05 ～ 2023-12-20 的三大法人**：這段在庫是 `outside_window`。用 `tools/taifex_add_institutional.py`：把原列的 JSON 加上 FinMind 的三大法人後寫回，其他內容（含公布的 Put/Call 比）逐列比對必須相同，否則 rollback。
    1. 確認沒有其他程式在寫這個 seed，並部署這版程式。
    2. `.venv/bin/python tools/taifex_add_institutional.py`（預設只列出天數與請求數）。
    3. `.venv/bin/python tools/taifex_add_institutional.py --apply --month 2018-06` 先做一個月，查 `pop.taifex_derivatives_daily` 該月 `institutional_status = 'ok'`、`txo_pc_oi_ratio_pct` 沒有變。
    4. `--apply` 做其餘月份：約 134 次 FinMind 請求，本服務每小時最多 120 次，額度用完會停，一小時後重跑同一個指令會從缺的月份繼續。
    5. 原列保存在 `job_control.taifex_before_institutional`，確認後才刪。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `trade_date` | DATE | 查詢日 | `taifex_derivatives_day_list.trade_date` |
| `taifex_derivatives` | JSONB | endpoint 回傳整包 JSON（含三大法人逐身份別完整明細）；非交易日為 NULL | `custom.http_get_content(url)` |

---

## taifex_derivatives_daily

- **上游 SQL**：[raw_taifex_derivatives](#raw_taifex_derivatives)
- **HTTP API endpoint**：無（純 JSON 攤平，每日一列寬表）
- 欄位 align `MarketDerivativesSummaryResponse`。三大法人以 `futures_by_identity` / `options_by_identity` 的 key 取值（不用 `GROUP BY`／window，rule 16）；交易口數、契約金額等完整明細留在 raw JSON。
- **PIT**：`known = data_date`（收盤後，`verify_questions/pit_audit.py` `PIT_REGISTRY`）；用 T 的 PCR／未平倉產生的訊號，成交用 T+1。
- **兩組 TXO 數字**：`txo_put_*` / `txo_call_*` / `txo_pc_*_ratio_pct` 是 TAIFEX 公布值（取不到時為 NULL，不用計算值代替）；`txo_quotes_*` / `txo_pcr_*` 是本服務由逐履約價行情加總算的（未平倉不含當日最後結算的契約，與 TAIFEX 定義相同）。兩張表獨立，可做 cross-source 斷言；2002–2026 抽 135 個交易日完全相等。**例外**（2026-12-21 全歷史回補後全表比對）：932 個結算日裡 16 天 TAIFEX 公布值**含**當天結算的契約（2009–2011 的 12 個雙月月選結算日、2013 年 4 個 `W5` 週選結算日），這 16 天 `txo_quotes_*_open_interest`／`txo_pcr_oi` 與公布值不同（差額 = raw JSON 的 `quotes_expiring_*_open_interest`）；其餘 916 個結算日與所有非結算日完全相等（`verify_questions/questions/Q117` C4）。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `trade_date` / `as_of` | DATE | 查詢日（= seed） | `raw_taifex_derivatives.trade_date` |
| `data_date` | DATE | 實際交易日（`max_lookback_days=0`，有值時 = `trade_date`） | `data_date` |
| `tx_contract_month` | TEXT | TX 近月契約月份 `YYYYMM` | `futures.contract_month` |
| `tx_open` … `tx_settlement_price` | NUMERIC | 近月一般時段開高低收、漲跌、結算價（指數點） | `futures.open/high/low/close/change/settlement_price` |
| `tx_volume` / `tx_open_interest` | NUMERIC | 近月一般時段成交量、未沖銷契約數（口） | `futures.volume/open_interest` |
| `tx_after_hours_close` / `tx_after_hours_volume` | NUMERIC | 近月盤後時段收盤、成交量（2017-05-15 前 NULL） | `futures.after_hours.close/volume` |
| `tx_total_volume` / `tx_total_open_interest` | NUMERIC | 所有單月 TX 成交量（含盤後）、未平倉合計 | `futures.total_volume/total_open_interest` |
| `txo_put_volume` / `txo_call_volume` | NUMERIC | TAIFEX 公布的賣權／買權成交量（含盤後） | `options.put_volume/call_volume` |
| `txo_put_open_interest` / `txo_call_open_interest` | NUMERIC | TAIFEX 公布的賣權／買權未平倉 | `options.put_open_interest/call_open_interest` |
| `txo_pc_volume_ratio_pct` / `txo_pc_oi_ratio_pct` | NUMERIC | TAIFEX 公布的買賣權成交量／未平倉比率（%） | `options.put_call_volume_ratio_pct/put_call_oi_ratio_pct` |
| `txo_quotes_put_volume` … `txo_quotes_call_open_interest` | NUMERIC | 逐履約價行情加總 | `options.quotes_*` |
| `txo_pcr_volume` / `txo_pcr_oi` | NUMERIC | 本服務計算的 PCR（比值，非 %） | `options.pcr_volume/pcr_oi` |
| `institutional_status` | TEXT | `ok` / `outside_window` / `missing` | `institutional_status` |
| `foreign_tx_net_oi` / `foreign_tx_long_oi` / `foreign_tx_short_oi` | NUMERIC | 外資及陸資臺股期貨淨／多方／空方未平倉（口） | `institutional.futures_by_identity.foreign.*` |
| `trust_tx_net_oi` / `dealer_tx_net_oi` | NUMERIC | 投信、自營商臺股期貨淨未平倉 | `institutional.futures_by_identity.{investment_trust,dealer}.net_open_interest` |
| `foreign_txo_call_net_oi` / `foreign_txo_put_net_oi` | NUMERIC | 外資臺指買權／賣權未平倉買賣淨額 | `institutional.options_by_identity.{CALL,PUT}.foreign.net_open_interest` |
| `dealer_txo_call_net_oi` / `dealer_txo_put_net_oi` | NUMERIC | 自營商臺指買權／賣權未平倉買賣淨額 | `institutional.options_by_identity.{CALL,PUT}.dealer.net_open_interest` |

---

## market_material_info_day_list

- **上游 SQL**：無（最上層 `_list`，純 `generate_series`）
- **HTTP API endpoint**：無
- 對應 [`/api/market-material-information`](../../app/main.py)（MOPS 當日重大訊息，全市場單日全文）。
- **設計理念（rule 11 / 15）**：上游一次請求回傳全市場一天，所以母體是「日」。約 1.2 萬天就是 1.2 萬次請求；改成公司 × 月要 50 萬次以上，還會漏掉不在現行清單的下市公司。
- **邊界（rule 13）**：`1992-12-29`（實測最早有公告的日子）到 `CURRENT_DATE − 1`。不含今天，因為公告常到 23 時以後才發完。週末與假日也產生，公司假日照常可以發布。
- **填滿估計**：母體 12,412 列（2026-12-24）。`batch_size.json` 起始 7 列／tick；冷快取實測 21 列 112 秒（約 5.3 秒／列，含 3 秒請求間隔），全量約 18 小時。實測 21 天、6,081 則共 10 MB（raw 3.3 MB、`material_info` 6.9 MB，約 1.7 KB／則）；全量若為 100–200 萬則，推估約 2–3 GB。補爬時 `order_by` 由近往遠。
- **按需爬取，不排程**：規則同其他讀 mopsov 的 seed，見「[mopsov 只按需爬取](#mopsov-只按需爬取)」。做分析時依需要的日期用 MCP `crawl_insert_filtered` 補（`since`／`until`，見 [`verify_questions/README.md` §8](../../verify_questions/README.md#8-補爬規則crawl_insert_filtered)）。使用限制見 README「MOPS 重大訊息」。
- **沒爬的日子不等於沒有公告**：下結論前先確認窗口內每一天都在 `raw_market_material_info` 且 `material_info` 不是 NULL（寫法見 Q122 的 C1）。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `spoke_date` | DATE | 發言日期（每天，含週末） | `generate_series(...)` |

---

## raw_market_material_info

- **上游 SQL**：[market_material_info_day_list](#market_material_info_day_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/market-material-information?date={spoke_date}`
  - 上游：MOPS `ajax_t05st02`（`TYPEK=all`）
- **沒有公告與上游失敗分得開**：沒有公告 → `found=false`、`items=[]`；上游失敗（502）→ `material_info` 為 NULL，由 `verify_questions/retry_failed.py` 重打。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `spoke_date` | DATE | 發言日期 | `market_material_info_day_list.spoke_date` |
| `material_info` | JSONB | endpoint 回傳整包 JSON（含 `items[]`） | `custom.http_get_content(url)` |

---

## material_info

- **上游 SQL**：[raw_market_material_info](#raw_market_material_info)
- **HTTP API endpoint**：無（純 JSON 攤平，每則公告一列）
- 欄位 align `MaterialInfoItem`。主鍵 `(stk_code, spoke_date, spoke_time, seq_no)`。
- **PIT**：`known` = `announced_at`（`verify_questions/pit_audit.py` `PIT_REGISTRY` 以日期 `spoke_date` 登記）。`after_close` 的公告最早用下一個交易日成交。`event_date` 不能當公開日。
- **更正**：更正、補充公告是獨立的一列，原公告保留。
- **不要用 `market` 篩歷史母體**：它是 MOPS 現在的歸類，已下市公司多半顯示 `pub`，也有維持原市場的（例：9101 顯示 `sii`）。
- **沒有發言時間**：早期少數公告的時間在 MOPS 是 `0`（例：1993-06-15 的 2015），`spoke_time`、`announced_at`、`session` 都是 NULL，不當成午夜，避免誤判為盤前已知。做分析時最早用下一個交易日。
- 一天沒有公告時本表 0 列；要分辨「沒有公告」和「還沒爬或失敗」，看 `raw_market_material_info`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 公司代號 | `items[].stock_id` |
| `as_of` | DATE | 查詢日（= seed） | `raw_market_material_info.spoke_date` |
| `data_date` | DATE | 資料日（有公告時 = `as_of`） | `data_date` |
| `spoke_date` | DATE | 發言日期（公開日） | `items[].spoke_date` |
| `spoke_time` | TEXT | 發言時間 `HH:MM:SS`（台北） | `items[].spoke_time` |
| `announced_at` | TIMESTAMP | 發言日期＋發言時間（台北時間，不帶時區） | `items[].spoke_date`、`items[].spoke_time` |
| `session` | TEXT | `before_open`／`trading_hours`／`after_close`（只看時鐘） | `items[].session` |
| `seq_no` | INT | 同公司當日發言序號（可不連續） | `items[].seq_no` |
| `company_name` | TEXT | 公司簡稱（MOPS 現在的值） | `items[].company_name` |
| `market` | TEXT | `sii`／`otc`／`rotc`／`pub`（MOPS 現在的值） | `items[].market` |
| `subject` | TEXT | 主旨 | `items[].subject` |
| `correction_type` | TEXT | 主旨含「更正」或「補充」時標示 | `items[].correction_type` |
| `clause` | INT | 符合條款（第幾款；款次定義隨法規修訂而變） | `items[].clause` |
| `event_date` | DATE | 事實發生日 | `items[].event_date` |
| `description` | TEXT | 說明全文 | `items[].description` |

---

## factory_registry_snapshot_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `listed_company_list`）
- **HTTP API endpoint**：[`/api/factory-registry/snapshots`](../../app/main.py)（經濟部登記工廠名錄，`app/factory_registry_source.py`）
- **設計理念（rule 11）**：一次請求涵蓋全市場，所以母體是「快照」，每個新版本一列。
- **邊界（rule 13）**：只有已取得的快照。上游只有現況，更早的版本拿不到，不產生列。
- **每月保存一份（手動，不排程）**：用 MCP `crawl_insert_filtered`，seed 填 `factory_registry_snapshot_list`、`filters` 填 `{}`。先 `dry_run` 看 `pending_matching`，再寫入。
  - 查這張 seed 就會讓 API 檢查上游（每天最多下載一次），有新版本才多一列；`pending_matching = 0` 表示內容沒有變。
  - 名錄約每月更新（檔名 `11511.csv` 表示 2026-11），**漏掉的月份之後補不回來**。
  - 只要保存快照、不寫資料庫時，呼叫 `GET /api/factory-registry/snapshots` 即可，之後再補寫資料庫。
  - `http_cache` 會保留這個 URL 的回應 1 小時，同一小時內重查不會看到更新的清單。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `available_date` | DATE | 本系統取得這個版本的日期（台北時間） | `snapshots[].available_date` |

---

## raw_factory_registry

- **上游 SQL**：[factory_registry_snapshot_list](#factory_registry_snapshot_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/factory-registry/listed-factories?available_date={available_date}`（只讀已存的快照，不打上游）
- **沒有工廠與沒有資料分得開**：看 `companies[].factory_count`。`0` 是名錄裡沒有工廠，`null` 是公司沒有可比對的統編（TDR），公司不在陣列裡是快照當天不在上市櫃清單。
- 整包 JSON 約 2 MB，入庫後約 0.5 MB（2026-12-25 實測）。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `available_date` | DATE | 取得日 | `factory_registry_snapshot_list.available_date` |
| `factory_registry` | JSONB | endpoint 回傳整包 JSON（`companies[]`、`factories[]`、`source_sha256`） | `custom.http_get_content(url)` |

---

## listed_company_factory

- **上游 SQL**：[raw_factory_registry](#raw_factory_registry)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(available_date, stk_code, factory_id)`。2026-12-25 的快照 2,873 列、約 1.4 MB。
- **PIT**：`known = available_date`。查詢取 `available_date <= T` 的**最新一份**快照，不要跨快照加總。核准日期是主管機關核准日，不能當公開日。
- **限制**：不含海外工廠；子公司、分公司的工廠不算在母公司；沒有產能或產值；主要產品是分類名稱。工廠從新快照消失，可能是歇業、註銷或統編改變，名錄不說明原因。
- 沒有工廠的公司在這張表沒有列，要分辨原因看 `raw_factory_registry` 的 `companies[]`（寫法見 Q124）。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號（以統一編號對應） | `factories[].stock_id` |
| `available_date` | DATE | 取得日（市場能用的時間以這天為準） | `raw_factory_registry.available_date` |
| `data_month` | TEXT | 名錄檔名標示的資料月份 `YYYY-MM` | `factories[].data_month` |
| `data_month_end` | DATE | 資料月份的月底（事件時間） | `factories[].data_month` |
| `factory_id` | TEXT | 工廠登記編號 | `factories[].factory_id` |
| `factory_name` | TEXT | 工廠名稱 | `factories[].factory_name` |
| `tax_id` | TEXT | 統一編號 | `factories[].tax_id` |
| `address` | TEXT | 工廠地址 | `factories[].address` |
| `township` | TEXT | 工廠市鎮鄉村里 | `factories[].township` |
| `organization_type` | TEXT | 工廠組織型態 | `factories[].organization_type` |
| `status` | TEXT | 工廠登記狀態 | `factories[].status` |
| `industries` | JSONB | 產業類別 `[{code, name}]` | `factories[].industries` |
| `products` | JSONB | 主要產品 `[{code, name}]`（分類名稱） | `factories[].products` |
| `establishment_approval_date` | DATE | 設立核准日期（多數沒有）；錯值為 NULL | `factories[].establishment_approval_date` |
| `registration_approval_date` | DATE | 登記核准日期；錯值為 NULL | `factories[].registration_approval_date` |

---

## us_macro_change_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `factory_registry_snapshot_list`）
- **HTTP API endpoint**：[`/api/us-macro/changes`](../../app/main.py)（聯準會理事會 H.15、EIA，`app/us_macro_source.py`）
- **設計理念（rule 11）**：上游一次給整份歷史檔，所以母體是「某序列在某天取得的異動」。第一次是全部歷史，之後只有新增與修訂。
- **邊界（rule 13）**：只有內容有變的日子才有列，沒有變動不產生列。
- 查這張 seed 就會讓 API 檢查上游（每天最多下載一次）。漏掉幾天沒關係，新值仍依發布時程推算可得日；但漏掉期間的修訂，可得日會是下次取得的日期。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `series_id` | TEXT | `US2Y`、`US10Y`、`US30Y`、`WTI` | `changes[].series_id` |
| `obtained_date` | DATE | 本系統取得這批異動的日期（台北時間） | `changes[].obtained_date` |

---

## raw_us_macro

- **上游 SQL**：[us_macro_change_list](#us_macro_change_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/us-macro/changes/{series_id}?obtained_date={obtained_date}`（只讀已存的異動，不打上游）
- 第一次的四列合計約 0.7 MB（2026-12-26 實測），四列在 2 秒內寫完。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `series_id` | TEXT | 序列代碼 | `us_macro_change_list.series_id` |
| `obtained_date` | DATE | 取得日 | `us_macro_change_list.obtained_date` |
| `us_macro` | JSONB | endpoint 回傳整包 JSON（`items[]`） | `custom.http_get_content(url)` |

---

## us_macro_daily

- **上游 SQL**：[raw_us_macro](#raw_us_macro)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(series_id, observation_date, available_date)`，每個版本一列。2026-12-26 共 53,414 列、約 5.2 MB。
- **PIT**：`known = available_date`。查詢取 `available_date <= T`，同一 `observation_date` 取 `available_date` 最大的版本，再排除 `value IS NULL`（寫法見 Q127）。不要用 `observation_date <= T`，會偷看 1 到 11 天。
- **NULL 與負值**：上游列出但沒有值的日子（多為假日）是 NULL，不是 0。WTI 可以是負值（2020-04-20）。
- **限制**：上線前的修訂看不到，回填的列是取得日當時的值；`available_basis = 'assumed'` 的年代沒有時程佐證；WTI 部分年份上游缺日。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `series_id` | TEXT | 序列代碼 | `raw_us_macro.series_id` |
| `observation_date` | DATE | 資料日（美國日期） | `items[].observation_date` |
| `available_date` | DATE | 台灣可得日 | `items[].available_date` |
| `value` | NUMERIC | 數值；沒有值為 NULL | `items[].value` |
| `unit` | TEXT | `percent_per_year` 或 `usd_per_barrel` | `items[].unit` |
| `source_series_id` | TEXT | 上游序列代碼 | `items[].source_series_id` |
| `available_basis` | TEXT | `obtained` 實際取得、`release_schedule` 依時程推算、`assumed` 推定 | `items[].available_basis` |
| `is_estimated` | BOOLEAN | 30 年期 2002-02-19 至 2006-02-08 的推估值 | `items[].is_estimated` |
| `obtained_date` | DATE | 本系統取得日 | `raw_us_macro.obtained_date` |

---

## taiwan_vix_estimate_day_list

- **上游 SQL**：[taifex_derivatives_day_list](#taifex_derivatives_day_list)（同一份交易日曆；上游 seed 要先有那幾天）
- **HTTP API endpoint**：無
- 對應 [`/api/taiwan-vix-estimate`](../../app/main.py)：**臺指 VIX 試算值，非期交所官方 TAIWAN VIX**。
- **邊界（rule 13）**：`2001-12-24`（TXO 上市）到昨天。
- **不排程**（`pipeline.MANUAL_SEEDS`）：需要的範圍用 `crawl_insert_filtered` 補。冷快取一個月打 FinMind 4 次（選擇權 3、期貨 1），和 `taifex_derivatives_day_list` 共用同一份下載；全歷史約 300 個月、1,200 次，每小時上限 120 次，約 10 小時。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `trade_date` | DATE | 平日（含 2001-12-24 以後的週六交易日） | `taifex_derivatives_day_list.trade_date` |

---

## raw_taiwan_vix_estimate

- **上游 SQL**：[taiwan_vix_estimate_day_list](#taiwan_vix_estimate_day_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/taiwan-vix-estimate?date={trade_date}&max_lookback_days=0`

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `trade_date` | DATE | 查詢日 | `taiwan_vix_estimate_day_list.trade_date` |
| `taiwan_vix_estimate` | JSONB | endpoint 回傳整包 JSON；非交易日為 NULL | `custom.http_get_content(url)` |

---

## taiwan_vix_estimate

- **上游 SQL**：[raw_taiwan_vix_estimate](#raw_taiwan_vix_estimate)
- **HTTP API endpoint**：無（純 JSON 攤平，每日一列）
- **試算值，非期交所官方 TAIWAN VIX**。Cboe VIX 公式，TXO 近月與次近月每日結算價；算法、與官方的差別見 `app/taiwan_vix_estimate.py` 開頭。
- **PIT**：`known = available_date`（交易日的次一日曆日）。查詢用 `available_date <= T`，不要用 `trade_date <= T`。
- **算不出來**：`vix_estimate` 為 NULL，原因在 `not_computable_reason`；不補 0、不沿用前一天。國定假日全欄 NULL（`data_date` 也是 NULL）。
- **和公布值的差**（2026-12-26）：40 個 2020 ～ 2026 年的公布值（來自期貨商日報與新聞，**多數只讀到搜尋摘要**，約三分之一是由報導的漲跌點數推回的前一日值，不是期交所原檔），平均差 0.14 點，最大 0.79 點（2025-10-16）。
- **涵蓋**：2001-12-24 ～ 2026-12-24 共 6,156 個交易日，6,137 天算得出來，19 天為 NULL（2001-12-25、12-31；2002-01-07、01-28、03-06、03-11、03-25、04-17、05-21、06-26、08-05；2004-03-22；2006-06-08；2008-01-22、10-08、10-09、10-24、10-27；2009-05-04）。原因都一樣：市場急漲急跌，遠期價格跑到所有掛牌履約價之外，少了一側的價外選擇權。
- **`strikes_truncated = true` 時偏低**：急漲急跌後掛牌履約價不夠寬，共 928 天，其中 898 天在 2014-03 以前（當時履約價少），之後集中在恐慌的日子。把完整的履約價截到同樣程度，結果平均低 9% ～ 26%。
- **換月日**平均比前一天高 2.2%（其他日子 0.05%），因為換到較長天期；看單日變化時留意。
- **2002 年雜訊大**：市場剛起步，單日變動的中位數 4.5%，各年最高（其他年份 2.1% ～ 3.8%），會有隔天就反轉的尖峰；看早年的單日變化不可靠。2020 年以前沒有公布值可比對。
- **利率**固定 1.5%：利率差 1 個百分點，結果約差 0.05%（最多 0.1%）。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `trade_date` / `as_of` | DATE | 查詢日（= seed）；事件日，不是可得日 | `raw_taiwan_vix_estimate.trade_date` |
| `data_date` | DATE | 實際交易日；國定假日為 NULL | `data_date` |
| `available_date` | DATE | 可得日＝交易日的次一日曆日 | `available_date` |
| `vix_estimate` | NUMERIC | **試算值**（年化 %，30 天）；算不出來為 NULL | `vix_estimate` |
| `not_computable_reason` | TEXT | 算不出來的原因 | `reason` |
| `strikes_truncated` | BOOLEAN | true＝有月份的 `edge_ratio` 超過 0.25，掛牌履約價不夠，試算值偏低 | `strikes_truncated` |
| `is_official` | BOOLEAN | 固定 false | `is_official` |
| `method` | TEXT | 算法簡述，含「非期交所官方」 | `method` |
| `near_contract_month` | TEXT | 近月契約 `YYYYMM` | `near.contract_month` |
| `near_final_settlement_date` / `near_days` | DATE / NUMERIC | 近月最後結算日、剩餘日曆天數 | `near.final_settlement_date/days` |
| `near_strikes` | NUMERIC | 近月使用的履約價數 | `near.strikes` |
| `near_forward` / `near_forward_source` | NUMERIC / TEXT | 近月遠期價格（點）與來源：`tx_close`、`put_call_parity`、`put_call_parity_futures_out_of_line` | `near.forward/forward_source` |
| `near_edge_ratio` | NUMERIC | 近月最外側價外選擇權價格 ÷ 價平價格；越接近 0 涵蓋越完整 | `near.edge_ratio` |
| `near_volatility_estimate` | NUMERIC | 近月年化波動率（%，試算） | `near.volatility` |
| `next_contract_month` | TEXT | 次近月契約 `YYYYMM` | `next.contract_month` |
| `next_final_settlement_date` / `next_days` | DATE / NUMERIC | 次近月最後結算日、剩餘日曆天數 | `next.final_settlement_date/days` |
| `next_strikes` | NUMERIC | 次近月使用的履約價數 | `next.strikes` |
| `next_forward` / `next_forward_source` | NUMERIC / TEXT | 次近月遠期價格（點）與來源：`tx_close`、`put_call_parity`、`put_call_parity_futures_out_of_line` | `next.forward/forward_source` |
| `next_edge_ratio` | NUMERIC | 次近月最外側價外選擇權價格 ÷ 價平價格；越接近 0 涵蓋越完整 | `next.edge_ratio` |
| `next_volatility_estimate` | NUMERIC | 次近月年化波動率（%，試算） | `next.volatility` |
| `risk_free_rate` | NUMERIC | 固定年利率假設 | `rate` |
| `price_basis` | TEXT | `daily_settlement` | `price_basis` |
| `txo_source` / `tx_source` | TEXT | 行情取得管道 | `sources.txo/tx` |

---

## us_trade_change_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `us_macro_change_list`）
- **HTTP API endpoint**：[`/api/us-trade/changes`](../../app/main.py)（美國普查局，`app/us_trade_source.py`）
- **設計理念（rule 11）**：母體是「方向 × 資料月份 × 取得日的異動」。第一次帶該月全部 HS4，之後只有新月份與被修正的月份才多一列。
- **邊界（rule 13）**：上游最早 2010-01。第一次取得以前的版本上游不提供，不產生列。
- 查這張 seed 會讓 API 檢查上游（每天一次小請求）。有新月份時在背景重讀最近六年（24 次請求，約 2 分鐘），所以那一天要多查一次 seed；清單有 1 小時的 http 快取。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `flow` | TEXT | `imports` 美國進口、`exports` 美國出口 | `changes[].flow` |
| `data_month` | DATE | 資料月份（該月 1 日） | `changes[].data_month` |
| `obtained_date` | DATE | 本系統取得這批異動的日期（台北時間） | `changes[].obtained_date` |

---

## raw_us_trade

- **上游 SQL**：[us_trade_change_list](#us_trade_change_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/us-trade/changes/{flow}?data_month={data_month}&obtained_date={obtained_date}`（只讀已存的異動，不打上游，不需要金鑰）
- 第一次 404 列（202 個月 × 2 個方向），約 43 MB（2026-12-26 實測）；`batch_size.json` 設為每批 8 列。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `flow` | TEXT | 方向 | `us_trade_change_list.flow` |
| `data_month` | DATE | 資料月份 | `us_trade_change_list.data_month` |
| `obtained_date` | DATE | 取得日 | `us_trade_change_list.obtained_date` |
| `us_trade` | JSONB | endpoint 回傳整包 JSON（`items[]`） | `custom.http_get_content(url)` |

---

## us_trade_hs4_monthly

- **上游 SQL**：[raw_us_trade](#raw_us_trade)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(flow, data_month, country_code, hs4, available_date)`，每個版本一列。2026-12-26 共 874,709 列、約 137 MB。
- **PIT**：`known = available_date`。查詢取 `available_date <= T`，同一 `(flow, data_month, country_code, hs4)` 取 `available_date` 最大的版本。不要用 `data_month <= T`：資料在月底後 30 到 85 天才公布。美東 8:30 公布，台灣當天已收盤，下一個交易日才用得到。
- **事後修正**：`is_revised_history = true` 是第一次取得前已被年度修正過的值，不是當年首次公布的值；長期趨勢可以用；精確的事件回測加 `NOT is_revised_history` 排除（篩選要放在取最新版本之前）。
- **加總**：`country_code = '-'` 是全部國家合計，已包含 `5830`（台灣），兩者不可相加。
- **0 與沒有列**：0 是上游寫的 0；沒有列代表當年到該月沒有這個品項的貿易。
- **口徑**：進口依原產地、海關價格；出口含再出口、FAS。HS 改版（2012、2017、2022）會增刪代碼。
- 資料來源：U.S. Census Bureau。This product uses the Census Bureau Data API but is not endorsed or certified by the Census Bureau.

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `flow` | TEXT | `imports` 或 `exports` | `raw_us_trade.flow` |
| `data_month` | DATE | 資料月份（該月 1 日） | `raw_us_trade.data_month` |
| `country_code` | TEXT | `5830` 台灣、`-` 全部國家合計 | `items[].country_code` |
| `hs4` | TEXT | HS 4 位碼 | `items[].hs4` |
| `available_date` | DATE | 可得日：官方公布日；修正與未列公布日的月份是取得日 | `items[].available_date` |
| `value_usd` | NUMERIC | 一般進口（海關價格）或總出口（FAS），美元 | `items[].value_usd` |
| `consumption_value_usd` | NUMERIC | 消費進口（海關價格），美元；出口為 NULL | `items[].consumption_value_usd` |
| `country_name` | TEXT | 國家名稱（英文） | `items[].country_name` |
| `hs4_name` | TEXT | 品項名稱（英文） | `items[].hs4_name` |
| `available_basis` | TEXT | `official_release` 官方公布日、`obtained` 實際取得日 | `items[].available_basis` |
| `vintage_date` | DATE | 這個值所屬版本的公布日 | `items[].vintage_date` |
| `is_revised_history` | BOOLEAN | 值含首次公布後的修正 | `items[].is_revised_history` |
| `obtained_date` | DATE | 本系統取得日 | `raw_us_trade.obtained_date` |

---

## comtrade_change_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `us_macro_change_list`）
- **HTTP API endpoint**：[`/api/comtrade/changes`](../../app/main.py)（UN Comtrade，`app/comtrade_source.py`；只讀 API 主機上已下載的資料）
- **設計理念（rule 11）**：上游一次給 12 期、所有國家，所以母體是「頻率 × 期間 × 取得日」。第一次取得日帶該期全部數值，之後只有新申報、修訂與撤下。
- **不排程**（`pipeline.MANUAL_SEEDS`）。補資料的順序：
  1. `python tools/comtrade_fetch.py` 看有多少新資料（2 次請求）；`--download` 下載。第一次約 65 次請求、30 分鐘（2026-12-26 實測），每日上限 500 次，程式用到 450 次就停，隔天同一個指令會接著做。
  2. **等下載全部完成**再補這張 seed。清單在資料庫有 1 小時 http 快取，下載中查過的話要等快取過期或用 `http_cache_evict` 清掉，否則會少最後幾期。
  3. 補 seed：2026-12-26 共 232 列，分批（每次約 24 列、10 秒）共約 1.5 分鐘。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `frequency` | TEXT | `A` 年、`M` 月 | `changes[].frequency` |
| `period` | TEXT | `YYYY` 或 `YYYYMM` | `changes[].period` |
| `obtained_date` | DATE | 本系統取得日（台北時間） | `changes[].obtained_date` |

---

## raw_comtrade

- **上游 SQL**：[comtrade_change_list](#comtrade_change_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/comtrade/changes/{frequency}/{period}?obtained_date={obtained_date}`（只讀本機資料，不打聯合國、不用額度）
- 232 列約 30 MB（壓縮後）。每次修訂過後，只有有變動的期間會多一列。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `frequency` / `period` / `obtained_date` | TEXT / TEXT / DATE | 同 seed | `comtrade_change_list` |
| `comtrade` | JSONB | endpoint 回傳整包 JSON（`datasets[]`、`items[]`） | `custom.http_get_content(url)` |

---

## comtrade_dataset

- **上游 SQL**：[raw_comtrade](#raw_comtrade)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 每個國家每一期的申報狀態，用來分辨「缺報」和「沒有貿易」。主鍵 `(frequency, period, reporter_code, obtained_date)`。2026-12-26 共 40,107 列。
- **PIT**：取 `available_date <= T`、`obtained_date` 最大的一列；沒有列，或 `status <> 'released'`，就是 T 當天看不到。
- **舊月份的可得日很晚**：上游每期只留最新版本，2020–2023 年大量重新釋出，65% 的月資料集是 `official_revision`。要用「當時就有數字、但值可能是之後修訂的」較寬規則，改用 `first_available_date`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `frequency` / `period` | TEXT | 頻率、期間 | `raw_comtrade` |
| `period_end` | DATE | 期間最後一天；**不是可得日** | `datasets[].period_end` |
| `reporter_code` / `reporter_name` | INTEGER / TEXT | 申報國 UN 代碼與名稱；490 是台灣 | `datasets[].reporter_code/reporter_name` |
| `status` | TEXT | `released` 已申報；`not_reported` 沒有這一期；`no_data_returned` 上游清單有、但查不到數值 | `datasets[].status` |
| `hs_edition` | TEXT | 申報用的 HS 版本：`H0` 1992 ～ `H6` 2022 | `datasets[].hs_edition` |
| `first_released_date` / `last_released_date` | DATE | 官方第一次、最近一次釋出日 | `datasets[].first_released_date/last_released_date` |
| `first_available_date` | DATE | 第一次釋出的次日 | `datasets[].first_available_date` |
| `available_date` | DATE | 這個版本的可得日（最近一次釋出的次日，或取得日） | `datasets[].available_date` |
| `available_basis` | TEXT | `official_release`、`official_revision`（先前的值看不到）、`obtained` | `datasets[].available_basis` |
| `obtained_date` | DATE | 本系統取得日 | `raw_comtrade.obtained_date` |

---

## comtrade_trade

- **上游 SQL**：[raw_comtrade](#raw_comtrade)
- **HTTP API endpoint**：無（純 JSON 攤平）
- **Source: UN Comtrade，只限內部使用，不得對外散布。**
- 主鍵 `(frequency, period, reporter_code, partner_code, commodity, flow, available_date)`，修訂過的值有多列。2026-12-26 共 1,204,442 列、約 155 MB。
- **涵蓋**：所有國家自台灣（490）與全世界（0）的進口；美國自所有國家的進口；18 個第三地國家對美國與全世界的出口、再出口；台灣對所有國家的出口（只有年）。品項是全部商品、8471、8473、8517、8542 與重要六位碼。年 1997 起、月 2010-01 起。
- **PIT**：取 `available_date <= T`，再取 `available_date` 最大的一列（寫法見 Q131、Q132）。
- **NULL 不是 0**：看 `status`。國家整期沒申報時這裡沒有列，看 `comtrade_dataset`。`cif_usd`、`fob_usd` 為 NULL 是該國沒有提供。
- **不可以相加**：0 是全世界；六位碼含在四位碼裡；`X` 含 `RX`；月合計不一定等於年值。
- **美國端與台灣端怎麼選**：看美國買了多少台灣製產品、或要月資料，用美國進口（`reporter_code = 842`，依原產地、CIF）；看台灣直接出貨到哪裡，用台灣出口（`reporter_code = 490`，依目的地、FOB，只有年）。兩者差在轉運、運保費與歸類，只比趨勢。台灣伺服器要把 8471、8473 合起來看：2024 年兩邊歸類差很多。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `frequency` / `period` | TEXT | 頻率、期間 | `raw_comtrade` |
| `reporter_code` | INTEGER | 申報國 | `items[].reporter_code` |
| `partner_code` / `partner_name` | INTEGER / TEXT | 夥伴國；0 全世界 | `items[].partner_code/partner_name` |
| `commodity` | TEXT | HS 代碼或 `TOTAL` | `items[].commodity` |
| `flow` | TEXT | `M` 進口、`X` 出口（含再出口）、`RX` 再出口 | `items[].flow` |
| `status` | TEXT | `reported`；`not_listed` 沒有紀錄；`code_not_in_edition` 當時的 HS 沒有這個代碼 | `items[].status` |
| `value_usd` | NUMERIC | 金額（美元）；進口多為 CIF、出口為 FOB | `items[].value_usd` |
| `cif_usd` / `fob_usd` | NUMERIC | 該國有提供時的 CIF、FOB 值 | `items[].cif_usd/fob_usd` |
| `is_reported` / `is_aggregate` | BOOLEAN | 上游標示：原始申報、由下層加總 | `items[].is_reported/is_aggregate` |
| `hs_edition` | TEXT | HS 版本 | `items[].hs_edition` |
| `available_date` / `available_basis` | DATE / TEXT | 可得日與依據，同 `comtrade_dataset` | `items[].available_date/available_basis` |
| `obtained_date` | DATE | 本系統取得日 | `raw_comtrade.obtained_date` |

---

## openfun_material_info_day_list

- **上游 SQL**：無（最上層 `_list`，純日期產生器）
- **HTTP API endpoint**：無
- 對應 [`/api/market-material-information/openfun`](../../app/main.py)：歐噴 OpenFun「公告快易查」歷史庫（CC-BY-4.0），原始來源 MOPS；只收重大訊息。
- **邊界（rule 13）**：`2013-01-01` 到 3 天前。留 3 天是因為歐噴的全文比公告晚補，太早寫入會凍結成沒有全文。
- **按需爬取，不排程**（`pipeline.ON_DEMAND_SEEDS`）：內容是 MOPS 公告，規則同「[mopsov 只按需爬取](#mopsov-只按需爬取)」；需要 `OPENFUN_TOKEN`。用 `crawl_insert_filtered` 給日期範圍。
- **填滿估計**（2026-12-26）：母體 5,105 天，約 5,200 次請求（超過 1,000 則的日子 2 次）；實測每天 1.4 秒（一般月份）到 2.5 秒（忙碌日），全部約 2–3.5 小時；資料庫約 1.4 GB，磁碟快取約 0.2 GB。`batch_size.json` 每批 15 天。
- **沒有 Token 或被拒絕（503）時 raw 會是 NULL**：先確認 Token 可用再寫入；補救用 `retry_failed.py --apply raw_openfun_material_info`。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `spoke_date` | DATE | 發言日期（含週末） | `generate_series` |

---

## raw_openfun_material_info

- **上游 SQL**：[openfun_material_info_day_list](#openfun_material_info_day_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/market-material-information/openfun?date={spoke_date}`
- 沒有公告 → `found=false`、`items=[]`；沒有 Token 或上游失敗（503）→ `material_info` 為 NULL。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `spoke_date` | DATE | 發言日期 | `openfun_material_info_day_list.spoke_date` |
| `material_info` | JSONB | endpoint 回傳整包 JSON（含 `items[]` 與收錄狀況） | `custom.http_get_content(url)` |

---

## openfun_material_info

- **上游 SQL**：[raw_openfun_material_info](#raw_openfun_material_info)
- **HTTP API endpoint**：無（純 JSON 攤平，每則公告一列）
- **主鍵**：`(stk_code, spoke_date, spoke_time, seq_no)`。更正／補充公告是獨立的一列。
- **PIT**：同 [material_info](#material_info)，`known = announced_at`；`session = 'after_close'` 最早用下一個交易日；`event_date` 不是公開日。
- **與官方版分開存放，沒有合併的 view**：官方版只有爬過的日子才有資料，合併後分不出「官方沒有」和「還沒爬」。需要合併時先讀 `material_info`，那天沒有載入官方版再讀本表。
- **範圍限制，不能直接回測全市場**：
  - 2013–2025 年下市、下櫃的 161 家公司完全沒有資料（存活者偏誤）。2026 年下市的 10 家有資料，但 3426、3454、4987、6806 在下市前幾個月就斷了。要這些公司的公告，用官方版。
  - 不含公司上市櫃前（例如興櫃時期）的公告。
- **是否上市櫃由官方名單判斷**：歐噴的市場別 2026-07-27 起多為 NULL，並混入興櫃公司。endpoint 用現行名單的上市櫃日、終止名單、上櫃轉上市日期判斷，不是上市櫃的不收，則數在 `excluded_count`。
- **`has_detail = false` 的公告可能不在官方紀錄**：歐噴會保留官方查詢頁已沒有的重複公告。計算公告則數時排除它們，或用 `material_info` 核對。
- **查不到不等於沒有公告**：先看 [openfun_material_info_day](#openfun_material_info_day)。

**與官方逐日頁比對**（2026-12-26；鍵＝公司、發言時間、序號）：

| 項目 | 結果 |
| --- | --- |
| 抽樣 | 2013–2026 每年 4 天共 56 天：2 天隨機平日、重大訊息最多的一天、總公告最多的一天 |
| 吻合率 | 25,787／25,846 = **99.77%**。分母是「公告當天已上市櫃」：當天在 TWSE／TPEx 行情表（25,801），加上當天停牌（45） |
| 各年 | 99.5%–100%，只有 **2022 年 97.98%**（2022-11-10 漏了一段；不計那天是 100%） |
| 用現在的上市櫃公司當分母 | 95.6%；差的 1,119 則都是上市櫃前的公告，歐噴一則都沒有 |
| 歐噴多出來的 | 抽樣 0 則。2026-12-29 用更多日子比對：有全文的 14,177 則全部在官方裡；沒有全文的 766 則有 7 則不在（6901，2024-11-01） |
| 主旨、發言時間、事實發生日、條款 | 全部相同 |
| 全文 | 99.7% 相同。不同的多半是 `>` 變成 `?`、特殊字元不同；約 0.06% 遇到 `<` 之後的內容被截掉 |
| 沒有全文 | 約 4%（全期間約 5%），`has_detail = false` |

**已知缺漏**：

| 類型 | 內容 | 標記 |
| --- | --- | --- |
| 整段漏抓 | 2022-11-10 17:10–17:30（28 則）、2026-11-12 10:20–16:00（官方 774 則缺 209 則：15:10 以前全空，15:10–16:00 缺約四成） | `coverage_status = 'gap_confirmed'` |
| 自動偵測 | 忙碌時段中間出現異常長的空白。全期間 5,105 天只抓到上面 2 天，以及 8 天經官方核對是 MOPS 本身的空檔 | `gap_suspected`（之後的新資料才會出現） |
| 深夜 | 2022-07 起 23:50 以後的公告幾乎都沒有，每年約 20 則 | `late_night_incomplete` |
| 單日 1,000 筆截斷 | 歐噴說明有 864 個日期檔待回補。抽查 36 個超過 1,000 筆的日子，官方 22,538 則缺 45 則，其中 30 則在 2022-11-10，其餘看不出截斷 | 無法逐日確認，**零星漏抓不會被標記** |

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 公司代號 | `items[].stock_id` |
| `as_of` | DATE | 查詢日（= seed） | `raw_openfun_material_info.spoke_date` |
| `spoke_date` / `spoke_time` | DATE / TEXT | 發言日期、時間 | `items[].spoke_date/spoke_time` |
| `announced_at` | TIMESTAMP | 市場得知的時間（台北時間） | 由上兩欄組成 |
| `session` | TEXT | `before_open`／`trading_hours`／`after_close` | `items[].session` |
| `seq_no` | INT | 同公司當日序號 | `items[].seq_no` |
| `company_name` | TEXT | 公司簡稱 | `items[].company_name` |
| `openfun_market` | TEXT | 歐噴的市場別原值，不可用來篩選 | `items[].openfun_market` |
| `listing_basis` | TEXT | 判定當天已上市櫃的依據：`official_list` 或 `openfun_market` | `items[].listing_basis` |
| `subject` | TEXT | 主旨 | `items[].subject` |
| `correction_type` | TEXT | 主旨含「更正」「補充」 | `items[].correction_type` |
| `clause` | INT | 符合條款；沒有全文時 NULL | `items[].clause` |
| `event_date` | DATE | 事實發生日，不是公開日；沒有全文時 NULL | `items[].event_date` |
| `has_detail` | BOOLEAN | 是否有全文 | `items[].has_detail` |
| `description` | TEXT | 說明全文；沒有時 NULL | `items[].description` |

---

## openfun_material_info_day

- **上游 SQL**：[raw_openfun_material_info](#raw_openfun_material_info)
- **HTTP API endpoint**：無（每天一列的收錄狀況）
- 用途：判斷「查不到公告」能不能當成「沒有公告」。沒有列 = 還沒爬；`is_loaded = false` = 上游失敗；`coverage_status` 不是 `no_gap_found` = 有漏抓的時段。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `spoke_date` | DATE | 發言日期 | `raw_openfun_material_info.spoke_date` |
| `is_loaded` | BOOLEAN | 是否成功載入 | `material_info` 不是 NULL |
| `item_count` | INT | 收錄則數 | `count` |
| `no_detail_count` | INT | 沒有全文的則數 | `no_detail_count` |
| `excluded_count` | INT | 當天不是上市櫃公司而排除的則數 | `excluded_count` |
| `all_types_count` | INT | 歐噴當日所有類別的公告數 | `all_types_count` |
| `coverage_status` | TEXT | `gap_confirmed`、`gap_suspected`、`no_gap_found` | `coverage_status` |
| `coverage_gaps` | JSONB | 漏抓或可疑的時段 | `coverage_gaps` |
| `late_night_incomplete` | BOOLEAN | 23:50 以後的公告是否幾乎沒有收錄 | `late_night_incomplete` |

---

## sec_update_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `us_macro_change_list`）
- **HTTP API endpoint**：[`/api/sec/updates`](../../app/main.py)（SEC EDGAR，`app/sec_edgar_source.py`；只讀 API 主機上已下載的資料）
- **設計理念（rule 11）**：上游一次回傳一家公司的全部歷史，所以母體是「公司 × 取得新內容的日子」。第一次取得日帶全部歷史，之後只有新申報帶來的內容，已入庫的列不必重打。
- **公司範圍**：[`app/sec_companies.csv`](../../app/sec_companies.csv)，217 家加 3 個改組前的 CIK（Google Inc.、Avago、Broadcom Ltd.）。
  - `note = sic`：在 Nasdaq 或 NYSE 上市、2024 或 2025 年營收至少 5 億美元，而且 SIC 是電子硬體業（3357、3570–3577、3651–3679 的電子類、3825、3827、5045、5065）。清單來自 SEC 的 `company_tickers_exchange.json`、XBRL `frames` 與 `submissions`。
  - `note = named`：SIC 或營收門檻篩不到、但和台灣供應鏈有關的公司，人工點名：雲端、汽車、零售通路、鞋服、工具機具、電信、電力設備、EDA，以及台灣公司的 ADR（TSM、UMC、ASX、HIMX、SIMO）。
  - 這是「可能相關」的範圍，不代表有供應關係。增減公司只改這個檔案，再下載一次。
- **另加 S&P 500 成分股**：[`app/sp500_ciks.csv`](../../app/sp500_ciks.csv) 是 2019 年起的成分股（含已下市、改名、改組），兩份清單合計約 770 家。這些公司**只有財報與申報清單**，股價、估值、台灣公司提及、年報文字仍只做上面那 220 家。用 `python tools/sec_update.py download --sp500` 下載，約 650 家、260 MB 流量、5 分鐘；對照方式見 [sp500_company](#sp500_company)。
- **不排程**（`pipeline.MANUAL_SEEDS`）。補資料的順序：
  1. `python tools/sec_update.py` 看有多少公司要下載；`download` 下載。第一次 658 次請求、約 2.5 分鐘（2026-12-26 實測，每秒最多 5 次），之後每次 440 次。
  2. **等下載全部完成**再補這張 seed。清單在資料庫有 1 小時 http 快取，下載前查過的話要等快取過期或用 `http_cache_evict` 清掉。
  3. 補 seed：220 列，每次 10 列，共約 30 秒，資料庫約增加 130 MB（含 http 快取 23 MB）。連線逾時的批次會整批回滾，重跑即可。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `cik` | INTEGER | SEC 公司代碼 | `updates[].cik` |
| `obtained_date` | DATE | 本系統取得日（台北時間） | `updates[].obtained_date` |

---

## raw_sec_company

- **上游 SQL**：[sec_update_list](#sec_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/sec/updates/{cik}/profile?obtained_date={obtained_date}`（只讀本機資料，不打 SEC）
- 公司基本資料；2026-12-26 共 220 列、192 kB。NULL 代表 API 失敗；沒有新內容時 `items` 是空陣列。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `cik` / `obtained_date` | INTEGER / DATE | 同 seed | `sec_update_list` |
| `sec_company` | JSONB | endpoint 回傳整包 JSON（`items[]`） | `custom.http_get_content(url)` |

---

## raw_sec_filing

- **上游 SQL**：[sec_update_list](#sec_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/sec/updates/{cik}/filings?obtained_date={obtained_date}`（只讀本機資料，不打 SEC）
- 申報清單；2026-12-26 共 220 列、4.8 MB。NULL 代表 API 失敗；沒有新內容時 `items` 是空陣列。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `cik` / `obtained_date` | INTEGER / DATE | 同 seed | `sec_update_list` |
| `sec_filing` | JSONB | endpoint 回傳整包 JSON（`items[]`） | `custom.http_get_content(url)` |

---

## raw_sec_financial

- **上游 SQL**：[sec_update_list](#sec_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/sec/updates/{cik}/financials?obtained_date={obtained_date}`（只讀本機資料，不打 SEC）
- 財報數字的每個版本；2026-12-26 共 220 列、18 MB。NULL 代表 API 失敗；沒有新內容時 `items` 是空陣列。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `cik` / `obtained_date` | INTEGER / DATE | 同 seed | `sec_update_list` |
| `sec_financial` | JSONB | endpoint 回傳整包 JSON（`items[]`） | `custom.http_get_content(url)` |

---

## sec_company

- **上游 SQL**：[raw_sec_company](#raw_sec_company)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(cik, obtained_date)`。2026-12-26 共 220 列。
- **不能當歷史資料用**：上游只有現值，每一列只從 `obtained_date` 起有效。T 早於第一列時視為不知道，不要回填。
- 電話、地址、稅號在解析時就捨棄。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `cik` / `obtained_date` | INTEGER / DATE | 公司、取得日 | `raw_sec_company` |
| `ticker` / `scope_group` | TEXT | 公司清單裡的代號與分組 | `items[].scope_ticker/scope_group` |
| `company_name` | TEXT | 公司名稱 | `items[].name` |
| `tickers` | JSONB | 全部代號與交易所 | `items[].tickers` |
| `sic` / `sic_description` | TEXT | 產業代碼與名稱 | `items[].sic/sic_description` |
| `fiscal_year_end` | TEXT | 會計年度結束日 `MMDD`；52／53 週制是概略日期 | `items[].fiscal_year_end` |
| `state_of_incorporation` / `filer_category` | TEXT | 註冊地、申報人類別 | `items[].state_of_incorporation/filer_category` |
| `former_names` | JSONB | 曾用名稱與起迄 | `items[].former_names` |

---

## sec_filing

- **上游 SQL**：[raw_sec_filing](#raw_sec_filing)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(cik, accession_number)`。2026-12-26 共 79,337 列。只收年報、季報、8-K／6-K、延遲申報通知與它們的修正。
- **PIT**：取 `available_date <= T`。`filing_date` 是美東日期，不可當成台灣可得日。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `cik` | INTEGER | 公司 | `raw_sec_filing.cik` |
| `accession_number` | TEXT | 申報編號 | `items[].accession_number` |
| `form` | TEXT | 表格；`/A` 是修正 | `items[].form` |
| `filing_date` / `report_date` | DATE | 申報日（美東）、報告期間結束日或事件日 | `items[].filing_date/report_date` |
| `available_at` / `available_date` | TIMESTAMP / DATE | 公眾可以讀到的台北時間與日期 | `items[].available_at/available_date` |
| `available_basis` | TEXT | `acceptance` 收件時間；`dissemination` 非發布時段收件，次一營業日美東 06:00；`filing_date` 沒有收件時間，用申報日結束 | `items[].available_basis` |
| `item_codes` | JSONB | 8-K 的 Item 代碼；其他表格是空陣列 | `items[].items` |
| `url` | TEXT | 主文件連結 | `items[].url` |
| `obtained_date` | DATE | 本系統取得日 | `raw_sec_filing.obtained_date` |

---

## sec_financial

- **上游 SQL**：[raw_sec_financial](#raw_sec_financial)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(cik, metric, unit, period_start, period_end, accession_number)`，每個數字的每個版本一列。2026-12-26 共 338,823 列、70 MB。
- **PIT**：取 `available_date <= T`，再取每個 `(cik, metric, unit, period_start, period_end)` 中 `available_at` 最大的一列（寫法見 Q137、Q138）。
- **科目**：`revenue`、`cost_of_revenue`、`gross_profit`、`research_and_development`、`operating_income`、`net_income`、`net_income_including_nci`、`eps_basic`、`eps_diluted`、`diluted_shares`、`operating_cash_flow`、`capital_expenditure`、`cash`、`receivables`、`inventory`、`current_assets`、`total_assets`、`current_liabilities`、`total_liabilities`、`equity`、`equity_including_nci`、`net_income_to_common`、`operating_cash_flow_continuing`、`interest_expense`、`interest_expense_debt`、`net_interest_income`、`interest_paid`、`interest_paid_gross`、`pretax_income`、`income_tax`、`shares_outstanding_cover`、`shares_outstanding_balance`。對應的 XBRL 科目在 `app/sec_edgar_source.py` 的 `METRICS`，實際採用的寫在 `concept`；沒有對應就沒有列。
- **科目怎麼選**：依 `METRICS` 的順序；同一份申報有多個候選時，用「營收 − 成本 = 毛利」判斷。候選有 0 也有別的數字時不取 0（Eaton 2013–2016 年的 10-K 另外標了母公司單獨的營收 0）。`Revenues` 比對得上的營收大超過 15% 時不取，那是未消除部門間銷售的合計（Diodes 2014 年第二季）。成本對不上毛利就不收。附註裡的局部數字不會取代已知的總額。
- **兩種淨利不可混用**：`net_income` 歸屬母公司股東，算 EPS、本益比、ROE 用這個；`net_income_including_nci` 是合併淨利，含子公司少數股權。公司沒申報的那一種沒有列，不互相填補；缺一種不代表兩者相等，不要用 `COALESCE` 合併。公司標錯時，錯的那一種不收：該申報沒有少數股權損益，而兩種淨利每一期都差三成以上，或金額相同、正負相反；哪一種錯由 EPS × 股數判斷。清單中有 6 家，例如 Ciena 2009–2016 年把部門獲利標成合併淨利，SolarEdge 2025 年的 10-K 則是歸屬母公司那一種標錯。
- **口徑不同的科目不互相填補**，缺的原因查 [sec_financial_missing](#sec_financial_missing)：
  - 沒有 `operating_income`（銀行、保險、多數 REIT，以及部分一般公司）時，`pretax_income + interest_expense` 可以當近似的息前稅前淨利，但要自己標明。銀行的利息是營業成本，不要加回。
  - `interest_expense` 是利息費用總額；`interest_expense_debt` 只含債務利息，兩者都有的報告只有 15% 相同。`net_interest_income` 是利息收入減費用，一般公司為負。`interest_paid` 是付出的現金、已扣資本化利息，`interest_paid_gross` 未扣。
  - `interest_expense` 不到同一份報告淨利息支出的一半時，代表公司只標了一部分，標 `scale_suspect`。
  - `equity_including_nci`、`net_income_including_nci` 含少數股權；`net_income_to_common` 已扣特別股股利。
- **流通股數**：`shares_outstanding_cover` 是封面日期的股數，`period_end` 是計算股數的那天；多種股別分開列的公司（例如 Visa、Berkshire）上游沒有值。`shares_outstanding_balance` 是資產負債表日。兩者都沒有時用 `diluted_shares`。**申報日之後的股票分割不在裡面**，算市值前要先乘上分割比例。
- **單季**：`is_derived = true` 是累計數相減，只在兩段口徑相同、有共同科目（或後一份申報證明兩個科目金額相同）時才推算。把全年標成第四季、把今年各季再標成去年的金額不收。年度重編後，第四季保留原來的推算值，不和新的年度數字相加減。
- **跨公司比較**用 `calendar_period`（期間中點所在的曆季）。12／16 週制的公司（例如 Costco）偶爾有兩季落在同一個曆季。
- **先排除 `scale_suspect = true`**（2026-12-26 共 345 列，多半是股數）：申報的單位可能錯一千倍。股數和 EPS 會拿同一份申報的淨利核對，只申報合併淨利的公司用合併淨利；EPS 錯時標 EPS，不標股數（例如 Bloom Energy 2025 年第三季的 10-Q 把 −0.10 填成 −100）。正負號可能相反的也標：營收、成本、研發費用、資本支出、利息費用與付息現金為負；虧損但 EPS 為正；營業利益、營業現金流、權益和前一版互為相反數。最後一種無法判斷哪一版才對，該申報同科目的本期數字也一起標。
- **不同幣別不可相加**：20-F 公司可能是 TWD、EUR、CNY，部分另有 USD 便利換算。
- **EPS 遇到股票分割**：分割後的申報會重編以前的 EPS，成為新版本；計算成長率時兩期要取自同一個 T。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `cik` | INTEGER | 公司 | `raw_sec_financial.cik` |
| `metric` | TEXT | 科目 | `items[].metric` |
| `period_type` | TEXT | `quarter`、`ytd_6m`、`ytd_9m`、`annual`（會計年度）、`trailing_12m`（滾動 12 個月，只有 AMZN 的 10-Q 每季給）、`instant`（時點）、`other` | `items[].period_type` |
| `period_start` / `period_end` | DATE | 期間起迄；時點數字沒有起日。**不是可得日** | `items[].period_start/period_end` |
| `calendar_period` | TEXT | 曆季 `2026Q3` 或曆年 `2026` | `items[].calendar_period` |
| `fiscal_year_start` / `fiscal_quarter` | DATE / INTEGER | 會計年度第一天、會計季 1–4；由期間長度判斷，不用上游的 `fy`、`fp`；改過會計年度的公司（BBY 2012）可能標錯 | `items[].fiscal_year_start/fiscal_quarter` |
| `value` / `unit` | NUMERIC / TEXT | 數值（未換算）與單位 | `items[].value/unit` |
| `concept` / `alternatives` | TEXT / JSONB | 採用的 XBRL 科目、同一份申報裡數值不同的其他候選 | `items[].concept/alternatives` |
| `is_derived` / `derivation` / `derived_from_accession` | BOOLEAN / TEXT / TEXT | 是否推算、算式、前一段累計數的申報編號 | `items[].is_derived/derivation/derived_from_accession` |
| `scale_suspect` | BOOLEAN | 單位可能錯一千倍，或正負號相反 | `items[].scale_suspect` |
| `change_type` / `previous_value` | TEXT / NUMERIC | `first`、`revised`、`concept_changed`、`derivation_changed`；前一版的值 | `items[].change_type/previous_value` |
| `accession_number` / `form` / `filing_date` | TEXT / TEXT / DATE | 這個版本所在的申報 | `items[].accession_number/form/filing_date` |
| `available_at` / `available_date` / `available_basis` | TIMESTAMP / DATE / TEXT | 同 `sec_filing` | `items[].available_at/available_date/available_basis` |
| `obtained_date` | DATE | 本系統取得日 | `raw_sec_financial.obtained_date` |

---

## openfun_company_list

- **上游 SQL**：[listed_company_list](#listed_company_list)，扣掉 [delisted_company_list](#delisted_company_list)（endpoint 不接受已下市公司，I062；下市前已載入的列保留）
- 對應 [`/api/company/{stock_id}/registration/versions`](../../app/main.py)：歐噴 OpenFun「台灣公司資料」（CC-BY-4.0），原始來源經濟部公司登記。需要 `OPENFUN_TOKEN`。
- **設計理念（rule 11）**：上游一次回傳一家公司的全部版本，所以母體是「公司」。版本帶有歐噴偵測到的時間，晚抓不會改變舊版本。
- **不排程**（`pipeline.MANUAL_SEEDS`）。補資料的順序：
  1. 先確認 Token 可用：`GET /api/company/2330/registration/versions` 回 200。
  2. 用 MCP `crawl_insert_filtered`，seed 填 `openfun_company_list`、`filters` 填 `{}`，每次 15 列。每家公司向歐噴請求一次（間隔至少 1 秒），全部約 2,000 家實測 41 分鐘。
  3. 遇到 503（限流、Token 失效）就停；補救用 `retry_failed.py --apply raw_openfun_company`。
- **更新**：要取得新的變更時，用 `crawl_delete_rows` 刪掉該公司的列再補。直接 `DELETE` seed 會留下孤兒列，不要用。API 快取保留 1 天。
  **一次最多刪 15 家**：攤平後的表沒有唯一索引，15 家實測約 40 秒，一次刪全部會跑非常久。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `listed_company_list.stk_code` |

---

## raw_openfun_company

- **上游 SQL**：[openfun_company_list](#openfun_company_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/company/{stk_code}/registration/versions`
- NULL 代表上游失敗或沒有 Token；台灣沒有登記的公司是 `found=false`、`versions=[]`。不含任何姓名。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `openfun_company_list` |
| `openfun_company` | JSONB | endpoint 回傳整包 JSON（`versions[]`） | `custom.http_get_content(url)` |

---

## openfun_company

- **上游 SQL**：[raw_openfun_company](#raw_openfun_company)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `stk_code`。[openfun_company_version](#openfun_company_version) 查不到某公司時先看這張表。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` | TEXT | 股票代號 | `raw_openfun_company` |
| `is_loaded` | BOOLEAN | false = 上游失敗 | JSON 是否為 NULL |
| `found` | BOOLEAN | 台灣是否有公司登記；存託憑證與多數外國公司（-KY）為 false | `found` |
| `tax_id` | TEXT | 統一編號（交易所名單） | `tax_id` |
| `fetched_at` | TIMESTAMP | 向歐噴讀取的台北時間 | `fetched_at` |
| `version_count` | INTEGER | 版本數 | `count` |
| `format_only_count` | INTEGER | 略過的紀錄數（只有寫法或欄位增減） | `format_only_count` |
| `chain_breaks` | INTEGER | 變更紀錄前後接不上的次數；應為 0 | `chain_breaks` |

---

## openfun_company_version

- **上游 SQL**：[raw_openfun_company](#raw_openfun_company)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(stk_code, version_no)`，公司登記的每個版本一列；每列都是當時的完整內容。2026-12-27 實測：1,995 檔、其中 1,895 檔有登記，51,549 個版本、282,264 個董監事席次列，五張表共 57 MB。
- **PIT**：取 `available_date <= T` 的最大 `version_no`。`approval_date` 是核准日，外界當天不知道。
  2013 年開始記錄以前就有的狀態是第 1 版（`detected_at` 為 NULL），從 2013-02-01 起可用。
- **`approval_advanced = false`** 的版本沒有新的核准日期，多半是來源更正或換寫法（登記機關改名、2013 與 2019 年補資料），做事件研究時先排除。
- **核對結果**（2026-12-27）：
  - **統一編號對應**：1,895 檔對交易所名單，1,865 檔名稱相同，30 檔只是寫法不同（異體字、縮寫、「英屬開曼群島商」等前綴），沒有對錯公司。
    其餘 100 檔（-KY 公司、存託憑證）沒有登記，經濟部也查無資料。
  - **現況，對經濟部商工登記 API**（1,895 家）：名稱、登記現況 100% 相同。資本額扣除 20 家外國公司的台灣分公司（沒有資本額）後，
    資本總額差 1 家、實收資本額差 41 家，這些公司的經濟部核准日期都比歐噴新，屬於更新時間差。另有 6 家歐噴的核准日期比經濟部 API 新，內容相同，原因未確認（3567、2855、3118、6570、2724、6220）。
  - **歷史，對經濟部每月「公司變更登記清冊」**（2013-10 至 2026-11 抽 16 個月，4,182 筆）：4,079 筆（97.5%）有相同核准日期的版本，
    其中名稱 100% 相同、實收資本額 4,062／4,065 相同（不同的 3 筆：84117341 核准 2013-10-16、27453928 核准 2025-11-24、27693238 核准 2025-11-19）。
    沒有對應版本的 103 筆是兩次讀取之間又核准了一次，只看得到後一次。
  - **可得日**：晚於核准日 0–108 天，中位數 17 天，95% 在 37 天內，沒有早於核准日的。
  - **隨機抽 132 家未上市公司**：登記現況只有 93% 相同（已廢止的仍顯示核准設立），低於 99% 的標準，所以不提供未上市公司。
- **限制**：
  - 不含已下市公司（存活者偏誤），也不含公司登記以外的資料（例如股東名冊）。
  - 歐噴定期讀取，兩次讀取之間核准兩次時，只看得到後一次。
  - **園區公司的地址**：2015-10 至 2019-09，歐噴把 154 家的地址截成只剩園區名稱。這裡當作缺值、沿用前一個地址，所以這段期間搬家的公司會顯示舊地址。
  - **無面額股的公司**（例如 6969、7812）：沒有資本總額，`authorized_capital` 是 NULL。登記把這一欄改成空白或 0，不是漏抓，所以不沿用以前的金額（I080）。
  - **11 檔的第 1 版沒有 `available_date`**（6492、1591、2748、2941、6846、8423、6811、6649、7642、4924、5907）：上游沒有那個狀態的核准日期，無法判斷何時看得到，所以 `as_of` 查詢不會回傳它。第 2 版的可得日之前視為沒有資料。
  - **外國公司的台灣分公司**（約 20 家 -KY）：沒有資本額、地址與董監事。
  - 登記的實收資本額比交易所公布的晚（可轉債、員工認股、庫藏股註銷要等變更登記）。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` / `tax_id` | TEXT | 股票代號、統一編號 | `raw_openfun_company` |
| `version_no` | INTEGER | 版本序號，由舊到新 | `versions[].version_no` |
| `detected_at` | TIMESTAMP | 歐噴第一次看到這個版本的台北時間 | `versions[].detected_at` |
| `available_date` | DATE | **可得日** | `versions[].available_date` |
| `approval_date` | DATE | 最後核准變更日期，不是公開日 | `versions[].approval_date` |
| `approval_advanced` | BOOLEAN | 核准日期是否比前一版新 | `versions[].approval_advanced` |
| `is_first` | BOOLEAN | 是否為第一個版本 | `versions[].is_first` |
| `changed_fields` | JSONB | 和前一版不同的欄位 | `versions[].changed_fields` |
| `company_name` / `status` | TEXT | 登記名稱、登記現況 | `versions[].company_name/status` |
| `authorized_capital` / `paid_in_capital` | BIGINT | 資本總額、實收資本額（元）；無面額股的資本總額是 0 或股數 | `versions[].authorized_capital/paid_in_capital` |
| `address` / `registry_office` | TEXT | 登記地址、登記機關 | `versions[].address/registry_office` |
| `setup_date` | DATE | 核准設立日期 | `versions[].setup_date` |
| `business_item_codes` | JSONB | 所營事業代碼 | `versions[].business_item_codes` |
| `representative_changed` / `board_members_changed` | BOOLEAN | 代表人、董監事成員是否換人（不含姓名） | `versions[].representative_changed/board_members_changed` |

---

## openfun_company_board_seat

- **上游 SQL**：[raw_openfun_company](#raw_openfun_company)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(stk_code, version_no, seat_no)`。只有名單（職稱、法人、股數）和前一版不同的版本才有列；某個版本的名單 = 不大於它、有列的最大 `version_no`。
- 沒有姓名。同一個席次換人而職稱、法人、股數都相同時，這裡沒有新列，看 `openfun_company_version.board_members_changed`。
- `shares` 是登記時的持股，不會隨買賣更新；要看最新持股請用其他來源。
- 登記原文偶爾把兩個股數打成一個（或多幾個 0）。一席的股數大於公司歷來最大的實收資本額（元），而且是前後版本的 8 倍以上時，存成 NULL，不猜正確的數字。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `stk_code` / `version_no` | TEXT / INTEGER | 同 `openfun_company_version` | `raw_openfun_company` |
| `seat_no` | INTEGER | 名單順序 | `versions[].board[].seat_no` |
| `available_date` / `approval_date` | DATE | 同 `openfun_company_version` | `versions[].available_date/approval_date` |
| `title` | TEXT | 職稱；登記時沒有填寫為 NULL | `versions[].board[].title` |
| `is_independent` / `is_vacant` | BOOLEAN | 獨立董事、缺額 | `versions[].board[].is_independent/is_vacant` |
| `represented_entity` | TEXT | 所代表的法人；自然人席次為 NULL | `versions[].board[].represented_entity` |
| `shares` | BIGINT | 登記持有股數；登記原文明顯打錯時為 NULL（I077） | `versions[].board[].shares` |

---

## sec_event

- **上游 SQL**：[raw_sec_filing](#raw_sec_filing)（不需要另外下載）
- **HTTP API endpoint**：無（純 JSON 攤平）
- 8-K 的事件，每個 Item 代碼一列，主鍵 `(cik, accession_number, item_code)`。2026-12-26 共 101,324 列，涵蓋清單公司全部 49,896 份 8-K 與 8-K/A。
- **事件種類由 SEC 的 Item 代碼決定，不靠關鍵字**。2004-08-23 起代碼改制，之前是 1–12 的整數（`item_scheme = 'before_2004'`），同一個數字意思不同；跨制度比較用 `item_name`。重大契約（`1.01`，5,763 份）只有新制才有。
- **PIT**：取 `available_date <= T`。`event_date` 是公司填的事件日，早於公開日；有 69 列晚於申報日，是申報人填錯，照原樣保留。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `cik` / `accession_number` / `form` / `filing_date` / `available_at` / `available_date` / `available_basis` / `url` / `obtained_date` | — | 同 [sec_filing](#sec_filing) | `items[]` |
| `item_code` | TEXT | Item 代碼 | `items[].items[]` |
| `item_name` | TEXT | 代碼的中文名稱（SQL 內對照） | 由 `item_code` 對照 |
| `item_scheme` | TEXT | `since_2004` 或 `before_2004` | 由 `item_code` 判斷 |
| `event_date` | DATE | 公司填的事件日 | `items[].report_date` |

---

## sec_text_update_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `sec_update_list`）
- **HTTP API endpoint**：[`/api/sec/text-updates`](../../app/main.py)（`app/sec_filing_text.py`；只讀 API 主機上已讀出的內容）
- **設計理念（rule 11）**：母體是「公司 × 讀出新內容的日子」。第一次那一列帶全部歷史，之後只有新申報或新找到的句子。
- **範圍**：[`app/sec_companies.csv`](../../app/sec_companies.csv) 的公司；2001 年起的 10-K、20-F、40-F、8-K，含附件與修正版。**10-Q 與 6-K 不搜尋**；2001 年以前沒有全文搜尋。
- **不排程**（`pipeline.MANUAL_SEEDS`）。補資料的順序：
  1. 先完成 [`sec_update_list`](#sec_update_list) 的 `download`。
  2. `python tools/sec_update.py aliases`：下載公司英文名稱（一個 104 MB 的檔案，約 20 秒，只留上市櫃公司的名稱）。
  3. `python tools/sec_update.py mentions`：第一次 約 170 次搜尋、約 4,100 份文件，約 35 分鐘（和下一步同時跑時的實測）。
  4. `python tools/sec_update.py agreements`：第一次 5,763 份 8-K，約 31 分鐘。每秒最多 5 次；3、4 中斷後重跑會接續。之後只讀新的。
  5. 補這張 seed 與 [`sec_tw_alias_list`](#sec_tw_alias_list)：421 列，約 17 秒，資料庫約增加 40 MB。清單在資料庫有 1 小時 http 快取，下載前查過的話用 `http_cache_evict` 清掉。
- 名稱或規則改變（`RULES_VERSION`、`app/tw_company_aliases.csv`）後，`mentions` 會重讀全部文件。新找到的句子會進新的一列；已入庫的舊句子不會自動移除，要用 `crawl_delete_rows` 刪掉重補。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `cik` | INTEGER | SEC 公司代碼 | `updates[].cik` |
| `obtained_date` | DATE | 本系統讀出的日子（台北時間） | `updates[].obtained_date` |

---

## raw_sec_tw_mention

- **上游 SQL**：[sec_text_update_list](#sec_text_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/sec/text-updates/{cik}/mentions?obtained_date={obtained_date}`（只讀本機資料，不打 SEC）
- 提到台灣公司的句子；2026-12-26 共 421 列、2.6 MB。NULL 代表 API 失敗；沒有新內容時 `items` 是空陣列。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `cik` / `obtained_date` | INTEGER / DATE | 同 seed | `sec_text_update_list` |
| `sec_tw_mention` | JSONB | endpoint 回傳整包 JSON（`items[]`） | `custom.http_get_content(url)` |

---

## raw_sec_agreement

- **上游 SQL**：[sec_text_update_list](#sec_text_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/sec/text-updates/{cik}/agreements?obtained_date={obtained_date}`（只讀本機資料，不打 SEC）
- 8-K 的 Item 1.01 段落；2026-12-26 共 421 列、3.3 MB。NULL 代表 API 失敗；沒有新內容時 `items` 是空陣列。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `cik` / `obtained_date` | INTEGER / DATE | 同 seed | `sec_text_update_list` |
| `sec_agreement` | JSONB | endpoint 回傳整包 JSON（`items[]`） | `custom.http_get_content(url)` |

---

## raw_sec_filing_scan

- **上游 SQL**：[sec_text_update_list](#sec_text_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/sec/text-updates/{cik}/scans?obtained_date={obtained_date}`（只讀本機資料，不打 SEC）
- 搜尋過的申報清單；2026-12-26 共 421 列、2.0 MB。NULL 代表 API 失敗；沒有新內容時 `items` 是空陣列。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `cik` / `obtained_date` | INTEGER / DATE | 同 seed | `sec_text_update_list` |
| `sec_filing_scan` | JSONB | endpoint 回傳整包 JSON（`items[]`） | `custom.http_get_content(url)` |

---

## sec_tw_mention

- **上游 SQL**：[raw_sec_tw_mention](#raw_sec_tw_mention)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 申報裡提到台灣上市櫃公司的句子，主鍵 `(cik, accession_number, document, stock_id, evidence_number)`。2026-12-26 共 15,073 列，144 家美國公司提到 307 家台灣公司。
- **提到不等於供應關係**。`relation` 只在 [`app/sec_relations.py`](../../app/sec_relations.py) 的句型規則明確成立時有值（4,705 列，31%），其餘 NULL 是未分類；不使用 AI。合約附件（EX-1、2、3、4、10）一律不分類，因為合約裡的「the Company」不一定是申報公司。
- **準確度**（2026-12-27 隨機抽樣，由開發時的 AI 逐句閱讀，不是第三方標註）：供應商 67/70、客戶 48/50、競爭者 50/50、合資 25/25 正確。**有關係的列數是下限**：未分類抽 40 句，約 10 句其實寫了關係，規則沒抓到。誤認例子：美光談 Inotera 供貨的句子裡，南亞科被一起標成供應商；日月光 2017 年申報同一句寫到和 TDK 合資、和矽品換股，矽品被標成合資。
- **名稱**：見 [`sec_tw_alias_list`](#sec_tw_alias_list)。同一段文字有兩個名稱重疊時取較長的（Wistron NeWeb 是 6285，不是 3231）。
- 每份文件、每家公司最多保留 20 句有關係的與 5 句未分類的；完整數量看 `sentence_count`、`mention_count`。
- **沒有列的意思**：先看 [`sec_filing_scan`](#sec_filing_scan) 有沒有搜尋過，再看 `sec_tw_alias_list` 有沒有這家公司。
- **PIT**：取 `available_date <= T`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `cik` / `accession_number` / `form` / `filing_date` / `available_at` / `available_date` / `available_basis` / `item_codes` / `obtained_date` | — | 同 [sec_filing](#sec_filing) | `items[]` |
| `stock_id` / `company_name` | TEXT | 被提到的台灣公司；名稱是現值 | `items[].stock_id/company_name` |
| `document` / `document_type` / `url` | TEXT | 檔名、主文件或附件編號、連結 | `items[].document/document_type/url` |
| `evidence_number` | INTEGER | 同一份文件、同一家公司的第幾句 | `items[].evidence_number` |
| `relation` / `relation_rule` | TEXT | 台灣公司對**申報公司**的角色：`supplier`、`customer`、`competitor`、`joint_venture`；成立的規則 | `items[].relation/relation_rule` |
| `evidence` | TEXT | 證據句，最多約 400 字元，`…` 表示截斷 | `items[].evidence` |
| `alias` / `alias_kind` / `matched_text` | TEXT | 命中的名稱、種類、文件上的寫法 | `items[].alias/alias_kind/matched_text` |
| `section` | TEXT | 所在的 Item 編號，例如 `1A`；沒有標題時 NULL | `items[].section` |
| `paragraph_number` / `paragraph_count` | INTEGER | 第幾段、文件總段數 | `items[].paragraph_number/paragraph_count` |
| `mention_count` / `sentence_count` | INTEGER | 這份文件提到這家公司的次數與不同句數 | `items[].mention_count/sentence_count` |

---

## sec_agreement

- **上游 SQL**：[raw_sec_agreement](#raw_sec_agreement)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 帶 Item 1.01「簽訂重大契約」代碼的 8-K，主鍵 `(cik, accession_number)`。2026-12-26 共 5,763 列，和 `sec_event` 的 `1.01` 一一對應。
- `status`：`extracted` 5,451、`refers_elsewhere` 216、`shared_section` 87、`not_found` 9。後三種沒有內容可看，不可當成沒有合約。
- `agreement_type` 是段落裡最先出現的合約名稱所屬類別，只用來篩選：融資 2,913、薪酬 927、未分類 914、併購 676、租賃 151、授權 99、供應 83。
- **PIT**：取 `available_date <= T`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `cik` / `accession_number` / `form` / `filing_date` / `available_at` / `available_date` / `available_basis` / `item_codes` / `url` / `obtained_date` | — | 同 [sec_filing](#sec_filing) | `items[]` |
| `status` | TEXT | `extracted` 取得段落；`shared_section` 和其他 Item 共用一段；`refers_elsewhere` 只寫見其他 Item；`not_found` 切不出段落；`no_document`、`download_failed` 沒讀到 | `items[].status` |
| `agreement_type` / `agreement_term` | TEXT | 類別（NULL 未分類）與據以分類的原文 | `items[].agreement_type/agreement_term` |
| `excerpt` / `section_length` | TEXT / INTEGER | 段落開頭最多約 1,200 字元、整段字元數 | `items[].excerpt/section_length` |

---

## sec_filing_scan

- **上游 SQL**：[raw_sec_filing_scan](#raw_sec_filing_scan)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 搜尋過台灣公司名稱的申報，主鍵 `(cik, accession_number)`。2026-12-26 共 53,323 列，其中 2,192 份提到至少一家。
- 用途：`companies_named = 0` 且 `unread_documents = 0` 是「搜尋過、沒有提到」；沒有列是「沒有搜尋」。有 31 份申報含讀不到的文件（29 個 PDF 或 XML 附件，3 個 2001 年的文字檔在 SEC 網站上已是 404），不可當成沒有提到。
- **PIT**：`available_date` 是申報的可得日；`obtained_date` 是本系統完成搜尋的日子。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `cik` / `accession_number` / `form` / `filing_date` / `available_at` / `available_date` / `available_basis` / `obtained_date` | — | 同 [sec_filing](#sec_filing) | `items[]` |
| `candidate_documents` | INTEGER | 全文搜尋指出可能提到的文件數 | `items[].candidate_documents` |
| `unread_documents` | INTEGER | 其中讀不到的份數 | `items[].unread_documents` |
| `companies_named` | INTEGER | 提到幾家台灣公司 | `items[].companies_named` |

---

## sec_tw_alias_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外：只打一個不帶參數的 URL）
- **HTTP API endpoint**：[`/api/sec/tw-aliases`](../../app/main.py)（`app/sec_aliases.py`；只讀 API 主機上的資料）
- 搜尋用的公司英文名稱，主鍵 `(stock_id, alias_kind, alias)`。2026-12-26 共 2,182 列、2,015 家公司。沒有列出的公司沒有被搜尋。
- `valid_from`、`valid_to`：名稱指這家公司的申報日範圍（含）。只有先後指過兩家公司的名稱才有限制：`Powerchip`（2018 年底前是 5346，2020 年起是 6770，2019 年不歸屬）、`MiTAC`（2013-09-12 起是 3706，之前是 2315）、`BenQ`（2006 年底前是 2352）。
- **來源**：法定名稱來自經濟部國際貿易署「[出進口廠商登記資料](https://data.gov.tw/dataset/79641)」（政府資料開放授權條款第 1 版），用統一編號對應，不用相似度；登記資料沒有的公司與簡稱、舊名在 [`app/tw_company_aliases.csv`](../../app/tw_company_aliases.csv)，每列有來源。
- **避免誤中**：法定名稱後面一定要有公司字尾（Inc.、Corp.、Co., Ltd.…），前面不能緊接另一個大寫字（Rockwell Collins, Inc. 不是 Collins）；兩家公司共用的名稱不採用；容易誤認的列為 `exclude`。
- **PIT**：名稱是現值。早期改名的公司會漏，不會提早看到。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `stock_id` / `company_name` | TEXT | 台股代號、公司名稱 | `items[].stock_id/company_name` |
| `alias` | TEXT | 名稱；`legal` 不含公司字尾 | `items[].alias` |
| `alias_kind` | TEXT | `legal` 法定名稱、`short` 簡稱或品牌、`former` 舊名或已下市 | `items[].kind` |
| `source` / `note` | TEXT | 來源與說明 | `items[].source/note` |
| `valid_from` / `valid_to` | DATE | 名稱指這家公司的申報日範圍（含）；沒有限制是 0001-01-01／9999-12-31 | `items[].valid_from/valid_to` |
| `obtained_date` | DATE | 名稱快照的取得日 | `obtained_date` |

---

## sec_annual_update_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `sec_update_list`）
- **HTTP API endpoint**：[`/api/sec/annual-updates`](../../app/main.py)（`app/sec_annual_filings.py`；只讀 API 主機上已讀出的內容）
- **設計理念（rule 11）**：母體是「公司 × 讀出新年報的日子」。第一次那一列帶全部歷史，之後只有新的 10-K 或 10-K/A。
- **範圍**：[`app/sec_companies.csv`](../../app/sec_companies.csv) 的公司裡交 10-K 的 202 個 CIK。另外 18 個只交 20-F 等表格，沒有 Item 1 與 Exhibit 21，不產生列；API 的 `no_10k` 列出它們。
- **不排程**（`pipeline.MANUAL_SEEDS`）。補資料的順序：
  1. 先完成 [`sec_update_list`](#sec_update_list) 的 `download`。
  2. `python tools/sec_update.py annual`：第一次 5,236 份年報，實測 14,653 次請求、約 2 小時（每秒最多 2 次），原文快取約 820 MB。中斷後重跑會接續；之後每份新年報最多 3 次請求。
  3. 補這張 seed：202 列，每次 5 列，約 50 秒，資料庫約增加 370 MB（含 http 快取）。清單在資料庫有 1 小時 http 快取，下載前查過的話用 `http_cache_evict` 清掉。
- 原文留在 `~/.cache/twstock_api/sec/files/annual`。切段規則改變（`RULES_VERSION`）後會從快取重讀，不必重新下載；刪掉快取就要重抓。已入庫的列不會自動更新，要用 `crawl_delete_rows` 刪掉重補。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `cik` | INTEGER | SEC 公司代碼 | `updates[].cik` |
| `obtained_date` | DATE | 本系統讀出的日子（台北時間） | `updates[].obtained_date` |

---

## raw_sec_business

- **上游 SQL**：[sec_annual_update_list](#sec_annual_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/sec/annual-updates/{cik}/business?obtained_date={obtained_date}`（只讀本機資料，不打 SEC）
- 10-K 的 Item 1 全文；2026-12-27 共 202 列、92 MB。NULL 代表 API 失敗。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `cik` / `obtained_date` | INTEGER / DATE | 同 seed | `sec_annual_update_list` |
| `sec_business` | JSONB | endpoint 回傳整包 JSON（`items[]`） | `custom.http_get_content(url)` |

---

## raw_sec_subsidiary

- **上游 SQL**：[sec_annual_update_list](#sec_annual_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/sec/annual-updates/{cik}/subsidiaries?obtained_date={obtained_date}`（只讀本機資料，不打 SEC）
- 10-K 的 Exhibit 21 子公司名單；2026-12-27 共 202 列、11 MB。NULL 代表 API 失敗。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `cik` / `obtained_date` | INTEGER / DATE | 同 seed | `sec_annual_update_list` |
| `sec_subsidiary` | JSONB | endpoint 回傳整包 JSON（`items[]`，每份申報裡再有 `items[]`） | `custom.http_get_content(url)` |

---

## sec_business

- **上游 SQL**：[raw_sec_business](#raw_sec_business)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 每份 10-K（含 10-K405、10-KT 與修正申報）一列，主鍵 `(cik, accession_number)`。2026-12-27 共 5,236 列；原始申報 4,719 份裡切出 4,686 份（99.3%）。
- **先看 `status`**：只有 `extracted`、`combined` 有內文。原始申報沒切出的 33 份：`index_only` 17（Intel 2018 年起只有對照索引）、`refers_elsewhere` 10、`not_found` 6。修正申報 517 份，多半只改部分章節，402 份沒有切出 Item 1。
- **PIT**：取 `available_date <= T`。`report_date` 是會計年度結束日，不是可得日，有 4 份申報人填成了申報日。修正申報自成一列，不取代原本的版本。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `cik` / `accession_number` / `form` / `filing_date` / `report_date` / `available_at` / `available_date` / `available_basis` / `url` / `obtained_date` | — | 同 [sec_filing](#sec_filing) | `items[]` |
| `status` | TEXT | `extracted` 切出；`combined` Item 1、2 合寫；`refers_elsewhere` 只寫見他處；`index_only` 只有目錄或對照索引；`not_found` 找不到標題；`no_document`、`download_failed` 沒讀到 | `items[].status` |
| `business_text` / `text_length` | TEXT / INTEGER | Item 1 全文（一段一行，表格攤平）與字元數 | `items[].text/text_length` |
| `heading` / `next_heading` | TEXT | 起點與終點的標題原文 | `items[].heading/next_heading` |

---

## sec_subsidiary_exhibit

- **上游 SQL**：[raw_sec_subsidiary](#raw_sec_subsidiary)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 每份 10-K 一列，說明有沒有子公司名單，主鍵 `(cik, accession_number)`。2026-12-27 共 5,236 列。
- **用途**：分開「有名單、名單裡沒有台灣」（`status = extracted`）和「不知道」。原始申報：`extracted` 4,216、`no_exhibit` 374、`partly_read` 61、`no_names` 56、`no_subsidiaries` 8、`names_omitted` 4。
- `partial_list = true` 是附件寫明只列重要子公司；`false` 只代表沒有寫明，不代表名單完整。
- **PIT**：取 `available_date <= T`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `cik` / `accession_number` / `form` / `filing_date` / `report_date` / `available_at` / `available_date` / `available_basis` / `url` / `obtained_date` | — | 同 [sec_filing](#sec_filing) | `items[]` |
| `status` | TEXT | `extracted` 有名單；`partly_read` 只讀出一部分，或有幾家擠在同一個名稱裡；`no_exhibit` 沒有附；`no_subsidiaries` 寫明沒有子公司；`names_omitted` 寫明省略名稱；`no_names` 附件認不出名單（多半是整頁沒有換行的文字）；`no_document`、`download_failed` 沒讀到 | `items[].status` |
| `subsidiary_count` / `without_place` | INTEGER | 列數、其中認不出註冊地的列數 | `items[].count/without_place` |
| `partial_list` | BOOLEAN | 附件寫明只列重要子公司或省略部分公司 | `items[].partial_list` |

---

## sec_subsidiary

- **上游 SQL**：[raw_sec_subsidiary](#raw_sec_subsidiary)
- **HTTP API endpoint**：無（純 JSON 攤平）
- Exhibit 21 的每家公司一列，主鍵 `(cik, accession_number, subsidiary_number)`。2026-12-27 共 297,860 列，96.8% 認得出註冊地；台灣 2,572 列、104 家申報公司。
- 台灣據點用 `country = 'Taiwan'` 篩。**查不到時先看 [`sec_subsidiary_exhibit`](#sec_subsidiary_exhibit)**，沒有列不代表沒有。
- **限制**：
  - 依規定可以只列重要子公司；註冊地也不等於營運地點。
  - 註冊地照原文。有申報人把中國寫成 Republic of China，會被歸為台灣，要對照 `place_text` 與名稱。Avnet 2020 年的附件本身把公司和國家排錯，照原樣保留。
  - 有些附件只寫名稱（27 家公司的 94 份），`country` 是 NULL，名稱裡有 Taiwan 也篩不到。單獨成行的地名分不出屬於哪家公司時也留 NULL。
  - 斷行或地址偶爾被當成公司名稱。抽樣準確度見 PR 說明。
- **PIT**：取 `available_date <= T`。名單是會計年度結束時的狀態，兩次年報之間的變動看不到。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `cik` / `accession_number` / `form` / `filing_date` / `report_date` / `available_at` / `available_date` / `obtained_date` | — | 同 [sec_filing](#sec_filing) | `items[]` |
| `subsidiary_number` | INTEGER | 在名單裡的順序 | `items[].items[].number` |
| `subsidiary_name` | TEXT | 公司名稱，照原文 | `items[].items[].name` |
| `country` | TEXT | 國家或地區；認不出是 NULL。只寫 Georgia 時分不出是州還是國家，也是 NULL | `items[].items[].country` |
| `place` / `place_text` | TEXT | 註冊地（美國為州名）與原文 | `items[].items[].place/place_text` |
| `document` | TEXT | 附件檔名；2001 年以前包在整份申報裡，是 NULL | `items[].items[].document` |

---

## finnhub_news_update_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `sec_update_list`）
- **HTTP API endpoint**：[`/api/us-news/finnhub/updates`](../../app/main.py)（`app/finnhub_news_source.py`；只讀 API 主機上已下載的資料，不打 Finnhub）
- **使用限制**：[條款](https://finnhub.io/terms-of-service)（2026-12-26 查閱）限個人使用；未經書面同意不得把資料或衍生結果提供給他人；訂閱結束時必須刪除全部資料。
- **設計理念（rule 11）**：母體是「公司 × 新聞月份 × 取得日」。第一次取得日帶整個月，之後每列只有新增或被改寫的新聞。一列一個月，是因為大型股一個月可能有上千則。
- **公司範圍**：[`app/finnhub_companies.csv`](../../app/finnhub_companies.csv)，48 家建議名單（人工挑選，偏重 AI 與半導體：47 家出自 [`app/sec_companies.csv`](../../app/sec_companies.csv) 的 217 家，另加中華電信 ADR `CHT`），`keywords` 是判斷新聞有沒有提到該公司的規則。增減公司只改這個檔案，或用 `FINNHUB_COMPANIES_FILE` 指到自己的清單。只下載指令裡點名的公司。
- **不排程**（`pipeline.MANUAL_SEEDS`）。**上游只有約 1 年歷史（2026-12-26 實測 360 天），不定期更新的話，超過 1 年的缺口補不回來。** 補資料的順序：
  1. `python tools/finnhub_update.py` 看缺多少天；`download TSM NVDA …`（或 `--all`）下載。中斷後重跑會接著做。最近 2 天的新聞還會陸續收錄，下次下載會自動重讀。
  2. **當天的下載全部完成後**才補這張 seed；已入庫的（公司、月份、取得日）不會重讀，太早補會少資料，Q141 的 C1 查得到缺日。清單有 1 小時 http 快取，下載前查過就先用 `http_cache_evict` 清掉。
  3. 補 seed：每次 12 列。2026-12-27 實測 91 列、24,330 則，每批最慢 1.5 秒。
  - 太早補的修復：刪掉那幾列 seed，**再**清掉 `http_cache` 裡同一家公司的 `/api/us-news/finnhub/updates/…`，然後重補。
- **成本**（2026-12-27 實測，48 家、2026-01-02～2026-12-26）：3,663 次請求、76 分鐘、337,826 列（公司 × 新聞，不重複的新聞 193,275 則）；SQLite 177 MB，資料庫增加 392 MB。平均每列：SQLite 約 520 B、資料表約 0.8 kB、http 快取約 0.3 kB。每家一年 13–353 次請求，一半的公司不超過 31 次。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `symbol` | TEXT | 美股代號 | `updates[].symbol` |
| `news_month` | DATE | 新聞月份第一天（Finnhub 時鐘） | `updates[].news_month` |
| `obtained_date` | DATE | 本系統取得日（台北時間） | `updates[].obtained_date` |

---

## raw_finnhub_news

- **上游 SQL**：[finnhub_news_update_list](#finnhub_news_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/us-news/finnhub/updates/{symbol}?news_month={news_month}&obtained_date={obtained_date}`（只讀本機資料）
- NULL 代表 API 失敗；沒有新聞時 `items` 是空陣列，`days` 仍列出查過的日子。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `symbol` / `news_month` / `obtained_date` | TEXT / DATE / DATE | 同 seed | `finnhub_news_update_list` |
| `finnhub_news` | JSONB | endpoint 回傳整包 JSON（`items[]`、`days[]`） | `custom.http_get_content(url)` |

---

## finnhub_news

- **上游 SQL**：[raw_finnhub_news](#raw_finnhub_news)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(symbol, article_id, obtained_date)`。同一則新聞掛在多家公司時 `article_id` 相同（12 家抽查占 14.5%），跨公司計數用 `DISTINCT article_id`。
- **PIT**：取 `available_date <= T`；決策在盤中時用 `available_at <= 決策時間`。要「T 當時的最新版本」就再取每則 `available_at` 最大的一列。
- **不要用 `finnhub_datetime`**：上游說是發布時間（UNIX 時間），但各媒體的時鐘不同。2026-12-26～27 和原文比對：

  | 媒體 | 上游時間 | 處理（`clock_basis`） | 證據 |
  | --- | --- | --- | --- |
  | Yahoo（含轉載） | UTC | 不改（`utc`） | 兩次抽樣約 115 則，多數同一分鐘；第二次 60 則中 42 則相同、13 則較晚、5 則比原文頁面早 |
  | CNBC | 紐約當地時間當成 UTC，早 4 或 5 小時 | 換回 UTC（`us_eastern`） | 冬夏共 41/41；修正後另抽 10/10 相同 |
  | Benzinga | 全年 UTC−4，早 4 小時 | +4 小時（`utc_minus_4`） | 冬夏共 10/10 |
  | ChartMill | UTC | 不改（`utc`） | 3/3 相同，另 1 則差 27 分鐘 |
  | Fintel | UTC | 不改（`utc`） | 原文無法讀取，由新聞編號順序推估 |
  | SeekingAlpha | 紐約當地時間當成 UTC | 換回 UTC（`us_eastern_estimated`） | 原文 403，由編號順序推估（冬 5.6、夏 4.9 小時） |
  | 其他 | 不明 | +5 小時，寧可晚（`unverified`） | 無 |

- **殘餘誤差**：Yahoo 轉載的少數新聞仍比原文頁面早幾分鐘到數小時（原文改過時間或轉載頁另計時間，無法分辨）。對時間敏感的研究，用次一交易日。Finnhub 自己收錄又比發布晚，由編號順序估計中位數約 1 小時、95% 在 21 小時內；即時使用時當下未必查得到。
- **`is_backfilled = true`**：發布後超過 3 天才取得，看不到取得日以前被刪除或改寫的版本。
- **相關性看 `mention`**：12 家抽查，公司名稱出現在標題的占 25–80%，標題或摘要占 25–86%，因公司而異（只有 1 則的公司不計）。`none` 多半是同產業或大盤新聞。
- 沒有情緒分數。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `symbol` | TEXT | 查詢的公司 | `raw_finnhub_news.symbol` |
| `article_id` | BIGINT | Finnhub 新聞編號 | `items[].article_id` |
| `change_type` | TEXT | `first` 第一次看到；`revised` 內容或時間被改過 | `items[].change_type` |
| `headline` / `summary` / `url` | TEXT | 標題、摘要（可能為 NULL）、連結 | `items[].headline/summary/url` |
| `medium` | TEXT | 媒體 | `items[].medium` |
| `mention` | TEXT | 公司名稱出現的位置：`headline`、`summary`、`none` | `items[].mention` |
| `finnhub_datetime` | TIMESTAMP | 上游原值，照 UTC 換成台北時間；**不可當可得時間** | `items[].finnhub_datetime` |
| `published_at` / `clock_basis` | TIMESTAMP / TEXT | 修正後的發布時間（台北）、修正依據 | `items[].published_at/clock_basis` |
| `available_at` / `available_date` | TIMESTAMP / DATE | 台灣可得的時間與日期 | `items[].available_at/available_date` |
| `available_basis` | TEXT | `published` 發布時間；`obtained` 改寫的版本，從取得時間起算 | `items[].available_basis` |
| `is_backfilled` | BOOLEAN | 是否事後補抓 | `items[].is_backfilled` |
| `news_day` | DATE | Finnhub 時鐘的日期，只供對照下載狀況 | `items[].news_day` |
| `obtained_date` | DATE | 本系統取得日 | `raw_finnhub_news.obtained_date` |

---

## finnhub_news_day

- **上游 SQL**：[raw_finnhub_news](#raw_finnhub_news)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(symbol, news_day, obtained_date)`；同一天取 `obtained_date` 最大的一列。
- **用途**：判斷「沒有新聞」能不能相信。沒有列＝沒下載；`is_capped`＝超過上游上限；`is_settled = false`＝下載太早。
- **上限**：上游一次最多給 250 則，只留最新的，沒有任何提示，也不能分頁或用時間切。下載時把期間一路縮到單日；單日仍超過的就標 `is_capped`，`complete_from` 以前的拿不到。2026-12-01～25 的 NVDA 有 10 天如此。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `symbol` / `news_day` | TEXT / DATE | 公司、Finnhub 時鐘的日期；台灣的一天跨兩個 `news_day` | `days[].news_day` |
| `article_count` | INTEGER | 上游回傳的則數 | `days[].article_count` |
| `is_capped` / `complete_from` | BOOLEAN / TIMESTAMP | 是否被截斷、從哪個時間起完整（台北） | `days[].is_capped/complete_from` |
| `is_settled` | BOOLEAN | 該日結束滿 2 天後才下載 | `days[].is_settled` |
| `not_returned_count` | INTEGER | 以前看過、這次上游沒再給的則數（原來的列保留） | `days[].not_returned_count` |
| `obtained_date` | DATE | 本系統取得日 | `raw_finnhub_news.obtained_date` |

---

## us_stock_update_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `sec_update_list`）
- **HTTP API endpoint**：[`/api/us-stock/updates`](../../app/main.py)（`app/us_price_source.py`；只讀 API 主機上已下載的資料，不打 Yahoo）
- **使用限制**：Yahoo 的 [robots.txt](https://query1.finance.yahoo.com/robots.txt) 是 `Disallow: /`，禁止自動擷取。repo 擁有者已知悉（2026-12-27）：只為自己的研究、只存本機、不排程、CI 不抓、遇到限流或封鎖就停。**不得對外提供資料、不得公開這個服務，repo、PR、log 都不可有股價。**
- **設計理念（rule 11 / 15）**：母體是「代號 × 取得新內容的日子」。第一次取得日帶全部歷史，之後每列只有新的交易日與更正。
- **範圍**：[`app/sec_companies.csv`](../../app/sec_companies.csv) 的 217 家，加 14 檔 ETF（`us_price_source.ETFS`：SPY、QQQ、11 檔產業 SPDR、SMH）。
- **不排程**（`pipeline.MANUAL_SEEDS`）。更新順序：
  1. `python tools/sec_update.py download`。估值只算到 SEC 下載日的前一天，因為之後可能還有沒抓到的財報。v0.0.27 以前下載的沒有流通股數，一定要重新下載。接著 `python tools/sec_update.py covers` 讀分股別列出股數的封面：第一次 895 頁、約 3 分鐘，之後只讀新申報；漏做的話這些公司的市值會退回平均股數。
  2. `python tools/us_price_update.py download`：一次一個代號、間隔 1 秒，約 7 分鐘，接著下載聯準會 H.10 匯率（1 次請求）並自動算估值。被拒絕就全部停止，由人確認後才執行 `clear-block`。
  3. 看輸出：未分類的事件、股數變動超過 30% 的公司。要補的寫進 [`app/us_price_events.csv`](../../app/us_price_events.csv)，再執行 `valuation`。
  4. 當天全部完成後才補這張 seed，每次 5 列（`filters: {}`）。已入庫的（代號、取得日）不會重讀，太早補會少資料；清單有 1 小時 http 快取，下載前查過就先用 `http_cache_evict` 清掉。
- **成本**（2026-12-28 實測，231 個代號、全部歷史）：231 次請求；股價 1,650,854 列、估值 768,004 列；本機 SQLite 約 350 MB。補 seed 約 2.5 分鐘（每次 5 列，最慢 9 秒），資料庫增加約 390 MB，另加 http 快取約 100 MB。Docker 偶爾連不上主機而逾時，該批會整批回復，重跑即可。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `symbol` | TEXT | 美股代號 | `updates[].symbol` |
| `obtained_date` | DATE | 本系統取得日（台北時間） | `updates[].obtained_date` |

---

## raw_us_stock_price

- **上游 SQL**：[us_stock_update_list](#us_stock_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/us-stock/updates/{symbol}/prices?obtained_date={obtained_date}`（只讀本機資料）
- NULL 代表 API 失敗；沒有新的交易日時 `items` 是空陣列。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `symbol` / `obtained_date` | TEXT / DATE | 同 seed | `us_stock_update_list` |
| `us_stock_price` | JSONB | endpoint 回傳整包 JSON（`items[]`、`coverage[]`） | `custom.http_get_content(url)` |

---

## raw_us_stock_valuation

- **上游 SQL**：[us_stock_update_list](#us_stock_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/us-stock/updates/{symbol}/valuation?obtained_date={obtained_date}`（只讀本機資料）
- NULL 代表 API 失敗；ETF 的 `items`、`bases` 是空陣列。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `symbol` / `obtained_date` | TEXT / DATE | 同 seed | `us_stock_update_list` |
| `us_stock_valuation` | JSONB | endpoint 回傳整包 JSON（`items[]`、`bases[]`） | `custom.http_get_content(url)` |

---

## us_stock_daily

- **上游 SQL**：[raw_us_stock_price](#raw_us_stock_price)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(symbol, trade_date, obtained_date)`。
- **三種價格，不可混用**：

  | 價格 | 算法 | 用途 |
  | --- | --- | --- |
  | 實際成交價 | `close`（以及 `open`、`high`、`low`） | 當天唯一看得到的價格；算市值、比較價位 |
  | 分割調整價 | `close × split_factor` | 跨日比較漲跌 |
  | 含息還原價 | `close × total_return_factor` | 含息報酬 |

- **還原價會隨未來事件改變**：一般網站的還原價以「今天」為基準，每次分割或配息都改寫全部歷史，**不可當成當時看得到的價格**。這裡存的兩個因子從第一個交易日的 1 開始累乘，只含當天以前的事件，歷史列不會改變。以 T 日為基準的還原價 = `close × 因子 ÷ T 日的因子`。兩個因子的絕對值沒有意義，只能相除。
- **PIT**：取 `available_date <= T`，每個 `(symbol, trade_date)` 再取 `obtained_date` 最大的一列。美股收盤是台灣隔天凌晨，所以 `available_date` 是交易日的隔天。上游後來更正的列另存一版（`revised`），從取得日起算。
- **上游的問題與處理**（2026-12-27 實測 231 個代號）：
  - `auto_adjust=False` 的 `Close` 不是實際成交價，已除以之後所有的「分割」；成交量與股利也是。這裡乘回去。
  - 分拆（例：IBM 2021 年）也列為分割，但股數沒有變。`event_kind`、`share_ratio` 分得開，分類在 [`app/us_price_events.csv`](../../app/us_price_events.csv)。
  - 有 6 次調整沒有列在事件裡（ASML 2012、VSH 2010、ASX 2010–2012 與 2018 年換股成日月光投控），有 1 次列了但沒有調整（MOD 2026）。都用「美股自 2001-04 起以整數美分報價」檢查出來並修正；檢查結果在 `price_check`。
  - 分拆以前的股利有最多約 0.5% 的進位誤差。
  - **有些分拆被記成現金股利**（HPQ 2000、JCI 2007 與 2016、ROK 1997／1999／2001、GLW 1997、MGA 2003、MOD 2005、QCOM 1998、EMR 1990）。`event_kind` 改標 `spin_off`，`dividend` 是分給股東的股票價值，不是現金。含息還原價會計入，**分割調整價不會**：用它算報酬會出現假的大跌。
  - **有些分拆完全沒有列**（AME 1997、ROK 1996、APTV 2026；GME 2025 分派認股權證）。日期已用公司的 SEC 申報查證，價值查不到可靠數字，所以標 `return_status = 'value_missing'`，不估。
  - 3 次早年的分割沒有列也沒有調整（ADI 1985、LOW 1983、LECO 1995）。已補上；LECO 有 10-K 佐證，另外兩次只有公開的分割紀錄可查。
  - 4 次股利看來有誤、沒有正確金額（HPQ 1972-10-04、SWK 1988-08-05：遠高於平常而股價沒跌；ASX 2013-07-30 和四天前的同一筆重複、2018-04-18 換股當天的現金在申報裡找不到），標 `dividend_doubtful`，不計入還原因子。
  - **另有 13 次多列的股利**，次數或金額和公司的 SEC 申報（QQQ 是年報）不符，同樣標 `dividend_doubtful`、不計入：AME、AVT、MSI 2001-09-10，CMCSA 1993-12-20，GNTX 2005-09-30，HD 2001-11-28，JCI 2000-09-11，PVH 1996-11-18 與 2003-02-18，QQQ 2010-06-25，RL 2013-06-27，SWK 1996-10-25，VZ 2000-07-06。被標的那天其實沒有除息，當天的價格報酬仍然正確。
    PVH 1996 與 RL 2013 確定只配一次，但申報不足以分辨兩個日期哪一個才對。
  - **PII 1990-12 的股利被列在 1991-02-25**：申報是 1990、1991 年各四次，上游是三次與五次，1990-12-11 開盤也跌了一次股利的幅度。總次數正確，所以沒有修改；跨這兩個日期之間的報酬會差約 4%。
  - **6 筆股利的金額有誤，已改成正確金額**（`event_kind = 'corrected_dividend'`）：ETN 1993-05-04 與 2020-05-13、JCI 2001-06-13、CMCSA 1994-02-28 依 SEC 申報；VZ 1985-06-24 依公司官網的股利紀錄；WMT 1981-10-05 依公司年報（年度合計，四次相同）。
  - **2 次漏列的股利已補上**，標示相同：VZ 1993-10-04 與 1997-07-11，依公司官網的股利紀錄。
  - **2026-12-29 用 SEC 的每股股利比對 2009 年以後的年度合計，並掃描每檔的配息節奏**，再更正以下各筆（依 10-K、10-Q、8-K、6-K、公司新聞稿或 Nasdaq 的除息公告）：
    - T 2022-04-11 分拆以前的 151 次配息：上游只把分拆比率套在股價，沒有套在股利，還原時多乘了 1.324。現在由程式判斷（還原後不是整齊金額、不還原才是）。
    - 金額有誤：AVGO 2018-03-21 與 2018-06-19、MGA 2012-08-29、LOW 1998-07-15、HOG 1994-05-18。
    - 漏列已補：ALV 2025-11-21、APTV 2018-08-07 與 2018-11-06、ETN 2018-08-02 與 2018-11-01、JCI 2025-09-22 與 2025-12-22、MGA 2025-11-14、QQQ 2020-09-21、TEL 2025-11-21、TTC 2002-06-14、LOGI 2013-09-12（上游記成一年後，2014-09-12 那筆標 `dividend_doubtful`）。
    - BELFA 2000-07-12 是 B 股才有的股利，標 `dividend_doubtful`。
  - **確定漏列但找不到除息日，沒有補**：LECO 1998-06、1998-09、1998-12、1999-03（各 0.10～0.12），KMT 2001-11（0.17）。含息報酬在那幾天會略低。
  - 2009 年以前只掃描過節奏，沒有逐年比對金額；1994 年以前沒有電子申報，仍可能有漏列。
  - LOW 1986-07-14 是前後各次的 8 倍，但找不到當年的申報或年報，標 `dividend_doubtful`，不計入。
  - **連續 20 天以上零成交、只有一個價格**的區間是上游的填充值，不收錄：HUBB 1972-06-05～1994-10-28（價格約差 10 倍）、CMTL 1985-09-03～1988-01-19、DAN 2008-01-03～2008-01-31。見 `us_stock_coverage.excluded_ranges`。
  - DORM 2008-10-09 單日大跌又回升**不是錯誤**：公司 10-K 寫的第四季最低價就是當天的價格。
  - 未列出的小型分拆（價值約 10% 以下）若公司 10-K 沒有提到，或發生在 1993 年以前，仍可能漏掉。`python tools/us_price_update.py review` 每次更新後列出可疑的日子。
  - HUBB 2021-05-05 的開盤價低於最低價，照原樣保留。
- **已下市的公司**上游會移除歷史（例：IRDM 只剩 1 天）；只有本機先前已下載的會留著。現行名單本身有存活者偏差。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `symbol` / `trade_date` | TEXT / DATE | 代號、交易日（美東） | `items[].symbol/trade_date` |
| `open` / `high` / `low` / `close` | NUMERIC | 當天實際成交價（美元） | `items[].open/high/low/close` |
| `volume` | BIGINT | 成交股數（當天的股數） | `items[].volume` |
| `dividend` | NUMERIC | 除息日的每股分派（當天的股數基準）；`event_kind = 'spin_off'` 時是股票的價值 | `items[].dividend` |
| `split_ratio` | NUMERIC | 除權日的價格調整比率，10 是一拆十 | `items[].split_ratio` |
| `event_kind` | TEXT | `share_split`、`stock_dividend`、`spin_off`、`recapitalization`、`different_security`、`special_dividend`、`doubtful_dividend`、`corrected_dividend`、`unclassified` | `items[].event_kind` |
| `share_ratio` | NUMERIC | 一股變成幾股；單純分拆是 1；NULL 是無法用一個比率表示 | `items[].share_ratio` |
| `split_factor` / `total_return_factor` | DOUBLE PRECISION | 見上 | `items[].split_factor/total_return_factor` |
| `return_status` | TEXT | 當天報酬能不能用：`ok`、`value_missing`、`dividend_doubtful`、`unclassified`。期間含有不是 `ok` 的日子，報酬不可用 | `items[].return_status` |
| `price_check` | TEXT | `cents` 還原後是整數美分；`not_testable` 2001-04 以前或天數太少；`failed` 價格水準不可用 | `items[].price_check` |
| `change_type` | TEXT | `first`、`revised` | `items[].change_type` |
| `available_date` / `available_basis` | DATE / TEXT | 台灣可得日與依據（`us_close`、`obtained`） | `items[].available_date/available_basis` |
| `obtained_date` | DATE | 本系統取得日 | `raw_us_stock_price.obtained_date` |

---

## us_stock_coverage

- **上游 SQL**：[raw_us_stock_price](#raw_us_stock_price)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(symbol, obtained_date)`；取 `obtained_date` 最大的一列看現況。
- **用途**：哪些代號歷史不完整。從來沒有下載成功的代號不在這裡，看 `GET /api/us-stock/updates` 的 `not_downloaded`。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `symbol` / `name` / `instrument_type` / `exchange` | TEXT | 代號、名稱、`EQUITY` 或 `ETF`、交易所 | `coverage[].symbol/name/instrument_type/exchange` |
| `first_date` / `last_date` / `day_count` | DATE / DATE / INTEGER | 範圍與交易日數 | `coverage[].first_date/last_date/day_count` |
| `price_check_failed_days` | INTEGER | 無法還原實際成交價的天數 | `coverage[].price_check_failed_days` |
| `status` | TEXT | `ok`；`short_history` 不到 60 天，多半已下市 | `coverage[].status` |
| `incomplete_days` / `unclassified_events` | JSONB | 上游缺價格的日子、還沒分類的事件 | `coverage[].incomplete_days/unclassified_events` |
| `excluded_ranges` | JSONB | 沒有成交、只有填充值而不收錄的區間 | `coverage[].excluded_ranges` |
| `obtained_date` | DATE | 本系統取得日 | `raw_us_stock_price.obtained_date` |

---

## us_stock_valuation_daily

- **上游 SQL**：[raw_us_stock_valuation](#raw_us_stock_valuation)
- **HTTP API endpoint**：無（純 JSON 攤平；計算在 [`app/us_valuation.py`](../../app/us_valuation.py)）
- 主鍵 `(symbol, trade_date, obtained_date)`。ETF 沒有列。
- **算法**：
  - `market_cap` = 當天實際收盤價 × `shares`。
  - `shares` = 最近一期申報的**流通股數**，乘上申報日之後的 `share_ratio`。申報日以前的分割已經反映在申報數字裡。分拆不改變股數。
  - `pb` = 市值 ÷ 歸屬母公司權益；`ps_ttm` = 市值 ÷ 近四季營收。
  - `pe_ttm` = 股價 ÷ 近四季稀釋 EPS，以股價 × 稀釋平均股數 ÷ 歸屬母公司淨利計算，不必把分割前後的單季 EPS 相加。**它不等於市值 ÷ 淨利**，因為稀釋股數含選擇權與可轉債。
- **股數來源**（`shares_source`），依序採用：
  - `cover`：申報封面的流通股數，計算日通常在申報前幾天。封面分股別列出的公司（META、NKE、GOOGL 等），SEC 彙整資料沒有股數，改讀封面頁並加總各股別（`tools/sec_update.py covers`）。封面只寫三位以內有效數字（例：「2.5 billion」）時，改用資產負債表的。
  - `balance_sheet`：資產負債表的期末流通股數。
  - `basic_average`：前兩者沒有或不可信，用最近一期的基本加權平均股數。2026-12-24 有 2 家：LULU、MBLY 的封面漏掉可交換股或 B 股。
  - `diluted_average`：連基本平均也沒有才用，含選擇權與可轉債，所以偏高。全部歷史只有 T 在 2011 年的 48 天。
- **流通股數怎麼檢查**：和同一份申報的基本平均股數相比，0.85～4 倍才採用；封面與資產負債表一致時放寬到 0.7 倍（大量買回）；掛牌或合併後的第一份申報放寬到 50 倍。另外不得低於稀釋股數的 0.55 倍。沒有基本平均股數就和稀釋平均比；完全沒有平均股數時，封面和資產負債表要相差 5% 以內。分股別加總的數字另有上限：不得超過平均股數或資產負債表的 1.4 倍（封面可能也列出子公司的單位，例：AVGO 2016～2018）；兩者都沒有時（BELFA），和最近三次加總的中位數相差要在 0.7～1.4 倍。用來擋掉只含一種股別或填錯單位的數字。
- **多種股別**（例：GOOGL、META）：全部股別都用這個代號的股價計算，沒有分別計價。
- **留空**：算不出來是 NULL，原因在 `*_status`，不要當成 0：

  | 狀態 | 意思 |
  | --- | --- |
  | `loss` | 近四季淨利為零或負，不計本益比 |
  | `negative_equity` | 淨值為零或負，不計股價淨值比 |
  | `no_revenue` | 近四季營收為零或負 |
  | `foreign_filer` | 申報 20-F、40-F、6-K，但換股比率還沒有查證（不在 `app/us_depositary_ratios.csv`） |
  | `missing_exchange_rate` | 財報幣別沒有匯率，或最近的匯率超過 21 天；只影響倍數，不影響市值 |
  | `not_usd` | 財報不是美元 |
  | `stale` | 最新財報的期末已超過 200 天；只有年報的外國公司是 500 天 |
  | `missing_net_income` | 湊不出連續四季的歸屬母公司淨利 |
  | `missing_revenue` | 湊不出連續四季的營收 |
  | `missing_equity` | 沒有同一期末的歸屬母公司權益 |
  | `missing_shares` | 沒有近期的流通股數或稀釋股數 |
  | `share_count_conflict` | 申報的股數和淨利除以 EPS 差 25% 以上，或和其他期差 50 倍以上（單位填錯，或只含一種股別） |
  | `share_count_changed` | 掛牌、大型合併或重整之後，還沒有那之後的股數（本益比：還沒有整段期間都在那之後的平均股數） |
  | `restated_basis` | 公司重編了去年同期（差 10% 以上）而其餘季度還沒重編，或兩種加總方式差 5% 以上（重編，或申報的標記有錯），不能相加 |
  | `different_security` | 這一天之前的股價屬於另一種證券 |
  | `price_unverified` | 無法確認當天實際成交價 |
- **PIT**：財報只用 `available_date <= trade_date` 的版本，之後的重編不會回頭改寫。美國盤後公布的財報從下一個交易日起使用。取用規則同 [us_stock_daily](#us_stock_daily)。
- **外國公司**（最新申報是 20-F、40-F、6-K 的 19 家，例：TSM、ASML；CLS、NXPI 後來改交 10-K）沒有完整的季報，`report_frequency = 'annual'`：
  - **全部用最近一份年報**，財報最舊可能超過一年，和近四季的倍數不能直接比較。季報不使用。ARM 每季以美元申報，照一般公司計算。
  - **股數是上市單位數**：普通股數除以申報當天的換股比率（TSM、UMC 5；ASX 5，2018-04-18 起 2；DQ 5→25→5；JKS、SIMO 4；HIMX 2；其餘 1）。比率與出處在 [`app/us_depositary_ratios.csv`](../../app/us_depositary_ratios.csv)，都查過公司的 20-F；之後變更比率要在這裡加一列。
  - **幣別**：淨利、營收、權益保留財報原幣（`us_stock_valuation_basis.currency`）。市值乘 `fx_rate`（聯準會 H.10，一美元的當地幣別）再除。H.10 每週一公布上週的匯率，只用當天已公布的，所以匯率是 5～21 天前的。財報自己附的美元換算用年底匯率，不使用。市值本身不需要匯率。
  - **年報的平均股數有兩種錯**，已更正：和封面相比少或多填 1,000 倍的（CAMT、NVMI、GFS、SSYS，含期末股數）；沒有稀釋平均股數的年度，用同一份年報的淨利 ÷ 稀釋 EPS，虧損年度用基本平均。
  - **分割後幾天才申報、股數仍是分割前的年報**有 2 份（TSEM 2012-08-10、MGA 2015-03-27）：`outstanding_filing_date`、`diluted_filing_date` 改記期末日，讓分割照常換算。
  - **上游沒有數字的年報**（TSM、UMC 2026 年申報的 20-F）改讀 SEC 網站的報表頁（`tools/sec_update.py covers`，`app/sec_statement_pages.py`）。只供估值使用，`sec_financial` 仍然沒有。
  - **仍留空**：NBIS 2025-04-30 以前沒有重整後的股數；JKS 部分年度的 EPS 扣掉可轉債影響，和淨利對不起來，沒有本益比；MGA 2018-03～2019-03 沒有股價營收比；SSYS 2022-02～05 沒有股價淨值比。
- **限制**：只申報權益總額的公司，扣掉同日少數股權後使用；只有可贖回少數股權時不扣，因為它本來就不在權益內。少數股權存在但金額沒有申報時，P/B 留空。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `symbol` / `trade_date` | TEXT / DATE | 代號、交易日（美東） | `items[].symbol/trade_date` |
| `basis_date` | DATE | 使用的財報依據，對應 `us_stock_valuation_basis` | `items[].basis_date` |
| `report_frequency` | TEXT | `quarterly` 近四季；`annual` 最近一份年報（外國公司） | `items[].report_frequency` |
| `fx_date` / `fx_rate` | DATE / NUMERIC | 匯率日期、一美元等於多少財報幣別；財報是美元時 NULL | `items[].fx_date/fx_rate` |
| `shares` / `market_cap` | NUMERIC | 換算到當天分割基準的股數（ADR 是單位數）、市值（美元） | `items[].shares/market_cap` |
| `shares_source` | TEXT | 股數來源：`cover`、`balance_sheet`、`basic_average`、`diluted_average` | `items[].shares_source` |
| `pe_ttm` / `pb` / `ps_ttm` | NUMERIC | 本益比、股價淨值比、股價營收比 | `items[].pe_ttm/pb/ps_ttm` |
| `market_cap_status` / `pe_status` / `pb_status` / `ps_status` | TEXT | `ok` 或留空的原因 | `items[].*_status` |
| `change_type` | TEXT | `first`、`revised`（事後補到財報或更正） | `items[].change_type` |
| `available_date` / `available_basis` | DATE / TEXT | 同 `us_stock_daily` | `items[].available_date/available_basis` |
| `obtained_date` | DATE | 計算日 | `raw_us_stock_valuation.obtained_date` |

---

## us_stock_valuation_basis

- **上游 SQL**：[raw_us_stock_valuation](#raw_us_stock_valuation)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(symbol, basis_date, obtained_date)`。財報數字每次改變就多一列，從 `basis_date` 起使用。
- **近四季的算法**（`net_income_method`、`revenue_method`）：`annual` 年報；`quarters` 連續四季相加；`year_to_date` 去年全年 ＋ 今年累計 － 去年同期累計。後兩種都算得出來但差 5% 以上時留空（`restated_basis`）：不是重編了一半，就是申報的標記有錯。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `symbol` / `basis_date` | TEXT / DATE | 代號、開始使用的日子（申報的台北可得日） | `bases[].symbol/basis_date` |
| `report_frequency` / `currency` | TEXT | `annual` 時以下都是最近一份年報的數字；淨利、營收、權益的幣別 | `bases[].report_frequency/currency` |
| `shares_per_unit` | NUMERIC | 一個上市單位等於幾股普通股；兩種股數已經除過 | `bases[].shares_per_unit` |
| `period_end` | DATE | 近四季的期末日 | `bases[].period_end` |
| `net_income_ttm` / `net_income_method` / `net_income_basis` | NUMERIC / TEXT / TEXT | 近四季歸屬母公司淨利、算法；`eps_x_shares` 是用同一份申報的稀釋 EPS × 稀釋股數 | `bases[].net_income_*` |
| `revenue_ttm` / `revenue_method` | NUMERIC / TEXT | 近四季營收、算法 | `bases[].revenue_*` |
| `equity` / `equity_date` / `equity_basis` | NUMERIC / DATE / TEXT | 歸屬母公司權益與日期；`from_total` 是權益總額扣掉同日少數股權 | `bases[].equity*` |
| `outstanding_shares` / `outstanding_date` / `outstanding_source` / `outstanding_filing_date` | NUMERIC / DATE / TEXT / DATE | 市值用的股數（還沒換算分割）、計算日（`basic_average` 是平均期間的第一天）、來源、申報日；沒有可信的數字時是 NULL | `bases[].outstanding_*` |
| `outstanding_to_basic` | NUMERIC | 流通股數 ÷ 同期基本平均股數（沒有就用稀釋的），檢查用；都沒有申報時是 NULL | `bases[].outstanding_to_basic` |
| `diluted_shares` / `diluted_period_start` / `diluted_period_end` / `diluted_filing_date` | NUMERIC / DATE | 本益比用的稀釋平均股數（還沒換算分割）、平均期間、申報日 | `bases[].diluted_*` |
| `newest_accession` / `newest_form` | TEXT | 當時最新一份申報 | `bases[].newest_accession/newest_form` |
| `net_income_status` / `revenue_status` / `equity_status` / `diluted_shares_status` | TEXT | 各數字的狀態 | `bases[].*_status` |
| `change_type` / `available_date` / `obtained_date` | TEXT / DATE / DATE | 版本、台灣可得日、計算日 | `bases[].change_type/available_date` |

---

## us_history_update_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `us_stock_update_list`）
- **HTTP API endpoint**：[`/api/us-history/updates`](../../app/main.py)（`app/us_history_source.py`；只讀 API 主機上已建立的資料，不打上游）
- **用途**：沒有存活者偏差的美股研究。`us_stock_daily` 只有現在還在的 231 個代號，這裡包含已下市的公司。兩者來源不同，互不覆蓋。
- **來源與授權**：
  - 日線、分割、股利：DoltHub [`post-no-preference/stocks`](https://www.dolthub.com/repositories/post-no-preference/stocks)，**CC BY-SA 4.0**（要標明出處，衍生資料用相同方式分享）。日線取自 Hugging Face 上的副本 [`siddharthmb/stocks-ohlcv`](https://huggingface.co/datasets/siddharthmb/stocks-ohlcv)，那一頁沒有寫授權，所以檔案只存本機，repo 不放任何一列。
  - 成分股：GitHub [`fja05680/sp500`](https://github.com/fja05680/sp500)，MIT。
- **範圍**：2018 年以後曾是 S&P 500 成分股的公司，加 `us_stock_daily` 的代號，共 781 家；2018-01-02 到 2026-01-28（副本的最後一天）。要擴大到全市場，改 `us_history_source.in_scope` 與 `scope` 即可，檔案已經是全市場。
- **不排程**（`pipeline.MANUAL_SEEDS`）。更新順序：
  1. `python tools/us_history_update.py download`：版本固定在 `app/us_history_files.py`。日線 1.21 GB 一次；分割、股利、代號約 25 分鐘的小查詢。被拒絕就全部停止。
  2. `python tools/us_history_update.py build`：約 30 秒，不連線。看輸出的「reason unknown」與「no price confirms」，查證後補進 `app/us_history_endings.csv`、`us_history_events.csv`、`us_history_renames.csv` 再執行一次。
  3. 當天全部完成後才補 `sp500_update_list`（1 列）與本表，每次 20 列（`filters: {}`）。
  - **規則改變後要整批重載**（例如股利修正）。seed 只新增不更新，少一步就會留下舊值而且不報錯：
    1. 先備份資料庫與本機檔案，再把 `history.sqlite3` 移走，重新 `build`。不移走的話，修正後的版本從取得日才算可得，更早的決策日仍會看到舊股利。
    2. 更新 `us_history_daily`、`us_history_security` 的定義。
    3. 用 `crawl_delete_rows` 刪掉 `us_history_update_list` 與 `sp500_update_list` 的全部舊列。單次上限 500 列，781 家要分批；不可直接 `DELETE`，會留下孤兒列。
    4. 清單 `/api/us-history/updates` 的快取保留一小時，`http_cache_evict` 清不掉它（樣式要有 4 位以上數字）。距離上次讀取清單超過一小時再做下一步。和舊列同一天重建時，其他網址也相同，先用樣式 `%/api/us-history/%<舊列的取得日>%` 清掉。
    5. 再用 `crawl_insert_filtered` 補回兩張 seed。
    6. 核對：每個 `security_id` 只有一個 `obtained_date`、有股利的列 `dividend_basis` 都不是空白、列數和重建的輸出相同。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `security_id` | TEXT | 證券：第一次收錄時的第一個代號加第一個交易日，例 `FB-20180102`；之後補進更早的資料也不變 | `updates[].security_id` |
| `obtained_date` | DATE | 本系統取得日（台北時間） | `updates[].obtained_date` |

---

## raw_us_history_price

- **上游 SQL**：[us_history_update_list](#us_history_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/us-history/updates/{security_id}/prices?obtained_date={obtained_date}`（只讀本機資料）

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `security_id` / `obtained_date` | TEXT / DATE | 同 seed | `us_history_update_list` |
| `us_history_price` | JSONB | endpoint 回傳整包 JSON（`items[]`、`coverage[]`） | `custom.http_get_content(url)` |

---

## us_history_daily

- **上游 SQL**：[raw_us_history_price](#raw_us_history_price)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(security_id, trade_date, obtained_date)`；取每個 `(security_id, trade_date)` 中 `obtained_date` 最大的一列。
- **移除的價格**：來源後來拿掉的日子會多一列 `change_type = 'removed'`，價格與因子都是 NULL；舊版本保留，給更早的決策日使用。先取最新版本，再排除它，順序不可相反。
- **代號不是公司**：用 `security_id` 串接歷史。FB 改名 META 後 `security_id` 不變；COHR、IR、CZR 換給另一家公司後不同。改名清單在 [`app/us_history_renames.csv`](../../app/us_history_renames.csv)。
- **報酬**：兩天的 `close × total_return_factor` 相除。因子定義同 `us_stock_daily`，從第一天的 1 開始，只含當天以前的事件。
- **不可直接用的列**：
  - `price_check = 'bad_range'`：開盤或收盤超出最高最低價，或最低價不到開收盤的一半（MRK 2021-06-11、WOLF 2025-09-29、VZ 2026-01-08）、最高價超過兩倍。最高最低價不可用。
  - `price_check = 'stale_close'`：2018-11-01、2018-11-06、2018-12-27、2019-02-14 上游把前一天的收盤價當成當天的，最高最低價是對的。
  - `return_status`：`value_missing` 分拆的價值不明，跌幅不是真的虧損；`dividend_gap` 固定配息的公司這天前後應該有一筆股利但上游沒有，沒有補值；`unclassified` 換成另一種股份，前後不可比較。
  - `days_since_previous > 1`：中間缺資料，這天的報酬是好幾天的。整個市場缺 8 天：2019-08-23、2019-09-17、2021-05-03、2021-05-14、2021-07-07、2021-07-08、2023-06-30、2024-03-25。
- **股利修正**：上游約 2% 的股利有漏、重複、日期或金額錯。`dividend` 是採用的值，因子也用它；`dividend_listed` 是上游原值；`dividend_basis` 說明依據：

  | `dividend_basis` | 意思 |
  | --- | --- |
  | `listed` | 只有上游一個來源，**沒有核對過** |
  | `confirmed` | 和 `us_stock_daily` 同一天、差不到 1%，或只差在對方四捨五入到小數第三位；保留上游金額 |
  | `second_source` | 上游漏列、金額或日期不同，改用 `us_stock_daily` |
  | `split_basis` | 上游用了分割另一邊的股數基準，已換回當天的基準 |
  | `duplicate` | 12 天內同金額列了兩次，這天不算，留後一天。重複的那筆在休市日、併到同一天時，只留採用的那筆 |
  | `not_paid` | `us_stock_daily` 這天沒有股利，不算 |

  - **核對範圍**：228 家有 `us_stock_daily` 可比（`us_history_security.dividends_checked_after`／`_until`）。其餘公司，包括多數已下市的，只能修正檔案自己看得出來的錯（`duplicate`、`split_basis`）。
  - 本機沒有 `us_stock_daily` 的資料時也能建立，但這 228 家不會被核對。先執行 `tools/us_price_update.py download`，再執行 `tools/us_history_update.py build`。
- **還可能漏的股利**（`return_status = 'dividend_gap'`，只標沒有核對過的公司）：
  - 一年配四次、兩次或一次的公司，中間少了一到三季就標。用 228 家核對：漏掉的 72 筆抓到 66 筆，另有 15 筆是誤報（2020 年暫停配息又恢復的公司）。
  - **標記的位置不精確**：日期是推算的。**回測不可只排除標記當天**，要排除前後各 10 個交易日，或整段持有期間。
  - 停更久的不標：查了 10 家，9 家是真的停發。只有 CBOE 是上游漏了 2021～2024 年，另外登記在 `LONG_GAPS`。
  - 漏在最後一次、第一次，或之後減發的，標不出來。
- **獨立驗證**：每年的股利合計和 SEC 申報的每股股利比對 494 家、2,918 個年度，修正後 50 個年度由錯變對，沒有一個由對變錯。
- **破產**：停牌後的損失不在價格裡（SIVB 停在 2023-03-09）。回測要自己決定歸零的方式。
- **分割**：上游的日期常是基準日或公告日，這裡放在價格實際反映的那天；價格沒有反映的不採用（`us_history_security.rejected_splits`）。
- **成交量**：和 `us_stock_daily` 常差幾個百分點，不可混用。
- **PIT**：`available_date` = 交易日的隔天（台北）；更正與移除的版本從取得日起算。`dividend_gap` 是事後才看得出來的標記，不可當訊號。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `security_id` / `trade_date` / `symbol` | TEXT / DATE / TEXT | 證券、交易日（美東）、當天的代號 | `items[].security_id/trade_date/symbol` |
| `open` / `high` / `low` / `close` | NUMERIC | 當天實際成交價，美元；最低價上游是 0 時留空 | `items[].open/high/low/close` |
| `volume` | BIGINT | 成交股數 | `items[].volume` |
| `dividend` | NUMERIC | 除息日的每股股利，當天的股數基準，修正後 | `items[].dividend` |
| `dividend_listed` / `dividend_basis` | NUMERIC / TEXT | 上游原值、採用值的依據（見上表） | `items[].dividend_listed/dividend_basis` |
| `split_ratio` / `event_kind` | NUMERIC / TEXT | 分割比率；`share_split`、`spin_off`、`different_security` | `items[].split_ratio/event_kind` |
| `split_factor` / `total_return_factor` | DOUBLE PRECISION | 累乘因子 | `items[].split_factor/total_return_factor` |
| `return_status` / `price_check` | TEXT | 報酬、價格能不能用 | `items[].return_status/price_check` |
| `days_since_previous` | INTEGER | 距離前一筆價格幾個交易日 | `items[].days_since_previous` |
| `change_type` / `available_date` / `available_basis` | TEXT / DATE / TEXT | 版本與可得日 | `items[].change_type/available_date/available_basis` |
| `obtained_date` | DATE | 本系統取得日 | `raw_us_history_price.obtained_date` |

---

## us_history_security

- **上游 SQL**：[raw_us_history_price](#raw_us_history_price)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(security_id, obtained_date)`；取 `obtained_date` 最大的一列。
- **用途**：分辨「下市或被併購」和「資料缺漏」。`end_status = 'ended_unknown'` 代表原因不明。
- **`last_trade_date`** 只在有公司或交易所公告時才有值（[`app/us_history_endings.csv`](../../app/us_history_endings.csv)）。晚於 `last_date` 代表上游缺最後幾天（LLL）；早於代表最後幾筆不是交易所的成交（CHK、SBNY）。
- **PIT**：整列都是取得日才知道的事，回測的決策不可使用。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `security_id` / `name` / `symbols` | TEXT / TEXT / JSONB | 證券、公司名稱、用過的代號 | `coverage[].security_id/name/symbols` |
| `sp500_member` | BOOLEAN | 是否曾是成分股 | `coverage[].sp500_member` |
| `first_date` / `last_date` / `day_count` | DATE / DATE / INTEGER | 價格範圍與天數 | `coverage[].first_date/last_date/day_count` |
| `end_status` | TEXT | `trading`、`acquired`、`bankruptcy`、`symbol_changed`、`ended_unknown`、`removed`（重新建立後不再有這個證券） | `coverage[].end_status` |
| `last_trade_date` / `end_index_date` / `end_source` | DATE / DATE / TEXT | 查證過的最後交易日、移出 S&P 500 的日子、來源網址 | `coverage[].last_trade_date/end_index_date/end_source` |
| `missing_days` / `stale_close_days` | JSONB / INTEGER | 中間缺少的交易日、收盤價是前一天的天數 | `coverage[].missing_days/stale_close_days` |
| `dividends_checked_after` / `dividends_checked_until` | DATE | 股利和 `us_stock_daily` 核對過的期間（不含起日）；空白代表沒有核對 | `coverage[].dividends_checked_after/dividends_checked_until` |
| `dividend_gap_days` / `rejected_splits` | JSONB | 推估漏了股利的日子、沒有採用的分割 | `coverage[].dividend_gap_days/rejected_splits` |
| `obtained_date` | DATE | 本系統取得日 | `raw_us_history_price.obtained_date` |

---

## sp500_update_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同上）
- **HTTP API endpoint**：[`/api/us-history/updates`](../../app/main.py) 的 `sp500_updates`
- 每一列是一份 1996 年起的完整清單。不排程，更新方式見 [us_history_update_list](#us_history_update_list)。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `obtained_date` | DATE | 本系統取得日（台北時間） | `sp500_updates[].obtained_date` |

---

## raw_sp500

- **上游 SQL**：[sp500_update_list](#sp500_update_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/us-history/sp500/updates/{obtained_date}`（只讀本機資料）

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `obtained_date` | DATE | 同 seed | `sp500_update_list` |
| `sp500` | JSONB | endpoint 回傳整包 JSON（`membership[]`、`changes[]`） | `custom.http_get_content(url)` |

---

## sp500_membership

- **上游 SQL**：[raw_sp500](#raw_sp500)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(symbol, start_date, obtained_date)`；只用 `obtained_date` 最大的那一批。
- **某日 D 的成分股與股價**：

```sql
SELECT m.symbol, m.company, p.close, p.return_status, p.price_check
FROM pop.sp500_membership m
LEFT JOIN LATERAL (
  SELECT d.close, d.return_status, d.price_check FROM pop.us_history_daily d
  WHERE d.security_id = m.security_id AND d.trade_date = DATE '2022-06-08' AND d.available_date <= DATE '2022-06-09'
  ORDER BY d.obtained_date DESC LIMIT 1) p ON TRUE
WHERE m.start_date <= DATE '2022-06-08' AND (m.end_date IS NULL OR m.end_date > DATE '2022-06-08')
  AND m.obtained_date = (SELECT MAX(obtained_date) FROM pop.sp500_membership);
```

- `available_date <= DATE '2022-06-09'` 是決策日（台北），最早是交易日的隔天。同一天的價格可能有更正或移除的版本，所以一定要用它限制，並只取 `obtained_date` 最大的一列；直接 JOIN 會重複，也會讀到決策日還不知道的更正。
- **涵蓋**：每年第一個交易日當天有價格的成分股，2018 年 469／505（上游有些公司從 2018 年 4 月或 9 月才開始），2019 年 504／505（缺 CPRI），2020 年 504／505（缺 NBL），2021 到 2026 年全部都有。
- **中段缺口**：成分股公司連續缺 5 個交易日以上的有 11 段：CPRI 2019-01-02～01-31（21 天，改名後才補上）、LHX 2019-06-17～07-05（14 天）、SBNY 2023-03-13～03-27（停牌）、BF.B 與 BRK.B 2022-06-09～06-17（各 7 天）、FTI 2020-11-30～12-07（6 天），以及 WBD 2022-04、HST 2020-11、IBKR 2019-10、KDP 2020-09、PANW 2021-10（各 5 天）。更短的缺口更多，用 `days_since_previous > 1` 找。
- **PIT**：`available_date` = 生效日。公告通常早幾天，來源沒有全部列出。`end_date` 在那天以前還不知道；`security_id`、`price_days` 是事後整理。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `symbol` / `company` | TEXT | 清單上的代號、公司名稱 | `membership[].symbol/company` |
| `start_date` / `end_date` | DATE | 生效日；移除的生效日（當天已不是成分股），空白代表仍是 | `membership[].start_date/end_date` |
| `security_id` / `price_days` | TEXT / INTEGER | 對應的證券、這段期間有價格的天數 | `membership[].security_id/price_days` |
| `available_date` / `obtained_date` | DATE | 可得日、本系統取得日 | `membership[].available_date`、`raw_sp500.obtained_date` |

---

## sp500_change

- **上游 SQL**：[raw_sp500](#raw_sp500)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(change_date, action, symbol, obtained_date)`；只用 `obtained_date` 最大的那一批。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `change_date` / `action` | DATE / TEXT | 生效日；`add` 或 `remove` | `changes[].change_date/action` |
| `symbol` / `company` / `related_symbol` | TEXT | 代號、公司、同一次異動的另一檔 | `changes[].symbol/company/related_symbol` |
| `reason` / `note` / `source_url` | TEXT | 原因、說明、公告網址（較早的多半沒有） | `changes[].reason/note/source_url` |
| `available_date` / `obtained_date` | DATE | 等於 `change_date`；本系統取得日 | `changes[].available_date`、`raw_sp500.obtained_date` |

---

## sp500_company_version_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `sec_update_list`）
- **HTTP API endpoint**：[`/api/sec/index-companies`](../../app/main.py) 的 `version`
- 只有一列：[`app/sp500_ciks.csv`](../../app/sp500_ciks.csv) 目前的版本。對照表有合理的空值（仍在指數內的沒有迄日、財報不在 SEC 的沒有 `cik`），而 seed 的每一欄都是主鍵、不可為空，所以內容放在 [sp500_company](#sp500_company)。
- **不排程**（`pipeline.MANUAL_SEEDS`）。CSV 改過後：
  1. 用 `crawl_delete_rows` 刪掉舊版本。
  2. 重啟 API（程式只在啟動後讀一次 CSV）。
  3. 距離上次讀取清單 `/api/sec/index-companies` **超過一小時**再補。清單有 1 小時 http 快取，`http_cache_evict` 清不掉它（樣式要有 4 位以上數字）。太早補會存入舊版本，`sp500_company` 變成 0 列，而且不報錯。
  4. 確認這張表只有一列，且 `sp500_company` 有資料。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `version` | TEXT | 對照表的版本，內容改了就不同 | `version` |

---

## raw_sp500_company

- **上游 SQL**：[sp500_company_version_list](#sp500_company_version_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/sec/index-companies?version={version}`（只讀本機；不是目前的版本回 404，存成 NULL）

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `version` | TEXT | 同 seed | `sp500_company_version_list` |
| `sp500_company` | JSONB | endpoint 回傳整包 JSON（`items[]`） | `custom.http_get_content(url)` |

---

## sp500_company

- **上游 SQL**：[raw_sp500_company](#raw_sp500_company)
- **HTTP API endpoint**：無（純 JSON 攤平）；內容是 [`app/sp500_ciks.csv`](../../app/sp500_ciks.csv)
- **用途**：把 [sp500_membership](#sp500_membership) 的代號接到 [sec_financial](#sec_financial) 的 `cik`。代號會被別的公司再次使用（`IR` 在 2020-03-02 前後是兩家），一定要連日期一起對。
- 主鍵 `(symbol, cik, valid_from, version)`，平常只有一個版本。2027-01-02 共 703 列、653 個 CIK；同一代號同一天只對到一家。範圍是 2019-01-01 起的成分股。
- **改組**：換了控股公司就換 CIK（Disney 2019、BlackRock 2024、Exxon Mobil 2026 等 10 家）。改組前的列 `basis = 'predecessor'`，期末在 `valid_to` 以前的數字仍然有效，要一起取。之後的不可取：它可能以子公司的身分繼續申報，例如 Apache 到 2024 年，封面股數是 1,000 股。
- **不在 SEC 的**：First Republic 與 Signature Bank 沒有控股公司，財報交給 FDIC，`cik` 是 NULL。

某日 D 的成分股與當時已公開的最新總資產（換科目即可；流量科目另外限定 `period_type`）：

```sql
SELECT m.symbol, f.value, f.period_end, f.available_date
FROM pop.sp500_membership m
LEFT JOIN LATERAL (
    SELECT s.value, s.period_end, s.available_date
    FROM pop.sp500_company c
    JOIN pop.sec_financial s ON s.cik = c.cik
    WHERE c.symbol = m.symbol
      AND COALESCE(c.valid_from, DATE '1900-01-01') <= DATE '2024-06-03'
      AND (c.basis = 'predecessor' AND s.period_end <= c.valid_to
           OR c.basis <> 'predecessor' AND COALESCE(c.valid_to, DATE '9999-12-31') > DATE '2024-06-03')
      AND s.metric = 'total_assets' AND s.available_date <= DATE '2024-06-03' AND NOT s.scale_suspect
    ORDER BY s.period_end DESC, s.available_at DESC
    LIMIT 1
) f ON TRUE
WHERE m.start_date <= DATE '2024-06-03' AND (m.end_date IS NULL OR m.end_date > DATE '2024-06-03')
  AND m.obtained_date = (SELECT MAX(obtained_date) FROM pop.sp500_membership)
```

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `symbol` / `company` | TEXT | 成分股名單裡當時的代號與名稱 | `items[].symbol/company` |
| `cik` | INTEGER | SEC 公司代碼；NULL 是財報不在 SEC | `items[].cik` |
| `valid_from` / `valid_to` | DATE | 對應的起日與迄日（不含）；起日 NULL 是 2019 年以前，迄日 NULL 是至今 | `items[].valid_from/valid_to` |
| `basis` | TEXT | 怎麼確認：`ticker_and_name` SEC 現行代號與名稱、`name` 名稱或曾用名稱、`delisting_notice` Form 25 下市申報、`predecessor` 改組前、`not_at_sec` | `items[].basis` |
| `evidence` | TEXT | SEC 的公司名稱，或申報的表格與編號 | `items[].evidence` |
| `version` | TEXT | 對照表的版本 | `raw_sp500_company.version` |

---

## sec_financial_missing

- **上游 SQL**：[raw_sec_financial](#raw_sec_financial)
- **HTTP API endpoint**：無（純 JSON 攤平 `missing[]`）
- **用途**：選股常用的 7 個科目（營業利益、利息費用、權益、淨利、營業現金流、總資產、封面股數），哪幾份定期報告缺、為什麼缺、有沒有口徑相近的科目。查得到列就是「已確認沒有」，不是漏抓。
- 主鍵 `(cik, metric, first_filing_date, obtained_date)`；連續幾份原因相同的報告合成一列。每次更新重列全部，**只用該公司 `obtained_date` 最大的那一批**。
- 不含修正申報（`/A`）與公司第一份有數字的報告之前。
- **PIT**：事後整理，不可當訊號。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `cik` / `obtained_date` | INTEGER / DATE | 公司、取得日 | `raw_sec_financial` |
| `metric` | TEXT | 缺的科目 | `missing[].metric` |
| `reason` | TEXT | `no_numbers` 上游沒有這份報告的任何數字；`industry` 金融、保險、不動產業沒有營業利益；`other_metric` 改用 `alternative` 的科目申報；`not_tagged` 沒有申報；`not_downloaded` 本機檔案是舊版，沒有收這個科目或它的替代科目，要重新下載 | `missing[].reason` |
| `alternative` | TEXT | 同一份報告裡相近、但口徑不同的科目 | `missing[].alternative` |
| `first_filing_date` / `last_filing_date` | DATE | 第一份與最後一份的申報日 | `missing[].first_filing_date/last_filing_date` |
| `first_accession_number` / `last_accession_number` | TEXT | 申報編號 | `missing[].first_accession_number/last_accession_number` |
| `report_count` | INTEGER | 連續幾份 | `missing[].report_count` |

---

## us_listed_check_list

- **上游 SQL**：無（DAG 根節點 seed，rule 2 例外，同 `us_history_update_list`）
- **HTTP API endpoint**：[`/api/us-listed/checks`](../../app/main.py)（`app/us_listed_source.py`，SEC 的 `company_tickers_exchange.json`）。只讀本機已保存的快照，不打 SEC。
- **設計理念（rule 11）**：一次請求涵蓋全市場，所以母體是「讀到清單的日子」。內容沒變的日子也有一列，和漏掉的日子分得開。
- **邊界（rule 13）**：SEC 不保留舊版本，漏掉的日子不產生列，也不用後來的清單回填。
- **手動更新**：`python tools/us_listed_update.py download`（一次請求、約 0.5 MB、數秒，需要 `SEC_USER_AGENT`），再用 `crawl_insert_filtered` 補這張 seed（`filters: {}`）。同一個台北日重跑不會再送請求。先前存下的檔案用 `import 檔案 --obtained-at 時間` 匯入，必須由舊到新。
- **啟用每日下載**（預設沒有啟用；部署並經使用者同意後才做）：
  1. 把 [`tools/us_listed_daily.plist.example`](../../tools/us_listed_daily.plist.example) 複製成 `~/Library/LaunchAgents/local.twstock-api.us-listed.plist`，`REPO` 換成部署中的目錄，`HOME` 換成家目錄。
  2. `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.twstock-api.us-listed.plist`；停用是 `launchctl bootout gui/$(id -u)/local.twstock-api.us-listed`。
  3. 隔天用 `python tools/us_listed_update.py` 看有沒有新的一天；紀錄在 `~/Library/Logs/twstock_api_us_listed.log`。
  4. 每日下載只存檔，不寫資料庫。資料庫什麼時候補都可以，快照不會遺失。
- **失敗**：檔案不完整或代號驟降時不當成清單，原檔留在 `rejected/`（檔名是取得時間），當天稍後會再試。由人確認內容沒問題後，用 `import 檔案 --obtained-at 時間 --accept-drop` 由舊到新匯入，要在存下更晚的日子之前做；它會略過所有門檻，只拒絕空清單。SEC 拒絕（403、429）時全部停止，處理方式見 `app/sec_client.py`。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `obtained_date` | DATE | 本系統讀到清單的日期（台北時間） | `checks[].obtained_date` |

---

## raw_us_listed_check

- **上游 SQL**：[us_listed_check_list](#us_listed_check_list)
- **HTTP API endpoint**：`GET http://host.docker.internal:5002/api/us-listed/checks/{obtained_date}`（只讀本機資料）
- 第一天的回應是整份清單（約 2.7 MB），之後每天只有異動。

| 欄位 | 型別 | 中文描述 | 來源 |
| --- | --- | --- | --- |
| `obtained_date` | DATE | 同 seed | `us_listed_check_list` |
| `us_listed_check` | JSONB | endpoint 回傳整包 JSON（統計與 `changes[]`） | `custom.http_get_content(url)` |

---

## us_listed_check

- **上游 SQL**：[raw_us_listed_check](#raw_us_listed_check)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `obtained_date`。看清單新不新、有沒有漏掉的日子、缺多少欄位。
- **PIT**：`available_date` = 取得日。SEC 的檔案沒有產生時間。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `obtained_date` / `available_date` | DATE | 取得日、可用日（相同） | seed、`available_date` |
| `obtained_at` | TEXT | 取得時間（台北，ISO 8601） | `obtained_at` |
| `list_date` / `is_new_list` | DATE / BOOLEAN | 這份內容第一次出現的日期、是否和前一次不同 | `list_date`、`is_new_list` |
| `list_sha256` | TEXT | 排序後內容的 SHA-256 | `list_sha256` |
| `previous_date` / `missed_days` | DATE / INTEGER | 前一次讀到的日期、中間漏掉幾天（第一天是 0） | `previous_date`、`missed_days` |
| `ticker_count` / `company_count` | INTEGER | 代號數、公司（CIK）數 | `ticker_count`、`company_count` |
| `added_count` / `changed_count` / `removed_count` | INTEGER | 新增、改變（名稱、交易所或推論的種類）、消失的代號數 | 同名 |
| `missing_cik` / `missing_ticker` / `duplicate_rows` | INTEGER | 沒有收錄的列數與原因 | 同名 |
| `missing_name` / `missing_exchange` | INTEGER | 有收錄，但沒有名稱或交易所 | 同名 |
| `exchanges` | JSONB | 各交易所的代號數，`none` 是沒有填 | `exchanges` |

---

## us_listed_change

- **上游 SQL**：[raw_us_listed_check](#raw_us_listed_check)
- **HTTP API endpoint**：無（純 JSON 攤平）
- 主鍵 `(obtained_date, ticker, cik)`。只存異動：第一天每個代號一列（`first`），之後每個異動一列。
- **某日 D 的清單**：

```sql
SELECT ticker, cik, company_name, exchange, security_kind FROM (
  SELECT DISTINCT ON (ticker, cik) * FROM pop.us_listed_change
  WHERE available_date <= DATE '2027-01-05' ORDER BY ticker, cik, obtained_date DESC
) AS latest WHERE change_type <> 'removed';
```

- **串接**：代號會換公司用，請用 `cik` 加日期。股別用連字號（`BRK-B`），其他來源的 `BRK.B` 要先換寫法。
- **PIT**：`available_date` = 取得日。D 早於第一份快照時查不到列，不可改用後來的清單。
- **限制**：`removed` 只代表不在這份清單，不等於下市。`security_kind`、`related_ticker` 是推論；`security_kind` 空白是看不出來，不代表普通股。

| 欄位 | 型別 | 中文描述 | 來源 JSON 路徑 |
| --- | --- | --- | --- |
| `obtained_date` / `available_date` | DATE | 看到異動的日期（前面有漏掉的日子時，實際日期可能更早） | seed、`changes[].available_date` |
| `change_type` | TEXT | `first`、`added`、`changed`、`removed` | `changes[].change_type` |
| `ticker` / `cik` | TEXT / BIGINT | 代號、SEC 登記人編號 | `changes[].ticker/cik` |
| `company_name` / `exchange` | TEXT | 名稱、交易所（原始值；`removed` 是最後一次看到的值） | `changes[].company_name/exchange` |
| `security_kind` / `kind_basis` | TEXT | 由代號推論的種類與依據 | `changes[].security_kind/kind_basis` |
| `previous_company_name` / `previous_exchange` / `previous_security_kind` | TEXT | `changed` 之前的值。種類看同公司的其他代號推論，所以原始欄位沒變時也可能改變 | 同名 |
| `related_ticker` | TEXT | 推論為改代號時的另一個代號 | `changes[].related_ticker` |
