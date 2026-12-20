"""Pipeline._get_matview_select_sqls inlines each non-seed upstream by plain text replacement of
``pop.<upstream>`` with ``(<upstream SQL>)``. A ``--`` comment that names ``pop.<upstream>`` gets the
multi-line subquery pasted into it; the first newline ends the comment and the rest is parsed as
SQL (syntax error). PR #88's taifex_derivatives_daily.sql hit this at deploy time (2026-12-20).
Seed upstreams (``*_list``, Pipeline.seed_tables) are read as tables, not inlined, so they are exempt."""
import re
from pathlib import Path

import pytest

POC = Path(__file__).resolve().parents[2] / "db" / "poc"
SQL_FILES = sorted(POC.glob("*.sql"))
REF = re.compile(r"(?:pop|\{\{\s*schema\s*\}\})\.(\w+)")


def _split(line: str) -> tuple[str, str]:
    code, sep, comment = line.partition("--")
    return code, comment if sep else ""


@pytest.mark.parametrize("path", SQL_FILES, ids=lambda p: p.name)
def test_comments_do_not_name_inlined_upstreams(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    upstreams = {m for line in lines for m in REF.findall(_split(line)[0]) if not m.endswith("_list")}
    bad = [(i + 1, line.strip()) for i, line in enumerate(lines)
           if any(name in upstreams for name in REF.findall(_split(line)[1]))]
    assert not bad, f"comment names an upstream as pop.<name>; write it without the schema: {bad}"
