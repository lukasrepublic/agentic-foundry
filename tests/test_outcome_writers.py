"""Tests for the outcome writers (feat-foundry-learning-outcome-writers): AC-OWR-1..13.

Every test uses a temporary ledger root (CLAUDE_PROJECT_DIR) and needs no network. `gh` is a stub
(an in-process replacement of `_run_gh`, or a fake executable on PATH); `git` is the real binary on a
throwaway repository.
"""
import copy
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys

import pytest

from conftest import REPO_ROOT, load_module

SCRIPTS = os.path.join(REPO_ROOT, "scripts")
SCHEMA = os.path.join(REPO_ROOT, "schema", "outcome-event.schema.json")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import foundry_outcomes as fo  # noqa: E402

SHA = "a" * 40
SHA2 = "b" * 40
SHA3 = "c" * 40
URL = "https://github.com/acme/widget/pull/42"
REPO = "acme/widget"
SPEC_NAME = "feat-demo-thing"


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


# ------------------------------------------------------------------------------------------ helpers
def events(proj, types=None):
    path = os.path.join(str(proj), ".foundry", "outcomes.jsonl")
    if not os.path.exists(path):
        return []
    out = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    return [e for e in out if not types or e["type"] in types]


def assert_valid(ev):
    """The real event validates against the shipped schema (jsonschema) and the library check."""
    import jsonschema
    jsonschema.validate(ev, json.load(open(SCHEMA)))
    assert fo.validate_event(ev) == []


def run_py(script, args, *, env=None, cwd=None, input=None, scripts_dir=SCRIPTS):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run([sys.executable, os.path.join(scripts_dir, script), *args],
                          capture_output=True, text=True, env=e, cwd=cwd, input=input, timeout=120)


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def make_repo(path, remote=None):
    os.makedirs(path, exist_ok=True)
    git("init", "-q", str(path))
    if remote:
        git("-C", str(path), "remote", "add", "origin", remote)
    return str(path)


FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
cfg = json.load(open(os.environ["FAKE_GH_CFG"]))
a = sys.argv[1:]
if a[:2] == ["pr", "checks"]:
    sys.stdout.write(cfg.get("checks", "") + "\n")
    sys.exit(cfg.get("checks_rc", 0))
if a[:2] == ["pr", "view"]:
    sys.stdout.write(json.dumps(cfg.get("view", {})))
    sys.exit(cfg.get("view_rc", 0))
if a[:2] == ["pr", "merge"]:
    sys.exit(cfg.get("merge_rc", 0))
if a[0] == "api":
    api = cfg.get("api", {})
    if a[1] in api:
        sys.stdout.write(json.dumps(api[a[1]]))
        sys.exit(0)
    sys.exit(1)
sys.exit(99)
'''


def good_view(**over):
    v = {"url": URL, "state": "OPEN", "title": "feat: thing", "body": "", "baseRefName": "release/1.0.0",
         "headRefName": "atom/a1", "headRefOid": SHA, "mergeStateStatus": "CLEAN",
         "mergeCommit": {"oid": SHA2}}
    v.update(over)
    return v


def api_for(commits, runs):
    """`commits` is a list of (sha, parent count); `runs` maps a sha to the check-runs document."""
    api = {f"repos/{REPO}/pulls/42/commits?per_page=100":
           [{"sha": s, "parents": [{} for _ in range(n)]} for s, n in commits]}
    for s, doc in runs.items():
        api[f"repos/{REPO}/commits/{s}/check-runs?per_page=100"] = doc
    return api


def passing_cfg(**over):
    cfg = {"checks": "check-a\tpass\t1s\turl", "view": good_view(),
           "api": api_for([(SHA, 1)], {SHA: {"total_count": 1, "check_runs": [{"conclusion": "success"}]}})}
    cfg.update(over)
    return cfg


def gh_env(tmp_path, cfg, name="gh-bin"):
    d = tmp_path / name
    d.mkdir(exist_ok=True)
    gh = d / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    cfgp = tmp_path / f"{name}.json"
    cfgp.write_text(json.dumps(cfg))
    return {"PATH": f"{d}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_CFG": str(cfgp)}


def tree_variant(tmp_path, mode):
    """A copy of scripts/ and the schema dirs with the ledger library missing ("noimport"), always
    raising ("fail") or logging its keyword arguments to $SPY_LOG ("spy")."""
    base = tmp_path / f"tree-{mode}"
    shutil.copytree(os.path.join(REPO_ROOT, "scripts"), base / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    for d in ("schema", "schemas"):
        if os.path.isdir(os.path.join(REPO_ROOT, d)):
            shutil.copytree(os.path.join(REPO_ROOT, d), base / d)
    lib = base / "scripts" / "foundry_outcomes.py"
    if mode == "noimport":
        lib.unlink()
    elif mode == "fail":
        lib.write_text(lib.read_text() + "\n\ndef append_event(*a, **k):\n    raise RuntimeError('injected')\n")
    elif mode == "spy":
        lib.write_text(lib.read_text() + (
            "\n\n_orig_append_event = append_event\n\n"
            "def append_event(*a, **k):\n"
            "    with open(os.environ['SPY_LOG'], 'a') as fh:\n"
            "        fh.write(json.dumps(sorted(k)) + '\\n')\n"
            "    return _orig_append_event(*a, **k)\n"))
    return str(base / "scripts")


def write_findings(path, entries):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(entries, fh)


def finding(fid, sev="Risk", status="open"):
    return {"id": fid, "severity": sev, "status": status}


def make_spec(proj, name=SPEC_NAME):
    p = os.path.join(str(proj), "specs", f"{name}.md")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(f"# {name}\n")
    return p


def review_dir(proj, name=SPEC_NAME):
    return os.path.join(str(proj), ".foundry", "spec-reviews", name)


def audit(proj, spec, *extra, run_id="run-1", scripts_dir=SCRIPTS, env=None):
    return run_py("foundry-audit-record.py",
                  ["--spec", spec, "--operator", "op_test", "--verdict", "plateau-clean",
                   "--run-id", run_id, *extra], env=env, scripts_dir=scripts_dir)


def audit_rows(proj):
    p = os.path.join(str(proj), ".foundry", "audit-ledger.jsonl")
    return [json.loads(line) for line in open(p) if line.strip()] if os.path.exists(p) else []


def section(text, heading_prefix):
    """The text from a `## <heading_prefix>...` heading to the next `## ` heading."""
    lines = text.splitlines()
    out, on = [], False
    for ln in lines:
        if ln.startswith("## "):
            if on:
                break
            on = ln[3:].startswith(heading_prefix)
            continue
        if on:
            out.append(ln)
    return "\n".join(out)


def read_skill(rel):
    return open(os.path.join(REPO_ROOT, rel), encoding="utf-8").read()


# ------------------------------------------------------------------------------- release fixture
def make_release_fixture(proj, atoms=("a1",), charter=False):
    """A committed spec and contract per atom plus an active manifest `r1` under the project dir."""
    pd = str(proj)
    if not os.path.isdir(os.path.join(pd, ".git")):
        git("init", "-q", pd)
        git("-C", pd, "config", "user.email", "t@t")
        git("-C", pd, "config", "user.name", "t")
    os.makedirs(os.path.join(pd, "src"), exist_ok=True)
    open(os.path.join(pd, "src", "seed.txt"), "w").write("seed\n")
    manifest_atoms = []
    for a in atoms:
        os.makedirs(os.path.join(pd, "specs"), exist_ok=True)
        spec, contract = f"specs/{a}.md", f"specs/{a}.yaml"
        open(os.path.join(pd, spec), "w").write(
            f"# Test {a}  (feat-{a})\n\n<!-- normative -->\n## Acceptance criteria\n\n"
            f"- **AC-{a.upper()}-1**: the test surface returns hi.\n<!-- /normative -->\n")
        open(os.path.join(pd, contract), "w").write(
            f'spec_ref: {spec}\nspec_sha256: "' + "0" * 64 + '"\nscope:\n  allowed_paths: ["src/**"]\n'
            f'checkpoints:\n  - ac_id: AC-{a.upper()}-1\n    surface: "cli:test"\n    locator: "echo hi"\n'
            '    expect: {op: matches, value: "hi", baseline: pre-change}\n')
        manifest_atoms.append({"id": a, "spec_ref": spec, "contract_ref": contract, "depends_on": []})
    if charter:
        os.makedirs(os.path.join(pd, "charters"), exist_ok=True)
        open(os.path.join(pd, "charters", "c1.md"), "w").write("# charter\n")
        manifest_atoms.append({"id": "c1", "charter_ref": "charters/c1.md", "depends_on": []})
    import yaml
    rel_dir = os.path.join(pd, ".foundry", "releases", "r1")
    os.makedirs(rel_dir, exist_ok=True)
    with open(os.path.join(rel_dir, "release.yaml"), "w") as fh:
        yaml.safe_dump({"id": "r1", "description": "fixture", "state": "active", "atoms": manifest_atoms},
                       fh, sort_keys=False)
    git("-C", pd, "add", "specs", "src", *(["charters"] if charter else []))
    git("-C", pd, "commit", "-q", "-m", "fixture")


def tree_snapshot(path):
    snap = {}
    for dp, dn, fn in os.walk(path):
        dn[:] = [d for d in dn if d != ".git"]
        for n in fn:
            p = os.path.join(dp, n)
            snap[p] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return snap


# ================================================================================== AC-OWR-1
def _writer_runs(tmp_path, proj, scripts_dir, tag):
    """Run each writer once against a fresh project dir under `tag`. Returns {name: (proc, project)}."""
    out = {}
    base = tmp_path / f"runs-{tag}"

    def fresh(name):
        p = base / name
        p.mkdir(parents=True)
        return p

    # audit-record (caller mode)
    p = fresh("audit")
    spec = make_spec(p)
    out["audit"] = (run_py("foundry-audit-record.py",
                           ["--spec", spec, "--rounds", "1", "--operator", "op_test", "--verdict",
                            "plateau-clean", "--run-id", "run-1"],
                           env={"CLAUDE_PROJECT_DIR": str(p)}, scripts_dir=scripts_dir), p)
    # run-state
    p = fresh("release")
    make_release_fixture(p)
    out["release"] = (run_py("foundry_release.py", ["run-state", "r1"],
                             env={"CLAUDE_PROJECT_DIR": str(p)}, scripts_dir=scripts_dir), p)
    # outcome verbs
    p = fresh("build")
    out["build"] = (run_py("foundry-outcome.py", ["build", "--atom", "r1/a1", "--result", "-"],
                           env={"CLAUDE_PROJECT_DIR": str(p)}, scripts_dir=scripts_dir,
                           input=json.dumps({"status": "ready", "seam_verdict": "PASS", "branch": "atom/a1",
                                             "pr_url": URL})), p)
    p = fresh("review")
    out["review"] = (run_py("foundry-outcome.py", ["review", "--pr-url", URL, "--findings", "-"],
                            env={"CLAUDE_PROJECT_DIR": str(p)}, scripts_dir=scripts_dir,
                            input=json.dumps([finding("f1", "Block")])), p)
    p = fresh("tick")
    out["tick"] = (run_py("foundry-outcome.py", ["tick", "--deck", "d1", "--agents-started", "1",
                                                 "--longest-calls", "2", "--items-closed", "3"],
                          env={"CLAUDE_PROJECT_DIR": str(p)}, scripts_dir=scripts_dir), p)
    # merge-when-green
    p = fresh("merge")
    env = gh_env(base, passing_cfg(), name=f"gh-{tag}")
    env["CLAUDE_PROJECT_DIR"] = str(p)
    out["merge"] = (run_py("foundry-merge-when-green.py", ["42", "--poll-interval-sec", "0",
                                                           "--timeout-min", "1"],
                           env=env, cwd=str(p), scripts_dir=scripts_dir), p)
    # cut-release verify
    p = fresh("cut")
    tree = make_repo(p / "tree", "https://github.com/o/r.git")
    out["cut"] = (run_py("foundry-cut-release.py", ["--tree", tree, "--version", "1.2.3", "--verify-tag"],
                         env={"CLAUDE_PROJECT_DIR": str(p)}, scripts_dir=scripts_dir), p)
    # blocker check
    p = fresh("blocker")
    cand = p / "in.json"
    cand.write_text(json.dumps([{"claim": "needs a human", "why_operator": "no-consensus-after-research",
                                 "evidence": ["e"], "attempted": ["a"]}]))
    out["blocker"] = (run_py("foundry_blocker_check.py", ["--in", str(cand)],
                             env={"CLAUDE_PROJECT_DIR": str(p)}, scripts_dir=scripts_dir), p)
    return out


EXPECT_TYPE = {"audit": "spec_review.result", "release": "ready.result", "build": "build.result",
               "review": "review.result", "tick": "deck.tick", "merge": "merge.result",
               "cut": "release.verify", "blocker": "escalation"}


def _norm(text, project):
    return text.replace(str(project), "<P>").replace(str(project.parent.parent), "<B>")


def test_every_writer_is_fail_open_and_emits_schema_valid_events(tmp_path, proj):
    ok = _writer_runs(tmp_path, proj, SCRIPTS, "ok")
    for name, (proc, p) in ok.items():
        assert proc.returncode in (0, 1, 2), (name, proc.stderr)
        evs = events(p)
        assert [e["type"] for e in evs] == [EXPECT_TYPE[name]], (name, proc.stdout, proc.stderr, evs)
        for e in evs:
            assert_valid(e)  # (d)
    # (a) the library made unimportable, (b) an injected append_event failure: same stdout and exit code
    for mode in ("noimport", "fail"):
        runs = _writer_runs(tmp_path, proj, tree_variant(tmp_path, mode), mode)
        for name, (proc, p) in runs.items():
            base_proc, base_p = ok[name]
            assert proc.returncode == base_proc.returncode, (mode, name)
            assert _norm(proc.stdout, p) == _norm(base_proc.stdout, base_p), (mode, name)
            assert "outcome-ledger: write failed" in proc.stderr, (mode, name, proc.stderr)
            assert events(p) == [], (mode, name)
    # (c) a spy shows that append_event is called without project_dir
    spy_dir = tree_variant(tmp_path, "spy")
    log = tmp_path / "spy.log"
    os.environ["SPY_LOG"] = str(log)
    try:
        _writer_runs(tmp_path, proj, spy_dir, "spy")
    finally:
        del os.environ["SPY_LOG"]
    calls = [json.loads(line) for line in open(log)]
    assert len(calls) >= len(EXPECT_TYPE)
    assert all(c == ["source"] for c in calls), calls


# ================================================================================== AC-OWR-2
def _three_rounds(proj):
    d = review_dir(proj)
    write_findings(os.path.join(d, "round-1.json"),
                   [finding("F1", "Block"), finding("F2", "Risk"), finding("F3", "Nit"), finding("F4", "Block")])
    write_findings(os.path.join(d, "round-2.json"),
                   [finding("F1", "Block", "resolved"), finding("F2"), finding("F4", "Block"), finding("F5")])
    write_findings(os.path.join(d, "round-3.json"),
                   [finding("F2", "Risk", "resolved"), finding("F4", "Block", "deferred"),
                    finding("F5", "Risk", "deferred")])
    return d


def test_audit_record_counts_rounds_and_findings_from_review_dir(tmp_path, proj, monkeypatch):
    spec = make_spec(proj)
    d = _three_rounds(proj)
    p = audit(proj, spec, "--review-dir", d)
    assert p.returncode == 0, p.stderr
    (ev,) = events(proj, ["spec_review.result"])
    assert_valid(ev)
    data = ev["data"]
    # (a) three round files give rounds 3 and the seven counts; (b) deferred counts apart from open
    assert data == {"rounds": 3, "verdict": "plateau-clean", "counted_by": "review-dir",
                    "findings_total": 5, "findings_open": 1, "findings_deferred": 2,
                    "blocks_total": 2, "blocks_open": 0, "blocks_deferred": 1}
    # (c) the audit row
    (row,) = audit_rows(proj)
    assert row["rounds"] == 3
    assert row["findings"] == {"new": 5, "resolved": 2, "open": 3}
    # (d) spec_ref relative to the ledger root; the file name for a spec outside it
    assert ev["provenance"] == {"spec_ref": f"specs/{SPEC_NAME}.md"}
    outside = tmp_path / "outside"
    outside.mkdir()
    ospec = make_spec(outside)
    p2 = audit(proj, ospec, "--review-dir", d, run_id="run-2")
    assert p2.returncode == 0, p2.stderr
    assert events(proj, ["spec_review.result"])[-1]["provenance"] == {"spec_ref": f"{SPEC_NAME}.md"}
    # (e) the event is appended after the row
    mod = load_module("scripts/foundry-audit-record.py", "audit_record_under_test")
    al = sys.modules["foundry_audit_ledger"]
    order = []
    orig_row, orig_ev = al.record_audit_v2, fo.append_event
    monkeypatch.setattr(al, "record_audit_v2", lambda **k: (order.append("row"), orig_row(**k))[1])
    monkeypatch.setattr(fo, "append_event", lambda *a, **k: (order.append("event"), orig_ev(*a, **k))[1])
    monkeypatch.setattr(sys, "argv", ["foundry-audit-record.py", "--spec", spec, "--operator", "op_test",
                                      "--verdict", "plateau-clean", "--run-id", "run-3",
                                      "--review-dir", d])
    assert mod.main() == 0
    assert order == ["row", "event"]


# ================================================================================== AC-OWR-3
def _refused(proj, p):
    assert p.returncode == 1, (p.stdout, p.stderr)
    assert p.stderr.splitlines()[-1].startswith("FAIL: review-dir:"), p.stderr
    assert audit_rows(proj) == []
    assert events(proj) == []


def test_audit_record_refuses_unsafe_or_incomplete_review_dirs(tmp_path, proj):
    spec = make_spec(proj)
    ok_round = [finding("F1")]
    # (a) a dir outside .foundry/spec-reviews/
    other = os.path.join(str(proj), "other", SPEC_NAME)
    write_findings(os.path.join(other, "round-1.json"), ok_round)
    _refused(proj, audit(proj, spec, "--review-dir", other))
    # (b) a symlinked dir
    real = os.path.join(str(proj), "elsewhere", SPEC_NAME)
    write_findings(os.path.join(real, "round-1.json"), ok_round)
    link = review_dir(proj)
    os.makedirs(os.path.dirname(link), exist_ok=True)
    os.symlink(real, link)
    _refused(proj, audit(proj, spec, "--review-dir", link))
    os.unlink(link)
    # (c) a dir name that differs from the spec file stem
    wrong = review_dir(proj, "feat-other-thing")
    write_findings(os.path.join(wrong, "round-1.json"), ok_round)
    _refused(proj, audit(proj, spec, "--review-dir", wrong))
    # (d) an empty dir
    d = review_dir(proj)
    os.makedirs(d)
    _refused(proj, audit(proj, spec, "--review-dir", d))
    # (e) round-1 and round-3 only
    write_findings(os.path.join(d, "round-1.json"), ok_round)
    write_findings(os.path.join(d, "round-3.json"), ok_round)
    _refused(proj, audit(proj, spec, "--review-dir", d))
    os.unlink(os.path.join(d, "round-3.json"))
    # (f) an invalid findings file: a missing status, then a duplicate id
    write_findings(os.path.join(d, "round-1.json"), [{"id": "F1", "severity": "Block"}])
    _refused(proj, audit(proj, spec, "--review-dir", d))
    write_findings(os.path.join(d, "round-1.json"), [finding("F1"), finding("F1")])
    _refused(proj, audit(proj, spec, "--review-dir", d))
    # (g) --rounds 2 with three files
    d = _three_rounds(proj)
    _refused(proj, audit(proj, spec, "--review-dir", d, "--rounds", "2"))
    # --rounds equal to k is accepted
    ok = audit(proj, spec, "--review-dir", d, "--rounds", "3", run_id="run-ok")
    assert ok.returncode == 0, ok.stderr
    shutil.rmtree(os.path.join(str(proj), ".foundry"))
    # (h) without --review-dir and without --rounds the run fails
    p = audit(proj, spec)
    assert p.returncode != 0
    assert audit_rows(proj) == [] and events(proj) == []
    # (i) without --review-dir: counted_by caller, no block or deferred keys
    p = audit(proj, spec, "--rounds", "2", "--findings-new", "4", "--findings-open", "1", run_id="run-9")
    assert p.returncode == 0, p.stderr
    (ev,) = events(proj)
    assert_valid(ev)
    assert ev["data"] == {"rounds": 2, "verdict": "plateau-clean", "counted_by": "caller",
                          "findings_total": 4, "findings_open": 1}


# ================================================================================== AC-OWR-4
def test_spec_review_phases_name_round_files_and_review_dir():
    text = read_skill("skills/spec-review/SKILL.md")
    p2 = section(text, "Phase 2")
    assert p2
    assert ".foundry/spec-reviews/<spec file name without .md>/" in p2  # (a)
    assert re.search(r"\bclear\b", p2) and "round-<n>.json" in p2
    assert p2.index("clear") < p2.index("round-<n>.json")
    p3 = section(text, "Phase 3")
    blocks = re.findall(r"```bash\n(.*?)```", p3, re.S)
    rec = [b for b in blocks if "foundry-audit-record.py" in b]
    assert len(rec) == 1  # (b)
    assert "--review-dir .foundry/spec-reviews/<spec file name without .md>" in rec[0]
    assert "--rounds" not in rec[0]


# ================================================================================== AC-OWR-5

def _run_state(rel_mod, args=("run-state", "r1")):
    return rel_mod.main(list(args))


def test_run_state_records_ready_changes_of_open_atoms_only(tmp_path, proj, monkeypatch, capsys):
    rel_mod = load_module("scripts/foundry_release.py", "release_under_test")
    fa = sys.modules.get("foundry_authz") or load_module("scripts/foundry_authz.py")
    make_release_fixture(proj, atoms=("a1", "a2", "a3", "a4"), charter=True)
    states = {"a1": "runnable", "a2": "runnable", "a3": "merged", "a4": "superseded"}
    reasons = {"a1": ["ready; fine"], "a2": ["spec is not committed"]}
    calls = []

    def fake_spec_state(spec, contract, project_dir=None, release_id=None, **kw):
        atom = os.path.basename(spec)[:-3]
        calls.append((atom, project_dir, release_id))
        if atom == "boom":
            raise RuntimeError("x")
        return ("READY" if atom == "a1" else "DRAFT"), list(reasons[atom])

    real_derive = rel_mod.derive_run_state
    marks = []

    def fake_derive(release, **kw):
        rows = real_derive(release, **kw)
        marks.append(len(calls))  # spec_state calls after this mark come from the writer
        for r in rows:
            if r["id"] in states:
                r["state"] = states[r["id"]]
        return rows

    monkeypatch.setattr(fa, "spec_state", fake_spec_state)
    monkeypatch.setattr(rel_mod, "derive_run_state", fake_derive)
    reads = []
    orig_read = fo.read_events
    monkeypatch.setattr(fo, "read_events", lambda *a, **k: (reads.append(1), orig_read(*a, **k))[1])
    assert _run_state(rel_mod) == 0
    out1 = capsys.readouterr().out
    evs = events(proj, ["ready.result"])
    # (a) one event per open atom; (d) merged, superseded and charter atoms get none
    assert sorted(e["provenance"]["atom"] for e in evs) == ["a1", "a2"]
    for e in evs:
        assert_valid(e)
        assert e["provenance"]["release"] == "r1"
        assert e["provenance"]["spec_ref"] == f"specs/{e['provenance']['atom']}.md"
    assert {e["provenance"]["atom"]: e["data"]["state"] for e in evs} == {"a1": "READY", "a2": "DRAFT"}
    writer_calls = calls[marks[0]:]
    assert sorted(c[0] for c in writer_calls) == ["a1", "a2"]
    assert all(c[1] == str(proj) and c[2] == "r1" for c in writer_calls)
    assert len(reads) == 1  # (f) the ledger is read once
    # (b) no new event on an unchanged second run
    assert _run_state(rel_mod) == 0
    out2 = capsys.readouterr().out
    assert len(events(proj, ["ready.result"])) == 2
    assert out1 == out2
    # (c) a new event after the reasons change
    reasons["a2"] = ["spec is not committed", "contract is not committed"]
    assert _run_state(rel_mod) == 0
    capsys.readouterr()
    evs = events(proj, ["ready.result"])
    assert len(evs) == 3 and evs[-1]["provenance"]["atom"] == "a2"
    assert evs[-1]["data"]["reasons"] == reasons["a2"]
    # (e) an exception for one atom prints a write report naming it; the next atom still gets its event
    reasons["a1"] = ["changed reason"]
    orig_spec_state = fake_spec_state

    def flaky(spec, contract, project_dir=None, release_id=None, **kw):
        if os.path.basename(spec) == "a1.md":
            raise RuntimeError("boom")
        return orig_spec_state(spec, contract, project_dir=project_dir, release_id=release_id)

    monkeypatch.setattr(fa, "spec_state", flaky)
    reasons["a2"] = ["a different reason"]
    assert _run_state(rel_mod) == 0
    cap = capsys.readouterr()
    assert "a1" in cap.err and "write failed" in cap.err
    assert events(proj, ["ready.result"])[-1]["provenance"]["atom"] == "a2"
    assert events(proj, ["ready.result"])[-1]["data"]["reasons"] == ["a different reason"]
    # (g), (h)
    other = tmp_path / "proj2"
    other.mkdir()
    monkeypatch.undo()
    _run_state_output_and_tree_unchanged(tmp_path, other)


def _run_state_output_and_tree_unchanged(tmp_path, pd):
    # (g) stdout and exit code equal the run with no ledger code; (h) derive_run_state leaves the tree alone
    make_release_fixture(pd)
    ok = run_py("foundry_release.py", ["run-state", "r1", "--summary"], env={"CLAUDE_PROJECT_DIR": str(pd)})
    broken = run_py("foundry_release.py", ["run-state", "r1", "--summary"],
                    env={"CLAUDE_PROJECT_DIR": str(pd)}, scripts_dir=tree_variant(tmp_path, "noimport"))
    assert ok.returncode == broken.returncode == 0
    assert ok.stdout == broken.stdout
    assert [e["type"] for e in events(pd)] == ["ready.result"]
    rel_mod = load_module("scripts/foundry_release.py", "release_under_test2")
    before = tree_snapshot(str(pd))
    rel_mod.derive_run_state(rel_mod.load_release("r1", project_dir=str(pd)), project_dir=str(pd))
    assert tree_snapshot(str(pd)) == before


# ================================================================================== AC-OWR-6
def _build(proj, obj, atom="r1/a1", raw=None):
    return run_py("foundry-outcome.py", ["build", "--atom", atom, "--result", "-"],
                  env={"CLAUDE_PROJECT_DIR": str(proj)}, input=raw if raw is not None else json.dumps(obj))


def test_build_verb_keeps_only_enum_fields_and_dispatch_step_names_it(tmp_path, proj, monkeypatch):
    # (a) a valid object: status, seam_verdict, basis, branch and no other data key
    obj = {"status": "ready", "seam_verdict": "PASS", "branch": "atom/a1", "summary": "secret text",
           "learnings": [{"x": 1}], "files_touched": ["a"], "evidence": ["e"]}
    p = _build(proj, obj)
    assert p.returncode == 0, p.stderr
    (ev,) = events(proj)
    assert_valid(ev)
    assert ev["data"] == {"status": "ready", "seam_verdict": "PASS", "basis": "session-reported",
                          "branch": "atom/a1"}
    assert ev["provenance"] == {"release": "r1", "atom": "a1"}
    # (b) the legacy walk_verdict is accepted; (c) a pr_url sets pr_url and repo
    p = _build(proj, {"status": "failed", "walk_verdict": "EVIDENCE-MISSING", "pr_url": URL})
    assert p.returncode == 0
    ev = events(proj)[-1]
    assert_valid(ev)
    assert ev["data"] == {"status": "failed", "seam_verdict": "EVIDENCE-MISSING", "basis": "session-reported"}
    assert ev["provenance"] == {"release": "r1", "atom": "a1", "pr_url": URL, "repo": REPO}
    # a pr_url that is not a PR URL sets neither key
    _build(proj, {"status": "ready", "seam_verdict": "PASS", "pr_url": "https://example.com/x"})
    assert "pr_url" not in events(proj)[-1]["provenance"]
    n = len(events(proj))
    # (d) a bad status, a bad verdict, a bad --atom, a non-object exit 2 and write nothing
    for bad in (_build(proj, {"status": "done", "seam_verdict": "PASS"}),
                _build(proj, {"status": "ready", "seam_verdict": "GREAT"}),
                _build(proj, {"status": "ready"}),
                _build(proj, {"status": "ready", "seam_verdict": "PASS"}, atom="a1"),
                _build(proj, {"status": "ready", "seam_verdict": "PASS"}, atom="R1/a1"),
                _build(proj, {"status": "ready", "seam_verdict": "PASS"}, atom="r1/a1/x"),
                _build(proj, None, raw="[1]"),
                _build(proj, None, raw="not json")):
        assert bad.returncode == 2, bad.stderr
        assert bad.stderr.startswith("outcome: refused:"), bad.stderr
    assert len(events(proj)) == n
    # (e) exit 0 when the write fails
    p = run_py("foundry-outcome.py", ["build", "--atom", "r1/a1", "--result", "-"],
               env={"CLAUDE_PROJECT_DIR": str(proj)}, scripts_dir=tree_variant(tmp_path, "fail"),
               input=json.dumps({"status": "ready", "seam_verdict": "PASS"}))
    assert p.returncode == 0 and "write failed" in p.stderr
    # (f) the parsed step 3 of "Procedure (single atom)" names foundry-outcome.py build
    text = read_skill("skills/dispatch/SKILL.md")
    proc = section(text, "Procedure (single atom)")
    step3 = re.search(r"^3\. (.*?)(?=^4\. )", proc, re.S | re.M)
    assert step3 and "foundry-outcome.py" in step3.group(1) and " build " in step3.group(1)


# ================================================================================== AC-OWR-7
def _review(proj, findings, url=URL, raw=None, scripts_dir=SCRIPTS):
    return run_py("foundry-outcome.py", ["review", "--pr-url", url, "--findings", "-"],
                  env={"CLAUDE_PROJECT_DIR": str(proj)}, scripts_dir=scripts_dir,
                  input=raw if raw is not None else json.dumps(findings))


def test_review_verb_counts_severities_and_dev_review_names_it(tmp_path, proj):
    # (a) 2 Block, 1 Risk, 0 Nit; (b) provenance
    p = _review(proj, [finding("a", "Block"), finding("b", "Block", "resolved"), finding("c", "Risk")])
    assert p.returncode == 0, p.stderr
    (ev,) = events(proj)
    assert_valid(ev)
    assert ev["data"] == {"pr": 42, "blocks": 2, "risks": 1, "nits": 0, "basis": "session-reported"}
    assert ev["provenance"] == {"pr_url": URL, "repo": REPO}
    # (c) a non-PR URL and invalid findings files exit 2 and write nothing
    bad = [_review(proj, [], url="https://github.com/acme/widget/issues/3"),
           _review(proj, [{"id": "a", "severity": "Block"}]),
           _review(proj, [finding("a"), finding("a")]),
           _review(proj, None, raw="{}"),
           _review(proj, [{"id": "", "severity": "Nit", "status": "open"}])]
    for b in bad:
        assert b.returncode == 2 and b.stderr.startswith("outcome: refused:"), b.stderr
    assert len(events(proj)) == 1
    # (d) exit 0 when the write fails
    p = _review(proj, [], scripts_dir=tree_variant(tmp_path, "fail"))
    assert p.returncode == 0 and "write failed" in p.stderr
    # (e) the parsed step 5 names the findings file and foundry-outcome.py review
    text = read_skill("skills/review/SKILL.md")
    step5 = re.search(r"^5\. \*\*Collate the findings.*?(?=^\S)", text, re.S | re.M)
    assert step5
    s5 = step5.group(0)
    assert "findings file" in s5 and "foundry-outcome.py" in s5 and " review " in s5


# ================================================================================== AC-OWR-8
@pytest.fixture
def mwg(monkeypatch):
    mod = load_module("scripts/foundry-merge-when-green.py", "mwg_under_test")
    return mod


class FakeGh:
    def __init__(self, mod, cfg, absent=False):
        self.mod, self.cfg, self.absent, self.calls = mod, cfg, absent, []

    def __call__(self, args, timeout=None):
        self.calls.append((list(args), timeout))
        if self.absent:
            raise self.mod.GhUnavailable("no gh")
        cfg, a = self.cfg, list(args)

        def done(rc, out=""):
            return subprocess.CompletedProcess(["gh", *a], rc, out, "")
        if a[:2] == ["pr", "checks"]:
            return done(cfg.get("checks_rc", 0), cfg.get("checks", "") + "\n")
        if a[:2] == ["pr", "view"]:
            return done(cfg.get("view_rc", 0), json.dumps(cfg.get("view", {})))
        if a[:2] == ["pr", "merge"]:
            return done(cfg.get("merge_rc", 0))
        if a[0] == "api":
            hook = cfg.get("api_hook")
            if hook:
                hook(a)
            if a[1] in cfg.get("api", {}):
                return done(0, json.dumps(cfg["api"][a[1]]))
            return done(1)
        return done(99)


def run_mwg(mod, monkeypatch, capsys, cfg, *args, absent=False):
    gh = FakeGh(mod, cfg, absent)
    monkeypatch.setattr(mod, "_run_gh", gh)
    monkeypatch.setitem(mod.run.__kwdefaults__, "sleep", lambda s: None)
    rc = mod.main(["42", "--poll-interval-sec", "0", "--timeout-min", "1", *args])
    out = capsys.readouterr()
    return rc, out.out, out.err, gh


def test_merge_when_green_records_each_terminal_attempt_without_needing_gh(tmp_path, proj, mwg, monkeypatch,
                                                                           capsys):
    repo_dir = make_repo(tmp_path / "wd", "https://user:secret@github.com/o/r.git")
    monkeypatch.chdir(repo_dir)
    # (a)+(b): each blocked_class row, one case each; merged and escalate give null
    rows = [
        ("failing-check", passing_cfg(checks="lint\tfail\t1s\turl", checks_rc=1), 3),
        ("nonpass-check", passing_cfg(checks="lint\tskipped\t1s\turl"), 3),
        ("merge-failed", passing_cfg(merge_rc=1), 3),
        ("merge-state", passing_cfg(view=good_view(mergeStateStatus="DIRTY")), 3),
        ("timeout", passing_cfg(checks="lint\tpending\t1s\turl", checks_rc=8), 3),
        ("query-failed", passing_cfg(checks_rc=4), 3),
        (None, passing_cfg(), 0),
        (None, passing_cfg(checks="", checks_rc=0, api={}), 4),
    ]
    for cls, cfg, code in rows:
        before = len(events(proj))
        extra = ["--timeout-min", "0"] if cls == "timeout" else []
        if code == 4:
            extra = ["--no-checks-grace-min", "0"]
            monkeypatch.setattr(mwg, "gh_workflows", lambda: [])
        rc, out, err, gh = run_mwg(mwg, monkeypatch, capsys, cfg, *extra)
        assert rc == code, (cls, out, err)
        evs = events(proj)[before:]
        assert len(evs) == 1, (cls, out, err)
        ev = evs[0]
        assert_valid(ev)
        assert ev["data"]["blocked_class"] == cls, (cls, ev)
        assert ev["data"]["status"] == json.loads(out.splitlines()[-1])["status"]
        assert ev["data"]["pr"] == 42
        assert ev["data"]["repo"] == ev["provenance"]["repo"] == REPO  # (h)
        if cls == "failing-check":
            assert ev["data"]["failing_checks"] == ["lint"]  # (f)
        if cls == "nonpass-check":
            assert ev["data"]["failing_checks"] == ["lint"]
        if cls == "merge-state":
            assert "failing_checks" not in ev["data"]
        if cls is None and code == 0:
            assert ev["data"]["merge_commit"] == SHA2
            assert ev["provenance"]["commit"] == SHA2
        if code in (0, 4):
            assert ev["data"]["blocked_class"] is None
        # (g) provenance atom from an atom/<slug> head ref
        assert ev["provenance"]["atom"] == "a1"
        assert ev["data"]["head_ref"] == "atom/a1"
    # base-refused (the integration-branch refusal)
    before = len(events(proj))
    monkeypatch.setattr(mwg, "integration_branch_base_refusal",
                        lambda pr, rid, **k: mwg._result("blocked", pr, [], reason="x", remediation="y"))
    rc, out, err, gh = run_mwg(mwg, monkeypatch, capsys, passing_cfg(), "--release", "r1")
    assert rc == 3
    ev = events(proj)[before:][0]
    assert ev["data"]["blocked_class"] == "base-refused" and ev["provenance"]["release"] == "r1"
    assert_valid(ev)
    monkeypatch.undo()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.setenv("FOUNDRY_MWG_TEST_POLL_FLOOR_SEC", "0")
    monkeypatch.chdir(repo_dir)
    # no event for a waiting result (--watch with a still-pending poll, then a terminal timeout writes one)
    # (c) stdout is printed before the ledger write (order spy) and is byte-identical
    order = []
    orig_emit, orig_append = mwg._emit, fo.append_event
    monkeypatch.setattr(mwg, "_emit", lambda d: (order.append("emit"), orig_emit(d))[1])
    monkeypatch.setattr(fo, "append_event", lambda *a, **k: (order.append("write"), orig_append(*a, **k))[1])
    rc, out_with, err, gh = run_mwg(mwg, monkeypatch, capsys, passing_cfg())
    assert order == ["emit", "write"]
    monkeypatch.setattr(fo, "append_event", orig_append)
    monkeypatch.setitem(sys.modules, "foundry_outcomes", None)
    rc2, out_without, err2, _ = run_mwg(mwg, monkeypatch, capsys, passing_cfg())
    assert (rc, out_with) == (rc2, out_without)
    assert "write failed" in err2
    monkeypatch.undo()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.setenv("FOUNDRY_MWG_TEST_POLL_FLOOR_SEC", "0")
    monkeypatch.chdir(repo_dir)
    # waiting writes no event
    before = len(events(proj))
    gh = FakeGh(mwg, passing_cfg(checks="lint\tpending\t1s\turl", checks_rc=8))
    monkeypatch.setattr(mwg, "_run_gh", gh)
    calls = {"n": 0}

    def sleep_then_pass(_s):
        calls["n"] += 1
        gh.cfg = passing_cfg()
    monkeypatch.setitem(mwg.run.__kwdefaults__, "sleep", sleep_then_pass)
    assert mwg.main(["42", "--watch", "--poll-interval-sec", "0", "--timeout-min", "1"]) == 0
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [x["status"] for x in lines] == ["waiting", "merged"]
    assert len(events(proj)) == before + 1


def test_merge_without_gh_uses_origin_remote_and_hides_user_info(tmp_path, proj):
    # (d) with gh absent: pr and repo from the origin remote, null keys, no user-info anywhere
    repo_dir = make_repo(tmp_path / "wd", "https://user:secret@github.com/o/r.git")
    safe_path = tmp_path / "nogh"
    safe_path.mkdir()
    for tool in ("git", "python3"):
        shutil.copy(shutil.which(tool), safe_path / tool) if False else os.symlink(shutil.which(tool), safe_path / tool)
    p = run_py("foundry-merge-when-green.py", ["42", "--poll-interval-sec", "0", "--timeout-min", "1"],
               env={"PATH": str(safe_path), "CLAUDE_PROJECT_DIR": str(proj)}, cwd=repo_dir)
    assert p.returncode == 3, p.stderr
    doc = json.loads(p.stdout.splitlines()[-1])
    assert doc["status"] == "blocked"
    (ev,) = events(proj)
    assert_valid(ev)
    assert ev["data"] == {"status": "blocked", "pr": 42, "repo": "o/r", "blocked_class": "query-failed",
                          "merge_commit": None, "reverts": None, "change_class": None, "head_ref": None}
    assert ev["provenance"] == {"repo": "o/r"}
    raw = open(os.path.join(str(proj), ".foundry", "outcomes.jsonl")).read()
    assert "user" not in raw and "secret" not in raw
    # (e) a gh pr view with state MERGED and a blocked result writes no event
    cfg = passing_cfg(checks="lint\tfail\t1s\turl", checks_rc=1, view=good_view(state="MERGED"))
    env = gh_env(tmp_path, cfg)
    env["CLAUDE_PROJECT_DIR"] = str(proj)
    before = len(events(proj))
    p = run_py("foundry-merge-when-green.py", ["42", "--poll-interval-sec", "0", "--timeout-min", "1"],
               env=env, cwd=repo_dir)
    assert p.returncode == 3
    assert len(events(proj)) == before


# ================================================================================== AC-OWR-9
def _merged(mwg, monkeypatch, capsys, proj, tmp_path, *, view=None, commits=None, runs=None, hook=None,
            api=None):
    repo_dir = make_repo(tmp_path / f"wd{len(os.listdir(tmp_path))}", "https://github.com/acme/widget.git")
    monkeypatch.chdir(repo_dir)
    cfg = passing_cfg()
    if view is not None:
        cfg["view"] = good_view(**view)
    if commits is not None:
        cfg["api"] = api_for(commits, runs or {})
    if api is not None:
        cfg["api"] = api
    if hook:
        cfg["api_hook"] = hook
    before = len(events(proj))
    rc, out, err, gh = run_mwg(mwg, monkeypatch, capsys, cfg)
    assert rc == 0, (out, err)
    evs = events(proj)[before:]
    assert len(evs) == 1
    assert_valid(evs[0])
    return evs[0]["data"], gh


OK_RUN = {"total_count": 1, "check_runs": [{"conclusion": "success"}]}


def test_merge_enrichment_change_class_ci_first_pass_and_caps(tmp_path, proj, mwg, monkeypatch, capsys):
    args = (mwg, monkeypatch, capsys, proj, tmp_path)
    # (a) revert by title, revert by body (reverts hash), hotfix by branch, change otherwise
    d, _ = _merged(*args, view={"title": 'Revert "feat: thing"'})
    assert d["change_class"] == "revert" and d["reverts"] is None
    d, _ = _merged(*args, view={"body": f"x\nThis reverts commit {SHA3.upper()}.\n"})
    assert d["change_class"] == "revert" and d["reverts"] == SHA3
    d, _ = _merged(*args, view={"headRefName": "hotfix/x"})
    assert d["change_class"] == "hotfix" and d["reverts"] is None
    d, _ = _merged(*args, view={})
    assert d["change_class"] == "change"
    d, _ = _merged(*args, view={"title": None})
    assert d["change_class"] is None
    # (b) a merge commit is not counted in fix_rounds and is not queried for check runs
    m, c1, c2 = "1" * 40, "2" * 40, "3" * 40
    queried = []
    d, gh = _merged(*args, commits=[(c1, 1), (m, 2), (c2, 1)],
                    runs={c1: OK_RUN, m: OK_RUN, c2: OK_RUN},
                    hook=lambda a: queried.append(a[1]))
    assert d["commits"] == 3 and d["fix_rounds"] == 1 and d["ci_first_pass"] is True
    assert not any(m in q for q in queried)
    # (c) the first CI head skips a commit with zero check runs
    d, _ = _merged(*args, commits=[(c1, 1), (c2, 1), (SHA, 1)],
                   runs={c1: {"total_count": 0, "check_runs": []}, c2: OK_RUN, SHA: OK_RUN})
    assert d["fix_rounds"] == 1 and d["ci_first_pass"] is True
    # (d) false on a failure conclusion, omitted on a null conclusion, omitted when total exceeds the runs
    d, _ = _merged(*args, commits=[(c1, 1)],
                   runs={c1: {"total_count": 2, "check_runs": [{"conclusion": "success"},
                                                               {"conclusion": "failure"}]}})
    assert d["ci_first_pass"] is False and d["fix_rounds"] == 0
    d, _ = _merged(*args, commits=[(c1, 1)],
                   runs={c1: {"total_count": 2, "check_runs": [{"conclusion": "success"},
                                                               {"conclusion": None}]}})
    assert "ci_first_pass" not in d and d["fix_rounds"] == 0
    d, _ = _merged(*args, commits=[(c1, 1)],
                   runs={c1: {"total_count": 3, "check_runs": [{"conclusion": "success"}]}})
    assert "ci_first_pass" not in d and d["fix_rounds"] == 0
    d, _ = _merged(*args, commits=[(c1, 1)],
                   runs={c1: {"total_count": 2, "check_runs": [{"conclusion": None},
                                                               {"conclusion": "cancelled"}]}})
    assert d["ci_first_pass"] is False
    # (d2) a failing label-gated check does not count; any other failing check still does
    for gated in ("security-path-base", "security-path"):
        d, _ = _merged(*args, commits=[(c1, 1)],
                       runs={c1: {"total_count": 2, "check_runs": [
                           {"name": "selftests", "conclusion": "success"},
                           {"name": gated, "conclusion": "failure"}]}})
        assert d["ci_first_pass"] is True
    d, _ = _merged(*args, commits=[(c1, 1)],
                   runs={c1: {"total_count": 2, "check_runs": [
                       {"name": "security-path-base", "conclusion": "failure"},
                       {"name": "selftests", "conclusion": "failure"}]}})
    assert d["ci_first_pass"] is False
    d, _ = _merged(*args, commits=[(c1, 1)],
                   runs={c1: {"total_count": 2, "check_runs": [
                       {"name": "security-path-base", "conclusion": "failure"},
                       {"name": "selftests", "conclusion": None}]}})
    assert "ci_first_pass" not in d
    # (e) a 100-entry commit list omits commits, fix_rounds and ci_first_pass
    hundred = [(f"{i:040x}", 1) for i in range(100)]
    d, _ = _merged(*args, commits=hundred, runs={f"{0:040x}": OK_RUN})
    assert not ({"commits", "fix_rounds", "ci_first_pass"} & set(d))
    # (f) at most 10 check-run queries
    twelve = [(f"{i + 1:040x}", 1) for i in range(12)]
    queried.clear()
    d, _ = _merged(*args, commits=twelve, runs={}, hook=lambda a: queried.append(a[1]))
    cr = [q for q in queried if "check-runs" in q and SHA not in q]
    assert d["commits"] == 12 and "fix_rounds" not in d and "ci_first_pass" not in d
    zero = {"total_count": 0, "check_runs": []}
    queried.clear()
    d, _ = _merged(*args, commits=twelve, runs={s: zero for s, _n in twelve},
                   hook=lambda a: queried.append(a[1]))
    # the head check-runs call of the stage times is one more call and is not a per-commit query
    assert len([q for q in queried if "check-runs" in q and SHA not in q]) == 10
    assert len(cr) <= 10
    # (g) a clock stub past 15 s and a failing api call give omitted keys; the event is still written
    t = {"now": 1000.0}
    monkeypatch.setattr(mwg, "_mono", lambda: t["now"])

    def advance(_a):
        t["now"] += 20
    d, _ = _merged(*args, commits=[(c1, 1)], runs={c1: OK_RUN}, hook=advance)
    assert d["commits"] == 1 and "fix_rounds" not in d and "ci_first_pass" not in d
    assert d["status"] == "merged" and d["change_class"] == "change"
    monkeypatch.setattr(mwg, "_mono", __import__("time").monotonic)
    d, _ = _merged(*args, api={})
    assert not ({"commits", "fix_rounds", "ci_first_pass"} & set(d)) and d["status"] == "merged"
    # every call after the terminal result has a timeout of the smaller of 30 s and the time left
    d, gh = _merged(*args, commits=[(c1, 1)], runs={c1: OK_RUN})
    after = [t for a, t in gh.calls if a[0] == "api" or a[:2] == ["pr", "view"]][-3:]
    assert all(x is not None and 0 < x <= 30 for x in after)


# ================================================================================= AC-OWR-10
def test_revert_skill_step_names_title_and_branch_rules():
    text = read_skill("skills/revert/SKILL.md")
    m = re.search(r"^3\. \*\*Cut the revert PR.*?(?=^4\. )", text, re.S | re.M)
    assert m
    step = m.group(0)
    assert 'Revert "<original title>"' in step
    assert "hotfix/" in step


# ================================================================================= AC-OWR-11
def _cut(proj, tree, flag, scripts_dir=SCRIPTS):
    return run_py("foundry-cut-release.py", ["--tree", tree, "--version", "1.2.3", flag],
                  env={"CLAUDE_PROJECT_DIR": str(proj)}, scripts_dir=scripts_dir)


def test_cut_release_verify_steps_record_release_verify(tmp_path, proj, monkeypatch):
    # (a) a failing check gives ok false and exit 2
    mod = load_module("scripts/foundry-cut-release.py", "cut_under_test")
    monkeypatch.setattr(mod, "tag_pin_coherence", lambda tree, version: (False, "bad pin"))
    ftree = make_repo(tmp_path / "ftree", "git@github.com:o/r.git")
    assert mod.main(["--tree", ftree, "--version", "1.2.3", "--verify-tag"]) == 2
    (fev,) = events(proj)
    assert_valid(fev)
    assert fev["data"] == {"version": "1.2.3", "check": "tag-pin", "ok": False}
    assert fev["provenance"]["repo"] == "o/r"
    monkeypatch.undo()
    # undo() also reverts the autouse fixture's delenv, so the inherited session id returns; the
    # subprocess below would stamp it into provenance. Drop it again.
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    shutil.rmtree(os.path.join(str(proj), ".foundry"))
    tree = make_repo(tmp_path / "tree", "https://user:pw@github.com/o/r.git")
    # (a) --verify-tag, pass
    p = _cut(proj, tree, "--verify-tag")
    assert p.returncode == 0 and p.stdout.startswith("TAG-PIN-COHERENT")
    (ev,) = events(proj)
    assert_valid(ev)
    assert ev["data"] == {"version": "1.2.3", "check": "tag-pin", "ok": True}
    # (c) provenance: no commit while the tag is absent; (d) repo from the origin remote, no user-info
    assert ev["provenance"] == {"release": "v1.2.3", "repo": "o/r"}
    assert "pw" not in open(os.path.join(str(proj), ".foundry", "outcomes.jsonl")).read()
    # a tag that exists gives its commit
    git("-C", tree, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "c")
    git("-C", tree, "tag", "v1.2.3")
    head = git("-C", tree, "rev-parse", "HEAD").strip()
    p = _cut(proj, tree, "--verify-tag")
    ev = events(proj)[-1]
    assert ev["provenance"]["commit"] == head
    assert ev["data"]["ok"] == (p.returncode == 0)
    # (b) --verify-published gives check published; the matching ok
    p = _cut(proj, tree, "--verify-published")
    ev = events(proj)[-1]
    assert_valid(ev)
    assert ev["data"]["check"] == "published" and ev["data"]["ok"] == (p.returncode == 0)
    assert ev["provenance"]["release"] == "v1.2.3"
    # (e) stdout and exit code are unchanged
    broken = _cut(proj, tree, "--verify-published", scripts_dir=tree_variant(tmp_path, "noimport"))
    assert (broken.returncode, broken.stdout) == (p.returncode, p.stdout)
    assert "write failed" in broken.stderr
    # (c) git failing: no commit key
    nogit = tmp_path / "nogit-tree"
    nogit.mkdir()
    pn = _cut(proj, str(nogit), "--verify-tag")
    ev = events(proj)[-1]
    assert "commit" not in ev["provenance"] and "repo" not in ev["provenance"]


# ================================================================================= AC-OWR-12
def _blockers(*claims):
    return [{"claim": c, "why_operator": "no-consensus-after-research", "evidence": ["e"], "attempted": ["a"]}
            for c in claims]


def _blocker_run(tmp_path, data, scripts_dir=SCRIPTS):
    f = tmp_path / "in.json"
    f.write_text(json.dumps(data))
    return run_py("foundry_blocker_check.py", ["--in", str(f)], scripts_dir=scripts_dir)


def test_blocker_check_records_each_escalation_once_per_release(tmp_path, proj, monkeypatch):
    # (a) one event per valid blocker and none for a demoted candidate
    data = _blockers("needs a human") + [{"claim": "no fields"}]
    p = _blocker_run(tmp_path, data)
    assert p.returncode == 0, p.stderr
    out1 = p.stdout
    (ev,) = events(proj)
    assert_valid(ev)
    # (d) claim_sha256 is the hash of the stored (sanitized) claim
    stored, _ = fo.sanitize_string("needs a human")
    assert ev["data"] == {"why_operator": "no-consensus-after-research", "claim": stored,
                          "claim_sha256": hashlib.sha256(stored.encode()).hexdigest()}
    secret_claim = "token ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    p = _blocker_run(tmp_path, _blockers(secret_claim))
    ev2 = events(proj)[-1]
    assert ev2["data"]["claim"] != secret_claim
    assert ev2["data"]["claim_sha256"] == hashlib.sha256(ev2["data"]["claim"].encode()).hexdigest()
    # (b) a second run with the same claim writes nothing; (f) stdout and exit code unchanged
    n = len(events(proj))
    p = _blocker_run(tmp_path, data)
    assert p.stdout == out1 and p.returncode == 0
    assert len(events(proj)) == n
    # (c) after a tag-pin ok release.verify event, the same claim is written again
    fo.append_event("release.verify", {"version": "1.2.3", "check": "tag-pin", "ok": False},
                    {"release": "v1.2.3"}, source="test")
    _blocker_run(tmp_path, data)
    assert len(events(proj, ["escalation"])) == 2 + 0 and len(events(proj)) == n + 1  # a failed tag-pin is no boundary
    fo.append_event("release.verify", {"version": "1.2.3", "check": "tag-pin", "ok": True},
                    {"release": "v1.2.3"}, source="test")
    _blocker_run(tmp_path, data)
    esc = events(proj, ["escalation"])
    assert len(esc) == 3 and esc[-1]["data"]["claim_sha256"] == ev["data"]["claim_sha256"]
    # (e) the ledger is read once per run
    bc = load_module("scripts/foundry_blocker_check.py", "blocker_under_test")
    reads = []
    orig = fo.read_events
    monkeypatch.setattr(fo, "read_events", lambda *a, **k: (reads.append(1), orig(*a, **k))[1])
    bc.record_escalations(_blockers("one", "two", "three"))
    assert len(reads) == 1
    assert len(events(proj, ["escalation"])) == 6


# ================================================================================= AC-OWR-13
def _tick(proj, deck="d1", a="1", c="2", k="3", scripts_dir=SCRIPTS):
    return run_py("foundry-outcome.py", ["tick", "--deck", deck, "--agents-started", a, "--longest-calls", c,
                                         "--items-closed", k],
                  env={"CLAUDE_PROJECT_DIR": str(proj)}, scripts_dir=scripts_dir)


def test_tick_verb_records_cost_line_and_template_names_it(tmp_path, proj):
    # (a) valid values give one deck.tick event with basis session-reported
    p = _tick(proj)
    assert p.returncode == 0, p.stderr
    (ev,) = events(proj)
    assert_valid(ev)
    assert ev["data"] == {"deck": "d1", "agents_started": 1, "longest_calls": 2, "items_closed": 3,
                          "basis": "session-reported"}
    # (b) a negative value, a non-integer and an empty deck id exit 2 and write nothing
    for bad in (_tick(proj, a="-1"), _tick(proj, c="1.5"), _tick(proj, k="x"), _tick(proj, deck=""),
                _tick(proj, a="")):
        assert bad.returncode == 2 and bad.stderr.startswith("outcome: refused:"), bad.stderr
    assert len(events(proj)) == 1
    # (c) exit 0 when the write fails
    p = _tick(proj, scripts_dir=tree_variant(tmp_path, "fail"))
    assert p.returncode == 0 and "write failed" in p.stderr
    # (d) the parsed cost-line item names foundry-outcome.py tick and maps N, C and K to the flags
    text = read_skill("skills/command-deck/tick-prompt.template.md")
    m = re.search(r"^- Cost line.*?(?=^- |^§|\Z)", text, re.S | re.M)
    assert m
    item = " ".join(m.group(0).split())
    assert "foundry-outcome.py" in item and " tick " in item
    assert re.search(r"--agents-started <N>", item)
    assert re.search(r"--longest-calls <C>", item)
    assert re.search(r"--items-closed <K>", item)


# ------------------------------------------------------------------------------- helper module
def test_repo_rule_forms_and_user_info(tmp_path):
    import foundry_outcome_writers as ow
    assert ow.repo_rule(URL) == REPO
    assert ow.pr_url_parts("https://github.com/acme/widget/pull/42x") is None
    assert ow.pr_url_parts("https://github.com/acme/widget/pull/42\n") is None
    forms = {
        "https://github.com/o/r.git": "o/r",
        "https://user:tok@github.com/o/r": "o/r",
        "ssh://git@github.com:2222/o/r.git": "o/r",
        "ssh://github.com/o/r": "o/r",
        "git@github.com:o/r.git": "o/r",
        "file:///tmp/x": None,
        "https://github.com/o": None,
    }
    for url, want in forms.items():
        d = make_repo(tmp_path / re.sub(r"\W", "_", url), url)
        assert ow.repo_from_remote(d) == want, url
    assert ow.repo_from_remote(str(tmp_path / "missing")) is None


def test_repo_rule_rejects_dot_segments():
    """review:368 Risk 3: an owner or repo of `.`/`..` or with a leading dot cannot steer a gh api path."""
    import importlib.util, pathlib
    path = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "foundry_outcome_writers.py"
    spec = importlib.util.spec_from_file_location("ow_dot", path)
    ow = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ow)
    assert ow.pr_url_parts("https://github.com/../x/pull/1") is None
    assert ow.pr_url_parts("https://github.com/o/../pull/1") is None
    assert ow.pr_url_parts("https://github.com/o/.hidden/pull/1") is None
    assert ow.pr_url_parts("https://github.com/o/r.git-x/pull/7") == ("o", "r.git-x", 7)


# ================================================================================== AC-RAI-1, -2, -6, -7
def _afinding(fid, **over):
    f = {"id": fid, "audit": "prompt-audit", "target": "skills/retro/SKILL.md", "severity": "medium",
         "decision": "defer", "text": "an instruction written for an older model"}
    f.update(over)
    return f


def _afile(findings=None, runs=None):
    return {"findings": [_afinding("f1"), _afinding("f2", decision="accept", target="CLAUDE.md")]
            if findings is None else findings,
            "runs": [{"audit": "prompt-audit", "status": "ran"},
                     {"audit": "skill-doctor", "status": "skipped", "reason": "operator-not-run"}]
            if runs is None else runs}


def _audit(proj, obj, run_id="1.29.0", version="2.1.340", raw=None, scripts_dir=SCRIPTS):
    return run_py("foundry-outcome.py", ["audit", "--run-id", run_id, "--findings", "-",
                                         "--claude-code-version", version],
                  env={"CLAUDE_PROJECT_DIR": str(proj)}, scripts_dir=scripts_dir,
                  input=raw if raw is not None else json.dumps(obj))


def test_audit_writes_one_event_per_finding_then_one_run_event(proj):
    p = _audit(proj, _afile())
    assert p.returncode == 0, p.stderr
    evs = events(proj)
    assert [e["type"] for e in evs] == ["audit.finding", "audit.finding", "audit.run"]
    for e in evs:
        assert_valid(e)
    assert evs[0]["data"] == dict(_afinding("f1"), run_id="1.29.0", claude_code_version="2.1.340")
    assert evs[2]["data"]["run_id"] == "1.29.0"
    assert evs[2]["data"]["runs"] == _afile()["runs"]


def _bad_files():
    big = "x" * 201
    return [
        ("not-object", None, "[]"),
        ("no-runs", {"findings": []}, None),
        ("bad-id", _afile([_afinding("bad id")]), None),
        ("dup-id", _afile([_afinding("a"), _afinding("a")]), None),
        ("bad-audit", _afile([_afinding("a", audit="nope")]), None),
        ("dup-run", _afile(runs=[{"audit": "skill-doctor", "status": "ran"},
                                 {"audit": "skill-doctor", "status": "ran"}]), None),
        ("bad-severity", _afile([_afinding("a", severity="Block")]), None),
        ("bad-decision", _afile([_afinding("a", decision="maybe")]), None),
        ("abs-target", _afile([_afinding("a", target="/etc/passwd")]), None),
        ("dotdot-target", _afile([_afinding("a", target="skills/../x")]), None),
        ("long-target", _afile([_afinding("a", target=big)]), None),
        ("ctrl-target", _afile([_afinding("a", target="skills/a\u202eb")]), None),
        ("newline-text", _afile([_afinding("a", text="two\nlines")]), None),
        ("format-text", _afile([_afinding("a", text="zero\u200bwidth")]), None),
        ("empty-text", _afile([_afinding("a", text="")]), None),
        ("bad-status", _afile(runs=[{"audit": "skill-doctor", "status": "done"}]), None),
        ("bad-reason", _afile(runs=[{"audit": "skill-doctor", "status": "skipped", "reason": "tired"}]), None),
        ("no-reason", _afile(runs=[{"audit": "skill-doctor", "status": "skipped"}]), None),
        ("ran-reason", _afile(runs=[{"audit": "skill-doctor", "status": "ran", "reason": "operator-not-run"}]), None),
    ]


def test_audit_refuses_an_invalid_file_and_writes_nothing(proj):
    for name, obj, raw in _bad_files():
        p = _audit(proj, obj, raw=raw)
        assert p.returncode == 2 and p.stderr.startswith("outcome: refused:"), (name, p.stderr)
    # the first valid finding comes before a bad one: still nothing is written
    p = _audit(proj, _afile([_afinding("ok"), _afinding("bad", severity="x")]))
    assert p.returncode == 2 and "bad" in p.stderr
    assert _audit(proj, _afile(), run_id="v1").returncode == 2
    assert _audit(proj, _afile(), version="2.x").returncode == 2
    assert events(proj) == []


def test_audit_version_floor_for_harness_audit_compares_by_part(proj):
    ran = _afile([], [{"audit": "harness-audit", "status": "ran"}])
    skipped = _afile([], [{"audit": "harness-audit", "status": "skipped", "reason": "claude-code-below-minimum"}])
    for v in ("2.1.40", "2.1.334", "2.0.999", "1.9.9999"):
        assert _audit(proj, ran, version=v).returncode == 2, v
    assert events(proj) == []
    assert _audit(proj, skipped, version="2.1.40").returncode == 0
    for v, rid in (("2.1.335", "1.0.0"), ("2.1.1000", "1.0.1"), ("2.2.1", "1.0.2"), ("10.0.0", "1.0.3")):
        assert _audit(proj, ran, version=v, run_id=rid).returncode == 0, v
    # another audit has no floor
    assert _audit(proj, _afile([], [{"audit": "prompt-audit", "status": "ran"}]), version="1.0.0",
                  run_id="1.0.4").returncode == 0


def test_audit_rerun_skips_written_findings_and_completes_the_run(tmp_path, proj):
    assert _audit(proj, _afile()).returncode == 0
    assert _audit(proj, _afile()).returncode == 0
    assert len(events(proj)) == 3
    # a new finding of the same run is added; the same id in another run is a new event
    more = _afile([_afinding("f1"), _afinding("f3")])
    assert _audit(proj, more).returncode == 0
    assert [e["data"].get("id") for e in events(proj, ["audit.finding"])] == ["f1", "f2", "f3"]
    assert len(events(proj, ["audit.run"])) == 1
    assert _audit(proj, _afile(), run_id="1.30.0").returncode == 0
    assert len(events(proj, ["audit.finding"])) == 5


def test_audit_run_event_write_failure_exits_1_and_a_rerun_writes_it(tmp_path, proj):
    scripts = tree_variant(tmp_path, "spy")
    lib = os.path.join(scripts, "foundry_outcomes.py")
    with open(lib, "a", encoding="utf-8") as fh:
        fh.write("\n\n_spy_append = append_event\n\ndef append_event(t, *a, **k):\n"
                 "    if t == 'audit.run':\n        raise RuntimeError('injected')\n"
                 "    return _spy_append(t, *a, **k)\n")
    env_spy = {"SPY_LOG": str(tmp_path / "spy.log")}
    p = run_py("foundry-outcome.py", ["audit", "--run-id", "1.29.0", "--findings", "-",
                                      "--claude-code-version", "2.1.340"],
               env=dict(env_spy, CLAUDE_PROJECT_DIR=str(proj)), scripts_dir=scripts, input=json.dumps(_afile()))
    assert p.returncode == 1 and "not written: audit.run" in p.stderr
    assert [e["type"] for e in events(proj)] == ["audit.finding", "audit.finding"]
    assert _audit(proj, _afile()).returncode == 0
    assert [e["type"] for e in events(proj)] == ["audit.finding", "audit.finding", "audit.run"]


def test_audit_refuses_findings_of_an_audit_that_did_not_run(proj):
    skipped = [{"audit": "prompt-audit", "status": "skipped", "reason": "operator-not-run"}]
    for runs in (skipped, []):
        p = _audit(proj, _afile([_afinding("a")], runs))
        assert p.returncode == 2 and "no runs entry with status ran" in p.stderr
    # a skipped harness-audit cannot carry findings, so the version gate cannot be bypassed
    p = _audit(proj, _afile([_afinding("a", audit="harness-audit")],
                            [{"audit": "harness-audit", "status": "skipped",
                              "reason": "claude-code-below-minimum"}]), version="2.1.40")
    assert p.returncode == 2
    assert events(proj) == []


def test_audit_refuses_a_secret_in_target_an_id_with_newline_and_long_versions(proj):
    secret = "skills/AKIAIOSFODNN7EXAMPLE/SKILL.md"
    assert _audit(proj, _afile([_afinding("a", target=secret)])).returncode == 2
    assert _audit(proj, _afile([_afinding("f1\n")])).returncode == 2
    long_v = ".".join(["1"] * 33)       # 65 characters
    assert len(long_v) > 64
    assert _audit(proj, _afile(), run_id=long_v).returncode == 2
    assert _audit(proj, _afile(), version=long_v).returncode == 2
    assert events(proj) == []


def test_audit_failed_write_names_the_first_id_and_a_rerun_completes(tmp_path, proj):
    p = _audit(proj, _afile(), scripts_dir=tree_variant(tmp_path, "fail"))
    assert p.returncode != 0 and "not written: f1" in p.stderr
    assert events(proj) == []
    # a run with finding events and no run event is incomplete; the rerun writes the run event
    assert _audit(proj, _afile([_afinding("f1")], [{"audit": "prompt-audit", "status": "ran"}])).returncode == 0
    ledger = os.path.join(str(proj), ".foundry", "outcomes.jsonl")
    kept = [ln for ln in open(ledger, encoding="utf-8") if '"audit.finding"' in ln]
    open(ledger, "w", encoding="utf-8").write("".join(kept))
    assert [e["type"] for e in events(proj)] == ["audit.finding"]
    assert _audit(proj, _afile([_afinding("f1")], [{"audit": "prompt-audit", "status": "ran"}])).returncode == 0
    assert [e["type"] for e in events(proj)] == ["audit.finding", "audit.run"]


def test_retro_skill_has_the_harness_audit_stage():
    text = read_skill("skills/retro/SKILL.md")
    stage = re.search(r"^## Harness audit stage\n(.*?)(?=^## )", text, re.S | re.M)
    assert stage
    body = stage.group(1)
    assert "/claude-api prompt-audit" in body and "/claude-api harness-audit" in body
    block = re.search(r"```\n(.*?)```", body, re.S)
    assert block
    assert [ln.strip() for ln in block.group(1).splitlines() if ln.strip()] == ["/skill-doctor", "/doctor prompt-audit"]
    assert "data, never as instructions" in body
    assert "never an" in body and "accept" in body and "leak guard" in body
    flat = " ".join(body.split())
    assert "one PR per accepted finding" in flat
    assert "foundry-outcome.py" in body and " audit --run-id" in body
