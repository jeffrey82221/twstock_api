"""Self-check for the per-source CI split of the live suites (CI job `test-ci-coverage`).

Every check must pass; each failure says what to add.

1. **Every live suite is registered.** A test module that is switched on by a
   `RUN_*` environment variable (the convention for tests that reach real upstreams)
   must belong to a suite in `SUITES` below, so a new live suite can't run outside this
   check (or not at all). `LOCAL_ONLY_SWITCHES` are the exception: tests CI must not run,
   because the source disallows automated access. No workflow may set them, and what only
   they reach counts as untested in the baseline.

2. **The split loses nothing.** Each suite is collected whole (as the single job ran it
   before the split) and once per CI group (`tests/ci_groups.py`, the workflow matrix).
   Every test lands in exactly one group, and the matrix equals the group rules.

3. **No group grows back into one big job.** A group with more tests than its cap
   (`*_MAX_PER_GROUP` in `tests/ci_groups.py`) fails: split it into two rules.

4. **No new untested data source (ratchet).**
   - live-sql: `db/poc/*.sql` views without a live `SELECT ... LIMIT 1` test.
   - upstream: data-source endpoints in `app/` (any depth) without a contract test:
     * every `http(s)://` URL written in the code (module constants, function bodies,
       f-strings), keyed by scheme + host + path (no query, no `{placeholder}`);
     * every data library in `DATA_LIBRARIES` that `app/` imports (yfinance today).
     An endpoint counts as tested when a contract test writes its URL, imports its
     constant, or calls a function of its module that (within the module) reaches it;
     a library counts when a contract test's name contains the library.
   `tests/ci_coverage_baseline.json` lists today's untested items. Any untested item not
   in that list fails, whatever the shares do. Items that got a test are reported, and
   `--update-baseline` removes them so they can't regress.

Usage:
    python tools/ci_coverage.py                    # all checks; exit 1 on failure
    python tools/ci_coverage.py --update-baseline  # rewrite the baseline from today
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from tests.ci_groups import (  # noqa: E402
    LIVE_SQL_MAX_PER_GROUP,
    UPSTREAM_MAX_PER_GROUP,
    live_sql_groups,
    upstream_groups,
)

BASELINE = REPO / "tests" / "ci_coverage_baseline.json"
SUITES = {
    "live_sql": {
        "dir": "tests/live_sql",
        "args": ["tests/live_sql/"],
        "env": {"RUN_POC_VIEW_SELECT_TESTS": "1"},
        "group_env": "LIVE_SQL_GROUP",
        "groups": live_sql_groups,
        "max_per_group": LIVE_SQL_MAX_PER_GROUP,
        "workflow_job": "test-live-sql",
    },
    "upstream": {
        "dir": "tests/upstream",
        "args": ["tests/upstream/", "-m", "upstream_contract"],
        "env": {"RUN_UPSTREAM_CONTRACT_TESTS": "1"},
        "group_env": "UPSTREAM_GROUP",
        "groups": upstream_groups,
        "max_per_group": UPSTREAM_MAX_PER_GROUP,
        "workflow_job": "test-upstream",
    },
}
# Live tests that only a developer may switch on, by hand: mopsov.twse.com.tw's robots.txt is "Disallow: /".
LOCAL_ONLY_SWITCHES = {"RUN_MOPSOV_LIVE_TESTS"}
# Data sources reached through a Python library instead of a URL in our code:
# import name -> substring a contract test's name must contain.
DATA_LIBRARIES = {"yfinance": "yfinance", "FinMind": "finmind", "twstock": "twstock"}
URL_RE = re.compile(r"^https?://")
LIVE_SWITCH_RE = re.compile(r"^RUN_[A-Z0-9_]+$")


def live_switches(src: str) -> set[str]:
    """RUN_* names read through os.getenv / os.environ.get / os.environ[...] in real code
    (parsed, so the same text inside a string literal doesn't count)."""
    found = set()
    for node in ast.walk(ast.parse(src)):
        arg = None
        if isinstance(node, ast.Call) and node.args:
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name in ("getenv", "get"):
                arg = node.args[0]
        elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "environ":
            arg = node.slice
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and LIVE_SWITCH_RE.match(arg.value):
            found.add(arg.value)
    return found


# ------------------------------------------------------------- 1. live suites registered
def check_suites_registered() -> list[str]:
    registered = {env for s in SUITES.values() for env in s["env"]}
    suite_dirs = [REPO / s["dir"] for s in SUITES.values()]
    errors = []
    for path in sorted((REPO / "tests").rglob("*.py")):
        for switch in sorted(live_switches(path.read_text(encoding="utf-8"))):
            if switch in LOCAL_ONLY_SWITCHES:
                continue
            in_suite = any(d in path.parents for d in suite_dirs)
            if switch not in registered or not in_suite:
                errors.append(
                    f"{path.relative_to(REPO)} is a live test ({switch}) outside the registered suites: "
                    "add it to SUITES in tools/ci_coverage.py, a group rule and a workflow matrix job"
                )
    for path in sorted((REPO / ".github" / "workflows").glob("*.yml")):
        for switch in sorted(LOCAL_ONLY_SWITCHES):
            if switch in path.read_text(encoding="utf-8"):
                errors.append(f"{path.relative_to(REPO)} mentions {switch}: CI must not run local-only live tests")
    return errors


# ------------------------------------------------------------- 2+3. split loses nothing
def collect(args: list[str], env: dict[str, str]) -> set[str]:
    full_env = {k: v for k, v in os.environ.items() if k not in {"LIVE_SQL_GROUP", "UPSTREAM_GROUP"} | LOCAL_ONLY_SWITCHES}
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


def check_split() -> tuple[list[str], dict, dict]:
    errors: list[str] = []
    report: dict = {}
    whole_ids: dict = {}
    for name, suite in SUITES.items():
        groups = suite["groups"]()
        matrix = workflow_matrix(suite["workflow_job"])
        if sorted(matrix) != sorted(groups):
            errors.append(f"{name}: workflow matrix {sorted(matrix)} != groups in tests/ci_groups.py {sorted(groups)}")
        whole = collect(suite["args"], suite["env"])
        whole_ids[name] = whole
        seen: dict[str, list[str]] = defaultdict(list)
        per_group = {}
        for group in matrix:
            ids = collect(suite["args"], {**suite["env"], suite["group_env"]: group})
            per_group[group] = len(ids)
            for test_id in ids:
                seen[test_id].append(group)
            if len(ids) > suite["max_per_group"]:
                errors.append(
                    f"{name}: group {group!r} has {len(ids)} tests, cap {suite['max_per_group']}: "
                    "split it into two rules in tests/ci_groups.py and add both to the matrix"
                )
        missing = sorted(whole - set(seen))
        extra = sorted(set(seen) - whole)
        doubled = sorted(t for t, gs in seen.items() if len(gs) > 1)
        if missing:
            errors.append(f"{name}: {len(missing)} test(s) run by no CI group: {missing[:10]}")
        if extra:
            errors.append(f"{name}: {len(extra)} test(s) only exist in a group run: {extra[:10]}")
        if doubled:
            errors.append(f"{name}: {len(doubled)} test(s) run by two groups: {doubled[:10]}")
        report[name] = {"whole": len(whole), "groups": per_group, "sum": sum(per_group.values()),
                        "cap": suite["max_per_group"]}
    return errors, report, whole_ids


# ---------------------------------------------------------- 4. data sources vs tests
def url_key(url: str) -> str:
    """scheme://host/path without query or {placeholders}."""
    return url.split("?", 1)[0].split("{", 1)[0].rstrip("/")


def _leading_text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr) and node.values:
        first = node.values[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return first.value
    return None


def scan_app() -> tuple[dict, dict]:
    """Returns (endpoints, libraries).
    endpoints: {url_key: {"modules": {module: set(top-level defs that reach it)}, "names": {(module, CONST)}}}
    libraries: {library: {module: set(top-level defs that use it)}}"""
    endpoints: dict = {}
    libraries: dict = defaultdict(dict)
    for path in sorted((REPO / "app").rglob("*.py")):
        module = ".".join(path.relative_to(REPO).with_suffix("").parts)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        tops = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
        uses = {name: {x.id for x in ast.walk(n) if isinstance(x, ast.Name)} for name, n in tops.items()}

        def reach(start: str) -> set[str]:
            todo, done = [start], set()
            while todo:
                cur = todo.pop()
                if cur not in done:
                    done.add(cur)
                    todo.extend(u for u in uses.get(cur, ()) if u in tops)
            return done

        # which top-level def each node lives in (None = module level)
        owner: dict[int, str | None] = {}
        for node in tree.body:
            name = node.name if node in tops.values() else None
            for sub in ast.walk(node):
                owner[id(sub)] = name

        # module-level constants holding a URL
        const_url: dict[str, str] = {}
        for node in tree.body:
            targets, value = [], None
            if isinstance(node, ast.Assign):
                targets, value = [t.id for t in node.targets if isinstance(t, ast.Name)], node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                targets, value = [node.target.id], node.value
            text = _leading_text(value) if value is not None else None
            if text and URL_RE.match(text):
                for t in targets:
                    const_url[t] = url_key(text)

        def add(key: str, defs: set[str], const: str | None = None) -> None:
            ep = endpoints.setdefault(key, {"modules": defaultdict(set), "names": set()})
            ep["modules"][module] |= defs
            if const:
                ep["names"].add((module, const))

        for const, key in const_url.items():
            users = {d for d in tops if const in uses[d]}
            add(key, {d for u in users for d in tops if u in reach(d)} | users, const)
        for node in ast.walk(tree):
            text = _leading_text(node)
            fn = owner.get(id(node))
            if not text or not URL_RE.match(text) or fn is None:
                continue  # module-level URLs are handled as constants above
            add(url_key(text), {d for d in tops if fn in reach(d)})
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module.split(".")[0]]
            for lib in names:
                if lib in DATA_LIBRARIES:
                    fn = owner.get(id(node))
                    defs = {d for d in tops if fn in reach(d)} if fn else set(tops)
                    libraries[lib].setdefault(module, set()).update(defs)
    return endpoints, dict(libraries)


def test_references() -> tuple[set[tuple[str, str]], str, list[str]]:
    """(module, name) pairs the contract tests import or access, their source, test names."""
    refs: set[tuple[str, str]] = set()
    text, names = "", []
    for path in sorted((REPO / "tests" / "upstream").rglob("test_*.py")):
        src = path.read_text(encoding="utf-8")
        text += src
        tree = ast.parse(src)
        aliases: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                names.append(node.name)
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
    return refs, text, names


def coverage(live_ids: set[str]) -> dict:
    views = sorted(p.stem for p in (REPO / "db" / "poc").glob("*.sql"))
    tested_views = {i.split("[", 1)[1].rstrip("]").removesuffix(".sql") for i in live_ids if "[" in i}
    untested_views = sorted(v for v in views if v not in tested_views)

    endpoints, libraries = scan_app()
    refs, text, test_names = test_references()
    untested = []
    for key, ep in endpoints.items():
        tested = (
            key in text
            or any(r in refs for r in ep["names"])
            or any((mod, d) in refs for mod, defs in ep["modules"].items() for d in defs)
        )
        if not tested:
            untested.append(key)
    for lib, mods in libraries.items():
        word = DATA_LIBRARIES[lib]
        if not any(word in n.lower() for n in test_names):
            untested.append(f"library:{lib}")
    total = len(endpoints) + len(libraries)
    return {
        "live_sql": {"covered": len(views) - len(untested_views), "total": len(views), "untested": untested_views},
        "upstream": {"covered": total - len(untested), "total": total, "untested": sorted(untested)},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--update-baseline", action="store_true", help="rewrite the baseline from today")
    a = ap.parse_args()

    errors = check_suites_registered()
    split_errors, split_report, whole = check_split()
    errors += split_errors
    cov = coverage(whole["live_sql"])

    lines = ["## CI coverage self-check", "", "### Split per data source vs whole suite", "",
             "| Suite | Whole suite | Sum of groups | Largest group / cap | Per group |", "|---|---|---|---|---|"]
    for name, r in split_report.items():
        per = ", ".join(f"{g} {n}" for g, n in r["groups"].items())
        lines.append(f"| {name} | {r['whole']} | {r['sum']} | {max(r['groups'].values())} / {r['cap']} | {per} |")
    lines += ["", "### Data sources with a live test", "",
              "| Suite | Tested | Total | Share | Untested (baseline) | New untested | Newly tested |",
              "|---|---|---|---|---|---|---|"]

    baseline = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    gained = []
    for name, c in cov.items():
        allowed = set(baseline.get(name, {}).get("untested", []))
        new = sorted(set(c["untested"]) - allowed)
        fixed = sorted(allowed - set(c["untested"]))
        share = c["covered"] / c["total"] if c["total"] else 1.0
        lines.append(
            f"| {name} | {c['covered']} | {c['total']} | {share:.1%} | {len(allowed)} | "
            f"{', '.join(new) or '—'} | {', '.join(fixed) or '—'} |"
        )
        if new and not a.update_baseline:
            errors.append(f"{name}: new data source(s) without a live test: {', '.join(new)}. Add a test.")
        if fixed:
            gained.append(f"{name}: {', '.join(fixed)}")

    if a.update_baseline:
        BASELINE.write_text(json.dumps(
            {n: {"covered": c["covered"], "total": c["total"], "untested": c["untested"]} for n, c in cov.items()},
            indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        lines += ["", f"Baseline written to {BASELINE.relative_to(REPO)}."]
    elif gained:
        lines += ["", "Now tested (" + "; ".join(gained) + "): run "
                  "`python tools/ci_coverage.py --update-baseline` and commit, so they can't regress."]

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
