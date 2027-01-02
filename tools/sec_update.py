"""Download SEC EDGAR data for the companies of app/sec_companies.csv. Nothing schedules it.

    python tools/sec_update.py                      # how many companies are missing or old, and what it would cost
    python tools/sec_update.py download [TICKER ...]  # download them; --max-age-hours 24 skips what is newer
    python tools/sec_update.py download --sp500     # the members of the S&P 500 since 2019 (app/sp500_ciks.csv) instead
    python tools/sec_update.py covers               # what `download` has not: share counts by class, the numbers of some 20-F
    python tools/sec_update.py aliases              # English names of the Taiwan-listed companies (one 100 MB file)
    python tools/sec_update.py mentions             # search the filings for them, and read the documents found
    python tools/sec_update.py agreements           # the Item 1.01 section of every 8-K that has one
    python tools/sec_update.py annual               # Item 1 and Exhibit 21 of every 10-K; the documents stay in the cache
    python tools/sec_update.py clear-block          # after a person has looked at why the SEC refused

`covers`, `mentions`, `agreements` and `annual` need `download` first, `mentions` also `aliases`. Stopped halfway, they go on where they were.
Then fill the database: crawl_insert_filtered on `sec_update_list`, `sec_text_update_list` and `sec_annual_update_list` (db/poc/README.md).
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import sec_aliases, sec_annual_filings as annual, sec_client, sec_cover_pages as covers, sec_edgar_source as src, sec_filing_text as text, sec_statement_pages as statements  # noqa: E402
from app.errors import UpstreamFetchError  # noqa: E402

WORKERS = 4
SAVE_EVERY = 100
ANNUAL_INTERVAL_S = 0.5            # `annual` sends thousands of requests: at most 2 a second


def _due(tickers: list[str], max_age_hours: float, sp500: bool = False) -> list[src.ScopeCompany]:
    members = {r.cik for r in src.index_companies()}
    scope = [r for r in src.companies().values() if r.cik in members] if sp500 else list(src.scope().values())
    rows = [r for r in scope if not tickers or r.ticker in tickers]
    unknown = set(tickers) - {r.ticker for r in rows}
    if unknown:
        raise SystemExit(f"not in {(src.INDEX_FILE if sp500 else src.SCOPE_FILE).name}: {', '.join(sorted(unknown))}")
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


async def _in_batches(todo: list, read, save) -> None:
    """Read SAVE_EVERY at a time with WORKERS workers; what was read is saved even when the SEC refuses the rest."""
    started = time.time()
    for at in range(0, len(todo), SAVE_EVERY):
        queue, done = list(reversed(todo[at:at + SAVE_EVERY])), []

        async def worker():
            while queue:
                done.append(await read(queue.pop()))

        try:
            async with asyncio.TaskGroup() as group:
                for _ in range(WORKERS):
                    group.create_task(worker())
        except* (sec_client.SecBlocked, sec_client.SecNotConfigured, sec_client.SecRequestLimit) as refused:
            raise refused.exceptions[0] from None
        finally:
            save(done)
        print(f"{min(at + SAVE_EVERY, len(todo))}/{len(todo)} in {time.time() - started:.0f} s", flush=True)


async def _covers() -> int:
    todo = [(cik, accession) for cik in src.scope() if src.last_checked(cik) for accession in covers.plan(cik)]
    empty = 0
    print(f"{len(todo)} cover pages to read", flush=True)

    async def read(row):
        return row, await covers.read(*row)

    def save(done):
        nonlocal empty
        by_cik = {}
        for (cik, accession), entry in done:
            by_cik.setdefault(cik, {})[accession] = entry
            empty += not entry["counts"]
        for cik, entries in by_cik.items():
            covers.store(cik, entries)

    await _in_batches(todo, read, save)
    print(f"{len(todo) - empty} with a share count, {empty} without")

    todo = [(cik, accession) for cik in src.scope() if src.last_checked(cik) for accession in statements.plan(cik)]
    print(f"{len(todo)} annual reports without numbers upstream", flush=True)

    async def read_statements(row):
        return row, await statements.read(*row)

    def save_statements(done):
        for (cik, accession), rows in done:
            statements.store(cik, {accession: rows})
            print(f"{src.scope()[cik].ticker}: {len(rows)} numbers")

    await _in_batches(todo, read_statements, save_statements)
    return 0


async def _aliases() -> int:
    rows = await sec_aliases.download_registry()
    changed = sec_aliases.save(text.alias_folder(), src.taipei_today().isoformat(), rows)
    names = text.aliases()
    listed = await sec_aliases.load_basic_table()
    print(f"{len(rows)} legal names from the registry{'' if changed else ' (unchanged)'}; {len(names)} names of "
          f"{len({a.stock_id for a in names})} companies to search; no name for: "
          f"{', '.join(sorted(set(listed) - {a.stock_id for a in names})) or 'none'}")
    return 0


async def _mentions() -> int:
    today, new, unread = src.taipei_today(), 0, []
    try:
        matcher, todo, state = await text.plan_mentions(today)
    except UpstreamFetchError as exc:
        print(f"the search did not answer completely, so nothing counts as searched: {exc}", file=sys.stderr)
        return 1
    print(f"{len(matcher.names)} names searched; {len(todo)} documents to read", flush=True)

    def save(entries):
        nonlocal new
        new += text.store_mentions(entries, today)
        unread.extend(e["url"] for e in entries if e["problem"])

    await _in_batches(todo, lambda row: text.read_mentions(row, matcher), save)
    text.finish_mentions(state, today)
    print(f"{new} new sentences; {len(unread)} documents could not be read", *unread[:20], sep="\n")
    return 0


async def _agreements() -> int:
    todo, today, statuses = text.plan_agreements(), src.taipei_today(), {}
    print(f"{len(todo)} reports with Item {text.AGREEMENT_ITEM} to read", flush=True)

    async def read(row):
        return row, await text.fetch_agreement(row[1])

    def save(done):
        by_cik = {}
        for (cik, filing), result in done:
            by_cik.setdefault(cik, {})[filing["accession_number"]] = result
            statuses[result["status"]] = statuses.get(result["status"], 0) + 1
        for cik, rows in by_cik.items():
            text.store_agreements(cik, rows, today)

    await _in_batches(todo, read, save)
    print(statuses)
    return 1 if statuses.get("download_failed") else 0


async def _annual() -> int:
    todo, today, statuses = annual.plan(), src.taipei_today(), {}
    print(f"{len(todo)} annual reports to read: at most {3 * len(todo)} requests, fewer for documents in the cache", flush=True)
    sec_client.MIN_INTERVAL_S = max(sec_client.MIN_INTERVAL_S, ANNUAL_INTERVAL_S)

    async def read(row):
        return row, await asyncio.to_thread(annual.read_parts, await annual.read_filing(*row))

    def save(done):
        by_cik = {}
        for (cik, accession), entry in done:
            by_cik.setdefault(cik, {})[accession] = entry
            for part in annual.PARTS:
                key = f"{part}: {entry[part]['status']}"
                statuses[key] = statuses.get(key, 0) + 1
        for cik, entries in by_cik.items():
            annual.store(cik, entries, today)

    await _in_batches(todo, read, save)
    print(*(f"{n:6} {key}" for key, n in sorted(statuses.items())), sep="\n")
    return 1 if any(key.endswith("download_failed") for key in statuses) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=["plan", "download", "covers", "aliases", "mentions", "agreements", "annual", "clear-block"], default="plan")
    parser.add_argument("tickers", nargs="*")
    parser.add_argument("--max-age-hours", type=float, default=24)
    parser.add_argument("--sp500", action="store_true")
    args = parser.parse_args()
    if args.command == "clear-block":
        print(f"was: {sec_client.block_status()}")
        sec_client.clear_block()
        return 0
    if args.command in ("covers", "aliases", "mentions", "agreements", "annual"):
        try:
            return asyncio.run({"covers": _covers, "aliases": _aliases, "mentions": _mentions, "agreements": _agreements, "annual": _annual}[args.command]())
        except (UpstreamFetchError, src.NoData) as exc:
            print(exc, file=sys.stderr)
            return 2
    rows = _due([t.upper() for t in args.tickers], args.max_age_hours, args.sp500)
    if args.command == "plan":
        print(f"{len(rows)} companies to download: about {3 * len(rows)} requests the first time, "
              f"{2 * len(rows)} later, at most {1 / sec_client.MIN_INTERVAL_S:.0f} a second")
        return 0
    try:
        return asyncio.run(_download(rows))
    except (sec_client.SecBlocked, sec_client.SecNotConfigured) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
