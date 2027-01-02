"""Re-crawl seed rows whose stored API response is an upstream failure.

Since I070 (2026-12-30) custom.insert_seed keeps such rows out and retries them by itself. This tool is for rows stored
before that, and for IMMVs refreshed by hand with pgivm.refresh_immv (that still stores NULL when the API fails).

Seed rows are frozen once inserted: if the API failed at that time (TWSE block page,
FinMind quota, timeout), the raw IMMV keeps that failure forever. This finds them --
response NULL (the endpoint answered 5xx) or carrying `source_errors` (the endpoint
answered 200 but an upstream call failed), or -- for one-to-one normalized tables in DERIVED -- a raw
answer the normalized table did not get (I054: each IMMV calls the API on its own) -- deletes them with the same checks as the
`crawl_delete_rows` MCP tool (README §10.3: responses pinned, 1:1 IMMVs verified, rollback
on orphans) and inserts the same keys again from hidden.<seed>.

    python verify_questions/retry_failed.py                    # dry run: counts per raw view
    python verify_questions/retry_failed.py raw_sbl_history --apply
    python verify_questions/retry_failed.py --apply --batch 5 --pause 2

Without raw view names, `--apply` leaves out the views fed by pipeline.ON_DEMAND_SEEDS (mopsov, README §8.4):
they are only counted. Name them to retry them.

Needs the API (port 5002) running. Rows are retried per stock, `--batch` keys per insert.
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

import pop_maintenance  # noqa: E402
from pg_tool import PostgreSQLTool  # noqa: E402
from pipeline import ON_DEMAND_SEEDS, Pipeline  # noqa: E402

# raw view -> (json column, seed, {seed key column: raw column})
RAW = {
    "raw_institutional_net_buy_sell": ("institutional_net_buy_sell", "institutional_monthly_list",
                                       {"stk_code": "stk_code", "month_start_date": "as_of"}),
    "raw_sbl_history": ("sbl_history", "sbl_history_monthly_list",
                        {"stk_code": "stk_code", "month_start_date": "as_of"}),
    "raw_company_valuation": ("company_valuation", "company_valuation_monthly_list",
                              {"stk_code": "stk_code", "valuation_date": "as_of"}),
    "raw_foreign_ownership": ("foreign_ownership", "foreign_ownership_monthly_list",
                              {"stk_code": "stk_code", "month_start_date": "as_of"}),
    "raw_financial_analysis": ("financial_analysis", "financial_analysis_year_list",
                               {"stk_code": "stk_code", "year": "year"}),
    "raw_mops_quarterly_financials": ("quarterly_financials", "mops_quarterly_financials_quarter_list",
                                      {"stk_code": "stk_code", "as_of_date": "as_of"}),
    "raw_monthly_revenue": ("revenue", "financial_month_list",
                            {"stk_code": "stk_code", "month_start_date": "as_of"}),
    "raw_monthly_revenue_twse": ("revenue", "financial_month_twse_list",
                                 {"stk_code": "stk_code", "as_of_date": "as_of"}),
    "raw_yearly_financials": ("financials", "financial_year_list",
                              {"stk_code": "stk_code", "year_start_date": "as_of"}),
    "raw_dividend": ("dividend", "dividend_event_list",
                     {"stk_code": "stk_code", "reference_date": "as_of"}),
    "raw_dividend_history": ("dividend_history", "company_finmind_list", {"stk_code": "stk_code"}),
    # I015 起上游是 company_basic_info_list（db/poc/raw_dividend_history_yfinance.sql）；
    # 寫成 company_list 會刪掉公司本身、重爬後這張 raw 卻不會重打
    "raw_dividend_history_yfinance": ("dividend_history", "company_basic_info_list", {"stk_code": "stk_code"}),
    "raw_dividend_yfinance": ("dividend", "dividend_event_yfinance_list",
                              {"stk_code": "stk_code", "reference_date": "as_of"}),
    "raw_quarterly_financials_yfinance": ("financials", "financial_quarter_yfinance_list",
                                          {"stk_code": "stk_code", "quater": "as_of"}),
    "raw_yearly_financials_yfinance": ("financials", "financial_year_yfinance_list",
                                       {"stk_code": "stk_code", "year_start_date": "as_of"}),
    "raw_finmind_news": ("finmind_news", "finmind_news_monthly_list",
                         {"stk_code": "stk_code", "month_start_date": "as_of"}),
    "raw_finmind_news_daily": ("finmind_news", "finmind_news_daily_list",      # I018：逐日
                               {"stk_code": "stk_code", "news_date": "as_of"}),
    "raw_product_revenue": ("product_revenue", "product_revenue_filer_list",
                            {"stk_code": "stk_code", "ym": "ym", "report_month": "report_month"}),
    "raw_ohlcv_monthly": ("ohlcv", "ohlcv_monthly_list",
                          {"stk_code": "stk_code", "month_start_date": "month_start_date"}),
    "raw_ohlcv_current_day": ("ohlcv", "ohlcv_current_day_list",            # I021：當月逐日
                              {"stk_code": "stk_code", "trade_date": "trade_date"}),
    # 大盤估值沒有股票代號：MI_QFIIS 失敗或空日檔時 endpoint 回 502（I033，不退回現行股數），
    # raw 存 NULL；沒有登記在這裡就永遠不會重打。
    # 國定假日正常回 404（NULL），重試時命中 job_control.http_cache 的 4xx，不打 TAIFEX；真正要救的是 502（Cloudflare 520）。
    "raw_taifex_derivatives": ("taifex_derivatives", "taifex_derivatives_day_list", {"trade_date": "trade_date"}),
    # 國定假日同上；算不出來的日子是 200 + reason（不是 NULL），不會被當成失敗重打。
    "raw_taiwan_vix_estimate": ("taiwan_vix_estimate", "taiwan_vix_estimate_day_list", {"trade_date": "trade_date"}),
    "raw_comtrade": ("comtrade", "comtrade_change_list",
                     {"frequency": "frequency", "period": "period", "obtained_date": "obtained_date"}),
    # 沒有公告的日子是 200 + items=[]（不是 NULL），所以 NULL 一定是上游失敗（502）。
    "raw_us_trade": ("us_trade", "us_trade_change_list",
                     {"flow": "flow", "data_month": "data_month", "obtained_date": "obtained_date"}),
    "raw_us_macro": ("us_macro", "us_macro_change_list", {"series_id": "series_id", "obtained_date": "obtained_date"}),
    # 只讀本機已下載的內容，沒有新內容是 200 + items=[]，所以 NULL 是 API 沒開或下載資料被移走。
    "raw_sec_company": ("sec_company", "sec_update_list", {"cik": "cik", "obtained_date": "obtained_date"}),
    "raw_sec_filing": ("sec_filing", "sec_update_list", {"cik": "cik", "obtained_date": "obtained_date"}),
    "raw_sec_financial": ("sec_financial", "sec_update_list", {"cik": "cik", "obtained_date": "obtained_date"}),
    "raw_sec_tw_mention": ("sec_tw_mention", "sec_text_update_list", {"cik": "cik", "obtained_date": "obtained_date"}),
    "raw_sec_agreement": ("sec_agreement", "sec_text_update_list", {"cik": "cik", "obtained_date": "obtained_date"}),
    "raw_sec_filing_scan": ("sec_filing_scan", "sec_text_update_list", {"cik": "cik", "obtained_date": "obtained_date"}),
    "raw_sec_business": ("sec_business", "sec_annual_update_list", {"cik": "cik", "obtained_date": "obtained_date"}),
    "raw_sec_subsidiary": ("sec_subsidiary", "sec_annual_update_list", {"cik": "cik", "obtained_date": "obtained_date"}),
    "raw_finnhub_news": ("finnhub_news", "finnhub_news_update_list",
                         {"symbol": "symbol", "news_month": "news_month", "obtained_date": "obtained_date"}),
    "raw_us_stock_price": ("us_stock_price", "us_stock_update_list", {"symbol": "symbol", "obtained_date": "obtained_date"}),
    "raw_us_stock_valuation": ("us_stock_valuation", "us_stock_update_list", {"symbol": "symbol", "obtained_date": "obtained_date"}),
    "raw_us_history_price": ("us_history_price", "us_history_update_list", {"security_id": "security_id", "obtained_date": "obtained_date"}),
    "raw_sp500": ("sp500", "sp500_update_list", {"obtained_date": "obtained_date"}),
    "raw_sp500_company": ("sp500_company", "sp500_company_version_list", {"version": "version"}),
    "raw_us_listed_check": ("us_listed_check", "us_listed_check_list", {"obtained_date": "obtained_date"}),
    "raw_factory_registry": ("factory_registry", "factory_registry_snapshot_list", {"available_date": "available_date"}),
    "raw_market_material_info": ("material_info", "market_material_info_day_list", {"spoke_date": "spoke_date"}),
    # 同上：NULL 是沒有 Token、被限流或上游失敗（503）。
    "raw_openfun_material_info": ("material_info", "openfun_material_info_day_list", {"spoke_date": "spoke_date"}),
    "raw_openfun_company": ("openfun_company", "openfun_company_list", {"stk_code": "stk_code"}),
    "raw_market_valuation_summary": ("market_valuation_summary", "market_valuation_date_list",
                                     {"valuation_date": "valuation_date"}),
}

# 刻意不重打的 raw（理由）。每張 raw_* 都要在 RAW 或這裡登記（tests/pipeline/test_retry_failed_registry.py）：
# 沒登記的 raw 遇到 5xx 就永遠凍結成 NULL。http_get_content 對 4xx、5xx 都回 NULL，所以「正常會回 404」的
# raw 放進 RAW 會每輪重打一批真的沒有資料的列。
NOT_RETRIED = {
    "raw_company_info": "company_list 約 17% 代號（產業鏈收錄、OpenAPI 查無）/basic 正常回 404，NULL 分不出 503；"
                        "現行清單不完整時改看 /api/companies/listed（503）與 company_basic_info_list 的筆數",
    "raw_chain_info": "/api/chain/{ic_code} 查無產業鏈正常回 404；47 條鏈，失敗時整張重建成本低",
    "raw_product_revenue_filers": "沒有申報的年月／市場正常回 404，NULL 分不出 5xx",
}

# 一對一的正規化表（I054）：IMMV 把 raw 的 poc view 展開成子查詢，插入 seed 時每張 IMMV 各自呼叫一次 API。
# 一次 5xx、一次 200 就會讓 raw 與正規化表分歧（2026-12-19：2317、6488 2023-03-31 的季報 raw NULL、正規化表有資料）。
# raw NULL 的那一邊已由 failed_keys 抓到；反過來（raw 有回應、正規化表是 NULL）只看 raw 永遠找不到，這裡登記
# 正規化表與「從 raw JSON 頂層取出的欄位」，raw 的 JSON 有值而正規化表沒有值的鍵也算失敗。
# raw view -> (正規化表, 正規化欄位, raw JSON 頂層鍵)；一對多（unnest）的表不登記：空清單本來就沒有列。
DERIVED = {
    "raw_market_material_info": ("material_info", "data_date", "data_date"),
    "raw_openfun_material_info": ("openfun_material_info_day", "coverage_status", "coverage_status"),
    "raw_openfun_company": ("openfun_company", "version_count", "count"),
    "raw_company_valuation": ("company_valuation", "data_date", "data_date"),
    "raw_financial_analysis": ("financial_analysis", "stock_id", "stock_id"),
    "raw_finmind_news": ("finmind_news", "stock_id", "stock_id"),
    "raw_finmind_news_daily": ("finmind_news_daily", "stock_id", "stock_id"),
    "raw_foreign_ownership": ("foreign_ownership", "stock_id", "stock_id"),
    "raw_institutional_net_buy_sell": ("institutional_net_buy_sell", "market", "market"),
    "raw_market_valuation_summary": ("market_valuation_summary", "data_date", "data_date"),
    "raw_monthly_revenue_twse": ("monthly_revenue_twse", "data_date", "data_date"),
    "raw_mops_quarterly_financials": ("mops_quarterly_financials", "stock_id", "stock_id"),
    "raw_taifex_derivatives": ("taifex_derivatives_daily", "data_date", "data_date"),
    "raw_taiwan_vix_estimate": ("taiwan_vix_estimate", "data_date", "data_date"),
}


def derived_mismatch_sql(raw: str) -> str:
    """raw 的 JSON 有值、一對一正規化表同一個鍵卻是 NULL（I054）；沒有登記的 raw 回空字串。"""
    if raw not in DERIVED:
        return ""
    col, _seed, keys = RAW[raw]
    derived, dcol, jkey = DERIVED[raw]
    on = " AND ".join(f'd."{r}" = r."{r}"' for r in keys.values())
    return (f'(r."{col}"->>\'{jkey}\' IS NOT NULL AND NOT EXISTS '
            f'(SELECT 1 FROM pop."{derived}" d WHERE {on} AND d."{dcol}" IS NOT NULL))')


# What counts as "said no data" for --include-not-found, when it is not `found = false`.
NOT_FOUND_SQL = {
    "raw_ohlcv_monthly": "jsonb_array_length(COALESCE(\"ohlcv\"->'rows', '[]'::jsonb)) = 0",
}


def failed_keys(cur, raw: str, include_not_found: bool = False) -> list[dict]:
    col, _seed, keys = RAW[raw]
    select = ", ".join(f'r."{r}" AS "{s}"' for s, r in keys.items())
    where = f'r."{col}" IS NULL OR r."{col}" ? \'source_errors\''
    if include_not_found:   # after fixing a parser bug: found=false answers were wrong too
        where += " OR " + NOT_FOUND_SQL.get(raw, f'r."{col}"->>\'found\' = \'false\'').replace('"ohlcv"', 'r."ohlcv"')
    mismatch = derived_mismatch_sql(raw)
    if mismatch:
        where += " OR " + mismatch
    cur.execute(f'SELECT {select} FROM pop."{raw}" r WHERE {where}')
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def fixed_keys(keys) -> list[str]:
    """同一批必須相同的 seed 鍵：最後一個以外的全部，加上股票代號。"""
    names = list(keys)
    return [c for c in names if c == "stk_code" or c != names[-1]]


def group_rows(rows: list[dict]) -> dict:
    """分批：每批只有最後一個 seed 鍵不同。delete_seed_rows 的各欄是獨立的 IN，兩欄都有好幾個值時會連
    沒有失敗的交叉組合（甲公司的日期 2）一起刪掉，而 reinsert 只補回失敗的列。只有一個鍵的 seed 整批一組，key 是 ()。"""
    groups: dict = defaultdict(list)
    for r in rows:
        groups[tuple(str(r[c]) for c in fixed_keys(r))].append(r)
    return groups


def retry_filters(keys: dict, chunk: list[dict]) -> dict:
    """delete_seed_rows 的 filters：這批相同的鍵鎖定一個值，最後一個鍵用 IN 清單。"""
    fixed = fixed_keys(keys)
    return {c: str(chunk[0][c]) if c in fixed else [str(r[c]) for r in chunk] for c in keys}


def reinsert(conn, seed: str, rows: list[dict]) -> int:
    cols = list(rows[0])
    cond = " OR ".join("(" + " AND ".join(f'h."{c}" = %s' for c in cols) + ")" for _ in rows)
    params = [r[c] for r in rows for c in cols]
    pick = psycopg.ClientCursor(conn).mogrify(
        f'SELECT h.* FROM hidden."{seed}" h WHERE ({cond}) EXCEPT SELECT * FROM pop."{seed}"', params)
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM custom.insert_seed(%s, %s)", (seed, pick))
        n, failed, error = cur.fetchone()
    conn.commit()
    if failed:
        print(f"  {failed} rows failed again, kept out of pop and retried later: {error}", flush=True)
    return n


def may_apply(raw: str, named: list[str]) -> bool:
    """按需來源（mopsov）只有明確指名時才重爬，不隨「全部重試」一起打。"""
    return raw in named or RAW[raw][1] not in ON_DEMAND_SEEDS


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("raws", nargs="*", help=f"raw views (default: all of {', '.join(RAW)})")
    ap.add_argument("--apply", action="store_true", help="delete and re-insert (default: dry run)")
    ap.add_argument("--batch", type=int, default=5, help="keys per delete / insert transaction")
    ap.add_argument("--pause", type=float, default=1.0, help="seconds between transactions")
    ap.add_argument("--include-not-found", action="store_true",
                    help="also retry found=false answers (use after fixing an adapter that wrongly said 'no data')")
    args = ap.parse_args()

    pipeline = Pipeline(setup_db=False)
    conn = PostgreSQLTool().get_conn()
    for raw in args.raws or list(RAW):
        _col, seed, keys = RAW[raw]
        with conn.cursor() as cur:
            rows = failed_keys(cur, raw, args.include_not_found)
        conn.commit()
        print(f"{raw}: {len(rows)} failed rows (seed {seed})", flush=True)
        if not args.apply or not rows:
            continue
        if not may_apply(raw, args.raws):
            print(f"{raw}: on demand only (README §8.4), not retried; name it to retry", flush=True)
            continue
        fixed = failed = 0
        for code, group in group_rows(rows).items():
            for i in range(0, len(group), args.batch):
                chunk = group[i:i + args.batch]
                filters = retry_filters(keys, chunk)
                out = pop_maintenance.delete_seed_rows(conn, pipeline, seed, filters, dry_run=False)
                if out.get("result") != "deleted":
                    print(f"  {code} {filters}: delete {out.get('result')} {out.get('reason', '')}", flush=True)
                    failed += len(chunk)
                    continue
                try:
                    fixed += reinsert(conn, seed, chunk)
                except Exception as e:  # noqa: BLE001 -- keep going; the row stays deleted and shows up as missing
                    conn.rollback()
                    failed += len(chunk)
                    print(f"  {code}: re-insert failed: {str(e).splitlines()[0][:150]}", flush=True)
                time.sleep(args.pause)
        with conn.cursor() as cur:
            left = len(failed_keys(cur, raw, args.include_not_found))
        conn.commit()
        print(f"{raw}: re-inserted {fixed}, errors {failed}, still failed after retry {left}", flush=True)
    conn.close()


if __name__ == "__main__":
    main()
