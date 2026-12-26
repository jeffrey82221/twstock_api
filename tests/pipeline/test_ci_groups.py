"""The CI matrices for the live suites must list exactly the groups in tests/ci_groups.py,
so no group (and no new view or contract test) is silently left out of CI."""
from __future__ import annotations

import os

import yaml

from tests.ci_groups import live_sql_group, live_sql_groups, upstream_group, upstream_groups

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _matrix(job: str) -> list[str]:
    with open(os.path.join(REPO_ROOT, ".github", "workflows", "test-all.yml"), encoding="utf-8") as f:
        wf = yaml.safe_load(f)
    return wf["jobs"][job]["strategy"]["matrix"]["group"]


def test_live_sql_matrix_matches_groups():
    assert sorted(_matrix("test-live-sql")) == sorted(live_sql_groups())


def test_upstream_matrix_matches_groups():
    assert sorted(_matrix("test-upstream")) == sorted(upstream_groups())


def test_the_comtrade_key_goes_to_its_own_group_only():
    with open(os.path.join(REPO_ROOT, ".github", "workflows", "test-all.yml"), encoding="utf-8") as f:
        text = f.read()
    wf = yaml.safe_load(text)
    assert set(wf[True]) == {"pull_request"}             # "on"; pull_request_target would give a fork's code the secrets
    uses = [line.split("#")[0].strip() for line in text.splitlines() if "secrets.COMTRADE_API_KEY" in line]
    assert uses == ["COMTRADE_API_KEY: ${{ matrix.group == 'comtrade' && secrets.COMTRADE_API_KEY || '' }}"] * 2
    for job in ("test-live-sql", "test-upstream"):       # the data and the key must not leave the job
        assert not [s for s in wf["jobs"][job]["steps"] if "artifact" in s.get("uses", "") or "actions/cache" in s.get("uses", "")]


def test_every_view_has_a_named_group():
    views = [f for f in os.listdir(os.path.join(REPO_ROOT, "db", "poc")) if f.endswith(".sql")]
    assert views
    unnamed = [v for v in views if live_sql_group(v) == "other"]
    assert unnamed == [], f"add a rule in tests/ci_groups.py for: {unnamed}"


def test_group_examples():
    assert live_sql_group("raw_taifex_derivatives.sql") == "taifex"
    assert live_sql_group("company_valuation.sql") == "valuation"
    assert live_sql_group("delisted_company_list.sql") == "company"
    assert live_sql_group("raw_sbl_history.sql") == "institutional"
    assert upstream_group("test_finmind_dataset_contracts[TaiwanStockNews-keys0]") == "finmind"
    assert upstream_group("test_tpex_ohlcv_contracts") == "market"
    assert upstream_group("test_twse_and_tpex_basic_contracts") == "twse-tpex"
