"""agent_lock.py：驗證 agent 與修復 agent 不會同時持有 DB 執行期鎖（README §11.0）。"""
import datetime as dt
import json

import pytest

from verify_questions import agent_lock


@pytest.fixture(autouse=True)
def _lock_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_LOCK_DIR", str(tmp_path))
    monkeypatch.delenv("AGENT_LOCK_STALE_HOURS", raising=False)
    return tmp_path


def test_acquire_and_release():
    assert agent_lock.acquire("verify", "Q085") == 0
    assert agent_lock.read_lock("verify")["note"] == "Q085"
    assert agent_lock.release("verify") == 0
    assert agent_lock.read_lock("verify") is None


def test_other_role_blocks_and_leaves_no_lock_behind():
    assert agent_lock.acquire("fix", "I042 重啟 API") == 0
    assert agent_lock.acquire("verify", "Q085", wait_minutes=0) == 2
    assert agent_lock.read_lock("verify") is None  # 拿不到時不留下自己的鎖
    agent_lock.release("fix")
    assert agent_lock.acquire("verify", "Q085") == 0


def test_own_lock_exists_requires_force():
    assert agent_lock.acquire("verify", "first") == 0
    assert agent_lock.acquire("verify", "second") == 3
    assert agent_lock.acquire("verify", "second", force=True) == 0
    assert agent_lock.read_lock("verify")["note"] == "second"


def test_stale_other_lock_is_ignored(_lock_dir):
    old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)).isoformat(timespec="seconds")
    (_lock_dir / "fix.lock").write_text(json.dumps({"role": "fix", "note": "crashed", "since": old}))
    assert agent_lock.acquire("verify", "Q085") == 0


def test_waits_until_other_releases(monkeypatch):
    assert agent_lock.acquire("fix", "I042") == 0
    calls = []

    def fake_sleep(seconds):
        calls.append(seconds)
        agent_lock.release("fix")

    monkeypatch.setattr(agent_lock.time, "sleep", fake_sleep)
    assert agent_lock.acquire("verify", "Q085", wait_minutes=1, poll_seconds=1) == 0
    assert len(calls) == 1
