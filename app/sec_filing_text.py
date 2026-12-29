"""What the filings of the companies in sec_companies.csv say: Taiwanese companies named in them, and material agreements.

Two scans, run by tools/sec_update.py; the routes only read what they stored in STORE_DIR/<cik>/ of sec_edgar_source:

mentions.json.gz     full-text search finds the documents with one of the names of sec_aliases.py, then each document is
                     read and matched here. Kept: where the name stands and one short sentence, never the document.
agreements.json.gz   the start of the section "Item 1.01 Entry into a Material Definitive Agreement" of every 8-K that
                     carries that Item code. The code decides, not a keyword.

Nothing found is not the same as not looked at:
* the search has to answer completely for every name before `scan.json` says up to which day a company was searched;
* a document that could not be read is stored with its `problem` and tried again by the next run;
* `get_update(..., "scans")` lists every searched filing, with zero when it names nobody.

`relation` is only filled when a rule of sec_relations.py matches; being named is not being a supplier.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import lru_cache
from itertools import groupby
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from . import sec_aliases, sec_client, sec_relations, sec_text, sec_text_search
from . import sec_edgar_source as edgar
from .errors import UpstreamFetchError
from .sec_edgar_source import NoData, _folder, _read, _write, scope, stored_filings, taipei_today

FORMS = ("10-K", "20-F", "40-F", "8-K")          # upstream's root forms: amendments and 10-K405 / 10-KT are included
_FORM = re.compile(r"(?:10-K(?:405|T)?|20-F|40-F|8-K)(?:/A)?")
NAMES_PER_QUERY = 60
RULES_VERSION = 3                                # raise it when names or relations match differently: every document is read again
PARALLEL_SEARCHES = 4
OVERLAP_DAYS = 10                                # searched again each time: upstream's index can lag
MAX_UNCLASSIFIED = 5                             # sentences without a relation kept per document and company
MAX_CLASSIFIED = 20
CONTRACT_EXHIBIT = re.compile(r"EX-(?:1|2|3|4|10)(?:\.|$)", re.I)      # "the Company" in a contract may be anybody
READABLE = (".htm", ".html", ".txt")
AGREEMENT_ITEM = "1.01"
EXCERPT = 1200


def alias_folder() -> Path:
    return edgar.STORE_DIR / "tw_aliases"


def aliases() -> list[sec_aliases.Alias]:
    days = sec_aliases.snapshot_days(alias_folder())
    if not days:
        raise NoData("the English names have not been downloaded (tools/sec_update.py aliases)")
    return _aliases(alias_folder(), days[-1])


@lru_cache(maxsize=2)
def _aliases(folder: Path, day: str) -> list[sec_aliases.Alias]:
    return sec_aliases.build(sec_aliases.load(folder, day))


def list_aliases(stock_id: Optional[str] = None) -> dict:
    rows = [vars(a) for a in aliases() if not stock_id or a.stock_id == stock_id]
    day = sec_aliases.snapshot_days(alias_folder())[-1]
    return {"obtained_date": day, "count": len(rows), "items": [{**r, **{k: r[k] or None for k in ("note", "valid_from", "valid_to")}} for r in rows]}


# ---------- mentions ----------
class Matcher:
    def __init__(self, names: Iterable[sec_aliases.Alias]):
        self.names = [(a, sec_aliases.pattern(a)) for a in names]
        self.key = hashlib.sha256(repr((RULES_VERSION, [a for a, _ in self.names], sec_aliases.others())).encode()).hexdigest()[:16]
        self.by_word: dict[str, list] = defaultdict(list)
        for alias, regex in self.names + [(a, sec_aliases.pattern(a)) for a in sec_aliases.others()]:
            self.by_word[sec_aliases.words(alias.alias)[0].lower()].append((alias, regex))

    def find(self, paragraph: str, filing_date: str) -> list[tuple[int, int, sec_aliases.Alias]]:
        """Names in one paragraph, those of other companies (kind `other`) included. Where two overlap the longer wins
        ("Wistron NeWeb" is not Wistron). A name that means nobody on the filing date is left out."""
        hits = []
        for word in {w.lower() for w in re.findall(r"[^\W_]+(?:'[^\W_]+)*", paragraph.replace("’", "'"))} & self.by_word.keys():
            for alias, regex in self.by_word[word]:
                hits += [(m.start(), m.end(), alias) for m in regex.finditer(paragraph) if alias.valid_on(filing_date) and sec_aliases.capitalised(m.group())
                         and not (alias.kind == "legal" and sec_aliases.part_of_longer_name(paragraph[:m.start()]))]
        hits.sort(key=lambda h: (h[0] - h[1], h[0]))
        kept: list[tuple[int, int, sec_aliases.Alias]] = []
        for start, end, alias in hits:
            if all(end <= s or start >= e for s, e, _ in kept):
                kept.append((start, end, alias))
        return sorted(kept, key=lambda h: h[0])

    def find_all(self, parts: list[str], filing_date: str) -> list[list[tuple[int, int, sec_aliases.Alias]]]:
        """The names in each paragraph of a document. A dated name is dropped where the document contradicts the date: when it
        also writes a longer name of another company that starts the same ("MiTAC Digital Corporation (MiTAC)")."""
        found = [self.find(part, filing_date) for part in parts]
        full = {(alias.alias.lower(), alias.stock_id if alias.kind != "other" else None) for hits in found for *_, alias in hits}

        def contradicted(alias: sec_aliases.Alias) -> bool:
            return alias.dated and any(name.startswith(alias.alias.lower() + " ") and owner != alias.stock_id for name, owner in full)

        return [[h for h in hits if h[2].kind != "other" and not contradicted(h[2])] for hits in found]


def read_document(raw: bytes, matcher: Matcher, document_type: str, filing_date: str) -> list[dict]:
    """One row per company and distinct sentence, in document order."""
    parts = sec_text.paragraphs(raw)
    found = matcher.find_all(parts, filing_date)
    where = sec_text.sections(parts)
    counts: Counter = Counter()
    rows: dict[tuple, dict] = {}
    for index, part in enumerate(parts):
        for start, end, alias in found[index]:
            counts[alias.stock_id] += 1
            sentence, at = sec_text.sentence_at(part, start, end)
            if (alias.stock_id, sentence) in rows:
                continue
            rule = None if CONTRACT_EXHIBIT.match(document_type) else sec_relations.classify(sentence, at, at + end - start)
            rows[alias.stock_id, sentence] = {
                "stock_id": alias.stock_id, "alias": alias.alias, "alias_kind": alias.kind, "matched_text": part[start:end],
                "section": where[index], "paragraph_number": index + 1, "paragraph_count": len(parts),
                "evidence": sec_text.shorten(sentence, at, at + end - start),
                "relation": sec_relations.RULES[rule] if rule else None, "relation_rule": rule}
    kept, taken = [], Counter()
    for row in rows.values():
        kind = (row["stock_id"], row["relation"] is not None)
        taken[kind] += 1
        if taken[kind] <= (MAX_CLASSIFIED if kind[1] else MAX_UNCLASSIFIED):
            kept.append(row)
    total = Counter(stock for stock, _ in rows)
    numbers: Counter = Counter()
    for row in kept:
        numbers[row["stock_id"]] += 1
        row |= {"evidence_number": numbers[row["stock_id"]], "mention_count": counts[row["stock_id"]],
                "sentence_count": total[row["stock_id"]]}
    return kept


def _stored(cik: int, name: str, empty: Any) -> Any:
    try:
        return _read(_folder(cik) / name)
    except FileNotFoundError:
        return empty


def _phrases(alias: sec_aliases.Alias) -> list[str]:
    """What to search for. A legal name of one word ("Universal") is only searched with its suffix behind it."""
    name = " ".join(w for w in sec_aliases.words(alias.alias) if w != "&")
    if alias.kind == "legal" and " " not in name:
        return [f'"{name} {suffix}"' for suffix in sec_aliases.SUFFIXES]
    return [f'"{name}"']


async def find_documents(names: list[str], start: date, end: date, ciks: list[int]) -> dict[tuple, dict]:
    """Every document that may contain one of the quoted names. Fails unless every search was complete."""
    gate = asyncio.Semaphore(PARALLEL_SEARCHES)

    async def one(at: int) -> list[dict]:
        async with gate:
            return await sec_text_search.search_all(" OR ".join(names[at:at + NAMES_PER_QUERY]), start, end, FORMS, ciks)

    answers = await asyncio.gather(*(one(at) for at in range(0, len(names), NAMES_PER_QUERY)))
    return {(row["accession_number"], row["document"]): row for answer in answers for row in answer}


NOT_TEXT, NOT_THERE = "not a text document", "not on the SEC site (HTTP 404)"
SETTLED = (None, NOT_TEXT, NOT_THERE)         # asking again would not change these


async def plan_mentions(today: date) -> tuple[Matcher, list[dict], dict]:
    """(names, documents to read, the state to save when all of them are done)."""
    matcher = Matcher(aliases())
    ciks = [c for c in scope() if (_folder(c) / "filings.json.gz").exists()]
    path = edgar.STORE_DIR / "tw_aliases" / "scan.json"
    try:
        state = _read(path)
    except FileNotFoundError:
        state = {"through": None, "phrases": [], "ciks": []}
    phrases = sorted({p for a, _ in matcher.names for p in _phrases(a)})
    known = set(state["phrases"]) if set(ciks) <= set(state["ciks"]) and state["through"] else set()
    found = await find_documents([p for p in phrases if p not in known], sec_text_search.MIN_DATE, today, ciks)
    if known:
        since = max(date.fromisoformat(state["through"]) - timedelta(OVERLAP_DAYS), sec_text_search.MIN_DATE)
        found |= await find_documents([p for p in phrases if p in known], since, today, ciks)
    in_scope = set(ciks)
    done: dict[int, dict] = {c: _stored(c, "mentions.json.gz", {"documents": {}})["documents"] for c in ciks}
    todo = []
    for (accession, document), row in sorted(found.items()):
        owners = [c for c in row["ciks"] if c in in_scope]
        seen = [done[c].get(f"{accession}/{document}") for c in owners]
        if not all(s and s["names"] == matcher.key and s["problem"] in SETTLED for s in seen):
            todo.append({**row, "ciks": owners})
    retry = {(d["accession_number"], d["document"]) for d in todo}
    for cik, documents in done.items():
        todo += [{**d, "ciks": [cik]} for d in documents.values()
                 if d["problem"] not in SETTLED and (d["accession_number"], d["document"]) not in retry]
    return matcher, todo, {"through": today.isoformat(), "phrases": phrases, "ciks": ciks}


async def read_mentions(row: dict, matcher: Matcher) -> dict:
    """Read one document. A document that cannot be read is an answer too, with its `problem`."""
    entry = {k: row[k] for k in ("accession_number", "document", "document_type", "form", "filing_date", "url")}
    entry |= {"ciks": row["ciks"], "names": matcher.key, "problem": None, "mentions": []}
    if not row["document"].lower().endswith(READABLE):
        return {**entry, "problem": NOT_TEXT}
    try:
        entry["mentions"] = read_document(await sec_client.fetch(row["url"]), matcher, row["document_type"], row["filing_date"])
    except (sec_client.SecBlocked, sec_client.SecNotConfigured):
        raise
    except sec_client.SecNotFound:
        entry["problem"] = NOT_THERE
    except UpstreamFetchError as exc:
        entry["problem"] = f"download failed: {type(exc).__name__}"
    except ValueError:
        entry["problem"] = "the document could not be parsed"
    return entry


def store_mentions(entries: list[dict], today: date) -> int:
    """Merge what was read. A sentence keeps the day on which it was first found."""
    by_cik: dict[int, list[dict]] = defaultdict(list)
    for entry in entries:
        for cik in entry["ciks"]:
            by_cik[cik].append(entry)
    self_filed, new = sec_aliases.self_filers(), 0
    for cik, rows in by_cik.items():
        store = _stored(cik, "mentions.json.gz", {"documents": {}})
        for entry in rows:
            key = f"{entry['accession_number']}/{entry['document']}"
            old = {(m["stock_id"], m["evidence"]): m["obtained_date"] for m in store["documents"].get(key, {}).get("mentions", [])}
            mentions = [{**m, "obtained_date": old.get((m["stock_id"], m["evidence"]), today.isoformat())}
                        for m in entry["mentions"] if m["stock_id"] not in self_filed.get(cik, ())]
            new += sum((m["stock_id"], m["evidence"]) not in old for m in mentions)
            store["documents"][key] = {**{k: v for k, v in entry.items() if k != "ciks"}, "mentions": mentions}
        _write(_folder(cik) / "mentions.json.gz", store)
    return new


def finish_mentions(state: dict, today: date) -> None:
    """Every search and every document is done: record which filings were searched, and until when."""
    for cik in state["ciks"]:
        searched = _stored(cik, "searched.json", {})
        for filing in stored_filings(cik):
            if _FORM.fullmatch(filing["form"]) and filing["filing_date"] >= sec_text_search.MIN_DATE.isoformat():
                searched.setdefault(filing["accession_number"], today.isoformat())
        _write(_folder(cik) / "searched.json", searched)
    _write(edgar.STORE_DIR / "tw_aliases" / "scan.json", state)


# ---------- agreements ----------
_AGREEMENTS = (
    ("supply", r"(?:supply|purchase and supply|manufacturing(?: services)?|foundry|wafer|capacity|procurement|offtake|product purchase"
               r"|component purchase|development and supply|long[- ]term)(?: and \w+| \w+)? agreement"),
    ("license", r"(?:licen[sc]e|cross[- ]licen[sc]e|patent|technology transfer|settlement)(?: and \w+)* agreement"),
    ("merger", r"agreement and plan of merger|merger agreement|(?:asset|stock|share|equity|interest|unit) purchase agreement"
               r"|(?:business combination|separation and distribution|transaction) agreement"),
    ("financing", r"credit (?:agreement|facility)|loan (?:and security )?agreement|indenture|underwriting agreement|note purchase agreement"
                  r"|receivables \w+ agreement|registration rights agreement|securities purchase agreement|term loan|revolving|promissory note"
                  r"|(?:senior|convertible) (?:\w+ )?notes"),
    ("compensation", r"(?:employment|severance|change in control|retention|consulting|separation|indemnification|option|award"
                     r"|restricted stock(?: unit)?) agreement|(?:incentive|bonus|deferred compensation|stock option|purchase|compensation|savings) plan"
                     r"|compensation committee|executive officers"),
    ("lease", r"(?:sub)?lease(?: agreement)?\b(?!s? (?:warehouse|financ))"),
)
_AGREEMENT = re.compile("|".join(f"(?P<{name}>\\b(?:{pattern}))" for name, pattern in _AGREEMENTS), re.I)
AGREEMENT_TYPES = tuple(name for name, _ in _AGREEMENTS)
_HEADING = re.compile(r"\s*(?:(?:items?|section)\s*1\.\s?01[\s.:|–—-]*)?(?:entry\s+into\s+(?:a\s+)?(?:material\s+definitive|definitive\s+material)\s+agreements?)?[\s.:|–—-]*(?:\d{1,2}$)?", re.I)
_LEFT_OF_HEADING = re.compile(r"[\W_]*(?:and)?[\W_]*", re.I)          # "Item 1.01 Entry into a Material Definitive Agreement and"
_ELSEWHERE = re.compile(r"\bincorporated (?:herein )?by reference\b|\bset forth (?:in|under)\b.{0,40}\bitem\b|\bsee\W+(?:items?\b|section\s+\d\.\s?\d\d)", re.I)


_TITLE = re.compile(r"entry\s+into\s+a\s+material\s+(?:definitive\s+)?agreement[\s.:|–—-]*(?:1\.01[\s.:|–—-]*)?", re.I)
_NEXT = re.compile(r"(?:^|(?<=[\s.]))(?:ITEM|Item)\s*(?!1\.\s?01)\d\.\s?\d\d(?:[\s.:|–—-]+(?=[A-Z])|[\s.:|–—-]*$)|\bSIGNATURES?\b")


def _by_title(parts: list[str]) -> str:
    """The section when no heading stands alone: old text files run heading and text together, some leave out "Item"."""
    text = " ".join(parts)
    titles = list(_TITLE.finditer(text))                      # the last one: a table of contents comes first
    if not titles:
        return ""
    end = _NEXT.search(text, titles[-1].end())
    return text[titles[-1].end():end.start() if end else len(text)].strip()


def read_agreement(raw: bytes) -> dict:
    """The section under the heading Item 1.01. `status`: extracted, shared_section, refers_elsewhere, or not_found.

    shared_section: the headings of Item 1.01 and other Items stand together over one text ("Item 1.01 ... Item 2.03 ...")."""
    parts = sec_text.paragraphs(raw)
    items = sec_text.sections(parts)
    body = [_HEADING.sub("", p, count=1) for p, item in zip(parts, items) if item == AGREEMENT_ITEM]
    text, shared = " ".join(p for p in body if p).strip(), False
    if _LEFT_OF_HEADING.fullmatch(text):
        text = ""
    if not text and AGREEMENT_ITEM in items:
        last = len(items) - 1 - items[::-1].index(AGREEMENT_ITEM)
        for item, run in groupby(range(last + 1, len(parts)), key=items.__getitem__):
            below = [parts[i] for i in run][1:]
            if below or item in (None, "9.01"):
                text = "" if item in (None, "9.01") else " ".join(below)
                shared = bool(text)
                break
    text = text or _by_title(parts)
    empty = {"excerpt": None, "section_length": 0, "agreement_type": None, "agreement_term": None}
    if not text:
        return {"status": "not_found", **empty}
    first = _AGREEMENT.search(text)
    status = "shared_section" if shared else "refers_elsewhere" if len(text) < 500 and _ELSEWHERE.search(text) and not first else "extracted"
    return {"status": status, "excerpt": text if len(text) <= EXCERPT else text[:text.rfind(" ", 0, EXCERPT)] + "…",
            "section_length": len(text), "agreement_type": first.lastgroup if first else None,
            "agreement_term": first.group() if first else None}


def plan_agreements() -> list[tuple[int, dict]]:
    """Every 8-K with Item 1.01 that has not been read, or could not be."""
    todo = []
    for cik in scope():
        if not (_folder(cik) / "filings.json.gz").exists():
            continue
        done = _stored(cik, "agreements.json.gz", {})
        todo += [(cik, f) for f in stored_filings(cik) if f["form"].startswith("8-K") and AGREEMENT_ITEM in f["items"]
                 and done.get(f["accession_number"], {"status": "download_failed"})["status"] == "download_failed"]
    return todo


async def fetch_agreement(filing: dict) -> dict:
    empty = {"excerpt": None, "section_length": 0, "agreement_type": None, "agreement_term": None}
    if not filing["url"].lower().endswith(READABLE) or filing["url"].endswith("-index.htm"):
        return {"status": "no_document", **empty}
    try:
        return read_agreement(await sec_client.fetch(filing["url"]))
    except (sec_client.SecBlocked, sec_client.SecNotConfigured):
        raise
    except (UpstreamFetchError, LookupError):
        return {"status": "download_failed", **empty}
    except ValueError:
        return {"status": "not_found", **empty}


def store_agreements(cik: int, rows: dict[str, dict], today: date) -> None:
    store = _stored(cik, "agreements.json.gz", {})
    store |= {accession: {**row, "obtained_date": today.isoformat()} for accession, row in rows.items()}
    _write(_folder(cik) / "agreements.json.gz", store)


# ---------- queries ----------
def _filing_fields(filing: dict) -> dict:
    return {k: filing[k] for k in ("accession_number", "form", "filing_date", "available_at", "available_date", "available_basis")}


def _company_names() -> dict[str, str]:
    return {a.stock_id: a.company_name for a in aliases() if a.company_name}


def mentions(cik: int) -> tuple[dict, ...]:
    folder = _folder(cik)
    try:
        stamp = ((folder / "mentions.json.gz").stat().st_mtime_ns, (folder / "filings.json.gz").stat().st_mtime_ns)
    except FileNotFoundError:
        return ()
    return _mentions(folder, cik, stamp)


@lru_cache(maxsize=256)
def _mentions(folder: Path, cik: int, _stamp: tuple) -> tuple[dict, ...]:
    filings, names, out = {f["accession_number"]: f for f in stored_filings(cik)}, _company_names(), []
    for entry in _read(folder / "mentions.json.gz")["documents"].values():
        filing = filings.get(entry["accession_number"])
        if filing is None:
            continue                                       # the filing list is older than the search; the next download adds it
        out += [{"cik": cik, **_filing_fields(filing), "items": filing["items"], "document": entry["document"],
                 "document_type": entry["document_type"], "url": entry["url"], "company_name": names.get(m["stock_id"]), **m}
                for m in entry["mentions"]]
    return tuple(sorted(out, key=lambda m: (m["available_at"], m["accession_number"], m["document"], m["stock_id"], m["evidence_number"])))


def agreements(cik: int) -> list[dict]:
    filings = {f["accession_number"]: f for f in stored_filings(cik)}
    return [{"cik": cik, **_filing_fields(filings[a]), "items": filings[a]["items"], "url": filings[a]["url"], **row}
            for a, row in _stored(cik, "agreements.json.gz", {}).items() if a in filings]


def scans(cik: int) -> list[dict]:
    """Every filing that was searched for the names, with what was found."""
    searched = _stored(cik, "searched.json", {})
    count: Counter = Counter()
    found: dict[str, set] = defaultdict(set)
    unread: Counter = Counter()
    for entry in _stored(cik, "mentions.json.gz", {"documents": {}})["documents"].values():
        accession = entry["accession_number"]
        count[accession] += 1
        unread[accession] += entry["problem"] is not None
        found[accession] |= {m["stock_id"] for m in entry["mentions"]}
    return [{"cik": cik, **_filing_fields(f), "candidate_documents": count[f["accession_number"]],
             "unread_documents": unread[f["accession_number"]], "companies_named": len(found[f["accession_number"]]),
             "obtained_date": searched[f["accession_number"]]}
            for f in stored_filings(cik) if f["accession_number"] in searched]


KINDS: dict[str, Callable[[int], Iterable[dict]]] = {"mentions": mentions, "agreements": agreements, "scans": scans}


def list_updates() -> dict:
    """Every (company, day on which a scan added something). Never reads upstream."""
    updates, missing = [], []
    for cik, row in scope().items():
        try:
            days = {r["obtained_date"] for read in KINDS.values() for r in read(cik)}
        except NoData:
            days = set()
        if not (_folder(cik) / "searched.json").exists():
            missing.append(row.ticker)
        updates += [{"cik": cik, "obtained_date": day} for day in sorted(days)]
    return {"count": len(updates), "updates": updates, "companies_in_scope": len(scope()), "not_searched": missing}


def get_update(cik: int, obtained_date: date, kind: str) -> dict:
    day = obtained_date.isoformat()
    rows = {k: [r for r in read(cik) if r["obtained_date"] == day] for k, read in KINDS.items()}
    if not any(rows.values()):
        raise NoData(f"no scan added anything for CIK {cik} on {day}")
    return {"cik": cik, "obtained_date": day, "count": len(rows[kind]), "items": rows[kind], "source": edgar.SOURCE}


def get_mentions(as_of: date, stock_id: Optional[str] = None, cik: Optional[int] = None, relations: Optional[list[str]] = None,
                 start: Optional[date] = None, limit: int = 100) -> dict:
    """Mentions public on `as_of`, newest first. `unclassified` asks for those without a relation."""
    companies = [cik] if cik else list(scope())
    if not any((_folder(c) / "searched.json").exists() for c in companies):
        raise NoData("not searched yet: only companies of sec_companies.csv are (tools/sec_update.py mentions)")
    rows = [m for c in companies for m in mentions(c)
            if m["available_date"] <= as_of.isoformat() and (not stock_id or m["stock_id"] == stock_id)
            and (not relations or (m["relation"] or "unclassified") in relations)
            and (not start or m["available_date"] >= start.isoformat())]
    rows.sort(key=lambda m: m["available_at"], reverse=True)
    return {"as_of": as_of, "total": len(rows), "count": len(rows[:limit]),
            "items": [{"ticker": scope()[m["cik"]].ticker, **m} for m in rows[:limit]], "source": edgar.SOURCE}
