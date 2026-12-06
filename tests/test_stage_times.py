"""Tests for the stage times (charter: foundry-learning-stage-times): AC-STM-1..13.

Writer tests stub `gh` in-process, as tests/test_outcome_writers.py does. Retro and schema tests build
fixture events and need no network.
"""
import copy
import json
import os
import re
import sys

import pytest

from conftest import REPO_ROOT, load_module

SCRIPTS = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import foundry_outcomes as fo  # noqa: E402
import foundry_retro as fr  # noqa: E402
from test_outcome_writers import (  # noqa: E402
    REPO, SCHEMA, SHA, SHA2, assert_valid, events, good_view, make_repo, passing_cfg, run_mwg)

TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
KEYS = {"opened_at", "first_commit_at", "last_commit_at", "checks_done_at", "merged_at"}
C1, C2 = "1" * 40, "2" * 40
COMMITS_URL = f"repos/{REPO}/pulls/42/commits?per_page=100"
HEAD_URL = f"repos/{REPO}/commits/{SHA}/check-runs?per_page=100"


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setenv("FOUNDRY_MWG_TEST_POLL_FLOOR_SEC", "0")
    return proj


@pytest.fixture
def proj(tmp_path):
    return tmp_path / "proj"


@pytest.fixture
def mwg():
    return load_module("scripts/foundry-merge-when-green.py", "mwg_stage_times")


def commit(sha, parents, author, committer):
    return {"sha": sha, "parents": [{} for _ in range(parents)],
            "commit": {"author": {"date": author}, "committer": {"date": committer}}}


def runs_doc(*completed, total=None):
    runs = [{"conclusion": "success", "completed_at": c} for c in completed]
    return {"total_count": len(runs) if total is None else total, "check_runs": runs}


def base_api(head_doc=None, commits=None):
    commits = commits if commits is not None else [
        commit(C1, 1, "2026-03-01T08:00:00Z", "2026-03-01T08:30:00Z"),
        commit(C2, 1, "2026-03-01T09:00:00Z", "2026-03-01T10:00:00Z")]
    api = {COMMITS_URL: commits}
    for c in commits:
        api[f"repos/{REPO}/commits/{c['sha']}/check-runs?per_page=100"] = runs_doc("2026-03-01T10:05:00Z")
    if head_doc is not None:
        api[HEAD_URL] = head_doc
    return api


def merge(mwg, monkeypatch, capsys, proj, tmp_path, api, view=None, hook=None):
    repo_dir = make_repo(tmp_path / f"wd{len(os.listdir(tmp_path))}", "https://github.com/acme/widget.git")
    monkeypatch.chdir(repo_dir)
    v = {"createdAt": "2026-03-01T09:30:00Z", "mergedAt": "2026-03-01T12:00:00Z"}
    v.update(view or {})
    cfg = passing_cfg(view=good_view(**v), api=api)
    if hook:
        cfg["api_hook"] = hook
    before = len(events(proj))
    rc, out, err, gh = run_mwg(mwg, monkeypatch, capsys, cfg)
    evs = events(proj)[before:]
    assert len(evs) == 1
    assert_valid(evs[0])
    return rc, evs[0]["data"], gh


# ------------------------------------------------------------------------------------------- writer
def test_writer_stores_all_five_times_and_reads_commits_once(tmp_path, proj, mwg, monkeypatch, capsys):
    rc, d, gh = merge(mwg, monkeypatch, capsys, proj, tmp_path, base_api(runs_doc(
        "2026-03-01T10:20:00Z", "2026-03-01T11:00:00Z")))
    assert rc == 0
    assert d["stage_times"] == {
        "opened_at": "2026-03-01T09:30:00Z", "merged_at": "2026-03-01T12:00:00Z",
        "first_commit_at": "2026-03-01T08:00:00Z", "last_commit_at": "2026-03-01T10:00:00Z",
        "checks_done_at": "2026-03-01T11:00:00Z"}
    calls = [a[1] for a, _t in gh.calls if a[0] == "api"]
    assert calls.count(COMMITS_URL) == 1
    assert calls.count(HEAD_URL) == 1
    # the head call comes before the per-commit loop
    loop = [i for i, c in enumerate(calls) if c.endswith("check-runs?per_page=100") and C1 in c]
    assert calls.index(HEAD_URL) < loop[0]
    assert "createdAt" in json.dumps([a for a, _t in gh.calls if a[:2] == ["pr", "view"]])


def test_writer_converts_offsets_to_utc_and_drops_unparseable(tmp_path, proj, mwg, monkeypatch, capsys):
    commits = [commit(C1, 1, "2026-03-01T09:00:00+01:00", "not a time")]
    rc, d, _ = merge(mwg, monkeypatch, capsys, proj, tmp_path, base_api(runs_doc("2026-03-01T12:00:00+01:00"),
                                                                      commits),
                     view={"createdAt": "2026-03-01T10:30:00+01:00"})
    st = d["stage_times"]
    assert st["first_commit_at"] == "2026-03-01T08:00:00Z"
    assert st["opened_at"] == "2026-03-01T09:30:00Z"
    assert st["checks_done_at"] == "2026-03-01T11:00:00Z"
    assert "last_commit_at" not in st
    assert all(TIME_RE.match(v) for v in st.values())


def test_failed_check_run_call_leaves_out_only_checks_done_at(tmp_path, proj, mwg, monkeypatch, capsys):
    rc, d, _ = merge(mwg, monkeypatch, capsys, proj, tmp_path, base_api(None))
    assert rc == 0
    assert set(d["stage_times"]) == KEYS - {"checks_done_at"}
    assert d["commits"] == 2


@pytest.mark.parametrize("doc", [
    {"total_count": 2, "check_runs": [{"completed_at": "2026-03-01T11:00:00Z"}]},
    {"total_count": 1, "check_runs": [{"completed_at": None}]},
    {"total_count": 0, "check_runs": []},
])
def test_incomplete_or_short_run_list_leaves_out_checks_done_at(tmp_path, proj, mwg, monkeypatch, capsys, doc):
    rc, d, _ = merge(mwg, monkeypatch, capsys, proj, tmp_path, base_api(doc))
    assert rc == 0
    assert set(d["stage_times"]) == KEYS - {"checks_done_at"}


def test_no_head_sha_makes_no_head_call_and_no_keys_leaves_out_stage_times(tmp_path, proj, mwg, monkeypatch,
                                                                         capsys):
    rc, d, gh = merge(mwg, monkeypatch, capsys, proj, tmp_path, {},
                      view={"headRefOid": "nothex", "createdAt": None, "mergedAt": "garbage"})
    assert rc == 0
    assert "stage_times" not in d
    assert not [a for a, _t in gh.calls if a[0] == "api" and "check-runs" in a[1]]


def test_hundred_commits_leave_out_commit_times(tmp_path, proj, mwg, monkeypatch, capsys):
    many = [commit(f"{i + 1:040x}", 1, "2026-03-01T08:00:00Z", "2026-03-01T08:00:00Z") for i in range(100)]
    rc, d, _ = merge(mwg, monkeypatch, capsys, proj, tmp_path, base_api(runs_doc("2026-03-01T11:00:00Z"), many))
    assert set(d["stage_times"]) == {"opened_at", "merged_at", "checks_done_at"}


def test_spent_budget_leaves_keys_out_and_keeps_exit_code(tmp_path, proj, mwg, monkeypatch, capsys):
    now = [0.0]
    monkeypatch.setattr(mwg, "_mono", lambda: now[0])

    def hook(a):
        if a[1] == COMMITS_URL:
            now[0] += 1000.0
    rc, d, _ = merge(mwg, monkeypatch, capsys, proj, tmp_path, base_api(runs_doc("2026-03-01T11:00:00Z")),
                     hook=hook)
    assert rc == 0
    assert "checks_done_at" not in d["stage_times"]
    assert d["status"] == "merged"


def test_stored_times_survive_the_sanitiser():
    for key in KEYS:
        assert fo.sanitize_string("2026-03-01T09:30:00Z", key=key) == ("2026-03-01T09:30:00Z", False)
    ev = fo._build_event("merge.result", {
        "status": "merged", "pr": 42, "repo": REPO, "blocked_class": None, "merge_commit": SHA2,
        "head_ref": "atom/a1", "change_class": "change", "reverts": None,
        "stage_times": {k: "2026-03-01T09:30:00Z" for k in KEYS}}, {"repo": REPO}, "test")
    assert "[redacted]" not in json.dumps(ev)
    assert ev["data"]["stage_times"] == {k: "2026-03-01T09:30:00Z" for k in KEYS}


# --------------------------------------------------------------------------------------- schema
def _merge_event(stage=None, **over):
    data = {"status": "merged", "pr": 7, "repo": "acme/foundry", "blocked_class": None, "merge_commit": SHA2,
            "head_ref": "atom/x", "change_class": "change", "reverts": None}
    if stage is not None:
        data["stage_times"] = stage
    data.update(over)
    return {"schema_version": 1, "event_id": "evt_%032x" % 1, "ts": "2026-03-01T12:00:00Z",
            "type": "merge.result", "source": "test", "provenance": {"repo": "acme/foundry"}, "data": data}


def _schema_errors(ev):
    import jsonschema
    try:
        jsonschema.validate(ev, json.load(open(SCHEMA)))
    except jsonschema.ValidationError:
        return True
    return False


def test_schema_accepts_stage_times_and_old_events_and_refuses_bad_ones():
    full = {k: "2026-03-01T12:00:00Z" for k in KEYS}
    assert not _schema_errors(_merge_event(full))
    assert not _schema_errors(_merge_event({"merged_at": "2026-03-01T12:00:00Z"}))
    assert not _schema_errors(_merge_event())
    assert fo.validate_event(_merge_event()) == []
    assert _schema_errors(_merge_event({"merged_at": "2026-03-01T12:00:00Z", "extra_at": "2026-03-01T12:00:00Z"}))
    assert _schema_errors(_merge_event({}))
    assert _schema_errors(_merge_event({"merged_at": "2026-03-01T12:00:00+01:00"}))
    assert _schema_errors(_merge_event({"merged_at": 5}))


# ----------------------------------------------------------------------------------------- retro
BASE = "2026-03-01T"


def at(h, m=0):
    return f"2026-03-{1 + h // 24:02d}T{h % 24:02d}:{m:02d}:00Z"


def ledger(pr_specs):
    """pr_specs: list of (pr, atom, stage_times or None). Ready for each atom at hour 0 of day 1."""
    evs, n = [], [0]

    def add(typ, ts, data, prov):
        n[0] += 1
        ev = {"schema_version": 1, "event_id": "evt_%032x" % n[0], "ts": ts, "type": typ, "source": "test",
              "provenance": prov, "data": data}
        assert fo.structural_errors(ev) == [], fo.structural_errors(ev)
        evs.append(ev)
    add("release.verify", "2026-01-01T00:00:00Z", {"version": "1.0.0", "check": "tag-pin", "ok": True},
        {"release": "v1.0.0"})
    for pr, atom, st in pr_specs:
        add("ready.result", at(0), {"state": "READY", "reasons": []},
            {"atom": atom, "release": "r1", "spec_ref": "specs/x.md"})
        d = {"blocked_class": None, "change_class": "change", "head_ref": f"atom/{atom}",
             "merge_commit": "%040x" % (1000 + pr), "pr": pr, "repo": "acme/foundry", "reverts": None,
             "status": "merged", "base_ref": "dev", "head": "%040x" % (2000 + pr)}
        if st is not None:
            d["stage_times"] = st
        add("merge.result", at(30), d, {"repo": "acme/foundry", "atom": atom})
    return evs


def full_times(**over):
    t = {"first_commit_at": at(2), "opened_at": at(4), "last_commit_at": at(7),
         "checks_done_at": at(8), "merged_at": at(11)}
    t.update(over)
    return t


def metrics(evs):
    return fr.delivery_metrics(evs, (None, "2026-12-31T00:00:00Z"), improvement_prs=[], repo="acme/foundry")


def test_five_medians_from_known_events():
    evs = ledger([(i, f"a{i}", full_times()) for i in range(1, 6)])
    m = metrics(evs)
    assert m["spec_to_build_hours"]["value"] == 2.0
    assert m["build_hours"]["value"] == 2.0
    assert m["review_hours"]["value"] == 3.0
    assert m["ci_wait_hours"]["value"] == 1.0
    assert m["merge_wait_hours"]["value"] == 3.0
    for name in fr.STAGE_METRICS:
        assert m[name]["sample"] == 5 and m[name]["excluded"] == 0


def test_no_commit_after_opening_gives_review_hours_zero():
    evs = ledger([(i, f"a{i}", full_times(last_commit_at=at(3))) for i in range(1, 6)])
    m = metrics(evs)
    assert m["review_hours"] == {"value": 0.0, "sample": 5, "advisory": False, "excluded": 0}
    assert m["ci_wait_hours"]["value"] == 4.0


def test_missing_key_drops_only_the_metrics_that_need_it():
    st = full_times()
    del st["checks_done_at"]
    m = metrics(ledger([(i, f"a{i}", dict(st)) for i in range(1, 6)]))
    assert m["ci_wait_hours"]["sample"] == 0 and m["ci_wait_hours"]["value"] is None
    assert m["merge_wait_hours"]["sample"] == 0
    assert m["build_hours"]["sample"] == 5 and m["review_hours"]["sample"] == 5
    assert m["spec_to_build_hours"]["sample"] == 5


def test_negative_interval_is_excluded_and_counted():
    specs = [(i, f"a{i}", full_times()) for i in range(1, 6)]
    specs.append((6, "a6", full_times(first_commit_at=at(5))))
    m = metrics(ledger(specs))
    assert m["build_hours"]["sample"] == 5 and m["build_hours"]["excluded"] == 1
    assert m["review_hours"]["sample"] == 6 and m["review_hours"]["excluded"] == 0


def test_pre_change_event_keeps_existing_metrics():
    old = metrics(ledger([(i, f"a{i}", None) for i in range(1, 6)]))
    new = metrics(ledger([(i, f"a{i}", full_times()) for i in range(1, 6)]))
    assert old["lead_time_hours"] == new["lead_time_hours"]
    assert old["lead_time_hours"]["value"] == 30.0
    for name in fr.STAGE_METRICS:
        assert old[name]["sample"] == 0 and old[name]["value"] is None
    assert old["merge_rate"] == new["merge_rate"]


def test_metric_directions():
    d = dict(fr.METRICS)
    assert d["ci_wait_hours"] == d["merge_wait_hours"] == "lower"
    assert d["build_hours"] == d["review_hours"] == d["spec_to_build_hours"] == "none"


def test_release_report_carries_the_five_metrics():
    evs = ledger([(i, f"a{i}", full_times()) for i in range(1, 6)])
    evs.append({"schema_version": 1, "event_id": "evt_%032x" % 999, "ts": "2026-06-01T00:00:00Z",
                "type": "release.verify", "source": "test", "provenance": {"release": "v1.1.0"},
                "data": {"version": "1.1.0", "check": "tag-pin", "ok": True}})
    rep = fr.release_report(version="1.1.0", now="2026-06-02T00:00:00Z", items=[], events=evs,
                            repo="acme/foundry")
    for name in fr.STAGE_METRICS:
        assert name in rep["metrics"]
        assert rep["metrics"][name]["sample"] == 5
    assert rep["metrics"]["build_hours"]["value"] == 2.0


# ------------------------------------------------------------------------------------ docs
def test_how_to_and_changelog_name_the_stage_times():
    how = open(os.path.join(REPO_ROOT, "docs", "how-to", "measure-and-improve.md"), encoding="utf-8").read()
    for name in fr.STAGE_METRICS:
        assert name in how
    assert "merge wait" in how.lower() and "check run" in how.lower()
    log = open(os.path.join(REPO_ROOT, "CHANGELOG.md"), encoding="utf-8").read()
    m = re.search(r"^## v[\d.]+ — Unreleased\n(.*?)(?=^## v)", log, re.S | re.M)
    assert m and "stage_times" in m.group(1)


def test_utc_time_refuses_out_of_range_years():
    """Security review of PR 385: a date that overflows or is outside 1970-9999 is left out."""
    mod = load_module("scripts/foundry-merge-when-green.py", "mwg_range")
    assert mod._utc_time("0001-01-01T00:30:00+01:00") is None
    assert mod._utc_time("9999-12-31T23:30:00-01:00") is None
    assert mod._utc_time("0999-06-01T00:00:00Z") is None
    assert mod._utc_time("2026-12-05T10:00:00+01:00") == "2026-12-05T09:00:00Z"
