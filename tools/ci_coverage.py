"""Self-check for the per-source CI split of the live suites (CI job `test-ci-coverage`).

Two checks, both must pass:

1. **The split loses nothing.** For tests/live_sql and tests/upstream, pytest collects the
   whole suite once without a group (as the single job did before the split) and once
   per CI group (`tests/ci_groups.py`, the workflow matrix). Every test must land in
   exactly one group: none missing, none in two groups, no group outside the matrix.

2. **Coverage does not fall as data sources grow.**
   - live-sql: share of `db/poc/*.sql` views that have a live `SELECT ... LIMIT 1` test.
   - upstream: share of upstream endpoints (module-level `*_URL` / `*_BASE` constants in
     `app/*.py`) that the contract tests reach, directly (the test imports the constant
     or writes its URL) or through a function of that module that uses it.
   Each share is compared with `tests/ci_coverage_baseline.json`. A lower share fails
   (a new source or view came without a test: add one). A higher share passes and asks
   you to raise the baseline (`--update-baseline`), so the gain is locked in.

Usage:
    python tools/ci_coverage.py                    # both checks; exit 1 on failure
    python tools/ci_coverage.py --update-baseline  # write the current shares as baseline
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from tests.ci_groups import live_sql_groups, upstream_groups  # noqa: E402

BASELINE = REPO / "tests" / "ci_coverage_baseline.json"
SUITES = {
    "live_sql": {
        "args": ["tests/live_sql/"],
        "env": {"RUN_POC_VIEW_SELECT_TESTS": "1"},
        "group_env": "LIVE_SQL_GROUP",
        "groups": live_sql_groups,
        "workflow_job": "test-live-sql",
    },
    "upstream": {
        "args": ["tests/upstream/", "-m", "upstream_contract"],
        "env": {"RUN_UPSTREAM_CONTRACT_TESTS": "1"},
        "group_env": "UPSTREAM_GROUP",
        "groups": upstream_groups,
        "workflow_job": "test-upstream",
    },
}
URL_SUFFIXES = ("_URL", "_BASE")


# ---------------------------------------------------------------- 1. split loses nothing
def collect(args: list[str], env: dict[str, str]) -> set[str]:
    full_env = {**os.environ, **env}
    full_env.pop("LIVE_SQL_GROUP", None)
    full_env.pop("UPSTREAM_GROUP", None)
    full_env.update(env)
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *args],
        cwd=REPO, env=full_env, capture_output=True, text=True,
    )
    if out.returncode not in (0, 5):
        raise SystemExit(f"pytest collection failed for {args}:\n{out.stdout[-2000:]}\n{out.stderr[-2000:]}")
    return {line.strip() for line in out.stdout.splitlines() if "::" in line}


def workflow_matrix(job: str) -> list[str]:
    import yaml

    wf = yaml.safe_load((REPO / ".github" / "workflows" / "test-all.yml").read_text(encoding="utf-8"))
    return list(wf["jobs"][job]["strategy"]["matrix"]["group"])


def check_split() -> tuple[list[str], dict]:
    errors: list[str] = []
    report: dict = {}
    for name, suite in SUITES.items():
        groups = suite["groups"]()
        matrix = workflow_matrix(suite["workflow_job"])
        if sorted(matrix) != sorted(groups):
            errors.append(
                f"{name}: workflow matrix {sorted(matrix)} != groups in tests/ci_groups.py {sorted(groups)}"
            )
        whole = collect(suite["args"], suite["env"])
        seen: dict[str, list[str]] = defaultdict(list)
        per_group = {}
        for group in matrix:
            ids = collect(suite["args"], {**suite["env"], suite["group_env"]: group})
            per_group[group] = len(ids)
            for test_id in ids:
                seen[test_id].append(group)
        missing = sorted(whole - set(seen))
        extra = sorted(set(seen) - whole)
        doubled = sorted(t for t, gs in seen.items() if len(gs) > 1)
        if missing:
            errors.append(f"{name}: {len(missing)} test(s) run by no CI group: {missing[:10]}")
        if extra:
            errors.append(f"{name}: {len(extra)} test(s) only exist in a group run: {extra[:10]}")
        if doubled:
            errors.append(f"{name}: {len(doubled)} test(s) run by two groups: {doubled[:10]}")
        report[name] = {"whole": len(whole), "groups": per_group, "sum": sum(per_group.values())}
    return errors, report


# ------------------------------------------------------------- 2. coverage vs data sources
def _module_name(path: Path) -> str:
    return "app." + path.stem


def upstream_endpoints() -> dict[str, dict]:
    """{"app.mod.CONST": {"module": "app.mod", "name": CONST, "value": str|None,
    "functions": {functions of the module that (transitively) use it}}}"""
    endpoints: dict[str, dict] = {}
    for path in sorted((REPO / "app").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module = _module_name(path)
        consts: dict[str, str | None] = {}
        for node in tree.body:
            targets = []
            if isinstance(node, ast.Assign):
                targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets = [node.target.id]
            for target in targets:
                if target.isupper() and target.endswith(URL_SUFFIXES):
                    value = getattr(node, "value", None)
                    text = value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else None
                    if text is None or text.startswith("http"):
                        consts[target] = text
        if not consts:
            continue
        # which names each top-level function/class uses
        uses: dict[str, set[str]] = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                uses[node.name] = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
        # transitive: a function using another function of the module inherits its constants
        reach: dict[str, set[str]] = {}
        for fn in uses:
            todo, done = [fn], set()
            while todo:
                cur = todo.pop()
                if cur in done:
                    continue
                done.add(cur)
                todo.extend(n for n in uses.get(cur, ()) if n in uses)
            reach[fn] = {n for f in done for n in uses.get(f, ()) if n in consts}
        for const, value in consts.items():
            endpoints[f"{module}.{const}"] = {
                "module": module,
                "name": const,
                "value": value,
                "functions": sorted(fn for fn, cs in reach.items() if const in cs),
            }
    return endpoints


def upstream_references() -> tuple[set[tuple[str, str]], str]:
    """(module, name) pairs the contract tests import or access, plus their source text."""
    refs: set[tuple[str, str]] = set()
    text = ""
    for path in sorted((REPO / "tests" / "upstream").glob("test_*.py")):
        src = path.read_text(encoding="utf-8")
        text += src
        tree = ast.parse(src)
        aliases: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    if node.module.startswith("app."):
                        refs.add((node.module, alias.name))
                    elif node.module == "app":
                        aliases[alias.asname or alias.name] = f"app.{alias.name}"
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("app."):
                        aliases[alias.asname or alias.name] = alias.name
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in aliases:
                refs.add((aliases[node.value.id], node.attr))
    return refs, text


def coverage() -> dict:
    views = sorted(p.stem for p in (REPO / "db" / "poc").glob("*.sql"))
    live_ids = collect(SUITES["live_sql"]["args"], SUITES["live_sql"]["env"])
    tested_views = {
        i.split("[", 1)[1].rstrip("]").removesuffix(".sql") for i in live_ids if "[" in i
    }
    untested_views = [v for v in views if v not in tested_views]

    endpoints = upstream_endpoints()
    refs, text = upstream_references()
    def base(url):  # the endpoint without query string or {placeholders}
        return url.split("?", 1)[0].split("{", 1)[0] if url else None

    covered_urls = set()
    status = {}
    for key, ep in endpoints.items():
        direct = (ep["module"], ep["name"]) in refs or bool(ep["value"] and base(ep["value"]) in text)
        via_function = any((ep["module"], fn) in refs for fn in ep["functions"])
        status[key] = direct or via_function
        if status[key] and ep["value"]:
            covered_urls.add(base(ep["value"]))
    # the same URL under another constant (e.g. FinMind's API in two modules) counts once tested
    uncovered = [
        key for key, ep in endpoints.items()
        if not status[key] and not (ep["value"] and base(ep["value"]) in covered_urls)
    ]
    return {
        "live_sql": {
            "covered": len(views) - len(untested_views),
            "total": len(views),
            "share": round((len(views) - len(untested_views)) / len(views), 4) if views else 1.0,
            "uncovered": untested_views,
        },
        "upstream": {
            "covered": len(endpoints) - len(uncovered),
            "total": len(endpoints),
            "share": round((len(endpoints) - len(uncovered)) / len(endpoints), 4) if endpoints else 1.0,
            "uncovered": sorted(uncovered),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--update-baseline", action="store_true", help="write current shares to the baseline")
    a = ap.parse_args()

    split_errors, split_report = check_split()
    cov = coverage()
    lines = ["## CI coverage self-check", "", "### 1. Per-source split vs whole suite", ""]
    lines += ["| Suite | Whole suite | Sum of groups | Per group |", "|---|---|---|---|"]
    for name, r in split_report.items():
        per = ", ".join(f"{g} {n}" for g, n in r["groups"].items())
        lines.append(f"| {name} | {r['whole']} | {r['sum']} | {per} |")
    lines += ["", "### 2. Coverage vs data sources", "", "| Suite | Covered | Total | Share | Baseline | Uncovered |",
              "|---|---|---|---|---|---|"]

    baseline = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    cov_errors, raised = [], []
    for name, c in cov.items():
        base = baseline.get(name, {}).get("share")
        lines.append(
            f"| {name} | {c['covered']} | {c['total']} | {c['share']:.1%} | "
            f"{'—' if base is None else f'{base:.1%}'} | {', '.join(c['uncovered']) or '—'} |"
        )
        if base is not None and c["share"] < base:
            cov_errors.append(
                f"{name}: coverage fell to {c['share']:.1%} ({c['covered']}/{c['total']}), baseline {base:.1%}. "
                f"Add tests for: {', '.join(c['uncovered'])}"
            )
        elif base is not None and c["share"] > base:
            raised.append(f"{name}: {base:.1%} → {c['share']:.1%}")

    if a.update_baseline:
        BASELINE.write_text(json.dumps(
            {n: {"share": c["share"], "covered": c["covered"], "total": c["total"]} for n, c in cov.items()},
            indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        lines += ["", f"Baseline written to {BASELINE.relative_to(REPO)}."]
    elif raised:
        lines += ["", "Coverage went up (" + "; ".join(raised) + "): run "
                  "`python tools/ci_coverage.py --update-baseline` and commit the baseline to lock it in."]

    errors = split_errors + ([] if a.update_baseline else cov_errors)
    if errors:
        lines += ["", "### Failures", ""] + [f"- {e}" for e in errors]
    report = "\n".join(lines) + "\n"
    print(report)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(report)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
