"""English names of Taiwan-listed companies, for finding them in US filings.

Sources (no key):
* legal names: the registry of importers and exporters of the International Trade Administration (Ministry of Economic
  Affairs, Open Government Data License 1.0, https://data.gov.tw/dataset/79641), matched by tax number (統一編號), so
  never by similarity. One CSV of about 100 MB; only the rows of listed companies are kept, and only their names.
* CURATED_FILE: what the registry lacks, each row with its source and checked by a person. `kind`:
    legal    full English name of a company that is not in the registry (KY companies, holdings), from MOPS
    short    a name used without its legal suffix, or a brand (`TSMC`, `Foxconn`), accepted after reading its matches
    former   a former name, or a delisted company
    exclude  a legal name that means another company in US filings: not searched at all
    other    the longer name of another company ("Advantech Wireless" is not Advantech): recognised, never reported
    self     the SEC filer number of the company itself (column `alias` holds the CIK): its own filings are not mentions

A name that has meant two companies has a row for each, with the filing dates on which it means that one (`valid_from`,
`valid_to`, both inclusive, blank = open): "Powerchip" was the company of stock_id 5346 before 6770 took over its fabs. When the
dates are not certain the rows leave a gap, and a filing in the gap names nobody. The full names have no dates: "Powerchip
Technology Corporation" is the old company in any year.

How a name matches: a `legal` name needs its legal suffix (Inc., Corp., Co., Ltd. ... in any form) behind it, because
many Taiwanese names are ordinary words without it ("Team Group", "Universal"), and no other capitalised word before it. A `short` or `former` name matches as it
is. Every word has to start with a capital letter in the document, and a name written in capitals here (`TSMC`) with no
more than five letters has to be in capitals there too.

The names are today's: a mention found through them says what the document says, not what was known about the company.
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional

import httpx

from .errors import UpstreamFetchError
from .factory_registry_source import _write_new
from .sources import SourceError, _record_source_error, load_basic_table

REGISTRY_URL = "https://fbfh.trade.gov.tw/opendata/companyData.csv"
REGISTRY_NAME = "TradeRegistry"
CURATED_FILE = Path(__file__).with_name("tw_company_aliases.csv")
KINDS = ("legal", "short", "former", "exclude", "other", "self")
MIN_REGISTRY_BYTES = 50_000_000
MIN_MATCHED = 1500
SUFFIXES = ("co", "corp", "corporation", "inc", "incorporated", "incorporation", "ltd", "limited", "company", "plc", "llc")
_SUFFIX = r"(?:" + "|".join(sorted(SUFFIXES, key=len, reverse=True)) + r")\b\.?"


@dataclass(frozen=True)
class Alias:
    stock_id: str
    company_name: Optional[str]
    alias: str                    # without the legal suffix when `kind` is legal
    kind: str
    source: str
    note: str = ""
    valid_from: str = ""          # filing dates, ISO; only for a name that has meant more than one company
    valid_to: str = ""

    @property
    def dated(self) -> bool:
        return bool(self.valid_from or self.valid_to)

    def valid_on(self, filing_date: str) -> bool:
        return self.valid_from <= filing_date <= (self.valid_to or "9999")


def words(name: str) -> list[str]:
    """`GIGA-BYTE TECHNOLOGY CO., LTD.` -> [GIGA, BYTE, TECHNOLOGY, CO, LTD]; the search index splits words the same way."""
    text = re.sub(r"\([^)]*\)", " ", name).replace("’", "'")
    text = re.sub(r"(?<=\b[A-Za-z])\.(?=[A-Za-z]\b)", "", text)          # U.S.A. -> USA.
    return re.findall(r"[^\W_]+(?:'[^\W_]+)*|&", text)


def core(name: str) -> str:
    """The name without its legal suffix."""
    parts = words(name)
    while len(parts) > 1 and parts[-1].lower() in SUFFIXES:
        parts.pop()
    return " ".join(parts)


def pattern(alias: Alias) -> re.Pattern:
    parts = words(alias.alias)
    exact = len(parts) == 1 and alias.kind != "legal" and alias.alias.isupper() and len(alias.alias) <= 5
    gap = r"[\s\-.,()]*" if alias.kind == "other" else r"[\s\-.,]*"        # "Delta Electronics (Thailand)" is another company
    body = gap.join(r"(?:&|\band\b)" if p == "&" else re.escape(p).replace("'", "['’]") for p in parts)
    if alias.kind == "legal":
        body += r"(?=[\s,.]*(?:\((?:Taiwan|R\.?O\.?C\.?)\)[\s,.]*)?" + _SUFFIX + ")"
    return re.compile(r"(?<![\w&])" + body + r"(?![\w])", 0 if exact else re.I)


_LEAD = re.compile(r"([^\W\d_][\w'’&.-]*)[ \xa0-]$")
_LEAD_WORDS = frozenset("a an and are as at because between both but by for from if in is not of on or our since than that the to under "
                        "was when where while who with".split())


def part_of_longer_name(before: str) -> bool:
    """Whether the words before a legal name belong to it: "Rockwell Collins, Inc." is not Collins Co., Ltd."""
    lead = _LEAD.search(before[-40:])
    return bool(lead) and lead[1][0].isupper() and not lead[1].endswith(".") and lead[1].lower() not in _LEAD_WORDS


def capitalised(text: str) -> bool:
    """Every word starts with a capital letter or a digit: a name, not "quanta computer" in running text."""
    return all(not w[0].islower() for w in re.findall(r"[^\W_]+", text) if w.lower() != "and")


@lru_cache(maxsize=1)
def curated() -> tuple[Alias, ...]:
    with open(CURATED_FILE, encoding="utf-8", newline="") as handle:
        rows = tuple(Alias(r["stock_id"], r["company_name"] or None, core(r["alias"]) if r["kind"] == "legal" else r["alias"],
                           r["kind"], r["source"], r["note"], r["valid_from"] or "", r["valid_to"] or "") for r in csv.DictReader(handle))
    bad = [r for r in rows if r.kind not in KINDS or not r.alias or not r.source]
    if bad:
        raise ValueError(f"{CURATED_FILE.name}: bad rows {bad[:3]}")
    return rows


def self_filers() -> dict[int, set[str]]:
    """{CIK: stock_ids} of the Taiwanese companies that file with the SEC themselves (a holding company has its old stock_id too)."""
    out: dict[int, set[str]] = {}
    for r in curated():
        if r.kind == "self":
            out.setdefault(int(r.alias), set()).add(r.stock_id)
    return out


def others() -> list[Alias]:
    """Names that only stop a shorter alias from matching inside them."""
    return [r for r in curated() if r.kind == "other"]


def build(registered: Iterable[dict]) -> list[Alias]:
    """The aliases to search. A name that two companies share at the same time is dropped: it cannot say which one is meant."""
    excluded = {(r.stock_id, r.alias.lower()) for r in curated() if r.kind == "exclude"}
    rows = [Alias(r["stock_id"], r["company_name"], core(r["english_name"]), "legal", "trade_registry") for r in registered]
    rows += [r for r in curated() if r.kind in ("legal", "short", "former")]
    owners: dict[str, dict[str, Alias]] = {}
    kept: dict[tuple, Alias] = {}
    for row in rows:
        key = row.alias.lower()
        if len(row.alias) < 2 or (row.stock_id, key) in excluded:
            continue
        owners.setdefault(key, {})[row.stock_id] = row
        kept.setdefault((row.stock_id, key, row.kind == "legal"), row)
    return [r for (_, key, _), r in sorted(kept.items()) if not _overlap(owners[key].values())]


def _overlap(rows: Iterable[Alias]) -> bool:
    spans = sorted((r.valid_from, r.valid_to or "9999") for r in rows)
    return any(later[0] <= earlier[1] for earlier, later in zip(spans, spans[1:]))


# ---------- the registry ----------
def parse_registry(lines: Iterable[str], tax_ids: dict[str, dict]) -> list[dict]:
    """The rows whose tax number is a listed company's. Addresses, people and phone numbers are never kept."""
    out = {}
    for row in csv.DictReader(lines):
        company = tax_ids.get(row["統一編號"])
        if company and row["廠商英文名稱"].strip():
            out[company["stock_id"]] = {"stock_id": company["stock_id"], "company_name": company["company_name"],
                                        "english_name": " ".join(row["廠商英文名稱"].split())}
    return [out[k] for k in sorted(out)]


async def download_registry() -> list[dict]:
    companies = await load_basic_table()
    tax_ids = {c["tax_id"]: c for c in companies.values() if c.get("tax_id")}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20, read=60)) as client:
            async with client.stream("GET", REGISTRY_URL) as response:
                response.raise_for_status()
                body = await response.aread()
    except httpx.HTTPError as exc:
        problem = f"{type(exc).__name__}"
        _record_source_error(SourceError(source=REGISTRY_NAME, url=REGISTRY_URL, status_code=None, message=problem,
                                         is_rate_limited=False))
        raise UpstreamFetchError(f"{REGISTRY_NAME} {REGISTRY_URL}: {problem}") from exc
    if len(body) < MIN_REGISTRY_BYTES:
        raise UpstreamFetchError(f"{REGISTRY_NAME}: only {len(body)} bytes; the file is about 100 MB")
    try:
        rows = parse_registry(io.StringIO(body.decode("utf-8-sig"), newline=""), tax_ids)
    except (KeyError, UnicodeDecodeError, csv.Error) as exc:
        raise UpstreamFetchError(f"{REGISTRY_NAME}: unexpected layout: {type(exc).__name__}") from exc
    if len(rows) < MIN_MATCHED:
        raise UpstreamFetchError(f"{REGISTRY_NAME}: only {len(rows)} listed companies found")
    return rows


def save(folder: Path, day: str, rows: list[dict]) -> bool:
    """Write a snapshot unless nothing changed."""
    days = snapshot_days(folder)
    if days and load(folder, days[-1]) == rows:
        return False
    _write_new(folder / f"{day}.json", json.dumps(rows, ensure_ascii=False).encode("utf-8"), replace=True)
    return True


def snapshot_days(folder: Path) -> list[str]:
    return sorted(p.stem for p in folder.glob("????-??-??.json"))


def load(folder: Path, day: str) -> list[dict]:
    return json.loads((folder / f"{day}.json").read_bytes())
