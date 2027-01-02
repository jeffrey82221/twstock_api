"""US daily prices with companies that no longer trade, and the members of the S&P 500 since 1996. Run by hand; nothing schedules it.

    python tools/us_history_update.py                     # what is stored (no request)
    python tools/us_history_update.py download            # the pinned files: 1.2 GB once, then about 25 minutes of small queries
    python tools/us_history_update.py build               # files to the local store: about half a minute (no request)

The files are pinned to a version (app/us_history_files.py), so a second download asks nothing. Licences are named there. The
data stays on this machine: never in the repository, a pull request or a log. When a source refuses, everything stops. Do not
work around it.

After `build` look at the list it prints: companies whose prices end without a known reason, and splits that no price confirms.
Add what you find to app/us_history_endings.csv, app/us_history_events.csv or app/us_history_renames.csv and build again.
Then fill the database: `us_history_update_list` and `sp500_update_list` (db/poc/README.md).
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import us_history_files as files, us_history_source as src, us_price_source  # noqa: E402


def plan() -> int:
    updates = src.list_updates()
    print(f"{len({u['security_id'] for u in updates['updates']})} securities, {updates['count']} updates, "
          f"index members obtained on {[u['obtained_date'] for u in updates['sp500_updates']]}")
    needed = [files.prices_file(), *map(files.member_file, files.MEMBER_FILES), *map(files.dolt_file, files.DOLT_TABLES)]
    print(f"files missing: {[p.name for p in needed if not p.exists()] or 'none'}")
    return 0


def download() -> int:
    def say(text: str) -> None:
        print(text, flush=True)

    with httpx.Client(timeout=120) as client:
        try:
            files.download_members(client)
            say("index members: done")
            files.download_dolt(client, src.scope(us_price_source.symbols()), time.sleep, say)
            files.download_prices(client)
        except files.SourceRefused as exc:
            print(exc, file=sys.stderr)
            return 2
    return 0


def build() -> int:
    began = time.time()
    found = src.build(us_price_source.symbols())
    results = found["results"]
    print(f"{found['saved']} in {time.time() - began:.0f} s; {len(results)} securities, prices until {found['file_end']}")
    print(f"ends: {dict(Counter(r['coverage']['end_status'] for r in results))}")
    print(f"days on which the file repeats old closes: {found['stale']}")
    print(f"dividends: {dict(Counter(b['dividend_basis'] for r in results for b in r['bars'] if b['dividend_basis']))}; "
          f"{sum(r['coverage']['dividends_checked_until'] is not None for r in results)} securities checked against us_price_source")
    have = {b["trade_date"] for r in results for b in r["bars"]}
    print(f"trading days without any price: {[d for d in found['calendar'] if d not in have]}")
    for r in results:
        c = r["coverage"]
        if c["end_status"] == "ended_unknown":
            print(f"  {c['symbols'][-1]}: prices end on {c['last_date']}, reason unknown")
        if c["rejected_splits"]:
            print(f"  {c['symbols'][-1]}: listed splits that no price confirms {c['rejected_splits']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=["plan", "download", "build"], default="plan")
    return {"plan": plan, "download": download, "build": build}[parser.parse_args(argv).command]()


if __name__ == "__main__":
    raise SystemExit(main())
