"""Files the TAIFEX adapter must keep, outside the repo and outside /tmp.

* `openapi/<dataset>/<YYYYMMDD>/<fetched_at>_<sha>.json.gz`: every distinct answer of the TAIFEX OpenAPI. It only
  serves the latest day, so an answer that is not kept cannot be downloaded again. Files are never changed or
  deleted; a corrected answer for the same day is added next to the first one and the newest is used.
* `cooldown.json`: until when a host that answered with a Cloudflare challenge must be left alone. On disk, so
  a restart or a second process does not start asking again.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

STORE_DIR = Path(os.environ.get("TAIFEX_STORE_DIR") or Path.home() / ".local" / "share" / "twstock_api" / "taifex")
COOLDOWN_S = 6 * 3600


def _write_whole(path: Path, data: bytes) -> None:
    """Whole file or nothing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


# ---------- kept OpenAPI answers ----------
def _day_dir(dataset: str, day: date) -> Path:
    return STORE_DIR / "openapi" / dataset / f"{day:%Y%m%d}"


def save(dataset: str, day: date, rows: list[dict[str, Any]], url: str) -> bool:
    """Keep `rows` as the answer for `day`. False when the newest kept answer is already the same."""
    body = json.dumps(rows, ensure_ascii=False, sort_keys=True)
    sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
    kept = _files(dataset, day)
    if kept and kept[-1].name.split("_")[1].startswith(sha[:16]):
        return False
    now = datetime.now(timezone.utc)
    record = {"dataset": dataset, "data_date": day.isoformat(), "fetched_at": now.isoformat(), "url": url,
              "sha256": sha, "rows": rows}
    _write_whole(_day_dir(dataset, day) / f"{now:%Y%m%dT%H%M%S%f}_{sha[:16]}.json.gz",
                 gzip.compress(json.dumps(record, ensure_ascii=False).encode("utf-8")))
    return True


def _files(dataset: str, day: date) -> list[Path]:
    return sorted(_day_dir(dataset, day).glob("*_*.json.gz"))


def load(dataset: str, day: date) -> Optional[list[dict[str, Any]]]:
    """The newest kept answer for `day`. A damaged file raises: it must not look like "no data"."""
    files = _files(dataset, day)
    if not files:
        return None
    return json.loads(gzip.decompress(files[-1].read_bytes()))["rows"]


def kept_days(dataset: str, start: date, end: date) -> list[date]:
    """Days from `start` to `end` with a kept answer, newest first."""
    days = (end - timedelta(days=n) for n in range((end - start).days + 1))
    return [day for day in days if _files(dataset, day)]


# ---------- hosts to leave alone ----------
def _cooldowns() -> dict[str, float]:
    try:
        return {str(k): float(v) for k, v in json.loads((STORE_DIR / "cooldown.json").read_text()).items()}
    except (FileNotFoundError, ValueError, TypeError, AttributeError):
        return {}


def cooldown_until(host: str) -> Optional[datetime]:
    """When `host` may be asked again, or None when it may be asked now."""
    until = _cooldowns().get(host, 0.0)
    return datetime.fromtimestamp(until, timezone.utc) if until > time.time() else None


def start_cooldown(host: str) -> None:
    _write_whole(STORE_DIR / "cooldown.json",
                 json.dumps({**_cooldowns(), host: time.time() + COOLDOWN_S}).encode())
