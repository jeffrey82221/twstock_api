"""模擬時鐘的 event loop：等待只會把時鐘往前撥，不會真的睡。"""
import asyncio
import re
import selectors
from pathlib import Path

_SETTING_SQL = Path(__file__).resolve().parents[2] / "db" / "setting.sql"
POSTGRES_TIMEOUT_S = int(re.search(
    r"^SET http\.timeout_msec = (\d+);", _SETTING_SQL.read_text(encoding="utf-8"), re.M).group(1)) / 1000


class FakeClockLoop(asyncio.SelectorEventLoop):
    def __init__(self):
        self.now = 1000.0
        selector = selectors.DefaultSelector()
        real_select = selector.select

        def select(timeout=None):
            self.now += timeout or 0
            return real_select(0)

        selector.select = select
        super().__init__(selector)

    def time(self):
        return self.now


def run(coro_fn):
    """(result or exception, simulated seconds)"""
    loop = FakeClockLoop()
    try:
        start = loop.now
        try:
            out = loop.run_until_complete(coro_fn())
        except Exception as exc:  # noqa: BLE001
            out = exc
        elapsed = loop.now - start
        pending = asyncio.all_tasks(loop)
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.wait(pending))
        return out, elapsed
    finally:
        loop.close()
