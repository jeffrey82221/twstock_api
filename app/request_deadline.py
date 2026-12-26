"""一次 API 請求的整體時間上限，以及時間用完時「正在等哪個上游」。

Postgres 的 `http.timeout_msec` 是 45 秒（db/setting.sql）。DB 先放棄的話只會留下
「Operation timed out after 45001 milliseconds」，看不出是哪個上游。用法：

    await run_with_deadline(work(), TOTAL_BUDGET_S)      # 整個請求；超過 → UpstreamFetchError（指出在等誰）
      ├─ waiting_on("TWSE", "BWIBBU_d 2026-10-05")       # 下載前先記下要等誰
      ├─ await attempt("TPEx", "dailyQuotes …", fetch)   # 單次等待有上限，逾時就重試
      └─ await shared(load_table, "listed-company list", source)  # 多個請求共用的載入：期限到只有自己放棄
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
from typing import Any, Awaitable, Callable, Optional, Union

from .sources import SourceError, UpstreamFetchError, _record_source_error

logger = logging.getLogger("twstock_api.deadline")

# 可變的 dict：子 task 會複製 context，但看到的是同一個物件。
_waiting: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar("twstock_api_waiting_on", default=None)
_shared_loads: set[asyncio.Task] = set()     # strong refs；呼叫端放棄後載入仍要跑完


def waiting_on(source: Union[str, Callable[[], str]], what: Union[str, Callable[[], str]]) -> None:
    """記下目前在等的上游；兩個參數都可以是函式，到真正逾時才決定內容（共用載入會換上游、並行下載會陸續完成）。"""
    state = _waiting.get()
    if state is not None:
        state.update(source=source, what=what)


async def run_with_deadline(work: Awaitable[Any], total_s: float) -> Any:
    """最多等 `total_s` 秒；超過就取消 `work`，記錄正在等的上游並拋 `UpstreamFetchError`。"""
    state: dict = {"source": "upstream", "what": "request"}
    token = _waiting.set(state)
    try:
        return await asyncio.wait_for(work, total_s)
    except asyncio.TimeoutError:
        source = state["source"]() if callable(state["source"]) else state["source"]
        what = state["what"]() if callable(state["what"]) else state["what"]
        message = f"{what} not ready within the {total_s:.0f}s request budget"
        _record_source_error(SourceError(source=source, url=what, status_code=None, message=message))
        raise UpstreamFetchError(f"{source}: {message}") from None
    finally:
        _waiting.reset(token)


async def attempt(source: str, what: str, fetch: Callable[[], Awaitable[Any]], *,
                  timeout_s: float, attempts: int, backoff_s: float = 0.6) -> Any:
    """執行 `fetch()`，每次最多 `timeout_s` 秒；只有逾時才重試，其他結果與例外原樣交給呼叫端。"""
    waiting_on(source, what)
    for n in range(1, attempts + 1):
        try:
            return await asyncio.wait_for(fetch(), timeout_s)
        except asyncio.TimeoutError:
            logger.warning("%s %s attempt %d/%d timed out after %.0fs", source, what, n, attempts, timeout_s)
            if n < attempts:
                await asyncio.sleep(backoff_s * n)
    message = f"{what} timed out {attempts} times ({timeout_s:.0f}s each)"
    _record_source_error(SourceError(source=source, url=what, status_code=None, message=message))
    raise UpstreamFetchError(f"{source}: {message}")


async def shared(load: Callable[[], Awaitable[Any]], what: Union[str, Callable[[], str]],
                 source: Union[str, Callable[[], str]]) -> Any:
    """等一個多請求共用的載入。呼叫端被取消（期限到）時載入繼續跑完，其他等待者與快取不受影響。"""
    waiting_on(source, what)
    task = asyncio.ensure_future(load())
    _shared_loads.add(task)
    task.add_done_callback(_shared_loads.discard)
    task.add_done_callback(lambda t: t.cancelled() or t.exception())   # 沒人等了也算已讀取，避免 asyncio 警告
    return await asyncio.shield(task)
