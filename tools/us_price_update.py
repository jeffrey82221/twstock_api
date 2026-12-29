"""Download US daily prices from Yahoo Finance and compute the valuation. Run by hand; nothing schedules it.

    python tools/us_price_update.py                       # what is stored (no request)
    python tools/us_price_update.py download              # every symbol, then the valuation: about 7 minutes
    python tools/us_price_update.py download NVDA SPY     # only these
    python tools/us_price_update.py rates                 # exchange rates of the Federal Reserve (one request); also part of `download`
    python tools/us_price_update.py valuation             # compute again (no request), after tools/sec_update.py download
    python tools/us_price_update.py review 2026-12-01     # falls after a day, odd distributions and late dividends, that may be a missing event (no request)
    python tools/us_price_update.py clear-block           # after a person has looked at why Yahoo refused

Yahoo's robots.txt disallows automated access. The owner decided (2026-12-27) to use it for their own research only: the data stays on this
machine, never in the repository, a pull request or a log. One symbol at a time, a pause after each; when Yahoo limits
or refuses, everything stops. Do not work around it.

Order: `tools/sec_update.py download`, then `covers`, first. The valuation ends on the day before the last SEC download, since a report
could be missing after it. Fill the database after the last step of the day: crawl_insert_filtered on
`us_stock_update_list` (db/poc/README.md). An update that is already in the database is not read again.
"""
from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.errors import UpstreamFetchError  # noqa: E402
from app import us_fx_source, us_price_source as src, us_valuation  # noqa: E402

WORKERS = 4


def plan() -> int:
    updates = src.list_updates()
    print(f"{updates['symbols_in_scope']} symbols; {len(updates['not_downloaded'])} never downloaded {updates['not_downloaded'][:10] or ''}")
    if src.block_status():
        print(f"BLOCKED: {src.block_status()}")
    if updates["count"]:
        with src.store() as db:
            for s in src.symbols():
                if s in updates["not_downloaded"]:
                    continue
                run = src.coverage(src.newest_run(db, s))
                notes = [n for n, on in ((run["status"], run["status"] != "ok"), (f"unclassified events {run['unclassified_events']}", run["unclassified_events"]),
                                         (f"{run['price_check_failed_days']} days with an unknown adjustment", run["price_check_failed_days"]),
                                         (f"no price on {run['incomplete_days']}", run["incomplete_days"])) if on]
                if notes:
                    print(f"  {s}: {'; '.join(notes)}")
            last = db.execute("SELECT max(trade_date), max(obtained_date) FROM bar").fetchone()
        print(f"prices until {last[0]}, obtained {last[1]}; the store has {src.store_path().stat().st_size / 1e6:.0f} MB")
    return 0


def review(since: date | None) -> None:
    found = src.review(since)
    print(f"{len(found)} days since {since or src.REVIEWED_UNTIL} that may be an event upstream does not list (spin-off, split) or lists as cash"
          + (". Look each one up (8-K, 10-K, announcement); add real events to app/us_price_events.csv:" if found else ""))
    for x in found:
        print(f"  {x['symbol']} {x['trade_date']}: {x['reason']} {x['size']:+.1%}")


def rates() -> int:
    try:
        print(f"exchange rates until {us_fx_source.download()}")
    except UpstreamFetchError as exc:
        print(f"{exc}\nThe valuation uses the rates stored before, if there are any.", file=sys.stderr)
        return 1
    return 0


def _compute(symbol: str) -> tuple[str, dict | str]:
    try:
        return symbol, us_valuation.compute(symbol)
    except LookupError as exc:
        return symbol, str(exc)


def valuation(symbols: list[str]) -> int:
    began, failed, days, jumps = time.time(), [], 0, {}
    with ProcessPoolExecutor(WORKERS) as pool:
        for symbol, result in pool.map(_compute, [s for s in symbols if s not in src.ETFS]):
            if isinstance(result, str):
                failed.append(symbol)
                print(f"{symbol}: no valuation: {result}")
                continue
            days += result["valuation"]
            if result["share_jumps"]:
                jumps[symbol] = result["share_jumps"]
    print(f"valuation: {days} new or changed days in {time.time() - began:.0f} s, {len(failed)} without {failed or ''}")
    if jumps:
        print("Share counts that changed by over 30% for no known reason. A merger paid with shares belongs in app/us_price_events.csv:")
        for symbol, found in jumps.items():
            print(f"  {symbol}: " + ", ".join(f"{day} x{ratio}" for day, ratio in found))
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=["plan", "download", "rates", "valuation", "review", "clear-block"], default="plan")
    parser.add_argument("symbols", nargs="*")
    args = parser.parse_args(argv)
    if args.command == "clear-block":
        print(f"was: {src.block_status()}")
        src.clear_block()
        return 0
    if args.command == "plan":
        return plan()
    if args.command == "rates":
        return rates()
    if args.command == "review":
        review(date.fromisoformat(args.symbols[0]) if args.symbols else None)
        return 0
    symbols = [s.upper() for s in args.symbols] or src.symbols()
    unknown = set(symbols) - set(src.symbols())
    if unknown:
        parser.error(f"not in the list: {', '.join(sorted(unknown))}")
    code = 0
    if args.command == "download":
        try:
            result = src.download_all(symbols, time.sleep, lambda text: print(text, flush=True))
        except src.YahooRefused as exc:
            print(exc, file=sys.stderr)
            return 2
        print(f"{result['changed']} new or changed days; failed: {result['failed'] or 'none'}")
        symbols = [s for s in symbols if s not in result["failed"]]
        code = 1 if result["failed"] else 0
    if args.command == "download":
        review(None)
        code = rates() or code
    return valuation(symbols) or code


if __name__ == "__main__":
    raise SystemExit(main())
