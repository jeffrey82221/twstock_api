"""The SEC's list of tickers and their CIK, one snapshot a day (app/us_listed_source.py). Nothing schedules it yet.

    python tools/us_listed_update.py                     # what is stored, and the days that were missed (no request)
    python tools/us_listed_update.py download            # read today's file: one request, about 0.5 MB, a few seconds
    python tools/us_listed_update.py import FILE --obtained-at 2027-01-02T15:21:40+08:00    # a copy saved earlier (.json or .json.gz)

A file that looks incomplete is not stored as a list but kept in the folder `rejected`, named by the time it was obtained. When a person
has checked that it is right, `import` it with --accept-drop, oldest first and before any later day is stored: it skips every limit
except that the list may not be empty. `download --accept-drop` does the same for the file of this moment.

`download` needs SEC_USER_AGENT. A second run on the same Taipei day sends nothing. Exit codes: 0 stored or already there, 1 failed
(run it again the same day), 2 the SEC refused: stop and look, see app/sec_client.py.
To run it every day: tools/us_listed_daily.plist.example. Then fill the database: `us_listed_check_list` (db/poc/README.md).
"""
from __future__ import annotations

import argparse
import asyncio
import gzip
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import sec_client, us_listed_source as src  # noqa: E402
from app.errors import UpstreamFetchError  # noqa: E402


def show(check: dict, new: bool) -> int:
    print(f"{check['obtained_date']}: {check['ticker_count']} tickers, {check['company_count']} companies, {check['exchanges']}; "
          f"{check['added_count']} added, {check['changed_count']} changed, {check['removed_count']} removed; "
          f"{check['missed_days']} days missed before it{'' if new else ' (already stored, nothing done)'}")
    return 0


def plan() -> int:
    checks = src.list_checks()["checks"]
    for check in checks[-10:]:
        show(check, True)
    missed = [(c["previous_date"], c["obtained_date"]) for c in checks if c["missed_days"]]
    print(f"{len(checks)} days stored in {src.STORE_DIR}; gaps: {missed or 'none'}; "
          f"rejected files to look at: {[p.name for p in src.rejected_files()] or 'none'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=["plan", "download", "import"], default="plan")
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--obtained-at", type=datetime.fromisoformat, help="when the copy was downloaded, with a time zone")
    parser.add_argument("--accept-drop", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "plan":
        return plan()
    try:
        if args.command == "download":
            return show(*asyncio.run(src.download(args.accept_drop)))
        if not args.file or not args.obtained_at or args.obtained_at.tzinfo is None:
            parser.error("import needs FILE and --obtained-at with a time zone")
        if args.obtained_at > src.taipei_now():
            parser.error("--obtained-at is in the future")
        content = args.file.read_bytes()
        content = gzip.decompress(content) if args.file.suffix == ".gz" else content
        return show(*src.store(content, args.obtained_at, args.accept_drop))
    except sec_client.SecBlocked as exc:
        print(exc, file=sys.stderr)
        return 2
    except (UpstreamFetchError, LookupError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
