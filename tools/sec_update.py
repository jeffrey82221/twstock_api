"""Download SEC EDGAR data for the companies of app/sec_companies.csv. Nothing schedules it.

    python tools/sec_update.py                      # how many companies are missing or old, and what it would cost
    python tools/sec_update.py download [TICKER ...]  # download them; --max-age-hours 24 skips what is newer
    python tools/sec_update.py clear-block          # after a person has looked at why the SEC refused

Then fill the database: crawl_insert_filtered on `sec_update_list` (db/poc/README.md).
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import sec_client, sec_edgar_source as src  # noqa: E402
from app.errors import UpstreamFetchError  # noqa: E402

WORKERS = 4


def _due(tickers: list[str], max_age_hours: float) -> list[src.ScopeCompany]:
    rows = [r for r in src.scope().values() if not tickers or r.ticker in tickers]
    unknown = set(tickers) - {r.ticker for r in rows}
    if unknown:
        raise SystemExit(f"not in {src.SCOPE_FILE.name}: {', '.join(sorted(unknown))}")
    checked = {r.cik: src.last_checked(r.cik) for r in rows}
    return [r for r in rows if checked[r.cik] is None
            or (src._now() - checked[r.cik]).total_seconds() > max_age_hours * 3600]


async def _download(rows: list[src.ScopeCompany]) -> int:
    queue, failed, started = list(reversed(rows)), [], time.time()

    async def worker():
        while queue:
            row = queue.pop()
            try:
                new = await src.download(row.cik)
                print(f"{row.ticker}: {new} new filings", flush=True)
            except sec_client.SecBlocked:
                queue.clear()
                raise
            except (UpstreamFetchError, src.NoData) as exc:
                failed.append(row.ticker)
                print(f"{row.ticker}: FAILED {exc}", flush=True)

    await asyncio.gather(*(worker() for _ in range(WORKERS)))
    size = sum(p.stat().st_size for p in src.STORE_DIR.rglob("*") if p.is_file())
    print(f"{len(rows) - len(failed)} done, {len(failed)} failed {failed or ''} in {time.time() - started:.0f} s; "
          f"{src.STORE_DIR} holds {size / 1e6:.0f} MB")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=["plan", "download", "clear-block"], default="plan")
    parser.add_argument("tickers", nargs="*")
    parser.add_argument("--max-age-hours", type=float, default=24)
    args = parser.parse_args()
    if args.command == "clear-block":
        print(f"was: {sec_client.block_status()}")
        sec_client.clear_block()
        return 0
    rows = _due([t.upper() for t in args.tickers], args.max_age_hours)
    if args.command == "plan":
        print(f"{len(rows)} of {len(src.scope())} companies to download: about {3 * len(rows)} requests the first time, "
              f"{2 * len(rows)} later, at most {1 / sec_client.MIN_INTERVAL_S:.0f} a second")
        return 0
    try:
        return asyncio.run(_download(rows))
    except (sec_client.SecBlocked, sec_client.SecNotConfigured) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
