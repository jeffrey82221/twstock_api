"""Opt-in live end-to-end check: for every `db/poc/*.sql` view, verify
`SELECT * FROM poc.<view> LIMIT 1` actually succeeds and returns a real
(not entirely-NULL) row -- i.e. the full HTTP-backed data pipeline works
end to end, not just that the view's SQL is syntactically valid (that is
`tests/sql/test_sql_view_creation.py`'s job).

Run with::

    RUN_POC_VIEW_SELECT_TESTS=1 pytest -m poc_view_select tests/live_sql/test_sql_select_one_row.py -v

Unlike the other `db/poc/*.sql` test modules, this one needs things the
sanitized pgserver mock in `tests/conftest.py` does NOT provide:

1. **A working `http` Postgres extension.** `pgserver-extend` v0.0.3
   (a drop-in `pgserver` replacement) bundles the `pgsql-http` extension,
   so this module runs on its own throw-away pgserver database -- no
   Docker / `start-db.sh` needed. Only `pg_ivm` / `pg_cron` statements in
   `db/setting.sql` are skipped.

2. **`host.docker.internal` resolving to this machine.** Every
   `raw_*.sql` file hard-codes `http://host.docker.internal:5002/api/...`
   (matching the `db_start/docker-compose.yaml` production deployment,
   where Docker provides that DNS entry automatically). Outside Docker,
   add it once:

       sudo sh -c 'echo "127.0.0.1 host.docker.internal" >> /etc/hosts'

   If it doesn't resolve, the module is skipped rather than a test editing
   system files.

3. **`app/main.py` actually serving on port 5002** (development direction
   1 for this task -- 把 endpoint API 起在背景). `live_app_server` below
   starts `uvicorn app.main:app --host 0.0.0.0 --port 5002` as a
   background subprocess automatically if `GET /api/health` isn't already
   answering there, and stops the subprocess it started once the test
   session ends -- a server already running (started manually by a
   developer) is left alone.

4. **`RUN_MOPSOV_LIVE_TESTS=1` for the 12 views that read mopsov.twse.com.tw**
   (`Pipeline.on_demand_views`). That site disallows automated access, so
   without the switch `tests/conftest.py` leaves them out; CI never sets it.
   Their overrides, timeouts and prewarm URLs below only matter then.

Because this test walks the *entire* real dependency chain -- 61 views,
several of which fan out through TWSE/TPEx/MOPS/FinMind/yfinance -- it is
opt-in and excluded from the default `pytest -q` run, for the same reason
`tests/upstream/test_upstream_contracts.py` is: live upstream data is slow, rate
limited, and occasionally flaky, and ordinary contributors should not be
coupled to that when running the fast local suite.

## How each per-view "successful case" was picked (development direction
## 2 -- inspect before writing assertions)

For most views, the *natural* first row (`SELECT * FROM poc.<view> LIMIT
1`, no filter) succeeds well within a minute, because `Pipeline`'s DAG
build order + Postgres's own LIMIT push-down only need to evaluate as many
upstream rows as it takes to produce one output row -- confirmed by
actually building all 61 views against the live backend and timing every
one (see `DEFAULT_TIMEOUT_S` below for the observed ceiling).

Four views needed different treatment after inspecting *why* the naive
query was slow/timed out against the real backend:

- `product_revenue_filer_list`, `raw_product_revenue`, `product_revenue`:
  `product_revenue_filer_list.sql` uses `SELECT DISTINCT ... CROSS JOIN
  LATERAL jsonb_array_elements_text(...)`. `DISTINCT` forces Postgres to
  materialize the *entire* underlying result before it can deduplicate --
  a `LIMIT 1` cannot be pushed through a `DISTINCT`. The underlying result
  is `raw_product_revenue_filers`: one HTTP call per (year-month, market)
  for the last 5 years (~120 calls). Each call is fast on its own
  (~0.01-2s observed directly against the real MOPS-backed endpoint) but
  120 of them add up past a short timeout, and `raw_product_revenue` /
  `product_revenue` both sit downstream of that same `DISTINCT`.

  All three views *do* expose `ym` (year-month) as a plain pass-through
  column, though, and `EXPLAIN (VERBOSE, COSTS OFF)` against the live
  backend confirms Postgres pushes a `WHERE ym = '...'` predicate all the
  way down through the `DISTINCT`/`HashAggregate`/`Unique` node into the
  `months` CTE that drives the HTTP fan-out -- because restricting which
  months get deduplicated doesn't change the result of deduplication,
  Postgres doesn't need `DISTINCT`'s correctness guarantee to see all rows
  first. That collapses ~120 HTTP calls down to 2 (one per market) before
  any grouping happens. `_recent_ym()` computes a `ym` two months before
  today (Republic-of-China year+month, e.g. `'11507'`) at test-collection
  time instead of hard-coding one, since a fixed literal would eventually
  age out of the 5-year rolling window `months.sql`-shaped CTEs generate
  from `CURRENT_DATE`; two months back stays safely clear of MOPS's ~10
  day monthly filing lag. Measured against the live backend: 0.06s /
  1.79s / 1.66s respectively -- comfortably inside `DEFAULT_TIMEOUT_S`,
  so none of the three need a longer timeout at all.

- `sbl_history`: `CROSS JOIN LATERAL jsonb_array_elements(records)` drops
  any (company, month) row whose SBL (借券/還券) history is empty that
  month -- and that is most rows, since SBL lending activity concentrates
  in a handful of liquid large caps. The natural first row in DAG order
  belongs to whichever company is first in `company_basic_info_list`,
  which has no SBL activity, so Postgres keeps calling the upstream
  endpoint (itself ~20s per call against the real backend) for one
  company/month after another and blows past any reasonable timeout.
  Direct inspection confirmed stk_code `2330` (TSMC) has SBL history in
  essentially every month and responds in ~0.2-2s, so the test targets it
  with `WHERE stk_code = '2330'` instead of relying on the natural
  (unfiltered, unordered) first row, further limited to the last 3 months
  (`as_of` is a pass-through column, so the predicate reaches the seed).
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from functools import lru_cache
from typing import Iterator, Optional

import psycopg
import pytest

from tests import live_retry

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SETTING_SQL_PATH = os.path.join(REPO_ROOT, "db", "setting.sql")

APP_PORT = 5002
APP_HEALTH_URL = f"http://127.0.0.1:{APP_PORT}/api/health"

LIVE = os.getenv("RUN_POC_VIEW_SELECT_TESTS") == "1"
pytestmark = [
    pytest.mark.poc_view_select,
    pytest.mark.skipif(not LIVE, reason="set RUN_POC_VIEW_SELECT_TESTS=1"),
]

# Observed ceiling for a view needing exactly one real HTTP call to a slow
# upstream (e.g. `foreign_ownership` ~23.5s) plus network-variance margin.
# Applies uniformly to all 61 views -- once product_revenue_filer_list /
# raw_product_revenue / product_revenue are given a `WHERE ym = ...` that
# Postgres can push down through their `DISTINCT` (see module docstring),
# none of the 61 views need a longer timeout than this.
DEFAULT_TIMEOUT_S = 60

# product_revenue_filer_list -> raw_product_revenue -> product_revenue walks
# one MOPS call per filing company until a company with non-empty `items` is
# found (INNER JOIN LATERAL drops empty filings), which routinely exceeds 60s
# on a cold CI runner (observed: QueryCanceled at 60s for product_revenue).
_VIEW_TIMEOUT_OVERRIDES_S = {
    "raw_product_revenue": 300,
    "product_revenue": 300,
    "financial_analysis": 180,
}

# `app/main.py` loads the 47 value-chain pages (ic.tpex.org.tw) in the
# background after /api/health already answers; `/api/chain/*` returns 503
# until then, which silently turns `raw_chain_info` / `chain_info_list` into
# 0 rows. Wait for it before running any test.
ICCHAIN_READY_TIMEOUT_S = 180

# How long to wait for a freshly spawned `uvicorn app.main:app` to answer
# /api/health. Normally ~2s, but the very first start in a brand-new venv /
# CI runner was observed blocking in "Waiting for application startup" for
# >20s (cold first-time loading of freshly installed packages / native
# libraries), which used to fail all 61 tests at setup. Overridable via env.
APP_STARTUP_TIMEOUT_S = int(os.getenv("POC_APP_STARTUP_TIMEOUT_S", "120"))


def _recent_ym(months_ago: int = 2) -> str:
    """Republic-of-China `ym` string (e.g. `'11507'`) for `months_ago`
    months before today. Computed at test-collection time rather than
    hard-coded, so it always lands inside the 5-year rolling window
    `months.sql`-shaped CTEs generate from `CURRENT_DATE` (a fixed literal
    would eventually age out) and stays safely clear of MOPS's ~10 day
    monthly product-revenue filing lag.
    """
    from datetime import date

    today = date.today()
    year, month = today.year, today.month - months_ago
    while month <= 0:
        month += 12
        year -= 1
    return f"{year - 1911:03d}{month:02d}"


# product_revenue_filer_list / raw_product_revenue / product_revenue all sit
# downstream of a `SELECT DISTINCT` that forces Postgres to materialize
# ~120 HTTP calls (5 years x 12 months x 2 markets) before a LIMIT can
# apply -- but all three expose `ym` as a plain pass-through column, and
# `EXPLAIN` confirms Postgres pushes a `WHERE ym = ...` filter down through
# the `DISTINCT` into the underlying `months` CTE, cutting ~120 HTTP calls
# to 2. See module docstring for the measured timings (all well under
# DEFAULT_TIMEOUT_S, no elevated timeout needed).
#
# sbl_history's natural (unfiltered) first row can stall indefinitely on
# sparse SBL activity -- see module docstring. Target a company confirmed
# (by direct inspection) to reliably have SBL history instead of relying
# on row order.
#
# The `ym` views get several candidate months: `get_product_revenue_filers`
# swallows MOPS failures (rate limit / transient errors from CI IPs) and
# returns `[]`, which surfaces as 0 rows. Try successive months until one
# yields a row.
_YM_CANDIDATES = [f"ym = '{_recent_ym(n)}'" for n in (2, 3, 4)]
_VIEW_WHERE_OVERRIDES = {
    "product_revenue_filer_list": _YM_CANDIDATES,
    "raw_product_revenue": _YM_CANDIDATES,
    "product_revenue": _YM_CANDIDATES,
    # The natural first company can be delisted or missing from the upstream
    # basic-info endpoint; use a consistently listed company instead.
    "company_basic_info_list": ["stk_code = '2330'"],
    # Historical monthly samples can make the endpoint scan back through
    # years of unavailable dates; use recent samples for an actively traded stock.
    "foreign_ownership": [
        "stk_code = '2330' AND as_of >= CURRENT_DATE - INTERVAL '3 months'"
    ],
    # `as_of` is a plain pass-through of the seed's month_start_date, so this
    # pushes down and only ~3 months hit TWSE SBL. Without it the query walks
    # 2330 month by month from 2005, and when TWSE's WAF blocks the runner
    # (307 block page) every month comes back empty until the statement
    # timeout -- ~70 extra requests that only prolong the block (PR #80 CI).
    "sbl_history": [
        "stk_code = '2330' AND as_of >= CURRENT_DATE - INTERVAL '3 months'"
    ],
    # Natural first row is (first company, year 2012..) -> one slow MOPS
    # call; pin to a company that reliably has data.
    "financial_analysis": ["stk_code = '2330'"],
    # Same MOPS full-market fan-out. On a cold CI runner the natural first
    # company (observed: 1593, 上櫃) needs whole-market downloads that took
    # longer than Postgres's 45s http.timeout_msec (PR #79 CI). 2330 is 上市,
    # so only one market is fetched per period.
    "raw_financial_analysis": ["stk_code = '2330'"],
    "raw_mops_quarterly_financials": ["stk_code = '2330'"],
    "mops_quarterly_financials": ["stk_code = '2330'"],
    # /revenue/twse fans out to up to 26 MOPS t21sc03 full-market pages. The
    # natural first row (first company, 2010-01) is all cold pages, which ran
    # past the 45s http.timeout_msec on CI (PR #80). `as_of` is a plain
    # pass-through of month_start_date, so this pushes down to the seed.
    "raw_monthly_revenue_twse": [
        "stk_code = '2330' AND as_of >= CURRENT_DATE - INTERVAL '3 months'"
    ],
    # Same row (and so the same URL, already in http_cache) as
    # raw_monthly_revenue_twse; `as_of` is a pass-through here too.
    "monthly_revenue_twse": [
        "stk_code = '2330' AND as_of >= CURRENT_DATE - INTERVAL '3 months'"
    ],
    # The natural first row of these raw views is a legitimate 404 (observed:
    # 1593 is 上櫃, so TWSE BWIBBU_d has no valuation for it; no SBL events /
    # FinMind news in its first month). The 404 body becomes a NULL payload,
    # which `_null_payload_columns` rejects, so target a row that has data.
    # `as_of` is a pass-through column in all three, so this pushes down.
    "raw_sbl_history": [
        "stk_code = '2330' AND as_of >= CURRENT_DATE - INTERVAL '3 months'"
    ],
    "raw_finmind_news": [
        "stk_code = '2330' AND as_of >= CURRENT_DATE - INTERVAL '3 months'"
    ],
    "raw_company_valuation": [
        "stk_code = '2330' AND as_of >= CURRENT_DATE - INTERVAL '3 months'"
    ],
    # Natural first row (1593) walks months of 404s until one has news;
    # 2330 has news in its first month. stk_code is a pass-through column.
    "finmind_news": ["stk_code = '2330'"],
    # Daily news (I018): the natural first row is (first company, 2019-01-01), a legitimate 404 with no
    # news. Pin a past weekday on which 2330 has news (crawled 2026-12-01: 2026-11-26 had items);
    # `as_of` is a pass-through of news_date, so this pushes down to one FinMind call.
    "raw_finmind_news_daily": ["stk_code = '2330' AND as_of = DATE '2026-11-26'"],
    "finmind_news_daily": ["stk_code = '2330' AND as_of = DATE '2026-11-26'"],
    # MOPS 重大訊息: the natural first rows are 1990s days, many without any announcement, so the flattened view
    # would walk day by day. Pin the day the contract test and Q122 use; `as_of` / `spoke_date` are pass-throughs.
    "raw_market_material_info": ["spoke_date = DATE '2024-11-12'"],
    "material_info": ["as_of = DATE '2024-11-12'"],
}


def _recent_monthly_seed(day: int, months_ago: int = 3):
    """First date on day-of-month `day` that is >= CURRENT_DATE - `months_ago`
    months, i.e. the first row `as_of >= CURRENT_DATE - INTERVAL '3 months'`
    selects from a seed of one date per month on that day (e.g.
    `financial_month_twse_list.sql`'s 10th-of-month `as_of_date`, I002)."""
    import calendar
    from datetime import date

    today = date.today()
    year, month = today.year, today.month - months_ago
    while month <= 0:
        month += 12
        year -= 1
    floor = date(year, month, min(today.day, calendar.monthrange(year, month)[1]))
    if floor.day <= day:
        return date(year, month, day)
    return date(year + (month == 12), month % 12 + 1, day)


# `financial_month_twse_list.sql` samples each month on this day (the TWSE
# monthly-revenue filing deadline, app/pit.py) -- point-in-time rule, I002.
_MONTHLY_REVENUE_SEED_DAY = 10


def _first_quarterly_as_of():
    """`as_of` of 2330's first `mops_quarterly_financials_quarter_list` row:
    the filing deadline of MOPS's earliest quarter (2013 Q1 -> 2013-05-15).
    Read from the app rather than hard-coded, so a change to the seed /
    point-in-time rule (I002 moved it from the quarter end 2013-03-31, which
    the endpoint now rejects with 400) cannot silently turn the prewarm
    into a no-op again (PR #81 CI)."""
    if REPO_ROOT not in sys.path:
        sys.path.insert(0, REPO_ROOT)
    from app.mops_quarterly_financials import QUARTERLY_MIN_DATE

    return QUARTERLY_MIN_DATE


# API URLs behind the views whose first call is slow on a cold runner:
# MOPS full-market downloads that run past the API's 25s
# UPSTREAM_TOTAL_BUDGET_S (the API answers 504 and finishes the download in
# the background). Sequentially those cost ~100s of the CI run.
# `live_prewarm` requests each URL in a background thread as soon as the API
# is up -- retrying until it answers 200 -- so the downloads overlap with the
# ~55 cheap views, and the test for each listed view waits for its URL first.
#
# The URLs are the first row each view's `_VIEW_WHERE_OVERRIDES` entry
# selects (2330: incorporated 1987, so the seeds' floors apply -- year 2012,
# quarter 2013 Q1 at its filing deadline, recent 10th-of-month). They are
# derived from the app / seed rules, not hard-coded: a URL that no longer
# matches its seed leaves the view cold, and the cold MOPS download then
# answers 504 inside the test's SELECT (PR #81 CI). A prewarm URL the API
# rejects outright (400/422) fails the views it serves -- see live_prewarm.
#
# Prewarm talks to the API directly, NOT through Postgres: a long SELECT
# keeps its job_control.http_cache upserts uncommitted until it ends, so
# every other session fetching the same URL (e.g. /api/company/2330/basic)
# would block on that row lock.
_PREWARM_URLS = {
    "/api/v1/fundamentals/financial-analysis?stock_id=2330&year=2012": (
        "raw_financial_analysis", "financial_analysis",
    ),
    f"/api/company/2330/quarterly-financials?as_of={_first_quarterly_as_of().isoformat()}": (
        "raw_mops_quarterly_financials", "mops_quarterly_financials",
    ),
    f"/api/company/2330/revenue/twse?as_of={_recent_monthly_seed(_MONTHLY_REVENUE_SEED_DAY).isoformat()}": (
        "raw_monthly_revenue_twse", "monthly_revenue_twse",
    ),
}
PREWARM_DEADLINE_S = 240
# path -> error, for prewarm URLs the API rejected as invalid (stale URL).
_PREWARM_REJECTED: dict = {}
_PREWARM_ATTEMPT_TIMEOUT_S = 60
_PREWARM_RETRY_SLEEP_S = 3

_JSONB_OID = 3802

_VIEW_REQUIRED_DATA_COLUMNS = {
    "foreign_ownership": (
        "stock_name",
        "issued_shares",
        "foreign_investment_shares",
        "foreign_investment_ratio_pct",
    ),
    # Its key columns come from the seed, so a failed API call still gives a row (NULL data columns).
    "taifex_derivatives_daily": ("tx_close", "tx_settlement_price", "tx_total_volume"),
    "taiwan_vix_estimate": ("vix_estimate", "near_strikes", "available_date"),
}


_API_LOG_PATH = None
_API_LOG_TAIL_LINES = 80


def _api_log_tail() -> str:
    """Tail of the uvicorn log of the API this module started (empty note if
    the server was started externally and its log is not captured)."""
    if not _API_LOG_PATH or not os.path.exists(_API_LOG_PATH):
        return "(API 為外部啟動，無法取得其 running log)"
    with open(_API_LOG_PATH, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()[-_API_LOG_TAIL_LINES:]
    return "\n".join(lines) or "(API log 為空)"


def _api_log_size() -> int:
    return os.path.getsize(_API_LOG_PATH) if _API_LOG_PATH and os.path.exists(_API_LOG_PATH) else 0


def _api_log_since(offset: int) -> str:
    if not _API_LOG_PATH or not os.path.exists(_API_LOG_PATH):
        return ""
    with open(_API_LOG_PATH, "rb") as f:
        f.seek(offset)
        return f.read().decode("utf-8", errors="replace")


_YAHOO_YEAR_VIEWS = {"financial_year_yfinance_list", "raw_yearly_financials_yfinance", "financial_yearly_yfinance"}


def yahoo_year_in_season(today: date) -> bool:
    """I085: Yahoo keeps about five quarters, so a full year can be asked for from its 03-31 deadline until 08-12. In
    the other months the seed is empty on purpose; the quarterly views check the same endpoint all year."""
    deadline = date(today.year if today >= date(today.year, 3, 31) else today.year - 1, 3, 31)
    return (today - deadline).days < 135


def _skip_if_taifex_blocked(view: str, log_offset: int) -> None:
    """Skip as NOT VERIFIED when TAIFEX's challenge page is the only reason this view has no data. The view only
    sees NULL, so the reason comes from what the API logged since `log_offset`; no log = no skip = the test fails."""
    from tests.ci_groups import live_sql_group
    from tests.upstream_block import skip_not_verified, taifex_block_in_api_log

    if live_sql_group(view) != "taifex":
        return
    blocked = taifex_block_in_api_log(_api_log_since(log_offset))
    if blocked:
        skip_not_verified(f"poc.{view}: {blocked}")


def _skip_if_factory_blocked(view: str, log_offset: int) -> None:
    """The same for the factory registry, whose block page leaves its views without a row."""
    from tests.ci_groups import live_sql_group
    from tests.upstream_block import factory_block_in_api_log, skip_not_verified

    if live_sql_group(view) == "factory":
        blocked = factory_block_in_api_log(_api_log_since(log_offset))
        if blocked:
            skip_not_verified(f"poc.{view}: {blocked}", "block")


def _prepare_sec(view: str) -> None:
    """The sec views read only what was downloaded: have the API download one company first (3 requests to the SEC), then
    read a few of its filings (tests/sec_live.py, 4 requests; the API reads the same folder). The annual report views need one filing (3 requests).
    Without SEC_USER_AGENT nothing can be checked."""
    from tests.ci_groups import live_sql_group
    from tests.upstream_block import skip_without_sec_contact

    if live_sql_group(view) not in ("sec", "sec-annual"):
        return
    skip_without_sec_contact()
    if live_sql_group(view) == "sec-annual":
        from tests.sec_live import read_one_annual_report

        return read_one_annual_report()
    url = f"http://127.0.0.1:{APP_PORT}/api/sec/companies/NVDA/filings?limit=1"
    with urllib.request.urlopen(url, timeout=60) as resp:
        assert json.load(resp)["count"] == 1
    from tests.sec_live import scan_one_company

    scan_one_company()


@lru_cache(maxsize=1)
def _load_us_trade() -> str:
    """Wait until the API has loaded the US trade years; returns what went wrong ("" = nothing). The endpoint answers
    200 with `source_errors` when only a part failed, which the views do not show."""
    deadline, problem = time.time() + 180, ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{APP_PORT}/api/us-trade/changes", timeout=60) as resp:
                body = json.load(resp)
            problem = "; ".join(body["source_errors"])
            if not problem and not body["years_to_load"]:
                return ""
        except urllib.error.HTTPError as exc:
            problem = f"HTTP {exc.code}: {exc.read()[:300]!r}"
        except (urllib.error.URLError, OSError) as exc:
            problem = type(exc).__name__
        if problem and "request budget" not in problem:
            return problem
        time.sleep(3)
    return problem or "still loading after 180 s"


def _timeout_hint(view: str, where_clause) -> str:
    where_arg = f", where={where_clause!r}" if where_clause else ""
    return (
        "\n\n[提示] SELECT 逾時 (statement_timeout)。請用 pipeline 的函式研究並改善 db/poc/"
        f"{view}.sql：\n"
        "  p = Pipeline(setup_db=False, in_memory_db=True); p.create_views()\n"
        f"  p.select_poc_view({view!r}, limit=5{where_arg})            # 取得實際結果\n"
        f"  p.explain_select_poc_view({view!r}, limit=1{where_arg})    # 讀 query plan，找出慢的原因\n"
        "  (加 analyze=True, timeout_seconds=N 可取得實際執行時間)\n"
        "常見原因：DISTINCT/聚合無法下推 LIMIT、大量 HTTP 呼叫 fan-out、缺少可下推的 WHERE 條件。"
    )


def _icchain_loaded() -> bool:
    try:
        with urllib.request.urlopen(APP_HEALTH_URL, timeout=3) as resp:
            return bool(json.load(resp).get("icchain", {}).get("loaded"))
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _wait_icchain_loaded() -> None:
    deadline = time.time() + ICCHAIN_READY_TIMEOUT_S
    while time.time() < deadline:
        if _icchain_loaded():
            return
        time.sleep(2)
    pytest.fail(
        f"app/main.py 的產業價值鏈資料在 {ICCHAIN_READY_TIMEOUT_S} 秒內未載入完成 "
        f"(GET {APP_HEALTH_URL} 的 icchain.loaded 仍為 false)",
        pytrace=False,
    )


def _app_server_alive() -> bool:
    try:
        with urllib.request.urlopen(APP_HEALTH_URL, timeout=3) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError):
        return False


@pytest.fixture(scope="module")
def live_comtrade(tmp_path_factory, request) -> Iterator[Optional[dict]]:
    """UN Comtrade views read a local store. Where there is none (CI), download a very small one for the API that
    `live_app_server` starts. Yields {"expected", "requests"}, {"problem": the skip or failure}, or None: use what
    this machine has. The problem is raised by the comtrade views only."""
    from tests import comtrade_live, upstream_block
    from tests.ci_groups import live_sql_group

    wanted = any(live_sql_group(item.callspec.params["sql_path"]) == "comtrade" for item in request.session.items
                 if "sql_path" in getattr(getattr(item, "callspec", None), "params", {}))
    if not wanted or upstream_block.has_comtrade_data() or _app_server_alive():
        yield None
        return
    folder = tmp_path_factory.mktemp("comtrade")
    with pytest.MonkeyPatch.context() as patch:
        try:
            used = comtrade_live.fetch_small(folder, patch, frozenset({comtrade_live.src.TAIWAN}), comtrade_live.MAX_REQUESTS["views"])
            result = {"expected": comtrade_live.expected_counts(folder), "requests": used}
        except (pytest.skip.Exception, pytest.fail.Exception) as exc:
            result = {"problem": exc}
        patch.setenv("COMTRADE_DIR", str(folder))
        yield result


@pytest.fixture(scope="module")
def live_finnhub(tmp_path_factory, request) -> Iterator[Optional[dict]]:
    """Like `live_comtrade`, for the finnhub views: one week of one company (1 request) for the API that
    `live_app_server` starts. Yields {"expected"}, {"problem"}, or None when no finnhub view was asked for."""
    from tests import finnhub_live
    from tests.ci_groups import live_sql_group

    if not any(live_sql_group(item.callspec.params["sql_path"]) == "finnhub" for item in request.session.items
               if "sql_path" in getattr(getattr(item, "callspec", None), "params", {})):
        yield None
        return
    folder = tmp_path_factory.mktemp("finnhub")
    with pytest.MonkeyPatch.context() as patch:
        try:
            if _app_server_alive():
                pytest.skip(f"{finnhub_live.NOT_VERIFIED}: port {APP_PORT} already has an API with its own store, nothing was checked")
            result = {"expected": finnhub_live.fetch_small(folder, patch)}
        except (pytest.skip.Exception, pytest.fail.Exception) as exc:
            result = {"problem": exc}
        patch.setenv("FINNHUB_NEWS_DIR", str(folder))
        yield result


@pytest.fixture(scope="module")
def live_us_stock(tmp_path_factory, request) -> Iterator[Optional[dict]]:
    """Yahoo may not be read by CI, so the us_stock views read an invented store (tests/us_stock_data.py) through the real API.
    Yields the rows every view must have, or None: use what this machine has."""
    from app import us_price_source
    from tests.ci_groups import live_sql_group
    from tests.us_stock_data import fill_store

    if _app_server_alive() or not any(live_sql_group(item.callspec.params["sql_path"]) == "us-stock" for item in request.session.items
                                      if "sql_path" in getattr(getattr(item, "callspec", None), "params", {})):
        yield None
        return
    folder = tmp_path_factory.mktemp("us_stock")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(us_price_source, "STORE_DIR", folder)
        patch.setenv("US_PRICE_DIR", str(folder))
        yield fill_store(patch)


@pytest.fixture(scope="module")
def live_us_history(tmp_path_factory, request) -> Iterator[Optional[dict]]:
    """CI does not download the files of the US price history: the views read an invented store (tests/us_history_data.py) through the
    real API. Yields the rows every view must have, or None: use what this machine has."""
    from app import us_history_files
    from tests.ci_groups import live_sql_group
    from tests.us_history_data import fill_store

    if _app_server_alive() or not any(live_sql_group(item.callspec.params["sql_path"]) == "us-history" for item in request.session.items
                                      if "sql_path" in getattr(getattr(item, "callspec", None), "params", {})):
        yield None
        return
    folder = tmp_path_factory.mktemp("us_history")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(us_history_files, "STORE_DIR", folder)
        patch.setenv("US_HISTORY_DIR", str(folder))
        yield fill_store()


@pytest.fixture(scope="module")
def live_us_listed(tmp_path_factory, request) -> Iterator[Optional[dict]]:
    """The views read an invented store (tests/us_listed_data.py) through the real API: what arrives from the SEC is checked by
    tests/upstream (test_sec_ticker_list_contract). None: a port that already has an API."""
    from app import us_listed_source
    from tests.ci_groups import live_sql_group
    from tests.us_listed_data import fill_store

    if _app_server_alive() or not any(live_sql_group(item.callspec.params["sql_path"]) == "us-listed" for item in request.session.items
                                      if "sql_path" in getattr(getattr(item, "callspec", None), "params", {})):
        yield None
        return
    folder = tmp_path_factory.mktemp("us_listed")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(us_listed_source, "STORE_DIR", folder)
        patch.setenv("US_LISTED_DIR", str(folder))
        yield fill_store(patch)


@pytest.fixture(scope="module")
def live_app_server(tmp_path_factory, live_comtrade, live_finnhub, live_us_stock, live_us_history, live_us_listed) -> Iterator[None]:
    """Ensure `app/main.py` is serving on port 5002. Reuses an already-
    running server (started manually, or by another test session) as-is;
    otherwise starts `uvicorn app.main:app --host 0.0.0.0 --port 5002` as a
    background subprocess for this module's duration and stops it
    afterwards."""
    if _app_server_alive():
        _wait_icchain_loaded()
        yield
        return

    from app import sec_client, sec_edgar_source

    global _API_LOG_PATH
    _API_LOG_PATH = str(tmp_path_factory.mktemp("api") / "uvicorn.log")
    log_file = open(_API_LOG_PATH, "wb")
    # PYTHONUNBUFFERED: make sure every log line reaches the file even if the
    # process is killed. PYTHONFAULTHANDLER: on SIGABRT (sent below when
    # startup times out) dump every thread's stack into the log, so a hang
    # shows exactly where it was stuck instead of a bare timeout.
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONFAULTHANDLER": "1",
           # an empty folder, so that stored data cannot hide an upstream failure, and only the recent year(s)
           "US_TRADE_DIR": str(tmp_path_factory.mktemp("us_trade")),
           "US_TRADE_LOAD_FROM_YEAR": str((date.today() - timedelta(days=130)).year),
           # tests/sec_live.py downloads in this process, the API reads it there: one temporary store and request count
           "SEC_EDGAR_DIR": str(sec_edgar_source.STORE_DIR), "SEC_CACHE_DIR": str(sec_client.CACHE_DIR)}
    env.pop("COMTRADE_API_KEY", None)  # the API only reads the store
    env.pop("FINNHUB_API_KEY", None)  # same
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", str(APP_PORT)],
        cwd=REPO_ROOT,
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    try:
        started_at = time.time()
        deadline = started_at + APP_STARTUP_TIMEOUT_S
        ready = False
        while time.time() < deadline:
            if _app_server_alive():
                ready = True
                break
            if proc.poll() is not None:
                pytest.fail(
                    "app/main.py 背景啟動後立即結束，請先確認能以 `uvicorn app.main:app` 手動啟動\n"
                    f"--- API log (tail) ---\n{_api_log_tail()}",
                    pytrace=False,
                )
            time.sleep(0.5)
        if not ready:
            # Ask faulthandler for a stack dump, give it a moment, then stop.
            proc.send_signal(signal.SIGABRT)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            pytest.fail(
                f"app/main.py 在 {APP_STARTUP_TIMEOUT_S} 秒內未能於 port {APP_PORT} 回應 /api/health"
                "（可用環境變數 POC_APP_STARTUP_TIMEOUT_S 調整）\n"
                f"--- API log (tail，含 faulthandler stack dump) ---\n{_api_log_tail()}",
                pytrace=False,
            )
        startup_s = time.time() - started_at
        if startup_s > 10:
            print(f"[live_app_server] app/main.py took {startup_s:.1f}s to answer /api/health")
        _wait_icchain_loaded()
        yield
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        log_file.close()


@pytest.fixture(scope="module")
def live_pg_dsn():
    """Throw-away pgserver-extend database with `db/setting.sql` applied
    (the `http` extension is bundled; `pg_ivm`/`pg_cron` are skipped)."""
    import re
    import shutil
    import tempfile

    import pgserver

    pgdata = tempfile.mkdtemp(prefix="twstock_pgserver_live_")
    server = pgserver.get_server(pgdata)
    try:
        server.psql("CREATE DATABASE app_db;")
        dsn = server.get_uri(database="app_db")
        with open(SETTING_SQL_PATH, "r", encoding="utf-8") as f:
            setting_sql = f.read()
        for pattern in (
            r"CREATE EXTENSION IF NOT EXISTS\s+pg_ivm\s*;",
            r"CREATE EXTENSION IF NOT EXISTS\s+pg_cron\s*;",
            r"CREATE\s+or\s+REPLACE\s+VIEW\s+public\.(job_run_details|job)\b.*?"
            r"GRANT SELECT ON public\.\1 TO mcp_reader;",
        ):
            setting_sql = re.sub(pattern, "", setting_sql, flags=re.IGNORECASE | re.DOTALL)
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(setting_sql)
        yield dsn
    finally:
        server.cleanup()
        shutil.rmtree(pgdata, ignore_errors=True)


@pytest.fixture(scope="module")
def live_poc_schema(live_pg_dsn):
    """Build every `db/poc/*.sql` view, once per module, against the live
    (http-enabled) database with `app/main.py` actually serving -- mirrors
    `Pipeline.create_views()`, in DAG order."""

    import pipeline as pipeline_module

    p = pipeline_module.Pipeline(setup_db=False)
    p._db_tool._dsn = live_pg_dsn

    p._db_tool.execute_query("DROP SCHEMA IF EXISTS poc CASCADE;")
    p._db_tool.execute_query("CREATE SCHEMA poc;")
    create_sqls = p.view_create_sqls
    for sql_path in p.ordered_sql_paths:
        p._db_tool.execute_query(create_sqls[sql_path])
    return p


_DEP_WARM_TIMEOUT_S = 240


def _view_deps(view: str) -> set:
    """poc views this view's SQL reads directly (`{{ schema }}.<name>`)."""
    with open(os.path.join(REPO_ROOT, "db", "poc", f"{view}.sql"), "r", encoding="utf-8") as f:
        return set(re.findall(r"\{\{\s*schema\s*\}\}\.([a-z0-9_]+)", f.read()))


@pytest.fixture(scope="module")
def live_group_deps_warm(live_poc_schema, live_app_server, request) -> list:
    """When CI runs one group (`LIVE_SQL_GROUP`, tests/ci_groups.py), first query the
    views in *other* groups that the selected views read, in DAG order, so the API
    cache is as warm as it was when the whole suite ran in one job (where those views
    had run earlier). Best effort: a failure here is left to that view's own group.
    Returns [(view, "ok" | error)]."""
    _ = live_app_server
    if not os.environ.get("LIVE_SQL_GROUP"):
        return []
    selected = {
        item.callspec.params["sql_path"][: -len(".sql")]
        for item in request.session.items
        if getattr(item, "callspec", None) is not None and "sql_path" in item.callspec.params
    }
    needed, todo = set(), list(selected)
    while todo:
        for dep in _view_deps(todo.pop()):
            if dep not in needed:
                needed.add(dep)
                todo.append(dep)
    order = [p[: -len(".sql")] for p in live_poc_schema.ordered_sql_paths]
    warmed = []
    for view in [v for v in order if v in needed - selected]:
        where = (_VIEW_WHERE_OVERRIDES.get(view) or [None])[0]
        try:
            _select_one(live_poc_schema._db_tool._dsn, _select_sql(view, where), _DEP_WARM_TIMEOUT_S)
            warmed.append((view, "ok"))
        except Exception as exc:  # noqa: BLE001 - best effort
            warmed.append((view, f"{type(exc).__name__}: {str(exc)[:200]}"))
    print("dependency warm-up (other groups):", warmed)
    return warmed


def _select_sql(view: str, where_clause) -> str:
    sql = f"SELECT * FROM poc.{view}"
    if where_clause:
        sql += f" WHERE {where_clause}"
    return sql + " LIMIT 1;"


def _select_one(dsn: str, select_sql: str, timeout_s: int):
    """Run `select_sql`; return (columns, type_oids, row). Raises on DB error."""
    with psycopg.connect(dsn, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(f"SET statement_timeout = '{timeout_s}s';")
        cur.execute(select_sql)
        row = cur.fetchone()
        columns = [d.name for d in cur.description]
        type_oids = [d.type_code for d in cur.description]
    return columns, type_oids, row


def _calls_http(view: str) -> bool:
    with open(os.path.join(REPO_ROOT, "db", "poc", f"{view}.sql"), "r", encoding="utf-8") as f:
        return "http_get_content" in f.read()


def _null_payload_columns(view: str, columns, type_oids, row) -> list:
    """jsonb columns of an HTTP-backed (raw_*) view that came back NULL.

    `custom.http_get_content` returns NULL for any non-2xx response (e.g. the
    API's 504 when an upstream exceeds its budget). The row's key columns
    (stk_code, year, as_of ...) are still filled in, so "not every column is
    NULL" alone would pass on a failed call.
    """
    if row is None or not _calls_http(view):
        return []
    return [
        name for name, oid, value in zip(columns, type_oids, row)
        if oid == _JSONB_OID and value is None
    ]


@pytest.fixture(scope="module")
def live_prewarm(live_app_server, request) -> Iterator[dict]:
    """Request every `_PREWARM_URLS` URL in a background thread (see the
    comment there). Yields {view: threading.Event}; an event is set once its
    URL answered 200 (or a non-retryable 4xx), or `PREWARM_DEADLINE_S` ran
    out, and the test for that view waits on it. A 400/422 means the URL
    itself is stale (no longer a valid request for the seed it mirrors), so
    it is recorded in `_PREWARM_REJECTED` and the views it serves fail."""
    import threading

    _ = live_app_server
    deadline = time.time() + PREWARM_DEADLINE_S
    events: dict = {}

    def _warm(path: str, done) -> None:
        url = f"http://127.0.0.1:{APP_PORT}{path}"
        try:
            while time.time() < deadline:
                try:
                    with urllib.request.urlopen(url, timeout=_PREWARM_ATTEMPT_TIMEOUT_S):
                        return
                except urllib.error.HTTPError as exc:
                    if exc.code in (400, 422):
                        _PREWARM_REJECTED[path] = f"HTTP {exc.code}: {exc.read()[:300]!r}"
                    if exc.code < 500:
                        return
                except (urllib.error.URLError, OSError):
                    pass
                time.sleep(_PREWARM_RETRY_SLEEP_S)
        finally:
            done.set()

    # Only the views this run selected (a CI group, see tests/ci_groups.py), so one
    # group's job doesn't load another group's upstreams.
    selected = {
        item.callspec.params["sql_path"][: -len(".sql")]
        for item in request.session.items
        if getattr(item, "callspec", None) is not None and "sql_path" in item.callspec.params
    }
    threads = []
    for path, views in _PREWARM_URLS.items():
        if selected and not selected.intersection(views):
            continue
        done = threading.Event()
        for view in views:
            events[view] = done
        threads.append(threading.Thread(target=_warm, args=(path, done), daemon=True))
    for thread in threads:
        thread.start()
    yield events
    for thread in threads:
        thread.join(timeout=5)


def _first_row(dsn: str, view: str, where_clauses, timeout_s: int):
    """The first row any of `where_clauses` gives: (DB error or None, sql, columns, type_oids, row)."""
    columns, type_oids, row, select_sql = [], [], None, ""
    for where_clause in where_clauses:
        select_sql = _select_sql(view, where_clause)
        try:
            columns, type_oids, row = _select_one(dsn, select_sql, timeout_s)
        except Exception as exc:  # noqa: BLE001 - the caller shows the exact SQL + DB error
            return exc, select_sql, [], [], None
        if row is not None:
            break
    return None, select_sql, columns, type_oids, row


def _assert_storable(dsn: str, view: str, select_sql: str, timeout_s: int) -> None:
    """Every column of a seed is part of its primary key (db/poc/README.md rule 7): a row with a NULL never reaches pop.

    Asked in SQL, because a JSON null is a value there and None here. Prints a count only, some rows may not be shown."""
    if view.endswith("_list"):
        bad = _select_one(dsn, f"SELECT count(*) FROM ({select_sql.strip().rstrip(';')}) AS t WHERE NOT (t IS NOT NULL)", timeout_s)[2][0]
        assert bad == 0, f"poc.{view}: {bad} 列有空值，寫不進 pop（db/poc/README.md rule 7）"


def _has_data(view: str, columns, type_oids, row) -> bool:
    """A row whose HTTP payload and required columns are filled in."""
    if row is None or _null_payload_columns(view, columns, type_oids, row):
        return False
    required = _VIEW_REQUIRED_DATA_COLUMNS.get(view)
    data = dict(zip(columns, row))
    return not required or data.get("data_date") is not None and any(data.get(c) is not None for c in required)


# ---------------------------------------------------------------------------
# The test itself -- `sql_path` is parametrized in DAG order by the
# `pytest_generate_tests` hook in tests/conftest.py.
# ---------------------------------------------------------------------------


def test_view_select_one_row_succeeds(live_app_server, live_poc_schema, live_group_deps_warm, live_prewarm, live_comtrade, live_finnhub,
                                     live_us_stock, live_us_history, live_us_listed, record_property, sql_path):
    """`SELECT * FROM poc.<view> LIMIT 1` must succeed and return one real
    row -- confirming the full HTTP-backed pipeline actually works end to
    end for this view, not just that its SQL is syntactically valid. For
    HTTP-backed views "real" means the response JSON is not NULL (a non-2xx
    response becomes NULL, see `_null_payload_columns`).

    Uses the same SQL shape as `Pipeline.check_view_run_speed()`
    (`SELECT * FROM poc.{table} LIMIT 1`), with a per-view `WHERE`
    override for the handful of views whose natural first row is
    unreliable -- see the module docstring for how each was found via
    direct inspection against the live backend. A single 60s
    `DEFAULT_TIMEOUT_S` applies to every view; none need more once the
    `WHERE` overrides are in place. Slow views wait for `live_prewarm`.
    """
    _ = live_app_server, live_group_deps_warm
    view = sql_path[: -len(".sql")]
    _prepare_sec(view)
    whole = live_poc_schema._db_tool._dsn, view, f"SELECT * FROM poc.{view}", DEFAULT_TIMEOUT_S       # where only counts are compared
    if "openfun" in view:  # counts only: a row or the API log would put announcements into the public CI log
        from tests.openfun_live import check_view

        check_view(view, lambda sql: _select_one(live_poc_schema._db_tool._dsn, sql, DEFAULT_TIMEOUT_S))
        _assert_storable(*whole)
        return
    if "finnhub" in view:  # counts only: the news may not appear in the public CI log
        from tests.finnhub_live import check_view

        if "problem" in live_finnhub:
            raise live_finnhub["problem"]
        check_view(lambda sql: _select_one(live_poc_schema._db_tool._dsn, sql, DEFAULT_TIMEOUT_S)[2], view, live_finnhub["expected"])
        _assert_storable(*whole)
        return
    if "us_listed" in view:
        if live_us_listed is None:
            pytest.skip(f"port {APP_PORT} already has an API with its own store, nothing was checked")
        rows = _select_one(live_poc_schema._db_tool._dsn, f"SELECT count(*) FROM poc.{view}", DEFAULT_TIMEOUT_S)[2][0]
        assert rows == live_us_listed[view], f"poc.{view}: {rows} rows"
        _assert_storable(*whole)
        return
    if "us_history" in view or "sp500" in view and "sp500_company" not in view:     # those read a file of the repository
        if live_us_history is None:
            pytest.skip(f"port {APP_PORT} already has an API with its own store, nothing was checked")
        rows = _select_one(live_poc_schema._db_tool._dsn, f"SELECT count(*) FROM poc.{view}", DEFAULT_TIMEOUT_S)[2][0]
        assert rows == live_us_history[view], f"poc.{view}: {rows} rows"
        _assert_storable(*whole)
        return
    if "us_stock" in view:  # counts only: on a developer's machine the store has real prices
        rows = _select_one(live_poc_schema._db_tool._dsn, f"SELECT count(*) FROM poc.{view}", DEFAULT_TIMEOUT_S)[2][0] \
            if live_us_stock else None
        assert live_us_stock is None or rows == live_us_stock[view], f"poc.{view}: {rows} rows"
        if live_us_stock is None:
            pytest.skip(f"port {APP_PORT} already has an API with its own store, nothing was checked")
        _assert_storable(*whole)
        return
    if "us_trade" in view:
        from tests.upstream_block import skip_without_census_key

        skip_without_census_key()
        problem = _load_us_trade()
        assert not problem, f"{problem}\n\n--- API running log ---\n{_api_log_tail()}"
    if "comtrade" in view:
        from tests import comtrade_live
        from tests.upstream_block import skip_without_comtrade

        if live_comtrade is None:
            skip_without_comtrade("data")
        elif "problem" in live_comtrade:
            raise live_comtrade["problem"]
        else:  # counts only: the row itself must not be printed
            rows, filled = comtrade_live.check_view(
                lambda sql: _select_one(live_poc_schema._db_tool._dsn, sql, DEFAULT_TIMEOUT_S)[2], view, live_comtrade["expected"])
            record_property("live", f"UN Comtrade views: {live_comtrade['requests']} requests in total")
            record_property("live", f"poc.{view}: {rows} rows, {filled} with content, same as the download")
            _assert_storable(*whole)
            return
    where_clauses = _VIEW_WHERE_OVERRIDES.get(view) or [None]
    timeout_s = _VIEW_TIMEOUT_OVERRIDES_S.get(view, DEFAULT_TIMEOUT_S)
    if view in live_prewarm:
        live_prewarm[view].wait(timeout=PREWARM_DEADLINE_S)
        stale = {
            path: error for path, error in _PREWARM_REJECTED.items()
            if view in _PREWARM_URLS[path]
        }
        assert not stale, (
            f"poc.{view} 的 prewarm URL 被 API 拒絕（URL 已和 seed 規則不一致，"
            f"請更新 _PREWARM_URLS）：{stale}"
        )

    for attempt in range(1, live_retry.TRIES + 1):
        log_offset = _api_log_size()
        error, select_sql, columns, type_oids, row = _first_row(live_poc_schema._db_tool._dsn, view, where_clauses, timeout_s)
        if error is None and _has_data(view, columns, type_oids, row):
            break
        lost = live_retry.connection_failure(_api_log_since(log_offset), str(error or ""))
        if not lost or attempt == live_retry.TRIES:
            break
        print(f"[live-retry] poc.{view} try {attempt}/{live_retry.TRIES}: {lost}")
        time.sleep(live_retry.WAIT_S)
    if error is not None:
        hint = _timeout_hint(view, where_clauses[0]) if isinstance(error, psycopg.errors.QueryCanceled) else ""
        pytest.fail(
            f"poc.{view} 無法成功 SELECT 單行：{type(error).__name__}: {error}\n\n"
            f"執行的 SQL：\n{select_sql}{hint}\n\n"
            f"--- API running log (最後 {_API_LOG_TAIL_LINES} 行) ---\n{_api_log_tail()}",
            pytrace=False,
        )

    if view in _YAHOO_YEAR_VIEWS:
        with psycopg.connect(live_poc_schema._db_tool._dsn) as conn:
            today = conn.execute("SELECT CURRENT_DATE").fetchone()[0]
        if not yahoo_year_in_season(today):
            assert row is None, f"poc.{view} 在 Yahoo 答得出來的月份以外仍有列"
            return
    if row is None:
        _skip_if_factory_blocked(view, log_offset)
    assert row is not None, (
        f"poc.{view} 回傳 0 列，預期至少 1 列（{select_sql}）\n\n"
        f"--- API running log (最後 {_API_LOG_TAIL_LINES} 行) ---\n{_api_log_tail()}"
    )
    assert len(row) == len(columns)
    assert any(value is not None for value in row), (
        f"poc.{view} 回傳的單行所有欄位皆為 NULL，可能代表上游呼叫實際上沒有取得任何資料："
        f"{dict(zip(columns, row))}"
    )
    _assert_storable(live_poc_schema._db_tool._dsn, view, select_sql, timeout_s)
    null_payload = _null_payload_columns(view, columns, type_oids, row)
    if null_payload:
        _skip_if_taifex_blocked(view, log_offset)
    assert not null_payload, (
        f"poc.{view} 的 HTTP 回應欄位 {null_payload} 為 NULL：API 回了非 2xx"
        f"（例如上游超過時限的 504），不是真的取得資料：{dict(zip(columns, row))}\n\n"
        f"執行的 SQL：\n{select_sql}\n\n"
        f"--- API running log (最後 {_API_LOG_TAIL_LINES} 行) ---\n{_api_log_tail()}"
    )
    if "found" in columns:
        assert row[columns.index("found")] is True, (
            f"poc.{view} 回傳 found=false，表示上游沒有取得資料："
            f"{dict(zip(columns, row))}"
        )
    required_data_columns = _VIEW_REQUIRED_DATA_COLUMNS.get(view)
    if required_data_columns:
        row_data = dict(zip(columns, row))
        has_data = _has_data(view, columns, type_oids, row)
        if not has_data:
            _skip_if_taifex_blocked(view, log_offset)
        assert has_data, (
            f"poc.{view} 缺少 payload 資料，可能代表 HTTP 呼叫失敗："
            f"{row_data}"
        )
