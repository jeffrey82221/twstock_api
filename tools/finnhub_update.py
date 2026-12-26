"""Download Finnhub company news for app/finnhub_companies.csv, or delete all of it. Nothing schedules it.

    python tools/finnhub_update.py                          # what is missing (no request)
    python tools/finnhub_update.py download NVDA TSM ...    # download these; --all: every company of the list
    python tools/finnhub_update.py download TSM --from 2026-06-01 --to 2026-06-30 --recheck
    python tools/finnhub_update.py clear-block              # after a person has looked at why Finnhub refused
    python tools/finnhub_update.py purge                    # what would be deleted; --yes deletes it

Upstream keeps about one year: a gap that gets older than that can never be filled. An interrupted download goes on
where it stopped. Then fill the database: crawl_insert_filtered on `finnhub_news_update_list` (db/poc/README.md).

`purge` is for the end of the subscription, when the terms ask for all data to be deleted: the local store, the request
state, the four `finnhub_news*` tables and every cached response. job_control.http_log keeps its lines: they are only the
addresses this service was asked for. Copies elsewhere (backups, exports) are yours to delete.
"""
from __future__ import annotations

import argparse
import asyncio
import shutil
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import finnhub_client as client, finnhub_news_source as src  # noqa: E402
from app.errors import UpstreamFetchError  # noqa: E402

DEFAULT_DSN = "postgresql://postgres:postgres@localhost:5432/app_db"
SEED = "finnhub_news_update_list"
TABLES = (SEED, "raw_finnhub_news", "finnhub_news", "finnhub_news_day")
URLS = "%/api/us-news/finnhub/%"
URL_TABLES = ("http_cache", "fetch_record")


def plan() -> int:
    companies = src.scope()
    due = {symbol: len(src.due_days(symbol)) for symbol in companies}
    print(f"{len(companies)} companies in {src.SCOPE_FILE.name}; news from {src.earliest_day()} on can still be downloaded")
    for symbol, days in due.items():
        if days:
            print(f"  {symbol}: {days} days missing or not settled")
    low, high = sum(-(-d // src.MAX_WINDOW_DAYS) for d in due.values()), sum(due.values())
    print(f"between {low} and {high} requests, at most {60 / client.MIN_INTERVAL_S:.0f} a minute; busy companies need one a day")
    return 0


async def download(symbols: list[str], start: date | None, end: date | None, recheck: bool) -> int:
    began, failed, total = time.time(), [], {"requests": 0, "days": 0, "capped_days": 0, "changed": 0}
    for symbol in symbols:
        try:
            result = await src.download(symbol, start, end, recheck)
        except client.FinnhubRefused:
            raise
        except UpstreamFetchError as exc:
            failed.append(symbol)
            print(f"{symbol}: FAILED {exc}", flush=True)
            continue
        total = {k: total[k] + result[k] for k in total}
        print(f"{symbol}: {result['changed']} new or changed articles in {result['days']} days, {result['requests']} requests"
              f"{', ' + str(result['capped_days']) + ' days cut off at the cap' if result['capped_days'] else ''}", flush=True)
    size = src._path().stat().st_size if src._path().exists() else 0
    print(f"{total['changed']} articles, {total['requests']} requests in {time.time() - began:.0f} s; "
          f"{len(failed)} failed {failed or ''}; the store holds {size / 1e6:.1f} MB")
    print("Fill the database only after the last download of the day: a month it already took today is not read again.")
    return 1 if failed else 0


def purge(dsn: str, yes: bool) -> int:
    import psycopg

    store = src._path()
    print(f"store: {store} ({store.stat().st_size / 1e6:.1f} MB)" if store.exists() else f"store: {store} (none)")
    print(f"request state: {client.STATE_DIR}")
    with psycopg.connect(dsn, autocommit=True) as conn:
        where = conn.execute("SELECT format('%s on port %s', current_database(), current_setting('port'))").fetchone()[0]
        print(f"database: {conn.info.host}:{conn.info.port} ({where})")
        exists = lambda name: conn.execute("SELECT to_regclass(%s)", (name,)).fetchone()[0] is not None
        tables = [t for t in TABLES if exists(f"pop.{t}")]
        url_tables = [t for t in URL_TABLES if exists(f"job_control.{t}")]

        def counts() -> dict[str, int]:
            found = {f"pop.{t}": conn.execute(f'SELECT count(*) FROM pop."{t}"').fetchone()[0] for t in tables}
            found |= {f"job_control.{t}": conn.execute(f"SELECT count(*) FROM job_control.{t} WHERE url LIKE %s", (URLS,)).fetchone()[0]
                      for t in url_tables}
            return found

        for name, rows in counts().items():
            print(f"  {name}: {rows} rows")
        if not yes:
            print("nothing was deleted; add --yes to delete all of this")
            return 0
        with conn.transaction():
            if SEED in tables:
                conn.execute(f'TRUNCATE pop."{SEED}"')           # pg_ivm empties the three tables built on it
            for name in url_tables:
                conn.execute(f"DELETE FROM job_control.{name} WHERE url LIKE %s", (URLS,))
        for name in url_tables:
            conn.execute(f"VACUUM job_control.{name}")
        left = {name: rows for name, rows in counts().items() if rows}
    if left:
        print(f"NOT deleted: {left}", file=sys.stderr)
        return 1
    src.purge()
    shutil.rmtree(client.STATE_DIR, ignore_errors=True)
    if store.exists():
        print(f"NOT deleted: {store}", file=sys.stderr)
        return 1
    print("deleted. Not covered: database backups, exports, and results written down elsewhere")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=["plan", "download", "clear-block", "purge"], default="plan")
    parser.add_argument("symbols", nargs="*")
    parser.add_argument("--all", action="store_true", help="download: every company of the list")
    parser.add_argument("--from", dest="start", type=date.fromisoformat)
    parser.add_argument("--to", dest="end", type=date.fromisoformat)
    parser.add_argument("--recheck", action="store_true", help="download: read days again that are already stored")
    parser.add_argument("--dsn", default=DEFAULT_DSN, help="purge: the database")
    parser.add_argument("--yes", action="store_true", help="purge: really delete")
    args = parser.parse_args(argv)
    if args.command == "clear-block":
        print(f"was: {client.block_status()}")
        client.clear_block()
        return 0
    if args.command == "purge":
        return purge(args.dsn, args.yes)
    if args.command == "plan":
        return plan()
    symbols = [s.upper() for s in args.symbols]
    unknown = set(symbols) - set(src.scope())
    if unknown:
        parser.error(f"not in {src.SCOPE_FILE.name}: {', '.join(sorted(unknown))}")
    if bool(symbols) == args.all:
        parser.error("name the companies to download, or --all")
    try:
        return asyncio.run(download(symbols or list(src.scope()), args.start, args.end, args.recheck))
    except (client.FinnhubRefused, client.FinnhubNotConfigured) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
