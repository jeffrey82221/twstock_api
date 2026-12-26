"""Add 三大法人 to stored TAIFEX days that were crawled as `outside_window`, and keep everything else of the row.

Deleting such a row and crawling it again would lose TAIFEX's published Put/Call numbers (`pcr`): no free source has
them for old days. So each row is put back as its own stored answer plus the 三大法人 part from FinMind:

1. copy every row to change into `job_control.taifex_before_institutional` (kept; the way back, and where a stopped
   run picks up);
2. per month: `pop_maintenance.delete_seed_rows` (checks both downstream tables, rolls back on orphans);
3. in one transaction: put the merged answer in `job_control.http_cache`, insert the seed rows (pg_ivm reads the
   cache, so nothing is asked of the API), drop the cache entries, and compare every row with the copy. A difference
   outside the 三大法人 keys rolls the inserts back; running again starts from the copy.

    .venv/bin/python tools/taifex_add_institutional.py                      # dry run: rows and requests, no download
    .venv/bin/python tools/taifex_add_institutional.py --apply              # all months
    .venv/bin/python tools/taifex_add_institutional.py --apply --month 2018-06

FinMind: two requests per month of data (about 134 for 2018-06 to 2023-12), at most 120 an hour. When the share is used
up the tool stops; the months already done stay done.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jinja2 import Template  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402

import pop_maintenance  # noqa: E402
from app import taifex_source as tx  # noqa: E402
from pipeline import Pipeline  # noqa: E402

SEED, RAW = "taifex_derivatives_day_list", "raw_taifex_derivatives"
COPY = "job_control.taifex_before_institutional"
CHANGED = {"institutional", "institutional_status", "institutional_window_start", "sources"}


def merge(stored: dict[str, Any], inst_fut: list, inst_opt: list) -> dict[str, Any]:
    """`stored` with 三大法人 added. Rows from before 2026-12-26 have no `sources`: all of it was the TAIFEX download."""
    if not inst_fut or not inst_opt:
        raise ValueError(f"{stored['data_date']}: FinMind has no 三大法人 for a stored trading day")
    old = stored.get("sources") or {
        "futures": tx.DOWNLOAD, "options_quotes": tx.DOWNLOAD, "pcr": tx.DOWNLOAD}
    return {**stored, "institutional": tx.institutional_payload(inst_fut, inst_opt), "institutional_status": "ok",
            "institutional_window_start": tx.INSTITUTIONAL_MIN_DATE.isoformat(),
            "sources": {**old, "institutional_futures": tx.FINMIND, "institutional_options": tx.FINMIND}}


def kept_part(answer: Optional[dict[str, Any]]) -> dict[str, Any]:
    return {k: v for k, v in (answer or {}).items() if k not in CHANGED}


def pending(conn, apply: bool) -> dict[str, dict[date, dict]]:
    """{month: {trade_date: stored answer}} still to do. With `apply`, rows not copied yet are copied first."""
    todo = (f"SELECT trade_date, taifex_derivatives FROM pop.{RAW} WHERE trade_date >= %s "
            "AND taifex_derivatives->>'institutional_status' = 'outside_window'")
    floor = tx.INSTITUTIONAL_MIN_DATE
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", (COPY,))
        copied = cur.fetchone()[0] is not None
        if apply:
            cur.execute(f"CREATE TABLE IF NOT EXISTS {COPY} (trade_date DATE PRIMARY KEY, taifex_derivatives JSONB NOT NULL)")
            cur.execute(f"INSERT INTO {COPY} {todo} ON CONFLICT DO NOTHING", (floor,))
            copied = True
        rows = dict(cur.execute(todo, (floor,)).fetchall())
        if copied:   # deleted by a run that stopped before it put them back
            rows |= dict(cur.execute(
                f"SELECT c.* FROM {COPY} c LEFT JOIN pop.{RAW} r USING (trade_date) WHERE r.trade_date IS NULL").fetchall())
    conn.commit() if apply else conn.rollback()
    months: dict[str, dict[date, dict]] = defaultdict(dict)
    for day in sorted(rows):
        months[f"{day:%Y-%m}"][day] = rows[day]
    return dict(months)


async def merged_month(stored: dict[date, dict]) -> dict[date, dict]:
    today, out = tx.taipei_today(), {}
    for day, answer in stored.items():
        fut = (await tx.finmind_days("inst_futures", day, today)).get(day.isoformat())
        opt = (await tx.finmind_days("inst_options", day, today)).get(day.isoformat())
        out[day] = merge(answer, fut, opt)
    return out


def put_back(conn, pipe: Pipeline, new: dict[date, dict], stored: dict[date, dict]) -> None:
    days = list(new)
    url_sql, _ = pop_maintenance.url_select_sql(pop_maintenance.poc_raw_sql(RAW))
    insert = pipe._build_seed_insert_sql(SEED, row_cnt=len(days), filters={"trade_date": [d.isoformat() for d in days]})[-1]
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(f"SELECT * FROM ({Template(url_sql).render(schema='hidden')}) u WHERE trade_date = ANY(%s)", (days,))
        urls = dict(cur.fetchall())
        if set(urls) != set(days):
            raise RuntimeError(f"hidden.{SEED} lacks {sorted(set(days) - set(urls))}")
        cur.executemany(
            "INSERT INTO job_control.http_cache (url, status_code, content, fetched_at) VALUES (%s, 200, %s, clock_timestamp()) "
            "ON CONFLICT (url) DO UPDATE SET status_code = 200, content = EXCLUDED.content, fetched_at = EXCLUDED.fetched_at",
            [(urls[d], Jsonb(new[d])) for d in days])
        cur.execute(insert)
        cur.execute("DELETE FROM job_control.http_cache WHERE url = ANY(%s)", (list(urls.values()),))
        cur.execute(f"""SELECT r.trade_date, r.taifex_derivatives, t.institutional_status, t.foreign_tx_net_oi IS NOT NULL
                        FROM pop.{RAW} r JOIN pop.taifex_derivatives_daily t USING (trade_date)
                        WHERE trade_date = ANY(%s)""", (days,))
        rows = cur.fetchall()
        wrong = [d for d, answer, status, has_oi in rows
                 if kept_part(answer) != kept_part(stored[d]) or status != "ok" or not has_oi]
        if len(rows) != len(days) or wrong:
            raise RuntimeError(f"rolled back: {len(rows)} of {len(days)} rows, different {wrong}")


def main() -> int:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--apply", action="store_true")
    args.add_argument("--month", help="YYYY-MM")
    opt = args.parse_args()
    pipe = Pipeline(setup_db=False)
    conn = pipe._db_tool.get_conn()
    try:
        months = pending(conn, opt.apply)
        if opt.month:
            months = {m: rows for m, rows in months.items() if m == opt.month}
        print(f"{sum(map(len, months.values()))} days in {len(months)} months, {2 * len(months)} FinMind requests")
        if not opt.apply:
            return 0
        for month, stored in months.items():
            new = asyncio.run(merged_month(stored))      # before anything is deleted
            result = pop_maintenance.delete_seed_rows(
                conn, pipe, SEED, {"trade_date": [d.isoformat() for d in stored]}, dry_run=False)
            if result["result"] not in ("deleted", "nothing_to_delete"):
                print(f"{month}: {result}")
                return 1
            put_back(conn, pipe, new, stored)
            print(f"{month}: {len(new)} days")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
