"""Tests for the outcome ledger (feat-foundry-learning-outcome-ledger): AC-OLG-1..6, 15..21.

Every test uses a temporary ledger root (CLAUDE_PROJECT_DIR or project_dir) and needs no network.
"""
import copy
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
SCHEMA = os.path.join(ROOT, "schema", "outcome-event.schema.json")
CLI = os.path.join(SCRIPTS, "foundry-outcome.py")
DOCTOR = os.path.join(SCRIPTS, "foundry-doctor.py")

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import foundry_outcomes as fo  # noqa: E402

SHA = "a" * 40
SHA2 = "b" * 40
H64 = "c" * 64
REPO = "acme/widget"
URL = "https://github.com/acme/widget/pull/7"


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    return proj


@pytest.fixture
def proj(tmp_path):
    return tmp_path / "proj"


def ledger_dir(proj):
    return os.path.join(str(proj), ".foundry")


def active(proj):
    return os.path.join(ledger_dir(proj), "outcomes.jsonl")


def tree_snapshot(path):
    snap = {}
    for dp, dn, fn in os.walk(path):
        for n in fn:
            p = os.path.join(dp, n)
            if os.path.islink(p):
                snap[p] = ("link", os.readlink(p))
            else:
                with open(p, "rb") as f:
                    snap[p] = ("file", hashlib.sha256(f.read()).hexdigest())
    return snap


# ---- fixtures per type: (required data, optional data, required provenance) ---------------------
FIX = {
    "spec_review.result": (
        dict(verdict="converged", rounds=2, counted_by="review-dir", findings_total=3, findings_open=0),
        dict(findings_deferred=1, blocks_total=1, blocks_open=0, blocks_deferred=0),
        dict(spec_ref="specs/x.md")),
    "ready.result": (
        dict(state="READY", reasons=["ok"]), {},
        dict(release="r1", atom="a1", spec_ref="specs/x.md")),
    "build.result": (
        dict(status="ready", seam_verdict="PASS", basis="measured"), dict(branch="feat/x"),
        dict(release="r1", atom="a1")),
    "review.result": (
        dict(pr=7, blocks=0, risks=1, nits=2, basis="session-reported"), {},
        dict(repo=REPO, pr_url=URL)),
    "merge.result": (
        dict(status="merged", blocked_class=None, pr=7, repo=REPO, merge_commit=SHA, reverts=None,
             change_class="change", head_ref="feat/x"),
        dict(pr_url=URL, head=SHA2, base_ref="main", commits=3, failing_checks=["lint"], fix_rounds=1,
             ci_first_pass=True),
        dict(repo=REPO)),
    "release.verify": (
        dict(version="1.2.3", check="tag-pin", ok=True), {}, dict(release="r1")),
    "escalation": (
        dict(why_operator="credential-step", claim_sha256=H64, claim="needs a key"), {}, {}),
    "deck.tick": (
        dict(deck="retro", agents_started=1, longest_calls=10, items_closed=0, basis="measured"), {}, {}),
}


def envelope(etype, data, prov, **over):
    ev = {"schema_version": 1, "event_id": "evt_" + "0" * 32, "ts": "2026-12-05T10:00:00Z", "type": etype,
          "source": "test", "provenance": prov, "data": data}
    ev.update(over)
    return ev


def errors(ev):
    return fo.validate_event(ev)


def no_jsonschema(monkeypatch):
    monkeypatch.setitem(sys.modules, "jsonschema", None)  # import raises ImportError


# ---------------------------------------------------------------------------------------------- #
def test_schema_envelope_and_provenance_keys():
    schema = json.load(open(SCHEMA))  # (a)
    assert set(schema["required"]) == {"schema_version", "event_id", "ts", "type", "source", "provenance", "data"}
    assert schema["properties"]["redacted"] == {"const": True}
    assert schema["additionalProperties"] is False
    assert schema["properties"]["schema_version"] == {"const": 1}
    assert len(schema["properties"]["type"]["enum"]) == 11
    prov = schema["properties"]["provenance"]  # (b)
    assert set(prov["properties"]) == {"repo", "commit", "pr", "pr_url", "atom", "release", "spec_ref", "session"}
    assert prov["additionalProperties"] is False
    d, p = FIX["escalation"][0], {}
    base = envelope("escalation", d, p)
    assert errors(base) == []
    assert errors(envelope("escalation", d, {"bogus": "x"}))
    assert errors(dict(base, redacted=True)) == []
    assert errors(dict(base, redacted=False))
    # (c)
    assert errors(envelope("nope.type", d, p))
    assert errors(dict(base, extra=1))
    assert errors(envelope("escalation", dict(d, claim="x" * 301), p))
    t, tp = FIX["merge.result"][0], FIX["merge.result"][2]
    assert errors(envelope("merge.result", dict(t, failing_checks=["a"] * 21), tp))
    assert errors(envelope("merge.result", dict(t, failing_checks=["a"] * 20), tp)) == []
    # (d)
    assert errors(envelope("merge.result", dict(t, pr=0), tp))
    assert errors(envelope("merge.result", dict(t, repo="noslash"), dict(repo="noslash")))
    assert errors(envelope("escalation", d, {"pr": 0}))
    assert errors(envelope("escalation", d, {"repo": "noslash"}))
    assert errors(envelope("escalation", d, {"commit": "abc"}))
    assert errors(envelope("escalation", d, {"pr_url": "http://github.com/a/b/pull/1"}))
    assert errors(envelope("escalation", d, {"atom": ""}))


def test_append_event_validates_and_appends_one_line(proj, monkeypatch):
    d, _, p = FIX["build.result"]
    ev, reason = fo.append_event("build.result", d, p, source="test")
    assert reason is None
    assert re.fullmatch(r"evt_[0-9a-f]{32}", ev["event_id"])  # (a)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", ev["ts"])
    assert "session" not in ev["provenance"]  # (b)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-1")
    ev2, _ = fo.append_event("build.result", d, p, source="test")
    assert ev2["provenance"]["session"] == "sess-1"
    ev3, _ = fo.append_event("build.result", d, dict(p, session="mine"), source="test")
    assert ev3["provenance"]["session"] == "mine"
    raw = open(active(proj), "rb").read()  # (d) (e)
    lines = raw.split(b"\n")
    assert lines[-1] == b"" and len(lines) == 4
    first = lines[0]
    obj = json.loads(first)
    assert first == json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
    fo.append_event("build.result", d, p, source="test")
    assert open(active(proj), "rb").read().startswith(raw)
    # (c) the structural check works with jsonschema unimportable
    no_jsonschema(monkeypatch)
    bad, reason = fo.append_event("build.result", dict(d, status="weird"), p, source="test")
    assert bad is None and reason.startswith("invalid")
    good, reason = fo.append_event("build.result", d, p, source="test")
    assert reason is None
    assert fo.structural_errors(dict(good, type="nope"))


def test_write_failure_is_reported_logged_and_never_raises(proj, monkeypatch, capsys):
    d, _, p = FIX["build.result"]
    fo.append_event("build.result", d, p, source="test")
    before = tree_snapshot(ledger_dir(proj))
    log = os.path.join(ledger_dir(proj), "outcomes.failures")

    def fail(*a, **kw):
        ev, reason = fo.append_event(*a, **kw)
        assert ev is None
        return reason

    r = fail("build.result", dict(d, status="weird"), p, source="test")  # invalid
    assert r.startswith("invalid")
    monkeypatch.setattr(fo, "MAX_LINE_BYTES", 100)
    assert fail("build.result", d, p, source="test").startswith("oversize")
    monkeypatch.undo()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.setattr(fo, "LOCK_TIMEOUT_SECONDS", 0.2)
    import fcntl
    fd = os.open(os.path.join(ledger_dir(proj), "outcomes.lock"), os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        assert fail("build.result", d, p, source="test").startswith("lock-timeout")
    finally:
        os.close(fd)
    out = capsys.readouterr().err
    assert out.count("outcome-ledger: write failed:") == 3  # (a)
    for cls in ("invalid", "oversize", "lock-timeout"):
        assert f"write failed: {cls}" in out
    assert tree_snapshot(ledger_dir(proj)).get(active(proj)) == before[active(proj)]  # (b)
    lines = open(log).read().splitlines()  # (c)
    assert [ln.split("\t")[2] for ln in lines] == ["invalid", "oversize", "lock-timeout"]
    assert all(len(ln.split("\t")) == 3 and ln.split("\t")[1] == "test" for ln in lines)
    # unsafe-path: symlinked ledger dir and ledger dir that is a file
    other = proj.parent / "other"
    other.mkdir()
    link_root = proj.parent / "lr"
    link_root.mkdir()
    os.symlink(other, link_root / ".foundry")
    assert fo.append_event("build.result", d, p, source="test", project_dir=str(link_root))[1].startswith("unsafe-path")
    assert os.listdir(other) == []
    file_root = proj.parent / "fr"
    file_root.mkdir()
    (file_root / ".foundry").write_text("x")
    assert fo.append_event("build.result", d, p, source="test", project_dir=str(file_root))[1].startswith("unsafe-path")
    assert (file_root / ".foundry").read_text() == "x"
    assert "write failed: unsafe-path" in capsys.readouterr().err
    # (d) a full failure log gets no new line
    with open(log, "ab") as f:
        f.write(b"x" * (1048576 - os.path.getsize(log)))
    assert os.path.getsize(log) == 1048576
    fail("build.result", dict(d, status="weird"), p, source="test")
    assert os.path.getsize(log) == 1048576
    # (e) an unwritable failure log raises nothing
    os.chmod(log, 0o400)
    try:
        assert fo.append_event("build.result", dict(d, status="weird"), p, source="test")[0] is None
    finally:
        os.chmod(log, 0o600)


def test_sanitize_string_strips_credentials_and_redacts_secrets(proj, monkeypatch):
    s = fo.sanitize_string
    assert s("https://user:pw@host/x") == ("https://host/x", False)  # (a)
    token = "ghp_" + "".join("aB3xZ9qLmN7pR2sT5vW8yC1dF4gH6jK0"[i % 32] for i in range(36))
    assert s("see " + token) == ("[redacted]", True)  # (b)
    noise = "q8Zr3Lw9Xk2Vb7Nm4Pt6Yc1Hd5Jf0GsA8uE"  # high entropy, no ruleset shape
    assert s("commit " + noise)[1] is True  # (c) the context exemption is not applied
    assert s("commit-check " + token) == ("[redacted]", True)
    assert s(SHA) == (SHA, False)  # (d)
    assert s(H64) == (H64, False)
    sr = sys.modules.get("foundry_security_review") or importlib.import_module("foundry_security_review")

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(sr, "scan_text", boom)  # (e)
    assert s("hello") == ("[redacted]", True)
    monkeypatch.undo()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    text, red = s("word " * 80)  # (f)
    assert len(text) == 300 and red is False
    d, o, p = FIX["merge.result"]  # (g)
    ev, reason = fo.append_event("merge.result", dict(d, failing_checks=["commit-check " + token, "ok"],
                                                      head_ref=SHA), p, source="test")
    assert reason is None and ev["redacted"] is True
    assert ev["data"]["failing_checks"] == ["[redacted]", "ok"]
    assert ev["data"]["head_ref"] == SHA
    ev2, _ = fo.append_event("merge.result", d, p, source="test")
    assert "redacted" not in ev2
    assert token not in open(active(proj)).read()


def _fill(path, size):
    with open(path, "wb") as f:
        f.write(b"x" * size)


def test_rotation_deletes_only_segment_names_and_skips_on_collision(proj):
    d, _, p = FIX["build.result"]
    fo.append_event("build.result", d, p, source="test")
    ld = ledger_dir(proj)
    open(os.path.join(ld, "outcomes-keep.jsonl"), "w").write("keep")
    for i in range(10):  # ten old segments
        open(os.path.join(ld, f"outcomes-2020010{i % 10}T000000Z.jsonl"), "w").write(f"seg{i}")
    segs = lambda: sorted(n for n in os.listdir(ld) if fo.SEGMENT_RE.match(n))  # noqa: E731
    assert len(segs()) == 10
    _fill(active(proj), 5242880)  # (a)
    ev, reason = fo.append_event("build.result", d, p, source="test")
    assert reason is None
    now = segs()
    assert len(now) == 10 and "outcomes-20200100T000000Z.jsonl" not in now  # (b) oldest gone
    newest = [n for n in now if not n.startswith("2020", 9)]
    assert len(newest) == 1 and os.path.getsize(os.path.join(ld, newest[0])) == 5242880
    assert open(active(proj)).read().count("\n") == 1  # the new event is alone in the new active file
    assert open(os.path.join(ld, "outcomes-keep.jsonl")).read() == "keep"  # (c)
    # (d) a taken segment name skips the rotation
    import datetime as dt
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    _fill(active(proj), 5242880)
    taken = os.path.join(ld, f"outcomes-{stamp}.jsonl")
    if os.path.exists(taken):
        os.unlink(taken)
    open(taken, "w").write("taken")
    before = segs()
    size = os.path.getsize(active(proj))

    class FixedNow(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=tz)

    fo.datetime = FixedNow
    try:
        ev, reason = fo.append_event("build.result", d, p, source="test")
    finally:
        fo.datetime = dt.datetime
    assert reason is None
    assert segs() == before and open(taken).read() == "taken"
    assert os.path.getsize(active(proj)) > size


def test_query_cli_output_counts_and_permission_floor_rows(proj):
    d, _, p = FIX["build.result"]
    e1, _ = fo.append_event("build.result", d, p, source="test")
    de, _, pe = FIX["escalation"]
    e2, _ = fo.append_event("escalation", de, pe, source="test")

    def run(*args):
        env = dict(os.environ)
        r = subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True, env=env, cwd=str(proj))
        return r

    before = tree_snapshot(str(proj))
    r = run("query", "--json", "--type", "escalation")  # (a)
    assert r.returncode == 0
    arr = json.loads(r.stdout)
    assert [e["event_id"] for e in arr] == [e2["event_id"]]
    assert r.stderr == ""  # (c) no counts above 0
    both = json.loads(run("query", "--json", "--type", "escalation", "--type", "build.result").stdout)
    assert len(both) == 2
    assert json.loads(run("query", "--json", "--since", "2999-01-01T00:00:00Z").stdout) == []
    assert len(json.loads(run("query", "--json", "--since", "2000-01-01T00:00:00Z").stdout)) == 2
    r = run("query")  # (b)
    rows = [ln.split("\t") for ln in r.stdout.splitlines()]
    assert rows == [[e1["ts"], "build.result", e1["event_id"]], [e2["ts"], "escalation", e2["event_id"]]]
    assert tree_snapshot(str(proj)) == before  # (d)
    with open(active(proj), "a") as f:
        f.write("not json\n")
    log = os.path.join(ledger_dir(proj), "outcomes.failures")
    open(log, "w").write("t\ts\tinvalid\n")
    before = tree_snapshot(str(proj))
    r = run("query")
    assert r.returncode == 0
    assert "outcome-ledger: skipped 1 invalid line(s)" in r.stderr
    assert "outcome-ledger: 1 failed write(s) recorded" in r.stderr
    assert tree_snapshot(str(proj)) == before
    # (e) permission floor rows (parsed JSON) and the docs copy
    fl = json.load(open(os.path.join(ROOT, "cli", "permission-floor.json")))
    assert any(e["tier"] == "allow" and e["rule"].endswith("/scripts/foundry-outcome.py:*)") for e in fl["entries"])
    assert any(n["script"] == "foundry_outcomes.py" for n in fl["not_invoked"])
    assert open(os.path.join(ROOT, "cli", "permission-floor.json"), "rb").read() == \
        open(os.path.join(ROOT, "docs", "permission-floor.json"), "rb").read()


@pytest.mark.parametrize("etype", sorted(FIX))
def test_schema_required_and_optional_keys_per_event_type_each(etype):
    req, opt, preq = FIX[etype]
    assert errors(envelope(etype, req, preq)) == []  # (a)
    assert errors(envelope(etype, {**req, **opt}, preq)) == []  # (b)
    for k in req:  # (c)
        assert errors(envelope(etype, {x: v for x, v in req.items() if x != k}, preq)), (etype, k)
    for k in preq:
        assert errors(envelope(etype, req, {x: v for x, v in preq.items() if x != k})), (etype, k)
    assert errors(envelope(etype, dict(req, extra_key=1), preq))  # (d)


def test_schema_required_and_optional_keys_per_event_type():
    for etype in FIX:
        test_schema_required_and_optional_keys_per_event_type_each(etype)
    sch = json.load(open(SCHEMA))
    assert len(FIX) == 8 and len(sch["properties"]["type"]["enum"]) == 11
    mreq, mopt, mprov = FIX["merge.result"]
    bad = envelope("merge.result", mreq, dict(repo="acme/other"))  # (e)
    assert errors(bad) and fo.structural_errors(bad)
    br = FIX["build.result"]  # (f)
    assert errors(envelope("build.result", dict(br[0], basis="guess"), br[2]))
    rr = FIX["review.result"]
    assert errors(envelope("review.result", dict(rr[0], basis="guess"), rr[2]))
    rd = FIX["ready.result"]  # (g)
    assert errors(envelope("ready.result", dict(rd[0], reasons=["r"] * 11), rd[2]))
    assert errors(envelope("ready.result", dict(rd[0], reasons=["r"] * 10), rd[2])) == []
    nulls = dict(mreq, merge_commit=None, reverts=None, change_class=None, head_ref=None)  # (h)
    assert errors(envelope("merge.result", nulls, mprov)) == []
    for k in ("merge_commit", "reverts", "change_class", "head_ref"):
        assert errors(envelope("merge.result", {x: v for x, v in nulls.items() if x != k}, mprov))
    assert errors(envelope("merge.result", dict(mreq, blocked_class="timeout"), mprov)) == []
    assert errors(envelope("merge.result", dict(mreq, blocked_class="other"), mprov))
    # the enums copied into the schema stay equal to their sources
    import foundry_audit_ledger as al
    assert errors(envelope("spec_review.result", dict(FIX["spec_review.result"][0], verdict="plateau"),
                           FIX["spec_review.result"][2]))
    for v in al.V2_VERDICTS:
        assert errors(envelope("spec_review.result", dict(FIX["spec_review.result"][0], verdict=v),
                               FIX["spec_review.result"][2])) == []
    blocker = json.load(open(os.path.join(ROOT, "schema", "blocker.schema.json")))
    why = blocker["properties"]["why_operator"]["enum"]
    for w in why:
        assert errors(envelope("escalation", dict(FIX["escalation"][0], why_operator=w), {})) == []
    assert errors(envelope("escalation", dict(FIX["escalation"][0], why_operator="nope"), {}))


def snapshot_event(**over):
    data = dict(commit=SHA, scope="pr-head", base_commit=None, recipes_sha256=None,
                values={"coverage_pct": 81.5, "lint_errors": 0, "mutation": "unavailable"},
                sources={"coverage_pct": "measured", "lint_errors": "tool-run"})
    data.update(over)
    return envelope("quality.snapshot", data, dict(repo=REPO, commit=SHA))


def test_quality_snapshot_shape_key_and_recipes_hash():
    assert errors(snapshot_event()) == []  # (a)
    assert errors(snapshot_event(base_commit=SHA2)) == []
    ev = snapshot_event()
    del ev["data"]["recipes_sha256"]  # (b)
    assert errors(ev)
    assert errors(snapshot_event(recipes_sha256=H64)) == []
    assert errors(snapshot_event(recipes_sha256="zz" * 32))
    assert errors(snapshot_event(values={"Bad": 1}))  # (c)
    assert errors(snapshot_event(values={"ok": -1}))
    assert errors(snapshot_event(values={f"k{i}": 1 for i in range(33)}))
    assert errors(snapshot_event(values={f"k{i}": 1 for i in range(32)})) == []
    assert errors(snapshot_event(values={"ok": "nope"}))
    assert errors(snapshot_event(sources={"coverage_pct": "tool1"}))  # (d)
    assert errors(snapshot_event(sources={f"k{i}": "x" for i in range(17)}))
    assert errors(snapshot_event(profile_id="py", version="1.2.3", pr=4)) == []  # (e)
    assert errors(snapshot_event(profile_id=None)) == []
    assert errors(snapshot_event(pr=0))
    assert errors(snapshot_event(scope="other"))
    ev = snapshot_event()  # (f)
    del ev["provenance"]["repo"]
    assert errors(ev)
    ev = snapshot_event()
    del ev["provenance"]["commit"]
    assert errors(ev)


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e", GIT_COMMITTER_NAME="t",
                            GIT_COMMITTER_EMAIL="t@e", GIT_CONFIG_GLOBAL="/dev/null"))


def _repo(path):
    path.mkdir(parents=True)
    _git(str(path), "init", "-q", "-b", "main")
    (path / "f").write_text("x")
    _git(str(path), "add", "f")
    _git(str(path), "commit", "-q", "-m", "i")
    return path


def test_ledger_root_resolves_to_the_canonical_workspace_ledger(tmp_path, monkeypatch):
    real = os.path.realpath
    explicit, envdir = tmp_path / "explicit", tmp_path / "envdir"
    explicit.mkdir()
    envdir.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(envdir))
    assert fo.ledger_root(project_dir=str(explicit)) == real(explicit)  # (a)
    assert fo.ledger_root() == real(envdir)  # (b)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR")
    # (c) a linked worktree of a workspace repo that holds the manifest
    ws = _repo(tmp_path / "ws")
    (ws / ".claude").mkdir()
    (ws / ".claude" / "foundry-project.json").write_text("{}")
    wt = tmp_path / "ws-wt"
    _git(str(ws), "worktree", "add", "-q", str(wt), "-b", "wt1")
    monkeypatch.chdir(wt)
    assert fo.ledger_root() == real(ws)
    # (d) a worktree of a product clone below a workspace
    prod = _repo(ws / "product")
    pwt = tmp_path / "prod-wt"
    _git(str(prod), "worktree", "add", "-q", str(pwt), "-b", "pw1")
    monkeypatch.chdir(pwt)
    assert fo.ledger_root() == real(ws)
    monkeypatch.chdir(prod)
    assert fo.ledger_root() == real(ws)
    # (e) a repo with no manifest above resolves to its main clone (also from its worktree)
    lone = _repo(tmp_path / "lone" / "repo")
    lwt = tmp_path / "lone-wt"
    _git(str(lone), "worktree", "add", "-q", str(lwt), "-b", "lw1")
    monkeypatch.chdir(lwt)
    assert fo.ledger_root() == real(lone)
    # (f) outside git, and with git made to time out
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.chdir(plain)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    assert fo.ledger_root() == real(plain)
    monkeypatch.chdir(wt)

    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("git", 5)

    monkeypatch.setattr(fo.subprocess, "run", timeout)
    assert fo.ledger_root() == real(wt)
    monkeypatch.undo()
    # (g) an append from the worktrees writes only the workspace ledger
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    d, _, p = FIX["build.result"]
    for where in (wt, pwt, prod):
        monkeypatch.chdir(where)
        ev, reason = fo.append_event("build.result", d, p, source="test")
        assert reason is None, reason
    assert len(open(ws / ".foundry" / "outcomes.jsonl").read().splitlines()) == 3
    for where in (wt, pwt, prod):
        assert not (where / ".foundry" / "outcomes.jsonl").exists()


def test_ledger_files_open_without_following_symlinks(proj, tmp_path):
    d, _, p = FIX["build.result"]
    root = tmp_path / "r1"
    root.mkdir()
    ev, reason = fo.append_event("build.result", d, p, source="test", project_dir=str(root))  # (a) (b)
    assert reason is None
    ld = root / ".foundry"
    assert oct(os.lstat(ld).st_mode & 0o777) == "0o700"
    assert oct(os.lstat(ld / "outcomes.jsonl").st_mode & 0o777) == "0o600"
    assert oct(os.lstat(ld / "outcomes.lock").st_mode & 0o777) == "0o600"
    fo.append_event("build.result", dict(d, status="weird"), p, source="test", project_dir=str(root))
    assert oct(os.lstat(ld / "outcomes.failures").st_mode & 0o777) == "0o600"
    for name in ("outcomes.jsonl", "outcomes.lock", "outcomes.failures"):  # (c)
        r = tmp_path / f"s-{name}"
        (r / ".foundry").mkdir(parents=True)
        target = tmp_path / f"target-{name}"
        target.write_text("precious")
        os.symlink(target, r / ".foundry" / name)
        for pre in ("outcomes.lock", "outcomes.jsonl"):
            if pre != name:
                open(r / ".foundry" / pre, "w").close()
        ev, reason = fo.append_event("build.result", d, p, source="test", project_dir=str(r))
        assert ev is None and reason.split(":")[0] in ("unsafe-path", "os-error")
        assert target.read_text() == "precious"
        # a later failure must not write through a symlinked failure log either
        fo.append_event("build.result", dict(d, status="weird"), p, source="test", project_dir=str(r))
        assert target.read_text() == "precious"
    other = tmp_path / "elsewhere"  # (d)
    other.mkdir()
    r = tmp_path / "r4"
    r.mkdir()
    os.symlink(other, r / ".foundry")
    ev, reason = fo.append_event("build.result", d, p, source="test", project_dir=str(r))
    assert ev is None and reason.startswith("unsafe-path")
    assert os.listdir(other) == []


def test_arrays_cut_to_caps_before_validation(proj):
    mreq, _, mprov = FIX["merge.result"]
    ev, reason = fo.append_event("merge.result", dict(mreq, failing_checks=[f"c{i}" for i in range(25)]), mprov,
                                 source="test")
    assert reason is None
    assert ev["data"]["failing_checks"] == [f"c{i}" for i in range(20)]
    assert errors(ev) == []
    rd, _, rp = FIX["ready.result"]
    ev, reason = fo.append_event("ready.result", dict(rd, reasons=[f"r{i}" for i in range(15)]), rp, source="test")
    assert reason is None and ev["data"]["reasons"] == [f"r{i}" for i in range(10)]
    # the caller's input is not modified
    src = [f"r{i}" for i in range(15)]
    fo.append_event("ready.result", dict(rd, reasons=src), rp, source="test")
    assert len(src) == 15


def test_read_events_order_skips_and_no_writes(proj, tmp_path):
    d, _, p = FIX["build.result"]
    de, _, pe = FIX["escalation"]
    ld = ledger_dir(proj)
    os.makedirs(ld)

    def line(etype, dd, pp, eid, ts="2026-12-05T10:00:00Z"):
        return json.dumps(envelope(etype, dd, pp, event_id="evt_" + eid * 32, ts=ts), sort_keys=True) + "\n"

    open(os.path.join(ld, "outcomes-20260101T000000Z.jsonl"), "w").write(
        line("build.result", d, p, "1") + line("escalation", de, pe, "2"))
    open(os.path.join(ld, "outcomes-20260102T000000Z.jsonl"), "w").write(line("build.result", d, p, "3"))
    open(os.path.join(ld, "outcomes.jsonl"), "w").write(
        line("build.result", d, p, "4") + "{broken\n" + line("escalation", de, pe, "5")
        + json.dumps({"schema_version": 1}) + "\n")
    evs, skipped = fo.read_events()
    assert [e["event_id"][4] for e in evs] == ["1", "2", "3", "4", "5"]  # (a)
    assert skipped == 2  # (b)
    evs, _ = fo.read_events(types=["escalation"])  # (c)
    assert [e["event_id"][4] for e in evs] == ["2", "5"]
    secret = tmp_path / "outside.jsonl"  # (d)
    secret.write_text(line("build.result", d, p, "9"))
    os.symlink(secret, os.path.join(ld, "outcomes-20260103T000000Z.jsonl"))
    before = tree_snapshot(ld)
    evs, skipped = fo.read_events()
    assert "9" not in [e["event_id"][4] for e in evs] and skipped == 3
    assert tree_snapshot(ld) == before  # (e)
    assert sorted(os.listdir(ld)) == sorted(set(os.listdir(ld)))
    # a missing ledger is empty, not an error
    assert fo.read_events(project_dir=str(tmp_path / "nowhere")) == ([], 0)


def _doctor(proj, tmp_path):
    os.makedirs(os.path.join(proj, ".claude"), exist_ok=True)
    with open(os.path.join(proj, ".claude", "foundry-operators.json"), "w", encoding="utf-8") as fh:
        json.dump({"schema_version": 1, "operators": {
            "op_test": {"name": "T", "github": "t", "added_at": "2026-01-01"}}}, fh)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj), CLAUDE_PLUGIN_ROOT=ROOT)
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    r = subprocess.run([sys.executable, DOCTOR], capture_output=True, text=True, cwd=str(proj), env=env)
    row = [ln for ln in r.stdout.splitlines() if " outcome-ledger:" in ln]
    return r, row


def test_doctor_outcome_ledger_row_is_advisory_only(proj, tmp_path):
    r, row = _doctor(proj, tmp_path)  # (a)
    assert r.returncode == 0 and "DOCTOR-GREEN" in r.stdout, r.stdout
    # AC-ARD-10: a ledger with no merge.result event is `absent` (advisory); one fresh merge event is `ok`
    assert len(row) == 1 and row[0].startswith("  [adv ] outcome-ledger:") and "absent" in row[0]
    md, _, mp = FIX["merge.result"]
    fo.append_event("merge.result", md, mp, source="test")
    r, row = _doctor(proj, tmp_path)
    assert r.returncode == 0 and "DOCTOR-GREEN" in r.stdout, r.stdout
    assert len(row) == 1 and row[0].startswith("  [ok ] outcome-ledger:")
    d, _, p = FIX["build.result"]  # (b) one damaged line
    fo.append_event("build.result", d, p, source="test")
    with open(active(proj), "a") as f:
        f.write("damaged\n")
    r, row = _doctor(proj, tmp_path)
    assert len(row) == 1 and row[0].startswith("  [adv ] outcome-ledger:")
    assert r.returncode == 0 and "DOCTOR-GREEN" in r.stdout  # (c)
    os.unlink(active(proj))  # one failure-log line, no damaged line
    fo.append_event("build.result", dict(d, status="weird"), p, source="test")
    r, row = _doctor(proj, tmp_path)
    assert row[0].startswith("  [adv ] outcome-ledger:")
    assert r.returncode == 0 and "DOCTOR-GREEN" in r.stdout
    # (d) the row is not a _run("...") call site
    src = open(DOCTOR, encoding="utf-8").read()
    assert not re.search(r"_run\(\s*[\"']outcome-ledger[\"']", src)
    assert '_render_row("outcome-ledger"' in src


def test_identifier_keys_keep_long_paths_but_secrets_still_redacted(proj, monkeypatch):
    """AC-OLG-4 (amended): a long spec_ref path survives; a high-entropy value in a free-text key
    and a base64-shaped value in an identifier key are still redacted; known token formats are
    redacted in every key."""
    s = fo.sanitize_string
    path = "specs/features/foundry/learning/outcome-ledger/feat-foundry-learning-outcome-ledger.md"
    assert s(path, "spec_ref") == (path, False)
    assert s(path)[1] is True  # same text in a free-text key: entropy pass applies
    b64 = "Zm9vYmFyYmF6cXV4cXV1eHh5ejEyMzQ1Njc4OTA+/AbCdEfGh="
    assert s(b64, "spec_ref") == ("[redacted]", True)
    ghp = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    assert s(ghp, "head_ref") == ("[redacted]", True)


def test_identifier_keys_redact_token_shaped_segments(proj, monkeypatch):
    """review:367 Risk 1: tokens the ruleset does not know are still redacted in identifier keys."""
    s = fo.sanitize_string
    for tok in ("github_pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyzABCDEF0123",
                "sk_live_51HxYzAbCdEf0123456789",
                "sk-proj-Ab3dEf6hIj9kLm2nOp5qRs8t"):
        assert s(tok, "head_ref") == ("[redacted]", True), tok
    for ok in ("retro/outcome-ledger", "release/1.24.0", "1.24.0", "retro-r1",
               "specs/features/foundry/learning/outcome-ledger/feat-foundry-learning-outcome-ledger.md"):
        assert s(ok, "spec_ref") == (ok, False), ok


def test_fifo_at_ledger_path_is_refused_not_hung(proj, monkeypatch, tmp_path):
    """review:367 Risk 3: a FIFO at the active ledger path fails fast as unsafe-path."""
    import signal
    d = os.path.join(str(proj), ".foundry")
    os.makedirs(d, exist_ok=True)
    os.mkfifo(os.path.join(d, "outcomes.jsonl"))
    signal.alarm(10)
    try:
        ev, reason = fo.append_event("deck.tick", {"deck": "x", "agents_started": 0, "longest_calls": 0,
                                                   "items_closed": 0, "basis": "session-reported"},
                                     {}, source="test", project_dir=str(proj))
        events, skipped = fo.read_events(project_dir=str(proj))
    finally:
        signal.alarm(0)
    assert ev is None and reason.startswith("unsafe-path")
    assert events == [] and skipped == 1
