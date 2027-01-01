"""Downloads for the US price history with delisted companies (app/us_history_source.py). Run by hand only
(tools/us_history_update.py download): nothing schedules it, CI never calls it, and no downloaded row enters the repository.

* Prices: one file on Hugging Face, a copy of the table `ohlcv` of DoltHub `post-no-preference/stocks`. The page of the
  copy names no licence. The database itself is CC BY-SA 4.0 (its LICENSE.md, read 2026-12-31): name the source, and
  share what is derived from it under the same licence.
* Splits, dividends and symbols: the SQL API of DoltHub, 1,000 rows an answer, all read as of one commit.
* Members of the S&P 500 since 1996: GitHub `fja05680/sp500`, MIT.

Every file is pinned to a version. A refused request (401, 403, 429, a page instead of data) stops the run.
"""
from __future__ import annotations

import csv
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import quote

import httpx

from .errors import UpstreamFetchError
from .local_dirs import STORES, local_dir

STORE_DIR = local_dir(STORES / "us_history", "US_HISTORY_DIR")

PRICES_VERSION = "de36a6a731b5ff46857146123d4624bed6e87419"
PRICES_SHA256 = "baae663fa581319d14865c6f6c38fd656ce9987ca3bc4af16fc31c0d5898baa4"
PRICES_URL = f"https://huggingface.co/datasets/siddharthmb/stocks-ohlcv/resolve/{PRICES_VERSION}/ohlcv.csv"
MEMBERS_VERSION = "6dbde3d1160add8a45ce407d226929854229f8c9"
MEMBERS_URL = f"https://raw.githubusercontent.com/fja05680/sp500/{MEMBERS_VERSION}/"
MEMBER_FILES = ("S&P 500 Historical Components.csv", "S&P 500 Ticker Intervals.csv", "inputs/sp500_changes.csv")
DOLT_VERSION = "coa4qsbemqkp2bhcmgoukf85k1nm171c"
DOLT_URL = "https://www.dolthub.com/api/v1alpha1/post-no-preference/stocks/master"

BYTES_PER_S = 12_000_000
PAUSE_S = 2.0
PAGE = 1000                     # rows in one answer of DoltHub
SYMBOLS_PER_QUERY = 60
TRIES = 3


class SourceRefused(UpstreamFetchError):
    """The source does not want to be asked. Do not ask again before a person has looked."""


def prices_file() -> Path:
    return STORE_DIR / "download" / f"hf_{PRICES_VERSION[:7]}" / "ohlcv.csv"


def member_file(name: str) -> Path:
    return STORE_DIR / "download" / f"sp500_{MEMBERS_VERSION[:7]}" / Path(name).name


def dolt_file(table: str) -> Path:
    return STORE_DIR / "download" / f"dolt_{DOLT_VERSION[:7]}" / f"{table}.csv"


def _check(response: httpx.Response, what: str) -> None:
    if response.status_code in (401, 402, 403, 429):
        raise SourceRefused(f"{what} refused: HTTP {response.status_code}")
    if response.status_code != 200 and response.status_code != 206:
        raise UpstreamFetchError(f"{what}: HTTP {response.status_code}")
    if "text/html" in response.headers.get("content-type", ""):
        raise SourceRefused(f"{what} answered with a web page")


def download_prices(client: httpx.Client, sleep: Callable[[float], None] = time.sleep) -> Path:
    """The whole file, continued where an earlier run stopped, and checked against its published SHA-256."""
    target = prices_file()
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".csv.part")
    done = part.stat().st_size if part.exists() else 0
    with client.stream("GET", PRICES_URL, headers={"Range": f"bytes={done}-"} if done else {}, follow_redirects=True) as response:
        if response.status_code != 416:             # 416: the part is already complete
            _check(response, "Hugging Face")
            with open(part, "ab" if response.status_code == 206 else "wb") as out:
                for chunk in response.iter_bytes(1 << 20):
                    out.write(chunk)
                    sleep(len(chunk) / BYTES_PER_S)
    digest = hashlib.sha256()
    with open(part, "rb") as handle:
        while block := handle.read(1 << 22):
            digest.update(block)
    if digest.hexdigest() != PRICES_SHA256:
        part.unlink()                               # a later run would continue the damaged file for ever
        raise UpstreamFetchError("Hugging Face: the file is not the expected one (SHA-256)")
    part.rename(target)
    return target


def download_members(client: httpx.Client, sleep: Callable[[float], None] = time.sleep) -> None:
    for name in MEMBER_FILES:
        target = member_file(name)
        if target.exists():
            continue
        response = client.get(MEMBERS_URL + quote(name))
        _check(response, "GitHub")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(response.content)
        sleep(PAUSE_S)


def _query(client: httpx.Client, sql: str, sleep: Callable[[float], None]) -> list[dict[str, Any]]:
    for n in range(1, TRIES + 1):
        try:
            response = client.get(DOLT_URL, params={"q": sql})
            _check(response, "DoltHub")
            answer = response.json()
            if answer.get("query_execution_status") not in ("Success", "RowLimit"):
                raise UpstreamFetchError(f"DoltHub: {str(answer.get('query_execution_message'))[:200]}")
            return answer["rows"]
        except SourceRefused:
            raise
        except (httpx.TransportError, UpstreamFetchError, json.JSONDecodeError) as exc:
            if n == TRIES:
                raise UpstreamFetchError(f"DoltHub failed {TRIES} times: {exc}") from exc
            sleep(15 * n)
    raise AssertionError("unreachable")


def _literal(symbol: str) -> str:
    if not symbol.replace(".", "").replace("-", "").replace("$", "").isalnum():
        raise ValueError(f"not a symbol: {symbol!r}")
    return f"'{symbol}'"


DOLT_TABLES = {                 # table: columns, first column after the symbol in the key, extra condition
    "split": ("act_symbol,ex_date,to_factor,for_factor", "ex_date", ""),
    "dividend": ("act_symbol,ex_date,amount", "ex_date", " AND ex_date >= '2011-01-01'"),
    "symbol": ("act_symbol,security_name,listing_exchange,is_etf,last_seen", "", ""),
}


def download_dolt(client: httpx.Client, symbols: Iterable[str], sleep: Callable[[float], None] = time.sleep,
                  progress: Callable[[str], None] = lambda text: None) -> None:
    """Rows of the symbols asked for. Symbols read by an earlier run of the same version are not asked again."""
    for table, (columns, second, condition) in DOLT_TABLES.items():
        target, asked_file = dolt_file(table), dolt_file(table).with_suffix(".symbols")
        target.parent.mkdir(parents=True, exist_ok=True)
        asked = set(asked_file.read_text().split()) if asked_file.exists() else set()
        todo = sorted(set(symbols) - asked)
        names = columns.split(",")
        for i in range(0, len(todo), SYMBOLS_PER_QUERY):
            batch, rows = todo[i:i + SYMBOLS_PER_QUERY], []
            within, order = ",".join(map(_literal, batch)), "act_symbol" + (f",{second}" if second else "")
            after = ""
            while True:
                page = _query(client, f"SELECT {columns} FROM `{table}` AS OF '{DOLT_VERSION}' WHERE act_symbol IN ({within}){condition}{after} "
                                      f"ORDER BY {order} LIMIT {PAGE}", sleep)
                rows += page
                sleep(PAUSE_S)
                if len(page) < PAGE:
                    break
                last = page[-1]
                key = _literal(last["act_symbol"])
                after = f" AND (act_symbol > {key} OR (act_symbol = {key} AND {second} > '{last[second]}'))"
            new = not target.exists()
            with open(target, "a", encoding="utf-8", newline="") as out:
                writer = csv.DictWriter(out, names, extrasaction="ignore")
                if new:
                    writer.writeheader()
                writer.writerows(rows)
            with open(asked_file, "a") as out:          # after the rows: a run cut in between asks this batch again
                out.write("\n".join(batch) + "\n")
            progress(f"{table}: {min(i + SYMBOLS_PER_QUERY, len(todo))}/{len(todo)} symbols")
