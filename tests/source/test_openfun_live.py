"""The live OpenFun tests skip only without a token, fail on everything else, and never print a token or an
announcement. All data is made up; no network."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from _pytest.outcomes import Failed, Skipped

from app import openfun_client
from app.errors import UpstreamFetchError
from tests import openfun_live as live
from tests.upstream_block import NOT_VERIFIED

SECRET, TEXT = "made-up-token", "虛構公告全文"
WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "test-all.yml"


def item(seq, detail=True):
    return {"stock_id": "0000", "spoke_time": "10:00:00", "seq_no": seq, "subject": TEXT, "spoke_date": live.DAY.isoformat(),
            "has_detail": detail, "description": TEXT if detail else None, "event_date": "2018-06-15" if detail else None,
            "clause": 51 if detail else None}


def day(**changes):
    return {"items": [item(n, detail=n <= 2) for n in range(1, 6)], "bins": [6], **changes}


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setenv(openfun_client.TOKEN_NAME, SECRET)


@pytest.fixture
def known_day(monkeypatch):
    monkeypatch.setattr(live, "KEYS_SHA256", live.digest(sorted(["0000", "10:00:00", n, TEXT] for n in range(1, 6))))


def test_no_token_skips_as_not_verified_without_a_request():
    def never(*_):
        raise AssertionError("no request may be sent")
    with pytest.raises(Skipped, match=NOT_VERIFIED):
        live.call(never)
    with pytest.raises(Skipped, match=NOT_VERIFIED):
        live.check_view("raw_openfun_material_info", never)


@pytest.mark.parametrize("error, label", [
    (openfun_client.OpenFunRefused("OpenFun HTTP 401: token rejected"), "OpenFunRefused (401)"),
    (openfun_client.OpenFunRefused("OpenFun HTTP 403: no permission"), "OpenFunRefused (403)"),
    (UpstreamFetchError("OpenFun: HTTP 503"), "UpstreamFetchError (503)"),
    (ValueError(f"{SECRET} {TEXT}"), "ValueError"),
])
def test_every_error_fails_with_its_kind_only(token, error, label):
    async def fetch():
        raise error

    def select(_):
        raise error
    for run in (lambda: live.call(fetch), lambda: live.check_view("openfun_material_info", select)):
        with pytest.raises(Failed) as caught:
            run()
        assert str(caught.value).endswith(label) and caught.value.pytrace is False
        assert SECRET not in str(caught.value) and TEXT not in str(caught.value)


@pytest.mark.parametrize("payload, problem", [
    (day(items=[item(n) for n in range(1, 5)]), "4 rows"),
    (day(bins=[5]), "5 announcements"),
    (day(items=[item(n) for n in (1, 2, 3, 4, 6)]), "differ"),
    (day(items=[{**item(n), "spoke_date": "2018-06-17"} for n in range(1, 6)]), "not dated"),
    (day(items=[item(n, detail=n == 1) for n in range(1, 6)]), "1 rows with the full text"),
    (day(items=[{**item(n), "event_date": None} for n in range(1, 6)]), "lacks"),
])
def test_a_wrong_day_fails_without_its_content(known_day, payload, problem):
    assert live.day_problems(day()) == []
    problems = live.day_problems(payload)
    assert any(problem in p for p in problems) and TEXT not in "".join(problems)
    with pytest.raises(Failed):
        live.report(problems)


GOOD = {
    "openfun_material_info_day_list": dict(days=1),
    "raw_openfun_material_info": dict(days=1, loaded=1, items=5),
    "openfun_material_info": dict(items=5, keys=5, timed=5, with_text=2, texts=2, event_dates=2),
    "openfun_material_info_day": dict(days=1, loaded=1, items=5, without_gap=1, all_types_counted=1),
}


@pytest.mark.parametrize("view", GOOD)
def test_view_checks(token, view):
    def answer(row):
        return lambda sql: (list(row), [], tuple(row.values()))
    live.check_view(view, answer(GOOD[view]))
    for name in GOOD[view]:
        with pytest.raises(Failed):          # NULL = the API answered 503
            live.check_view(view, answer({**GOOD[view], name: None}))
    assert set(GOOD) == set(live.VIEW_SQL)


def test_ci_gives_the_token_to_the_openfun_group_only():
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    triggers = workflow.get("on", workflow.get(True))     # YAML 1.1 reads the key `on` as True
    assert set(triggers) == {"pull_request"}
    given = [step["env"][openfun_client.TOKEN_NAME] for job in workflow["jobs"].values() for step in job["steps"]
             if openfun_client.TOKEN_NAME in step.get("env", {})]
    assert given == ["${{ matrix.group == 'openfun' && secrets.OPENFUN_TOKEN || '' }}"] * 2
    assert text.count("secrets.OPENFUN_TOKEN") == 2
