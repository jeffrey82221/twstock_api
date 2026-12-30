"""登記工廠名錄（經濟部產業發展署，政府資料開放平臺 dataset 6569）：上市櫃公司在台灣登記的工廠。

Upstream (open data, free, no API key): ZIP_URL, about 6 MB, holds one UTF-8 CSV with every registered factory in Taiwan
(about 100,000 rows). It is overwritten in place, so the past cannot be downloaded: each version is kept here as a
snapshot.
The address is fixed on purpose. The dataset page names it through a list on www.ida.gov.tw, and that site blocks
programs (2026-12-25), so the list is not read (repo owner's decision). If the download starts to fail, look up the new
address on the dataset page by hand. Requests use the default headers; a refusal or a block page is reported, not
retried and not worked around.

Point in time:
  * `available_date` is the Taipei day this system obtained a version. A query for `as_of` reads the newest snapshot
    with available_date <= as_of. Before the first snapshot there is no answer; a later version is never used instead.
  * The approval dates in the file are when the government approved a factory, not when the market could know of it.
  * Upstream is read at most once per Taipei day, so one day has at most one snapshot. A version whose CSV equals the
    newest snapshot is not stored again. A stored snapshot is never changed.

What a snapshot holds: the companies listed on that day, and the factories whose 統一編號 is one of theirs. The name of
the person responsible for the factory is dropped while parsing; the ZIP itself never touches the disk.
STORE_DIR is outside the repo. It is not a cache: old snapshots cannot be downloaded again.
"""
from __future__ import annotations

import asyncio
import csv
import gzip
import hashlib
import html
import io
import json
import logging
import os
import re
import tempfile
import zipfile
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import httpx

from . import sources
from .errors import BLOCK_PAGE_MARKER, UpstreamBlockedError, UpstreamFetchError, is_cloudflare_block_page
from .local_dirs import STORES, local_dir
from .request_deadline import run_with_deadline, shared
from .sources import SourceError, _classify_http_exc, _record_source_error

logger = logging.getLogger(__name__)

ZIP_URL = ("https://serv.gcis.nat.gov.tw/RDownLoad/Data/statistical/"
           "%E7%94%9F%E7%94%A2%E4%B8%AD%E5%B7%A5%E5%BB%A0%E6%B8%85%E5%86%8A.zip")      # 生產中工廠清冊.zip
SOURCE = "經濟部產業發展署 登記工廠名錄（data.gov.tw/dataset/6569，政府資料開放授權條款第 1 版）"
SOURCE_NAME = "FactoryRegistry"
STORE_DIR = local_dir(STORES / "factory_registry", "FACTORY_REGISTRY_DIR")

ATTEMPTS = 2
ATTEMPT_TIMEOUT_S = 15.0
TOTAL_BUDGET_S = 35.0            # below Postgres' 45 s http.timeout_msec
MAX_CSV_BYTES = 300_000_000      # 29 MB in 2026-12
MIN_ROWS = 80_000                # 101,674 in 2026-12; fewer means an incomplete file
MIN_MATCHED_COMPANIES = 800      # 1,180 in 2026-12

# CSV column -> field. 工廠負責人姓名 is deliberately absent, 工廠設立許可案號 is not needed.
COLUMNS = {
    "工廠登記編號": "factory_id", "工廠名稱": "factory_name", "工廠地址": "address", "工廠市鎮鄉村里": "township",
    "統一編號": "tax_id", "工廠組織型態": "organization_type", "工廠登記狀態": "status",
    "工廠設立核准日期": "establishment_approval_date", "工廠登記核准日期": "registration_approval_date",
    "產業類別": "industries", "主要產品": "products",
}
DATE_FIELDS = ("establishment_approval_date", "registration_approval_date")

_lock = asyncio.Lock()


class NoSnapshot(LookupError):
    """There is no snapshot that may answer the question (HTTP 404, not "no factory")."""


def taipei_today() -> date:
    return datetime.now(timezone(timedelta(hours=8))).date()


# ---------- parsing ----------
def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value)).strip()            # `&#21452;` for a character Big5 lacks


def parse_roc_date(value: str, latest: date) -> Optional[str]:
    """民國 7 碼 → ISO. None for blank, impossible, later than `latest`, or 民國 1 年 (0010101 is a filler)."""
    m = re.fullmatch(r"(\d{3})(\d{2})(\d{2})", value.strip())
    if not m or int(m[1]) <= 1:
        return None
    try:
        day = date(int(m[1]) + 1911, int(m[2]), int(m[3]))
    except ValueError:
        return None
    return day.isoformat() if day <= latest else None


def parse_categories(value: str) -> list[dict]:
    """`22塑膠製品製造業  、25金屬製品製造業` → [{code, name}]. Names contain 、 too (`電腦、電子產品…`), so split only
    where a code follows. Repeats are dropped; a few old rows have a bare 7-digit code without a name."""
    out: list[dict] = []
    for part in re.split(r"、(?=\d{2})", value):
        part = _clean(part).strip("、")
        if not part:
            continue
        code = re.match(r"\d*", part)[0]
        item = {"code": code or None, "name": part[len(code):].strip() or None}
        if item not in out:
            out.append(item)
    return out


def unzip_csv(content: bytes) -> tuple[str, bytes]:
    """(file name, CSV bytes). zipfile checks the CRC, so a damaged download raises."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            files = [i for i in archive.infolist() if i.filename.lower().endswith(".csv")]
            if len(files) != 1:
                raise ValueError(f"expected one CSV in the ZIP, got {[i.filename for i in archive.infolist()][:5]}")
            if files[0].file_size > MAX_CSV_BYTES:
                raise ValueError(f"CSV is too large: {files[0].file_size} bytes")
            return files[0].filename, archive.read(files[0])
    except zipfile.BadZipFile as exc:
        raise ValueError(f"not a complete ZIP ({exc}): {content[:80]!r}") from exc


def data_month(filename: str) -> Optional[str]:
    """`11511.csv` → `2026-11`: the month the file describes. None when the name has another form."""
    m = re.search(r"(?<!\d)(\d{3})(0[1-9]|1[0-2])\.csv$", filename, re.I)
    return f"{int(m[1]) + 1911}-{m[2]}" if m else None


def valid_tax_id(value: Any) -> Optional[str]:
    """TDR issuers are listed with 00000000, and a few factories use it as well: that is not a match."""
    text = str(value or "").strip()
    return text if re.fullmatch(r"\d{8}", text) and text != "00000000" else None


def build_snapshot(filename: str, content: bytes, listed: dict[str, dict], available: date) -> dict:
    rows = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""))
    header = [h.strip() for h in next(rows, [])]
    missing = [c for c in COLUMNS if c not in header]
    if missing:
        raise ValueError(f"CSV columns changed: missing {missing}, got {header[:20]}")
    index = {field: header.index(column) for column, field in COLUMNS.items()}

    companies = [{"stock_id": code, "company_name": row.get("company_name") or "", "market": row.get("market"),
                  "tax_id": valid_tax_id(row.get("tax_id"))} for code, row in sorted(listed.items())]
    codes: dict[str, list[str]] = {}
    for company in companies:
        if company["tax_id"]:
            codes.setdefault(company["tax_id"], []).append(company["stock_id"])

    total, factories, seen = 0, [], {}
    for row in rows:
        if not row:
            continue
        total += 1
        if len(row) != len(header):
            raise ValueError(f"row {total + 1} has {len(row)} columns, the header has {len(header)}")
        tax_id = valid_tax_id(row[index["tax_id"]])
        if tax_id not in codes:
            continue
        item: dict[str, Any] = {field: _clean(row[i]) or None for field, i in index.items()}
        for field in DATE_FIELDS:
            raw = row[index[field]].strip()
            item[field] = parse_roc_date(raw, available)
            if raw and item[field] is None:
                logger.warning("factory %s: %s %r is not a usable date", item["factory_id"], field, raw)
        for field in ("industries", "products"):
            item[field] = parse_categories(row[index[field]])
        if not item["factory_id"] or not item["factory_name"]:
            raise ValueError(f"row {total + 1} has no factory id or name")
        if item["factory_id"] in seen:
            if seen[item["factory_id"]] != item:
                raise ValueError(f"factory {item['factory_id']} appears twice with different content")
            continue
        seen[item["factory_id"]] = item
        factories += [{"stock_id": code, **item} for code in codes[tax_id]]
    if total < MIN_ROWS:
        raise ValueError(f"only {total} factories in {filename} (expected at least {MIN_ROWS})")

    counts: dict[str, int] = {}
    for item in factories:
        counts[item["stock_id"]] = counts.get(item["stock_id"], 0) + 1
    if len(counts) < MIN_MATCHED_COMPANIES:
        raise ValueError(f"only {len(counts)} listed companies matched (expected at least {MIN_MATCHED_COMPANIES})")
    for company in companies:
        company["factory_count"] = counts.get(company["stock_id"], 0) if company["tax_id"] else None
    factories.sort(key=lambda f: (f["stock_id"], f["factory_id"]))
    return {"available_date": available.isoformat(), "data_month": data_month(filename), "source_file": filename,
            "source_sha256": hashlib.sha256(content).hexdigest(), "registry_rows": total,
            "companies": companies, "factories": factories}


# ---------- store ----------
def snapshot_dates() -> list[date]:
    return sorted(date.fromisoformat(p.name[:10]) for p in STORE_DIR.glob("????-??-??.json.gz"))


@lru_cache(maxsize=4)
def _read(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        snapshot = json.load(handle)
    for factory in snapshot["factories"]:                # files stored before 2026-12-30 still have them
        factory.update((k, _clean(factory[k])) for k in ("factory_name", "address") if factory.get(k))
    return snapshot


def read_snapshot(day: date) -> dict:
    return _read(STORE_DIR / f"{day.isoformat()}.json.gz")


def _write_new(path: Path, data: bytes, replace: bool = False) -> None:
    """Whole file or nothing. Without `replace` an existing file is kept: snapshots are never changed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        if replace:
            os.replace(tmp, path)
        else:
            try:
                os.link(tmp, path)
            except FileExistsError:
                logger.info("snapshot %s already exists, kept", path.name)
    finally:
        Path(tmp).unlink(missing_ok=True)


def last_checked() -> Optional[date]:
    try:
        return date.fromisoformat(json.loads((STORE_DIR / "last_check.json").read_text())["checked_on"])
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return None


# ---------- upstream ----------
async def _download() -> bytes:
    """The ZIP. Only a network error or a 5xx is tried again: any other answer is the site saying no."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            async with httpx.AsyncClient(timeout=ATTEMPT_TIMEOUT_S, follow_redirects=True) as client:
                response = await client.get(ZIP_URL)
            response.raise_for_status()
            return response.content
        except httpx.HTTPError as exc:
            refused = isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500
            if refused or attempt == ATTEMPTS:
                raise
            await asyncio.sleep(0.6 * attempt)
    raise AssertionError("unreachable")


async def _refresh() -> None:
    """Read upstream once per Taipei day and store a snapshot when the content is new."""
    async with _lock:
        if last_checked() == taipei_today():
            return
        try:
            filename, content = unzip_csv(await _download())
            days = snapshot_dates()
            today = taipei_today()                       # after the download: never earlier than we had it
            if not days or read_snapshot(days[-1])["source_sha256"] != hashlib.sha256(content).hexdigest():
                listed = await sources.load_basic_table()
                snapshot = await asyncio.to_thread(build_snapshot, filename, content, listed, today)
                packed = gzip.compress(json.dumps(snapshot, ensure_ascii=False).encode("utf-8"))
                _write_new(STORE_DIR / f"{today.isoformat()}.json.gz", packed)
        except UpstreamFetchError:
            raise
        except (httpx.HTTPError, ValueError) as exc:     # ValueError includes UnicodeDecodeError
            status, message, limited = _classify_http_exc(exc, ZIP_URL)
            blocked = isinstance(exc, httpx.HTTPStatusError) and is_cloudflare_block_page(exc.response)
            if blocked:
                message = f"{BLOCK_PAGE_MARKER} {message}"
            _record_source_error(SourceError(
                source=SOURCE_NAME, url=ZIP_URL, status_code=status, message=message, is_rate_limited=limited))
            raise (UpstreamBlockedError if blocked else UpstreamFetchError)(f"登記工廠名錄 {ZIP_URL}: {message}") from exc
        _write_new(STORE_DIR / "last_check.json", json.dumps({"checked_on": today.isoformat()}).encode(), replace=True)


async def refresh() -> None:
    """`_refresh` within the request budget. A caller that gives up leaves the download running for the next one."""
    if last_checked() != taipei_today():
        await run_with_deadline(
            shared(_refresh, "登記工廠名錄 download", lambda: sources.basic_table_loading_from or SOURCE_NAME),
            TOTAL_BUDGET_S)


# ---------- queries ----------
def _snapshot_info(snapshot: dict) -> dict:
    return {k: snapshot[k] for k in ("available_date", "data_month", "source_sha256")}


async def list_snapshots() -> dict:
    """Every stored version, after making sure today's has been looked for."""
    await refresh()
    rows = []
    for day in snapshot_dates():
        snapshot = read_snapshot(day)
        rows.append({**_snapshot_info(snapshot), "registry_rows": snapshot["registry_rows"],
                     "company_count": len(snapshot["companies"]), "factory_count": len(snapshot["factories"])})
    return {"last_checked": last_checked(), "snapshots": rows, "source": SOURCE}


def get_snapshot(available: date) -> dict:
    """One stored version, whole market. Never reads upstream."""
    if available not in snapshot_dates():
        raise NoSnapshot(f"no 登記工廠名錄 snapshot was obtained on {available.isoformat()}")
    snapshot = read_snapshot(available)
    return {**_snapshot_info(snapshot), "company_count": len(snapshot["companies"]),
            "factory_count": len(snapshot["factories"]), "companies": snapshot["companies"],
            # data_month is repeated in every item so that the SQL view unpacks this 2 MB response only once
            "factories": [{**f, "data_month": snapshot["data_month"]} for f in snapshot["factories"]], "source": SOURCE}


async def get_company_factories(stock_id: str, as_of: date) -> dict:
    if as_of >= taipei_today():
        await refresh()                                  # a past as_of only needs what is already stored
    days = snapshot_dates()
    usable = [d for d in days if d <= as_of]
    if not usable:
        first = f"the first snapshot was obtained on {days[0].isoformat()}" if days else "no snapshot has been obtained yet"
        raise NoSnapshot(f"no 登記工廠名錄 data as of {as_of.isoformat()}: {first}, and the registry has no history")
    snapshot = read_snapshot(usable[-1])
    company = next((c for c in snapshot["companies"] if c["stock_id"] == stock_id), None)
    if company is None:
        raise NoSnapshot(f"stock_id={stock_id!r} was not a listed company (上市／上櫃) in the snapshot of "
                         f"{snapshot['available_date']}")
    items = [f for f in snapshot["factories"] if f["stock_id"] == stock_id]
    reason = None if items else "no_registered_factory" if company["tax_id"] else "no_tax_id"
    return {"found": bool(items), "reason": reason, "stock_id": stock_id, "company_name": company["company_name"],
            "tax_id": company["tax_id"], "as_of": as_of, **_snapshot_info(snapshot), "count": len(items),
            "items": items, "source": SOURCE}
