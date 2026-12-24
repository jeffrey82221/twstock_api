"""Unit tests for tools/ci_coverage.py's data-source scan (no pytest subprocesses)."""
from __future__ import annotations

import importlib.util
import os
import textwrap

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture()
def cc(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("ci_coverage", os.path.join(REPO_ROOT, "tools", "ci_coverage.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "REPO", tmp_path)
    (tmp_path / "app" / "pkg").mkdir(parents=True)
    (tmp_path / "tests" / "upstream").mkdir(parents=True)
    (tmp_path / "db" / "poc").mkdir(parents=True)
    return mod


def _write(root, rel, body):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body), encoding="utf-8")


def test_url_key_drops_query_and_placeholders(cc):
    assert cc.url_key("https://a.tw/x/y?date=1") == "https://a.tw/x/y"
    assert cc.url_key("https://a.tw/x/{ic}/z") == "https://a.tw/x"


def test_finds_constants_inline_urls_fstrings_subpackages_and_libraries(cc):
    root = cc.REPO
    _write(root, "app/a.py", '''
        A_URL = "https://a.tw/api?x=1"
        def get():
            return A_URL
        def other():
            return "https://b.tw/inline"
    ''')
    _write(root, "app/pkg/c.py", '''
        def quotes(sid):
            return f"https://c.tw/q/{sid}"
        def hist():
            import yfinance
    ''')
    endpoints, libraries = cc.scan_app()
    assert set(endpoints) == {"https://a.tw/api", "https://b.tw/inline", "https://c.tw/q"}
    assert ("app.a", "A_URL") in endpoints["https://a.tw/api"]["names"]
    assert "get" in endpoints["https://a.tw/api"]["modules"]["app.a"]
    assert set(libraries) == {"yfinance"}


def test_coverage_counts_url_text_constant_function_and_library(cc):
    root = cc.REPO
    _write(root, "app/a.py", '''
        A_URL = "https://a.tw/api"
        def get():
            return A_URL
        def inline():
            return "https://b.tw/inline"
        def untested():
            return "https://d.tw/none"
        def hist():
            import yfinance
    ''')
    _write(root, "tests/upstream/test_x.py", '''
        from app.a import inline
        def test_a():
            _get("https://a.tw/api")
        def test_b():
            inline()
        def test_yfinance_contract():
            pass
    ''')
    cov = cc.coverage(set())
    assert cov["upstream"]["untested"] == ["https://d.tw/none"]
    assert cov["upstream"]["total"] == 4  # 3 URLs + yfinance


def test_untested_library_is_reported(cc):
    _write(cc.REPO, "app/a.py", "import twstock\n")
    assert cc.coverage(set())["upstream"]["untested"] == ["library:twstock"]


def test_live_switch_outside_registered_suites_fails(cc):
    _write(cc.REPO, "tests/other/test_live.py", 'import os\nLIVE = os.getenv("RUN_NEW_LIVE") == "1"\n')
    errors = cc.check_suites_registered()
    assert len(errors) == 1 and "RUN_NEW_LIVE" in errors[0]


def test_registered_live_suites_pass(cc):
    _write(cc.REPO, "tests/upstream/test_c.py", 'import os\nLIVE = os.getenv("RUN_UPSTREAM_CONTRACT_TESTS") == "1"\n')
    assert cc.check_suites_registered() == []


def test_run_switch_inside_a_string_literal_is_not_a_live_test(cc):
    _write(cc.REPO, "tests/other/test_text.py", "SAMPLE = 'os.getenv(\"RUN_NOT_REAL\")'\n")
    assert cc.check_suites_registered() == []


def test_environ_subscript_and_get_are_detected(cc):
    assert cc.live_switches('import os\nos.environ["RUN_A"]\nos.environ.get("RUN_B")\n') == {"RUN_A", "RUN_B"}


def test_local_only_switch_is_allowed_in_tests_but_not_in_a_workflow(cc):
    _write(cc.REPO, "tests/mopsov_local/test_m.py", 'import os\nLIVE = os.getenv("RUN_MOPSOV_LIVE_TESTS") == "1"\n')
    assert cc.check_suites_registered() == []
    _write(cc.REPO, ".github/workflows/x.yml", "env:\n  RUN_MOPSOV_LIVE_TESTS: 1\n")
    errors = cc.check_suites_registered()
    assert len(errors) == 1 and "x.yml" in errors[0]
