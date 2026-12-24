"""Download mopsov.twse.com.tw pages to the local cache, so that a database crawl afterwards reads them from disk.

    python tools/mopsov_prefetch.py revenue --from 2022-11 --to 2024-12               # show pages and time only
    python tools/mopsov_prefetch.py revenue --from 2022-11 --to 2024-12 --download    # download

Kinds (the period is the data period; YYYY, YYYY-MM or YYYY-MM-DD, both ends included):

    revenue          monthly revenue, one page per market and month. A TTM needs the 26 months up to the queried one.
    quarterly        quarterly statements, two pages per market and quarter. Q2–Q4 also need the quarter before.
    annual           financial analysis and audited statements, four pages per market and year (two are Q4 balance
                     sheets: this year's and last year's, shared between years)
    material-info    material information, one page per calendar day, all markets
    product-filers   who filed product revenue, two requests per market and month
    product-detail   product revenue, one request per company and month; run product-filers first

Without --download nothing is sent. Pages already on disk are skipped, so running the same command again after Ctrl-C
or a failure continues where it stopped. A block page stops the download and every other mopsov request on this
machine (exit code 3); report it, do not work around it. Then:

    python tools/mopsov_prefetch.py status        # blocked or not, and where the cache is
    python tools/mopsov_prefetch.py clear-block   # after a person has checked

`import-cache` copies pages that older versions kept in /tmp. Rules: verify_questions/README.md §8.4.
"""
from __future__ import annotations

import argparse
import asyncio
import re
import shutil
import sys
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterator, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import (  # noqa: E402
    mops_annual_statements as annual, mops_financial_analysis as analysis, mops_material_info_source as material,
    mops_quarterly_financials as quarterly, mopsov_client, pit, sources,
)
from app.errors import UpstreamFetchError  # noqa: E402

MARKETS = ("sii", "otc")
MAX_CONSECUTIVE_FAILURES = 3
EXIT_FAILED, EXIT_BLOCKED = 1, 3


@dataclass
class Page:
    label: str
    path: Path
    final_on: date
    load: Callable[[], Awaitable[Any]]
    requests: int = 1

    @property
    def cached(self) -> bool:
        return not mopsov_client.is_stale(self.path, self.final_on)


def parse_period(text: str) -> tuple[date, date]:
    """First and last day of YYYY, YYYY-MM or YYYY-MM-DD."""
    match = re.fullmatch(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?", text)
    if not match:
        raise argparse.ArgumentTypeError(f"{text!r} is not YYYY, YYYY-MM or YYYY-MM-DD")
    year, month, day = (int(g) if g else None for g in match.groups())
    try:
        if day:
            return date(year, month, day), date(year, month, day)
        return date(year, month or 1, 1), pit.month_end(year, month or 12)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{text!r}: {exc}") from exc


def _months(start: date, end: date) -> Iterator[tuple[int, int]]:
    """Months from newest to oldest."""
    year, month = end.year, end.month
    while (year, month) >= (start.year, start.month):
        yield year, month
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)


async def _required(work: Awaitable[Any]) -> None:
    if await work is None:                    # these adapters record the error and return None
        raise UpstreamFetchError("download failed (reason in the log line above)")


def revenue_pages(start: date, end: date, markets: tuple[str, ...], today: date) -> list[Page]:
    return [Page(f"revenue {market} {y}-{m:02d}", sources._revenue_page_path(market, y - 1911, m),
                 sources._monthly_final_on(y, m), lambda k=market, y=y, m=m: sources._fetch_mops_revenue_page(k, y - 1911, m))
            for y, m in _months(start, end) for market in markets
            if (y, m) >= sources.MOPS_REVENUE_FIRST_MONTH[market] and pit.revenue_available_date(y, m) <= today]


def quarterly_pages(start: date, end: date, markets: tuple[str, ...], today: date) -> list[Page]:
    pages = []
    for y, m in _months(max(start, date(2013, 1, 1)), end):
        q = m // 3
        # the general deadline: most companies have filed by then
        if m % 3 or pit.quarterly_available_date(y, q, financial=False) > today:
            continue
        for market in markets:
            for kind in ("operating", "income"):
                pages.append(Page(
                    f"quarterly {kind} {market} {y}Q{q}", quarterly._cache_path(kind, market, y - 1911, q),
                    mopsov_client.fiscal_final_on(pit.quarter_end(y, q)),
                    lambda a=(kind, market, y - 1911, q): _required(quarterly._fetch(*a))))
    return pages


def annual_pages(start: date, end: date, markets: tuple[str, ...], today: date) -> list[Page]:
    pages: dict[str, Page] = {}
    for year in range(end.year, max(start.year, analysis.FA_MIN_YEAR) - 1, -1):
        if pit.quarterly_available_date(year, 4) > today:
            continue
        for market in markets:
            tw = year - 1911
            page = Page(f"annual analysis {market} {year}", analysis._cache_path(market, tw),
                        annual.fiscal_year_final_on(tw), lambda a=(market, tw): analysis._fetch_mops_t51sb02(*a))
            pages[page.label] = page
            for kind, y in (("income", tw), ("balance", tw), ("balance", tw - 1)):
                page = Page(f"annual {kind} {market} {y + 1911}", annual._cache_path(kind, market, y),
                            annual.fiscal_year_final_on(y), lambda a=(kind, market, y): _required(annual.fetch_summary(*a)))
                pages.setdefault(page.label, page)
    return list(pages.values())


def material_info_pages(start: date, end: date, markets: tuple[str, ...], today: date) -> list[Page]:
    first, last = max(start, material.MIN_DATE), min(end, today - timedelta(days=1))   # today is not complete yet
    days = [last - timedelta(days=n) for n in range((last - first).days + 1)]
    # A day's file is only written after the day ended, so it is always final.
    return [Page(f"material-info {day}", material._cache_path(day), day, lambda d=day: material.load_day(d)) for day in days]


def _filer_months(start: date, end: date, today: date) -> list[str]:
    return [sources._to_minguo_ym(y, m) for y, m in _months(start, end) if pit.revenue_available_date(y, m) <= today]


async def _load_filers(ym: str, market: str) -> None:
    async with mopsov_client.new_client(timeout=30.0, headers=sources._MOPS_HEADERS) as client:
        await sources._fetch_filer_list(client, ym, market)


def product_filer_pages(start: date, end: date, markets: tuple[str, ...], today: date) -> list[Page]:
    return [Page(f"product-filers {market} {ym}", sources._filer_list_path(ym, market), sources._minguo_ym_final_on(ym),
                 lambda a=(ym, market): _load_filers(*a), requests=2)
            for ym in _filer_months(start, end, today) for market in markets]


async def _load_detail(stock_id: str, ym: str, form_fields: dict, referer: str) -> None:
    async with mopsov_client.new_client(timeout=30.0, headers=sources._MOPS_HEADERS) as client:
        parsed = await sources._product_detail(client, stock_id, ym, form_fields, referer)
    if not (parsed.get("found") or parsed.get("no_data")):
        raise UpstreamFetchError("the detail page could not be parsed")


def product_detail_pages(start: date, end: date, markets: tuple[str, ...], today: date) -> list[Page]:
    pages, unknown = [], []
    for ym in _filer_months(start, end, today):
        for market in markets:
            filers = sources._cached_filer_list(ym, market)
            if filers is None:
                unknown.append(f"{market} {ym}")
                continue
            co_ids, form_fields, referer = filers
            pages += [Page(f"product-detail {stock} {ym}", sources._product_detail_path(ym, stock),
                           sources._minguo_ym_final_on(ym),
                           lambda a=(stock, ym, form_fields or {}, referer or sources.MOPS_T05ST08_URL): _load_detail(*a))
                      for stock in sorted(co_ids)]
    if unknown:
        print(f"NOT COUNTED: {len(unknown)} filer lists are not downloaded yet (first: {unknown[0]}). "
              "Run product-filers for the same period first.")
    return pages


KINDS: dict[str, Callable[..., list[Page]]] = {
    "revenue": revenue_pages, "quarterly": quarterly_pages, "annual": annual_pages,
    "material-info": material_info_pages, "product-filers": product_filer_pages, "product-detail": product_detail_pages,
}


def _duration(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return f"{seconds:.0f} s"
    return f"{minutes} min" if minutes < 90 else f"{seconds / 3600:.1f} h"


async def download(pages: list[Page]) -> int:
    """Download in order. Returns the process exit code."""
    total, done, failed, streak = sum(p.requests for p in pages), 0, [], 0
    started = time.monotonic()
    for number, page in enumerate(pages, 1):
        try:
            await page.load()
        except mopsov_client.MopsovBlocked as exc:
            print(f"BLOCKED at {page.label}: {exc}\n{number - 1 - len(failed)} of {len(pages)} pages saved.")
            return EXIT_BLOCKED
        except mopsov_client.MopsovStop:
            raise
        except Exception as exc:  # noqa: BLE001 - one bad page must not lose the rest; it is listed and retried by a rerun
            failed.append(page.label)
            streak += 1
            print(f"[{number}/{len(pages)}] FAILED {page.label}: {exc}")
            if streak >= MAX_CONSECUTIVE_FAILURES:
                print(f"{streak} failures in a row: stopped. Check the site by hand before running again.")
                break
        else:
            streak = 0
            done_requests = sum(p.requests for p in pages[:number])
            left = (total - done_requests) * (time.monotonic() - started) / done_requests
            print(f"[{number}/{len(pages)}] {page.label}  about {_duration(left)} left", flush=True)
            done += 1
    print(f"{done} pages saved, {len(failed)} failed, {len(pages) - done - len(failed)} not tried.")
    if failed:
        print("Failed: " + ", ".join(failed) + "\nRun the same command again to retry them.")
    return EXIT_FAILED if failed else 0


OLD_CACHES = {
    Path("/tmp/valuation_cache/mops_quarterly"): lambda: quarterly.CACHE_ROOT,
    Path("/tmp/valuation_cache/mops_annual_statements"): lambda: annual.CACHE_ROOT,
    Path("/tmp/valuation_cache/mops_t51sb02"): lambda: analysis.CACHE_ROOT,
    Path("/tmp/mops_material_info_cache/v2"): lambda: material.CACHE_ROOT,
}


def import_cache() -> int:
    """Copy, never move. Empty tables are left out: older versions saved a "too many queries" page as an empty table."""
    import gzip
    import json

    copied = skipped = 0
    for old, new_root in OLD_CACHES.items():
        for source in sorted(old.rglob("*.json.gz")):
            target = new_root() / source.relative_to(old)
            try:
                with gzip.open(source, "rt", encoding="utf-8") as handle:
                    payload = json.load(handle)
            except (OSError, EOFError, ValueError):
                payload = None
            if target.exists() or payload is None or payload == {}:
                skipped += 1
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)      # keeps the time saved, which decides whether the page is final
            copied += 1
    print(f"{copied} pages copied to {mopsov_client.CACHE_DIR}, {skipped} skipped (already there, empty or unreadable).")
    return 0


def main(argv: Optional[list[str]] = None, today: Optional[date] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for kind in KINDS:
        sub = commands.add_parser(kind)
        sub.add_argument("--from", dest="start", required=True, type=parse_period)
        sub.add_argument("--to", dest="end", required=True, type=parse_period)
        if kind != "material-info":
            sub.add_argument("--market", choices=(*MARKETS, "all"), default="all")
        sub.add_argument("--download", action="store_true", help="really download; without it only show the plan")
    for name in ("status", "clear-block", "import-cache"):
        commands.add_parser(name)
    args = parser.parse_args(argv)

    if args.command == "clear-block":
        mopsov_client.clear_block()
    if args.command == "import-cache":
        return import_cache()
    blocked = mopsov_client.block_status()
    if args.command in ("status", "clear-block"):
        print(f"cache: {mopsov_client.CACHE_DIR}")
        print(f"BLOCKED since {blocked['at']}: {blocked['reason']} ({blocked['url']})" if blocked else "not blocked")
        return EXIT_BLOCKED if blocked else 0

    market = getattr(args, "market", "all")
    pages = KINDS[args.command](args.start[0], args.end[1], MARKETS if market == "all" else (market,), today or date.today())
    todo = [p for p in pages if not p.cached]
    requests = sum(p.requests for p in todo)
    print(f"{args.command}: {len(pages)} pages in the period, {len(pages) - len(todo)} already on disk, "
          f"{len(todo)} to download = {requests} requests, about {_duration(mopsov_client.estimate_seconds(requests))}. "
          "Periods whose filing deadline has not passed are left out.")
    if blocked:
        print(f"BLOCKED since {blocked['at']}: {blocked['reason']}. Nothing can be downloaded.")
        return EXIT_BLOCKED
    if not args.download:
        print("Nothing was sent. Add --download to download.")
        return 0
    try:
        return asyncio.run(download(todo))
    except KeyboardInterrupt:
        print("\nInterrupted. Saved pages are kept; run the same command to continue.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
