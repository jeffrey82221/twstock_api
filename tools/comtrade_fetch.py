"""Download UN Comtrade data into the local store (app/comtrade_source.py). Run by hand; nothing schedules it.

    python tools/comtrade_fetch.py                       # what is new, and how many requests it takes (2 requests)
    python tools/comtrade_fetch.py --download            # fetch it
    python tools/comtrade_fetch.py --download --frequency M --from 202401 --to 202612

Needs COMTRADE_API_KEY (environment or envs/.env). Only datasets with a new release are downloaded. Each block of up to
12 periods is stored whole or not at all: after an error or a used-up quota, run the same command again.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import comtrade_source as source  # noqa: E402
from app.errors import UpstreamFetchError, UpstreamQuotaError  # noqa: E402

SECONDS_PER_REQUEST = 20


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--download", action="store_true", help="fetch and store (default: only show the plan)")
    parser.add_argument("--frequency", choices=["A", "M"], help="A annual, M monthly (default: both)")
    parser.add_argument("--from", dest="start", help="first period, 2019 or 201901")
    parser.add_argument("--to", dest="end", help="last period")
    args = parser.parse_args(argv)
    if (args.start or args.end) and not args.frequency:
        parser.error("--from / --to need --frequency")
    try:
        for frequency in [args.frequency] if args.frequency else ["A", "M"]:
            plan = source.make_plan(frequency, args.start, args.end)
            left = source.requests_left()
            print(f"{frequency}: {len(plan.needed)} new or revised datasets, about {plan.requests} requests "
                  f"({plan.requests * SECONDS_PER_REQUEST // 60} min); {left} of {source.DAILY_LIMIT} requests left today", flush=True)
            if plan.waiting:
                print(f"  already stored today, changed again, left for another day: {', '.join(plan.waiting)}")
            if args.download:
                result = source.download(plan, lambda text: print(f"  {text}", flush=True))
                if result["no_data_returned"]:
                    print(f"  listed as released but without data: {', '.join(result['no_data_returned'])}")
    except UpstreamQuotaError as exc:
        print(f"stopped: {exc}", file=sys.stderr)
        return 3
    except UpstreamFetchError as exc:
        print(f"failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
