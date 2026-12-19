"""已下市名單（app/delisted_source.py，I034）預設為空：adapter 在現行清單查不到時會退回查它，
測試不可因此打到 TWSE／TPEx。要測真的合併邏輯的測試加 `@pytest.mark.real_delisted`，自己 patch 上游。"""
import pytest

from app import delisted_source


@pytest.fixture(autouse=True)
def _empty_delisted_table(request, monkeypatch):
    delisted_source._cache.clear()
    if request.node.get_closest_marker("real_delisted") is None:
        async def _empty():
            return {}
        monkeypatch.setattr(delisted_source, "load_delisted_table", _empty)
    yield
    delisted_source._cache.clear()
