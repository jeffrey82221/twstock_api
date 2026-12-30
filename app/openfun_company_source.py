"""OpenFun (歐噴) company registry: every change of a company's official registration since 2013.

    GET https://twcompany.openfun.app/api/show/{統一編號}?with_changelog=1

The original is the registry of the Ministry of Economic Affairs, which only shows the present. OpenFun reads it
again every month (since 2026-05 every day), and records which field changed, from what, to what, and when it saw that.
`build_versions` plays this log backwards from the present state, so each version is the whole registration as it was.
Numbers of the checks against the ministry's monthly change lists: db/poc/README.md, `openfun_company_version`.

**Point in time.** A version has two dates:
* `approval_date`: 最後核准變更日期, when the ministry approved the change. Nobody outside could know it that day;
* `detected_at`: when OpenFun first saw it in the public registry. **Use this one in a backtest** (`available_date`).
  It is late, never early: the change was public by then.
Versions detected in 2013-01 also count from INITIAL_AVAILABLE_DATE, so the dates never go back.
The state before the first recorded change has no `detected_at`. OpenFun had loaded it when the log began in
2013-01, so it counts as available from INITIAL_AVAILABLE_DATE, provided it was approved before that.

**Changes that are not changes.** OpenFun has changed the way it reads the registry (2019-10, 2026-05 …), which left log
entries for fields that appeared, disappeared or are written differently. Values are compared after normalising width,
spaces and 臺/台, versions without a remaining difference are dropped (`format_only_count`), and `approval_advanced` tells
whether the approval date moved too: without it, a difference is usually a correction by the source.

**No personal names.** The names of representatives, directors, supervisors and managers are dropped while parsing. They
reach neither the cache nor the answer; `representative_changed` and the board seats (title, the legal entity a
seat represents, shares) stay.

**Which company.** Today's listed companies, by the tax id (統一編號) in the official list. Two groups are left out:
* delisted companies: no official list gives their tax id;
* companies that were never listed: in a random sample OpenFun still showed as active several that the ministry had
  struck off (廢止) years ago (db/poc/README.md). Listed companies passed the same check.
Foreign companies (-KY) have a record only if they registered a Taiwan branch. That record has no capital, address or
board: `company_name`, `status` and the dates are all it gives.
"""
from __future__ import annotations

import gzip
import json
import re
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from itertools import groupby
from typing import Any, Optional

from . import openfun_client
from .local_dirs import CACHES, local_dir
from .sources import (
    SourceError, UpstreamBudgetExceeded, UpstreamFetchError, _record_source_error, load_basic_table, run_within_budget,
)

SHOW_URL = "https://twcompany.openfun.app/api/show/{}"
SOURCE = f"{openfun_client.ATTRIBUTION}台灣公司資料；原始來源：經濟部商業發展署 公司登記（政府資料開放授權條款第 1 版）"
MIN_DATE = date(2013, 2, 1)
INITIAL_AVAILABLE_DATE = MIN_DATE
CACHE_DIR = local_dir(CACHES / "openfun" / "company" / "v1")
CACHE_TTL = timedelta(days=1)
TAIPEI = timezone(timedelta(hours=8))
NO_TAX_ID = "00000000"           # what the official list gives for depositary receipts

# field -> the columns OpenFun has used for it, newest first
SCALARS = {
    "company_name": ("公司名稱",),
    "status": ("登記現況", "公司狀況"),
    "authorized_capital": ("資本總額(元)",),
    "paid_in_capital": ("實收資本額(元)",),
    "address": ("公司所在地",),
    "registry_office": ("登記機關",),
    "setup_date": ("核准設立日期",),
    "approval_date": ("最後核准變更日期",),
}
COMPARED = (*SCALARS, "business_item_codes", "board")
_EMPTY = ("", None, [])
TYPO_FACTOR = 8                  # a share count this many times its neighbours, and above the capital, is a typo


# ----------------------------------------------------------------------------- one state

def _text(value: Any) -> Optional[str]:
    while isinstance(value, list):           # a foreign company: [[name, remark], …]
        value = value[0] if value else None
    return re.sub(r"\s+", " ", str(value)).strip() or None if value is not None else None


def _entity(value: Any) -> Optional[str]:
    """The legal entity a seat represents. A few seats have a person's name there: too short for an entity, so dropped."""
    name = _text(value)
    return name if name and (len(name) > 4 or name[-1] in "院部會局處府署") else None


def _amount(value: Any) -> Optional[int]:
    digits = re.sub(r"[,\s]", "", str(value or ""))
    if digits and not digits.isdigit():
        raise UpstreamFetchError("OpenFun: an amount is not a number")
    return int(digits) if digits else None


def _date(value: Any) -> Optional[str]:
    try:
        return date(value["year"], value["month"], value["day"]).isoformat()
    except (TypeError, KeyError, ValueError):
        return None                          # null, or the 1911-00-00 of an empty field


def _seat(number: int, row: dict[str, Any]) -> dict[str, Any]:
    title = re.sub(r"\s+", "", str(row.get("職稱") or ""))
    title = "" if "請選擇" in title else title          # the prompt of an unfilled drop-down list
    entity = row.get("所代表法人") or None     # "" or [tax id or 0, name]
    if isinstance(entity, list):
        entity = _text(entity[1]) if len(entity) > 1 else None
    name = re.sub(r"\s+", "", str(row.get("姓名") or ""))
    return {"seat_no": number, "title": title or None, "is_independent": "獨立董事" in title, "represented_entity": _entity(entity),
            "shares": _amount(row.get("出資額")), "is_vacant": not name or "缺額" in name}


def parse_state(columns: dict[str, Any]) -> dict[str, Any]:
    """The kept fields of one state of the registry, without any personal name."""
    raw = {field: next((columns[c] for c in names if columns.get(c) not in _EMPTY), None) for field, names in SCALARS.items()}
    return {
        **{field: _text(raw[field]) for field in ("company_name", "registry_office")},
        # 2015-10 to 2019-09 the source cut many science-park addresses down to the name of the park: a missing value
        "address": None if (address := _text(raw["address"])) and address.endswith("園區") else address,
        "status": re.sub(r"\s*[(（].*", "", _text(raw["status"]) or "") or None,      # 解散 (date and number of the order)
        "authorized_capital": _amount(raw["authorized_capital"]) or None,       # 0: no par value, so there is none
        "paid_in_capital": _amount(raw["paid_in_capital"]),
        **{field: _date(raw[field]) for field in ("setup_date", "approval_date")},
        "business_item_codes": sorted({str(item[0]).strip() for item in columns.get("所營事業資料") or [] if item and item[0]}),
        "board": [_seat(n, row) for n, row in enumerate(columns.get("董監事名單") or [], 1)],
    }


def _comparable(value: Any) -> Any:
    if isinstance(value, str):
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value)).replace("臺", "台")
    if isinstance(value, dict):
        return {k: _comparable(v) for k, v in value.items()}
    return [_comparable(v) for v in value] if isinstance(value, list) else value


def _people(columns: dict[str, Any]) -> tuple[Any, Any]:
    """Representative and board names, for comparing two states only. Never returned or stored."""
    return (_comparable(_text(columns.get("代表人姓名"))),
            sorted(_comparable(str(row.get("姓名") or "")) for row in columns.get("董監事名單") or []))


# ----------------------------------------------------------------------------- all versions

def build_versions(data: dict[str, Any]) -> dict[str, Any]:
    """{versions (oldest first), format_only_count, chain_breaks} from the `data` of one answer."""
    logs = data.get("_change_logs") or {}
    if not isinstance(logs, dict):
        raise UpstreamFetchError("OpenFun: unexpected layout of the change log")
    columns = {k: v for k, v in data.items() if not k.startswith("_") and k != "財政部"}
    changes: dict[int, dict[str, tuple[Any, Any]]] = defaultdict(dict)
    try:
        for column, entries in logs.items():
            for entry in entries:
                changes[int(entry["db_updated_at"])][column] = (entry["old_value"], entry["new_value"])
    except (KeyError, TypeError, ValueError):
        raise UpstreamFetchError("OpenFun: unexpected layout of the change log") from None

    kept = {c for names in SCALARS.values() for c in names} | {"所營事業資料", "代表人姓名"}
    states, breaks = [], 0                   # newest first
    for moment in sorted(changes, reverse=True):
        states.append((moment, dict(columns)))
        for column, (old, new) in changes[moment].items():
            have = columns.get(column)
            if column in kept and have != new and not (have in _EMPTY and new in _EMPTY):
                breaks += 1
            if old in _EMPTY:
                columns.pop(column, None)
            else:
                columns[column] = old
    if any(columns.get(c) not in _EMPTY for c in SCALARS["company_name"]) or not states:
        states.append((None, columns))

    versions: list[dict[str, Any]] = []
    previous, people, format_only = None, None, 0
    for moment, columns in reversed(states):
        state, now = parse_state(columns), _people(columns)
        if state["company_name"] is None:    # a branch, a business or an empty record under this id at that time
            previous, people = None, None
            continue
        if previous is None:
            changed = []
        else:
            changed = [f for f in COMPARED if _comparable(state[f]) != _comparable(previous[f])]
            # a field the source stopped or started giving is not a change of the company
            changed = [f for f in changed if state[f] not in _EMPTY and previous[f] not in _EMPTY]
            for index, field in enumerate(("representative", "board_members")):
                if now[index] != people[index] and now[index] and people[index]:
                    changed.append(field)
            if not changed:
                format_only += 1
                previous, people = _carry(state, previous), tuple(n or p for n, p in zip(now, people))
                continue
            state, now = _carry(state, previous), tuple(n or p for n, p in zip(now, people))
        detected = datetime.fromtimestamp(moment, TAIPEI) if moment is not None else None
        versions.append({
            "version_no": len(versions) + 1,
            "detected_at": detected.isoformat() if detected else None,
            "available_date": _available_date(detected, state["approval_date"]),
            "is_first": previous is None,
            "changed_fields": changed,
            "approval_advanced": bool(previous and (state["approval_date"] or "") > (previous["approval_date"] or "")),
            "representative_changed": "representative" in changed,
            "board_members_changed": "board_members" in changed,
            **state,
        })
        previous, people = state, now
    _drop_impossible_amounts(versions)
    return {"versions": versions, "format_only_count": format_only, "chain_breaks": breaks}


def _drop_impossible_amounts(versions: list[dict[str, Any]]) -> None:
    """Blank amounts that cannot be true. The right number is not guessed.

    * The registry sometimes holds two share counts typed as one (6448695 and 6286695 as 64,486,956,286,695) or extra
      zeros. Such a seat has more shares than the largest capital the company ever had in NT$, and at least TYPO_FACTOR
      times what the same seat has in the versions before and after. The largest capital, because in one version the
      capital itself may be the wrong number. Both conditions, because shares may have a par value below NT$1.
    * A company without par value has no authorized capital: the field turns empty, or 0. `_carry` then keeps the old
      amount, which the paid-in capital outgrows.
    """
    capital = max((v["paid_in_capital"] or 0 for v in versions), default=0)
    seats = defaultdict(list)
    for version in versions:
        for seat in version["board"]:
            if seat["shares"]:
                seats[seat["title"], seat["represented_entity"] or seat["seat_no"]].append(seat)
        if version["authorized_capital"] is not None and version["authorized_capital"] < (version["paid_in_capital"] or 0):
            version["authorized_capital"] = None
    if not capital:
        return
    for same in seats.values():
        # versions in which the list did not change repeat the same number, so compare runs of equal numbers
        runs = [(shares, list(run)) for shares, run in groupby(same, key=lambda seat: seat["shares"])]
        for n, (shares, run) in enumerate(runs):
            around = [value for value, _ in runs[max(n - 1, 0):n] + runs[n + 1:n + 2]]
            if around and shares > capital and shares >= TYPO_FACTOR * max(around):
                for seat in run:
                    seat["shares"] = None


def _carry(state: dict[str, Any], previous: dict[str, Any]) -> dict[str, Any]:
    return {field: previous[field] if state[field] in _EMPTY else state[field] for field in state}


def _available_date(detected: Optional[datetime], approval: Optional[str]) -> Optional[str]:
    if detected:
        return max(detected.date(), INITIAL_AVAILABLE_DATE).isoformat()          # never before the first version's
    if approval and approval < INITIAL_AVAILABLE_DATE.isoformat():
        return INITIAL_AVAILABLE_DATE.isoformat()
    return None


# ----------------------------------------------------------------------------- fetching

async def _fetch(tax_id: str) -> dict[str, Any]:
    answer = await openfun_client.request_json("GET", SHOW_URL.format(tax_id), params={"with_changelog": "1"})
    data = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(data, dict):
        raise UpstreamFetchError("OpenFun: unexpected answer layout")
    return {"tax_id": tax_id, "fetched_at": datetime.now(TAIPEI).isoformat(timespec="seconds"), **build_versions(data)}


async def load(tax_id: str) -> dict[str, Any]:
    """All versions of one company, from the disk cache when it is younger than CACHE_TTL."""
    path = CACHE_DIR / f"{tax_id}.json.gz"
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            stored = json.load(handle)
        if datetime.now(TAIPEI) - datetime.fromisoformat(stored["fetched_at"]) < CACHE_TTL:
            return stored
    except (OSError, EOFError, ValueError, KeyError):
        pass
    try:
        payload = await _fetch(tax_id)
    except openfun_client.OpenFunTokenMissing:
        raise
    except UpstreamFetchError as exc:
        _record_source_error(SourceError(source="OpenFun", url=SHOW_URL.format(tax_id), status_code=None, message=str(exc),
                                         is_rate_limited=isinstance(exc, openfun_client.OpenFunRefused)))
        raise
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    temporary.replace(path)
    return payload


async def tax_id_of(stock_id: str) -> Optional[str]:
    """The tax id in the official list, None for a depositary receipt. LookupError: not listed today."""
    row = (await load_basic_table()).get(stock_id)
    if row is None:
        raise LookupError(f"{stock_id} is not in today's official list of listed companies")
    tax_id = str(row.get("tax_id") or "").strip()
    return tax_id if re.fullmatch(r"\d{8}", tax_id) and tax_id != NO_TAX_ID else None


async def _history(stock_id: str) -> dict[str, Any]:
    tax_id = await tax_id_of(stock_id)
    payload = await load(tax_id) if tax_id else {"versions": [], "fetched_at": None, "format_only_count": 0, "chain_breaks": 0}
    return {
        "stock_id": stock_id, "tax_id": tax_id, "found": bool(payload["versions"]), "fetched_at": payload["fetched_at"],
        "count": len(payload["versions"]), "format_only_count": payload["format_only_count"],
        "chain_breaks": payload["chain_breaks"], "source": SOURCE,
        "versions": [v if v["is_first"] or "board" in v["changed_fields"] else {**v, "board": None} for v in payload["versions"]],
    }


async def get_history(stock_id: str) -> dict[str, Any]:
    try:
        return await run_within_budget(_history(stock_id))
    except UpstreamBudgetExceeded as exc:
        raise UpstreamFetchError(f"OpenFun company registry: {exc}") from None


async def get_as_of(stock_id: str, as_of: date) -> dict[str, Any]:
    """The newest version that was available on `as_of` (a version seen that day counts)."""
    history = await get_history(stock_id)
    known = [v for v in history["versions"] if v["available_date"] and v["available_date"] <= as_of.isoformat()]
    latest = None
    if known:
        # `board` is kept only where it changed, so the unchanged list may stand on an older version without a date
        so_far = [v for v in history["versions"] if v["version_no"] <= known[-1]["version_no"]]
        board = next(v["board"] for v in reversed(so_far) if v["board"] is not None)
        latest = {**known[-1], "board": board}
    return {
        "stock_id": stock_id, "tax_id": history["tax_id"], "as_of": as_of.isoformat(), "found": bool(known),
        "data_date": known[-1]["available_date"] if known else None, "fetched_at": history["fetched_at"],
        "registration": latest, "source": SOURCE,
    }
