"""Where this app keeps files: the stores, which cannot all be downloaded again, and the caches.

Under pytest every default is a temporary folder instead. The tests' conftest.py gives each test its own folder too,
but a test file run without it (copied elsewhere, `--noconftest`) once wrote invented prices into the real store, and
from there they reached the database (I074). A folder named by an environment variable is always used as it is.
"""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Optional

STORES = Path.home() / ".local" / "share" / "twstock_api"      # not a cache: old versions cannot be downloaded again
CACHES = Path.home() / ".cache" / "twstock_api"
TMP = Path("/tmp")


@lru_cache(maxsize=1)
def _test_root() -> Path:
    root = Path(tempfile.mkdtemp(prefix="twstock_api_test_"))
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    return root


def local_dir(default: Path, env_name: Optional[str] = None) -> Path:
    """The folder named by `env_name`, else `default`; in a process that runs pytest, a temporary folder for `default`."""
    if env_name and os.environ.get(env_name):
        return Path(os.environ[env_name])
    if "pytest" in sys.modules:
        return _test_root().joinpath(*default.parts[1:])
    return default
