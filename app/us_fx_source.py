"""Exchange rates for the US-listed companies that report in another currency: Federal Reserve Board H.10 (public domain).

`download()` reads one ZIP (2 MB, the whole history of every currency) by hand, through tools/us_price_update.py; nothing
schedules it, and us_valuation.py reads the stored file. H.10 has the noon buying rates in New York and comes out once a
week, so a valuation uses the newest rate that had been published (`pit.h10_available_date`), 5 to 12 days old.
"""
from __future__ import annotations

import gzip
import io
import json
import zipfile
from bisect import bisect_right
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Optional

import httpx
from lxml import etree

from . import us_price_source as prices
from .errors import UpstreamFetchError
from .factory_registry_source import _write_new
from .pit import h10_available_date

SOURCE = "Board of Governors of the Federal Reserve System, H.10 Foreign Exchange Rates"
H10_URL = "https://www.federalreserve.gov/releases/h10/data/FRB_h10_xml.zip"
# currency -> (series, whether upstream quotes dollars per unit instead of units per dollar)
SERIES = {"TWD": ("RXI_N.B.TA", False), "CNY": ("RXI_N.B.CH", False), "EUR": ("RXI$US_N.B.EU", True)}
MAX_AGE_DAYS = 21               # an older rate means that the file was not updated
TIMEOUT_S = 30.0
MAX_UNPACKED_BYTES = 200_000_000


def parse(content: bytes) -> dict[str, dict[str, float]]:
    """{currency: {day: units for one dollar}}. Holidays (ND) are left out."""
    wanted = {series: currency for currency, (series, _) in SERIES.items()}
    out: dict[str, dict[str, float]] = {currency: {} for currency in SERIES}
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = [i for i in archive.infolist() if i.filename.lower().endswith("_data.xml")]
            if len(names) != 1 or names[0].file_size > MAX_UNPACKED_BYTES:
                raise ValueError(f"expected one *_data.xml, got {archive.namelist()[:8]}")
            current = None
            with archive.open(names[0]) as handle:
                for event, node in etree.iterparse(handle, events=("start", "end"), resolve_entities=False):
                    tag = etree.QName(node).localname if isinstance(node.tag, str) else ""
                    if tag == "Series" and event == "start":
                        current = wanted.get(node.get("SERIES_NAME"))
                    elif tag == "Obs" and event == "end":
                        if current and node.get("OBS_STATUS") != "ND":
                            rate = float(node.get("OBS_VALUE"))
                            if node.get("OBS_STATUS") != "A" or not rate > 0:
                                raise ValueError(f"{current} {node.get('TIME_PERIOD')}: unexpected observation")
                            day = date.fromisoformat(node.get("TIME_PERIOD")).isoformat()
                            out[current][day] = round(1 / rate, 6) if SERIES[current][1] else rate
                        node.getparent().remove(node)
    except (zipfile.BadZipFile, etree.XMLSyntaxError, TypeError) as exc:
        raise ValueError(f"not a complete H.10 file: {exc}") from exc
    if not all(out.values()):
        raise ValueError(f"no rates of {', '.join(c for c, found in out.items() if not found)}")
    return out


def _path() -> Path:
    return prices.STORE_DIR / "h10.json.gz"


def download() -> str:
    """Read the file again; returns the newest day."""
    try:
        answer = httpx.get(H10_URL, timeout=TIMEOUT_S)
        answer.raise_for_status()
        found = parse(answer.content)
    except (httpx.HTTPError, ValueError) as exc:
        raise UpstreamFetchError(f"Federal Reserve {H10_URL}: {type(exc).__name__}: {exc}") from exc
    _write_new(_path(), gzip.compress(json.dumps(found).encode()), replace=True)
    return min(max(days) for days in found.values())


@lru_cache(maxsize=2)
def _read(path: Path, _mtime: int) -> dict[str, tuple[list[str], list[tuple[str, float]]]]:
    out = {}
    for currency, days in json.loads(gzip.decompress(path.read_bytes())).items():
        rows = sorted((h10_available_date(date.fromisoformat(day)).isoformat(), day, rate) for day, rate in days.items())
        out[currency] = ([r[0] for r in rows], [(r[1], r[2]) for r in rows])
    return out


def rate_known_on(currency: str, day: str) -> Optional[tuple[str, float]]:
    """(day of the rate, units for one dollar): the newest one published by `day` (Taipei). None: none, or too old."""
    try:
        found = _read(_path(), _path().stat().st_mtime_ns).get(currency)
    except FileNotFoundError:
        return None
    n = bisect_right(found[0], day) if found else 0
    if not n or (date.fromisoformat(day) - date.fromisoformat(found[1][n - 1][0])) > timedelta(days=MAX_AGE_DAYS):
        return None
    return found[1][n - 1]
