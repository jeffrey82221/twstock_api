"""Collect the current 重大訊息 file of TWSE (上市) and TPEx (上櫃) OpenAPI into the archive.

Run it once a day after the files are replaced (about 05:24 Taipei time), at the latest before the next replacement:
the OpenAPI serves only the previous day. A rerun without new announcements writes nothing.

    python tools/collect_material_info.py          # both markets
    python tools/collect_material_info.py --status # only show what is stored and what is missing

The archive is MATERIAL_INFO_ARCHIVE_DIR (default ~/.local/share/twstock_api/material_info). The API must read the
same directory.

Exit codes: 0 everything expected is stored; 1 a market could not be read; 2 the read worked, but the latest expected
day is still missing (the OpenAPI has not replaced its file yet: run again later the same day).
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import material_info_source as source  # noqa: E402


async def _collect() -> bool:
    ok = True
    for market in source.URLS:
        result = await source.collect(market)
        print(" ".join(f"{k}={v}" for k, v in result.items()))
        ok = ok and result["status"] != "failed"
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--status", action="store_true", help="do not contact the OpenAPI")
    args = parser.parse_args()
    ok = True if args.status else asyncio.run(_collect())
    coverage = source.coverage()
    print(f"archive={source.archive_dir()} start={coverage['start_date']} expected_through={coverage['expected_through']}")
    for m in coverage["markets"]:
        missed, pending = (" ".join(map(str, m[k])) or "-" for k in ("missed_dates", "pending_dates"))
        print(f"{m['market']}: {m['collected_days']} days {m['first_date']}..{m['last_date']} missed: {missed} pending: {pending}")
    if not ok:
        return 1
    return 2 if any(m["pending_dates"] for m in coverage["markets"]) else 0


if __name__ == "__main__":
    sys.exit(main())
