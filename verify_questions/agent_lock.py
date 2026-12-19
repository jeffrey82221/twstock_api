"""驗證 agent 與修復 agent 共用同一個 DB 與 API 時的執行期鎖（README §11.0）。

兩個 agent 各自在不同的 git 工作目錄（主目錄／worktree）裡工作，但補爬、跑斷言、重啟 API、
重建 view／IMMV、刪列重爬都打在同一個 Postgres 與 port 5002 上。這個鎖讓兩邊不會同時動 DB：

    .venv/bin/python verify_questions/agent_lock.py acquire verify --note "Q085 補爬＋斷言" --wait 30
    .venv/bin/python verify_questions/agent_lock.py release verify
    .venv/bin/python verify_questions/agent_lock.py status

- 鎖檔放在**主工作目錄**的 `verify_questions/locks/`（gitignore），從 worktree 執行也指到同一處
  （`git worktree list` 的第一列）；測試用 `AGENT_LOCK_DIR` 覆寫。
- `acquire` 先以 O_EXCL 建立自己的鎖，再看對方的鎖；對方持有就刪掉自己的、等一下重試
  （兩邊同時搶也不會都拿到）。`--wait` 分鐘內拿不到 → exit 2。
- 超過 `AGENT_LOCK_STALE_HOURS`（預設 3）小時的鎖視為過期（agent 當掉沒釋放），會被忽略並印警告。
- 自己的鎖已存在且未過期 → exit 3（上一步忘了 release，或另一個同角色的 agent 正在跑）；
  確定是自己留下的才加 `--force` 覆寫。

exit code：0 成功；2 對方持有、等待逾時；3 自己的鎖已存在。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

ROLES = ("verify", "fix")


def lock_dir() -> Path:
    env = os.environ.get("AGENT_LOCK_DIR")
    if env:
        return Path(env)
    here = Path(__file__).resolve().parent
    try:
        out = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=here,
                             capture_output=True, text=True, check=True).stdout
        main = Path(out.splitlines()[0].split(" ", 1)[1])
    except Exception:
        main = here.parent
    return main / "verify_questions" / "locks"


def stale_hours() -> float:
    return float(os.environ.get("AGENT_LOCK_STALE_HOURS", "3"))


def _path(role: str) -> Path:
    return lock_dir() / f"{role}.lock"


def _other(role: str) -> str:
    return "fix" if role == "verify" else "verify"


def read_lock(role: str) -> Optional[dict]:
    try:
        return json.loads(_path(role).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (json.JSONDecodeError, OSError):
        return {"role": role, "note": "（無法解析的鎖檔）", "since": None}


def age_hours(info: dict, now: Optional[dt.datetime] = None) -> Optional[float]:
    since = info.get("since")
    if not since:
        return None
    now = now or dt.datetime.now(dt.timezone.utc)
    return (now - dt.datetime.fromisoformat(since)).total_seconds() / 3600


def is_stale(info: dict, now: Optional[dt.datetime] = None) -> bool:
    age = age_hours(info, now)
    return age is not None and age > stale_hours()


def _write_exclusive(role: str, note: str) -> bool:
    path = _path(role)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"role": role, "note": note,
                   "since": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")},
                  f, ensure_ascii=False)
    return True


def acquire(role: str, note: str, wait_minutes: float = 0, force: bool = False,
            poll_seconds: float = 30) -> int:
    mine = read_lock(role)
    if mine is not None:
        if force or is_stale(mine):
            print(f"覆寫{'過期的' if not force else ''}自己的鎖：{mine}", file=sys.stderr)
            _path(role).unlink(missing_ok=True)
        else:
            print(f"{role}.lock 已存在：{mine}（忘了 release？確定是自己留下的才加 --force）", file=sys.stderr)
            return 3
    deadline = time.monotonic() + wait_minutes * 60
    while True:
        if not _write_exclusive(role, note):
            print(f"{role}.lock 被同角色搶先建立：{read_lock(role)}", file=sys.stderr)
            return 3
        other = read_lock(_other(role))
        if other is None:
            return 0
        if is_stale(other):
            print(f"忽略過期的 {_other(role)}.lock（{age_hours(other):.1f} 小時）：{other}", file=sys.stderr)
            return 0
        _path(role).unlink(missing_ok=True)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            print(f"{_other(role)}.lock 持有中：{other}", file=sys.stderr)
            return 2
        time.sleep(min(remaining, poll_seconds * (0.5 + random.random())))


def release(role: str) -> int:
    path = _path(role)
    if not path.exists():
        print(f"{role}.lock 不存在（已釋放）", file=sys.stderr)
        return 0
    path.unlink()
    return 0


def status() -> int:
    for role in ROLES:
        info = read_lock(role)
        if info is None:
            print(f"{role:6} 空閒")
        else:
            age = age_hours(info)
            flag = "（過期）" if is_stale(info) else ""
            age_txt = f"{age:.1f} 小時" if age is not None else "?"
            print(f"{role:6} 持有 {age_txt}{flag}：{info.get('note')}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("acquire")
    a.add_argument("role", choices=ROLES)
    a.add_argument("--note", required=True, help="在做什麼、動到哪些表（例：I042 重啟 API＋重爬 ohlcv_daily）")
    a.add_argument("--wait", type=float, default=0, help="對方持有時最多等幾分鐘")
    a.add_argument("--force", action="store_true", help="覆寫自己留下的鎖")
    r = sub.add_parser("release")
    r.add_argument("role", choices=ROLES)
    sub.add_parser("status")
    args = ap.parse_args(argv)
    if args.cmd == "acquire":
        return acquire(args.role, args.note, args.wait, args.force)
    if args.cmd == "release":
        return release(args.role)
    return status()


if __name__ == "__main__":
    sys.exit(main())
