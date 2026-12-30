"""No test may write into the folders the real app uses (I074), also when it runs without tests/source/conftest.py."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app import local_dirs

ROOT = Path(__file__).resolve().parents[2]
FOLDER = re.compile(r"^(?:STORE_DIR|CACHE_DIR|CACHE_ROOT|STATE_DIR) = ", re.M)
MODULES = sorted(p.stem for p in (ROOT / "app").glob("*.py") if FOLDER.search(p.read_text(encoding="utf-8")))
SHOW = (f"import importlib\nfor name in {MODULES!r}:\n    m = importlib.import_module('app.' + name)\n"
        "    for key in ('STORE_DIR', 'CACHE_DIR', 'CACHE_ROOT', 'STATE_DIR'):\n"
        "        if hasattr(m, key): print(name, key, getattr(m, key))\n")


def _run(args, cwd=ROOT, **env):
    clean = {k: v for k, v in os.environ.items() if not k.endswith(("_DIR", "PYTEST_ADDOPTS")) and k != "PYTEST_CURRENT_TEST"}
    return subprocess.run([sys.executable, "-W", "ignore", *args], cwd=cwd, capture_output=True, text=True, timeout=120,
                          env={**clean, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1", **env})


def _folders(out):
    return {tuple(line.split(" ", 2)[:2]): line.split(" ", 2)[2] for line in out.splitlines() if line.startswith(tuple(MODULES))}


def test_a_test_file_without_our_conftest_gets_temporary_folders(tmp_path):
    (tmp_path / "test_copied.py").write_text(f"def test_it():\n    exec({SHOW!r})\n", encoding="utf-8")
    home = tmp_path / "home"
    ran = _run(["-m", "pytest", "-q", "-s", "-p", "no:cacheprovider", "test_copied.py"], cwd=tmp_path, HOME=str(home))
    found = _folders(ran.stdout)
    assert ran.returncode == 0 and {name for name, _ in found} == set(MODULES), ran.stdout + ran.stderr
    assert all("twstock_api_test_" in folder for folder in found.values()), found


def test_the_app_itself_uses_the_real_folders(tmp_path):
    ran = _run(["-c", "import sys, app.main\nassert 'pytest' not in sys.modules\n" + SHOW], HOME=str(tmp_path))
    found = _folders(ran.stdout)
    assert ran.returncode == 0 and {name for name, _ in found} == set(MODULES), ran.stderr
    real = tuple(str(p) + "/" for p in (tmp_path / ".local/share/twstock_api", tmp_path / ".cache/twstock_api")) + ("/tmp/",)
    assert all(f.startswith(real) and "twstock_api_test_" not in f for f in found.values()), found


def test_a_named_folder_is_used_as_it_is(monkeypatch, tmp_path):
    monkeypatch.setenv("SOME_DIR", str(tmp_path))
    assert local_dirs.local_dir(local_dirs.STORES / "x", "SOME_DIR") == tmp_path
    monkeypatch.delenv("SOME_DIR")
    assert "twstock_api_test_" in str(local_dirs.local_dir(local_dirs.STORES / "x", "SOME_DIR"))


@pytest.mark.parametrize("path", sorted((ROOT / "app").glob("*.py")), ids=lambda p: p.stem)
def test_every_folder_goes_through_local_dir(path):
    if path.stem == "local_dirs":
        return
    text = path.read_text(encoding="utf-8")
    assert "Path.home()" not in text and "expanduser" not in text and not re.search(r"""Path\(["']/tmp""", text)
