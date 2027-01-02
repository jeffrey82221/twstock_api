"""CI groups for the live test suites (tests/live_sql and tests/upstream).

Both suites call real upstreams (TWSE, TPEx, FinMind, TAIFEX ...; never mopsov, see tests/conftest.py). Run as one
job, a timeout at any single source failed the whole suite. CI now runs one job per
group (the matrix in `.github/workflows/test-all.yml`), so a failing source fails only
its own job, and only that job needs a rerun.

How it works:
- `live_sql_group(view)` and `upstream_group(test_name)` map a test to a group: the
  first matching rule wins, and anything unmatched falls into "other", so a new view or
  contract test is never silently left out of CI.
- `tests/conftest.py` deselects tests whose group differs from the env var
  `LIVE_SQL_GROUP` / `UPSTREAM_GROUP` (unset = run everything, the local default).
- `tests/pipeline/test_ci_groups.py` checks the workflow matrices list exactly these
  groups.

To add a source: add a rule here and the group name to the matching matrix.
"""
from __future__ import annotations

import re

# (group, regex on the view name, i.e. the db/poc file name without ".sql")
LIVE_SQL_RULES: list[tuple[str, str]] = [
    ("us-trade", r"us_trade"),                # needs CENSUS_API_KEY; skipped as NOT VERIFIED without it
    ("comtrade", r"comtrade"),
    ("openfun", r"openfun"),                   # needs OPENFUN_TOKEN; skipped as NOT VERIFIED without it
    ("sec-annual", r"^(raw_)?sec_(annual|business|subsidiary)"),   # same
    ("sec", r"^(raw_)?sec_"),                  # needs SEC_USER_AGENT; skipped as NOT VERIFIED without it
    ("finnhub", r"finnhub"),                   # needs FINNHUB_API_KEY; skipped as NOT VERIFIED without it
    ("us-history", r"us_history|sp500"),       # files are downloaded by hand: synthetic data (tests/us_history_data.py)
    ("us-listed", r"us_listed"),               # the SEC list is not downloaded for it: synthetic data (tests/us_listed_data.py)
    ("us-stock", r"us_stock"),                 # Yahoo is never read in CI: synthetic data (tests/us_stock_data.py)
    ("us-macro", r"us_macro"),
    ("factory", r"factory"),
    ("material-info", r"material_info"),
    ("taifex", r"taifex|taiwan_vix"),
    ("valuation", r"valuation"),
    ("dividend", r"dividend"),
    ("revenue", r"revenue"),
    ("financials", r"financial|mops_quarterly"),
    ("ohlcv", r"ohlcv"),
    ("institutional", r"institutional|foreign_ownership|sbl"),
    ("news", r"news"),
    ("chain", r"chain"),
    ("company", r"company|listed"),
]

# (group, regex on the test function name)
UPSTREAM_RULES: list[tuple[str, str]] = [
    ("us-trade", r"us_trade"),
    ("comtrade", r"comtrade"),
    ("openfun", r"^test_openfun_"),
    ("sec", r"^test_sec_"),
    ("finnhub", r"finnhub"),
    ("us-macro", r"us_macro"),
    ("factory", r"factory"),
    ("material-info", r"material_info"),
    ("taifex-download", r"taifex_download"),  # optional source, usually behind a Cloudflare challenge
    ("taifex", r"taifex|taiwan_vix"),
    ("finmind", r"finmind"),
    ("yfinance", r"yfinance"),
    ("gcis", r"gcis"),
    ("chain", r"ic_chain"),
    ("market", r"ohlcv|institutional|foreign_ownership|valuation"),
    ("twse-tpex", r"twse|tpex"),
]

OTHER = "other"

# Most tests one CI job may hold. A group past its cap fails test-ci-coverage
# (tools/ci_coverage.py): split it into two rules, so one slow upstream never again
# fails (and reruns) a large share of the suite.
LIVE_SQL_MAX_PER_GROUP = 20
UPSTREAM_MAX_PER_GROUP = 8


def _match(rules: list[tuple[str, str]], name: str) -> str:
    for group, pattern in rules:
        if re.search(pattern, name):
            return group
    return OTHER


def live_sql_group(view: str) -> str:
    return _match(LIVE_SQL_RULES, view.removesuffix(".sql"))


def upstream_group(test_name: str) -> str:
    return _match(UPSTREAM_RULES, test_name.split("[", 1)[0])


def live_sql_groups() -> list[str]:
    return [g for g, _ in LIVE_SQL_RULES] + [OTHER]


def upstream_groups() -> list[str]:
    return [g for g, _ in UPSTREAM_RULES] + [OTHER]
