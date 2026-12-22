"""Tests for the retrospective (feat-foundry-learning-retrospective): AC-RTR-1..14.

Every test builds a fixture ledger and a fixture store in a throwaway project dir (the conftest
CLAUDE_PROJECT_DIR), and a throwaway plugin root (CLAUDE_PLUGIN_ROOT). No network and no `gh` call.
The CLI is driven in-process through its `main`; one test runs it as a subprocess.
"""
import contextlib
import fcntl
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

from conftest import REPO_ROOT, load_module

SCRIPTS = os.path.join(REPO_ROOT, "scripts")
CLI_PATH = os.path.join(SCRIPTS, "foundry-retro.py")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import foundry_outcomes as fo  # noqa: E402
import foundry_quality as fq  # noqa: E402
import foundry_retro as fr  # noqa: E402

cli = load_module("scripts/foundry-retro.py", "foundry_retro_cli")

REPO = "acme/foundry"
OTHER = "acme/other"
BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)
TARGET = "skills/dispatch/SKILL.md"


def D(days, hours=0):
    return (BASE + timedelta(days=days, hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def h(n):
    return "%040x" % n


# ------------------------------------------------------------------------------------------ fixtures
@pytest.fixture(autouse=True)
def plug(tmp_path, monkeypatch):
    root = tmp_path / "plugin"
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": "foundry", "repository": f"https://github.com/{REPO}"}))
    for rel in ("skills/dispatch/SKILL.md", "skills/other/SKILL.md", "scripts/foo.py",
                "scripts/foundry_quality.py", "docs/x.md", "skills/spec-review/SKILL.md"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n")
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(root))
    return root


@pytest.fixture
def proj():
    return os.environ["CLAUDE_PROJECT_DIR"]


class W:
    """A fixture-ledger writer. Events get deterministic ids; flush() writes the JSONL file."""

    def __init__(self, proj):
        self.proj = proj
        self.events = []
        self.n = 0

    def add(self, typ, ts, data, prov):
        self.n += 1
        ev = {"schema_version": 1, "event_id": "evt_%032x" % self.n, "ts": ts, "type": typ,
              "source": "test", "provenance": prov, "data": data}
        assert fo.structural_errors(ev) == [], fo.structural_errors(ev)
        self.events.append(ev)
        return ev["event_id"]

    def merge(self, ts, pr, status="merged", repo=REPO, base_ref="dev", head_ref="atom/x", change_class="change",
              reverts=None, ci=None, fix=None, blocked=None, atom=None, head=None, commit=True):
        d = {"blocked_class": blocked, "change_class": change_class, "head_ref": head_ref,
             "merge_commit": h(1000 + pr) if commit and status == "merged" else None, "pr": pr, "repo": repo,
             "reverts": reverts, "status": status, "base_ref": base_ref}
        if ci is not None:
            d["ci_first_pass"] = ci
        if fix is not None:
            d["fix_rounds"] = fix
        d["head"] = head or h(2000 + pr)
        prov = {"repo": repo}
        if atom:
            prov["atom"] = atom
        return self.add("merge.result", ts, d, prov)

    def tag(self, ts, version, ok=True):
        return self.add("release.verify", ts, {"version": version, "check": "tag-pin", "ok": ok},
                        {"release": f"v{version}"})

    def ready(self, ts, atom, state="READY"):
        return self.add("ready.result", ts, {"state": state, "reasons": []},
                        {"atom": atom, "release": "r1", "spec_ref": "specs/x.md"})

    def review(self, ts, pr, blocks, basis="measured", repo=REPO):
        return self.add("review.result", ts, {"pr": pr, "blocks": blocks, "risks": 0, "nits": 0, "basis": basis},
                        {"repo": repo, "pr_url": f"https://github.com/{repo}/pull/{pr}"})

    def spec_review(self, ts, rounds, verdict="converged", counted_by="review-dir"):
        return self.add("spec_review.result", ts, {"verdict": verdict, "rounds": rounds, "counted_by": counted_by,
                                                   "findings_total": 0, "findings_open": 0},
                        {"spec_ref": "specs/x.md"})

    def esc(self, ts):
        return self.add("escalation", ts, {"claim": "c", "claim_sha256": "a" * 64, "why_operator": "operator-approval"},
                        {})

    def tick(self, ts, deck, agents, basis="measured"):
        return self.add("deck.tick", ts, {"deck": deck, "agents_started": agents, "longest_calls": 1,
                                          "items_closed": 1, "basis": basis}, {})

    def snap(self, ts, scope, commit, values, repo=REPO, base=None, release=None, version=None):
        data = {"commit": commit, "scope": scope, "base_commit": base, "recipes_sha256": "b" * 64,
                "sources": {"tests": "ok"}, "values": values}
        prov = {"repo": repo, "commit": commit}
        if release:
            prov["release"] = release
            data["version"] = version
        return self.add("quality.snapshot", ts, data, prov)

    def flush(self):
        os.makedirs(os.path.join(self.proj, ".foundry"), exist_ok=True)
        with open(os.path.join(self.proj, ".foundry", "outcomes.jsonl"), "w", encoding="utf-8") as fh:
            for ev in self.events:
                fh.write(json.dumps(ev, sort_keys=True, separators=(",", ":")) + "\n")


def new_item(**kw):
    it = {"id": "LI-000000000001", "rule": "ci-fail", "target": TARGET, "text": "t", "later_texts": [],
          "source_event_ids": [], "analysis_refs": [], "metric": None, "seen": 1, "helpful": 0, "harmful": 0,
          "status": "open", "unmeasured": False, "trending": False, "created_ts": D(1), "last_seen_ts": D(1),
          "proposal": None, "adopted_release": None, "checked_releases": []}
    it.update(kw)
    return it


def put_store(proj, items):
    os.makedirs(os.path.join(proj, ".foundry"), exist_ok=True)
    obj = {"schema_version": 1, "items": sorted(items, key=lambda i: i["id"])}
    with open(os.path.join(proj, ".foundry", "learning-items.json"), "w", encoding="utf-8") as fh:
        fh.write(fr.dumps(obj))


def get_store(proj):
    with open(os.path.join(proj, ".foundry", "learning-items.json"), encoding="utf-8") as fh:
        return json.load(fh)


def store_bytes(proj):
    p = os.path.join(proj, ".foundry", "learning-items.json")
    return open(p, "rb").read() if os.path.exists(p) else None


def proposal(metric="coverage_line_pct", pr=50, repo=REPO, **kw):
    p = {"repo": repo, "pr": pr, "pr_url": f"https://github.com/{repo}/pull/{pr}", "metric": metric,
         "proposed_ts": D(1), "touches_measurement": False}
    p.update(kw)
    return p


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = cli.main([str(a) for a in argv])
        except SystemExit as e:
            rc = e.code
    return rc, out.getvalue(), err.getvalue()


def tree(root):
    snap = {}
    for dp, _dn, fns in os.walk(root):
        for fn in fns:
            p = os.path.join(dp, fn)
            snap[os.path.relpath(p, root)] = open(p, "rb").read()
    return snap


def series_world(proj, cov, start_day=10, step=10, extra=None):
    """Tagged releases v1.0.0 ... with one release snapshot each. `cov` is the coverage_line_pct per release
    (a number, None for no value). Return (W, [versions])."""
    w = W(proj)
    versions = []
    for i, c in enumerate(cov):
        v = f"1.{i}.0"
        versions.append(v)
        t = D(start_day + step * i)
        vals = {"tests_failed": i % 3, "static_findings": 10 + i, "complex_functions": 5, "size_lines": 1000 + i}
        if c is not None:
            vals["coverage_line_pct"] = c
        w.snap(t, "release", h(100 + i), vals, release=f"v{v}", version=v)
        w.tag(t, v)
    if extra:
        extra(w, versions)
    w.flush()
    return w, versions


# ------------------------------------------------------------------------------------------ AC-RTR-1
def test_triggers_apply_rules_in_order_and_skip_linked_events(proj):
    now = D(200)
    w = W(proj)
    e_rev = w.merge(D(190), 1, change_class="revert", reverts=h(7))
    e_hot = w.merge(D(190, 1), 2, change_class="hotfix")
    e_ci = w.merge(D(191), 3, status="blocked", blocked="failing-check")
    e_ci_again = w.merge(D(192), 3, ci=False)  # second ci-fail event for the same PR key
    e_ci_merged = w.merge(D(192), 4, ci=False)
    e_rb = w.review(D(193), 5, 2)
    e_rb0 = w.review(D(193, 1), 6, 0)
    e_sr = w.spec_review(D(194), 3)
    e_sr_op = w.spec_review(D(194, 1), 1, verdict="needs-operator")
    e_sr_ok = w.spec_review(D(194, 2), 2)
    e_esc = w.esc(D(195))
    e_esc_m = w.merge(D(195, 1), 8, status="escalate")
    e_two = w.merge(D(196), 9, change_class="revert", reverts=h(8), ci=False)  # revert-or-hotfix beats ci-fail
    e_old = w.review(D(108), 10, 3)  # 92 days before now
    e_edge = w.review(D(110), 11, 1)  # exactly 90 days before now: listed
    e_linked = w.review(D(197), 12, 1)
    # an improvement revert: PR 50 is an improvement PR whose merge commit PR 51 reverts
    w.merge(D(150), 50)
    e_impr_rev = w.merge(D(198), 51, change_class="revert", reverts=h(1050))
    # a revert of a revert: PR 60 reverts something; PR 61 reverts PR 60's merge commit
    e_r1 = w.merge(D(180), 60, change_class="revert", reverts=h(9))
    e_rr = w.merge(D(199), 61, change_class="revert", reverts=h(1060))
    w.flush()
    put_store(proj, [new_item(id="LI-aaaaaaaaaaaa", source_event_ids=[e_linked], proposal=proposal(pr=50),
                              status="adopted")])
    got = fr.list_triggers(None, now)
    by = {t["event_id"]: t["rule"] for t in got}
    assert by[e_rev] == "revert-or-hotfix" and by[e_hot] == "revert-or-hotfix"
    assert by[e_ci] == "ci-fail" and by[e_ci_merged] == "ci-fail"
    assert by[e_rb] == "review-block"
    assert by[e_sr] == "spec-review-long" and by[e_sr_op] == "spec-review-long"
    assert by[e_esc] == "escalation" and by[e_esc_m] == "escalation"
    assert by[e_two] == "revert-or-hotfix"  # (d) first rule wins
    assert by[e_edge] == "review-block"
    assert by[e_r1] == "revert-or-hotfix"
    for absent in (e_old, e_linked, e_impr_rev, e_rr, e_ci_again, e_rb0, e_sr_ok):  # (b) (c)
        assert absent not in by
    # (e) exact keys, ledger order
    order = [ev["event_id"] for ev in w.events if ev["event_id"] in by]
    assert [t["event_id"] for t in got] == order
    for t in got:
        assert set(t) == {"event_id", "rule", "ts", "provenance"}
    before = tree(proj)
    rc, out, _err = run("triggers", "--json", "--now", now)
    assert rc == 0 and json.loads(out) == got
    rc, out, _err = run("triggers", "--now", now)  # (f) three tab-separated fields
    lines = out.strip().split("\n")
    assert rc == 0 and len(lines) == len(got)
    assert all(len(line.split("\t")) == 3 for line in lines)
    assert lines[0].split("\t") == [got[0]["event_id"], got[0]["rule"], got[0]["ts"]]
    assert tree(proj) == before  # (g) byte-identical tree
    # the real CLI process agrees
    r = subprocess.run([sys.executable, CLI_PATH, "triggers", "--json", "--now", now], capture_output=True,
                       text=True, env=dict(os.environ))
    assert r.returncode == 0 and json.loads(r.stdout) == got
    assert tree(proj) == before


# ------------------------------------------------------------------------------------------ AC-RTR-2
def test_item_add_creates_merges_votes_and_refuses(proj, plug):
    w = W(proj)
    ids = [w.merge(D(10 + i), 100 + i, status="blocked", blocked="failing-check") for i in range(8)]
    e_none = w.merge(D(30), 200, ci=True)  # matches no rule
    w.flush()
    rc, out, err = run("item", "add", "--event", ids[0], "--target", TARGET, "--text", "first lesson")
    iid = "LI-" + hashlib.sha256(f"ci-fail\0{TARGET}".encode()).hexdigest()[:12]
    assert rc == 0 and out.strip() == iid, err
    item = get_store(proj)["items"][0]
    assert item == new_item(id=iid, text="first lesson", source_event_ids=[ids[0]], created_ts=D(10),
                            last_seen_ts=D(10))
    # (c) a second event: appends, seen, last_seen_ts, keeps text
    assert run("item", "add", "--event", ids[1], "--target", TARGET, "--text", "second")[0] == 0
    item = get_store(proj)["items"][0]
    assert item["source_event_ids"] == ids[:2] and item["seen"] == 2 and item["last_seen_ts"] == D(11)
    assert item["text"] == "first lesson" and item["later_texts"] == ["second"]
    # (d) repeated text is not appended again; a distinct one is; only the last 5 stay
    assert run("item", "add", "--event", ids[2], "--target", TARGET, "--text", "second")[0] == 0
    assert get_store(proj)["items"][0]["later_texts"] == ["second"]
    assert run("item", "add", "--event", ids[3], "--target", TARGET, "--text", "first lesson")[0] == 0
    assert get_store(proj)["items"][0]["later_texts"] == ["second"]
    for i, n in enumerate(range(4, 8)):
        assert run("item", "add", "--event", ids[n], "--target", TARGET, "--text", f"more {i}")[0] == 0
    item = get_store(proj)["items"][0]
    assert item["later_texts"] == ["second", "more 0", "more 1", "more 2", "more 3"]
    assert item["seen"] == 8
    # (e) expired and abandoned items return to open
    for status in ("expired", "abandoned"):
        w2 = W(proj)
        w2.events = list(w.events)
        w2.n = w.n
        new = w2.merge(D(40), 300 + len(status), status="blocked", blocked="failing-check")
        w2.flush()
        put_store(proj, [dict(item, status=status)])
        assert run("item", "add", "--event", new, "--target", TARGET, "--text", "again")[0] == 0
        assert get_store(proj)["items"][0]["status"] == "open"
        w.events, w.n = w2.events, w2.n
    # (f) harmful votes only after the improvement PR merged
    w.merge(D(50), 50)  # the improvement PR merges at day 50
    after = w.merge(D(60), 400, status="blocked", blocked="failing-check")
    before = w.merge(D(45), 401, status="blocked", blocked="failing-check")
    w.flush()
    for status in ("adopted", "effective", "flagged-revert"):
        put_store(proj, [new_item(id=iid, status=status, proposal=proposal(pr=50), source_event_ids=["x"])])
        assert run("item", "add", "--event", before, "--target", TARGET, "--text", "t1")[0] == 0
        assert get_store(proj)["items"][0]["harmful"] == 0
        put_store(proj, [new_item(id=iid, status=status, proposal=proposal(pr=50), source_event_ids=["x"])])
        assert run("item", "add", "--event", after, "--target", TARGET, "--text", "t2")[0] == 0
        assert get_store(proj)["items"][0]["harmful"] == 1
    # (g) each refusal exits 2 with "retro error:" and leaves the store unchanged
    put_store(proj, [])
    base = store_bytes(proj)
    secret = "AKIA" + "IOSFODNN7EXAMPLE"
    cases = [
        ("evt_" + "f" * 32, TARGET, "ok"),            # event not in ledger
        (e_none, TARGET, "ok"),                        # no rule
        (ids[0], "/etc/passwd", "ok"),                 # absolute target
        (ids[0], "skills/../scripts/foo.py", "ok"),    # .. segment
        (ids[0], "tests/test_x.py", "ok"),             # outside the prefix list
        (ids[0], "skills/missing/SKILL.md", "ok"),     # missing file
        (ids[0], TARGET, ""),                          # empty text
        (ids[0], TARGET, "x" * 281),                   # 281 characters
        (ids[0], TARGET, "two\nlines"),                # newline
        (ids[0], TARGET, f"key {secret}"),             # secret-scan finding
    ]
    for ev, tgt, text in cases:
        rc, out, err = run("item", "add", "--event", ev, "--target", tgt, "--text", text)
        assert rc == 2 and err.startswith("retro error:") and out == "", (ev, tgt, text, err)
        assert store_bytes(proj) == base
    # (g) already linked
    put_store(proj, [new_item(id=iid, source_event_ids=[ids[0]])])
    base = store_bytes(proj)
    rc, _out, err = run("item", "add", "--event", ids[0], "--target", TARGET, "--text", "ok")
    assert rc == 2 and err.startswith("retro error:") and store_bytes(proj) == base
    # a target of exactly 280 characters is valid
    put_store(proj, [])
    assert run("item", "add", "--event", ids[0], "--target", TARGET, "--text", "y" * 280)[0] == 0


# ------------------------------------------------------------------------------------------ AC-RTR-3
def _store_world(proj, plug):
    """A world in which each of the four store-writing verbs would succeed. Return a dict of arg lists."""
    def extra(w, versions):
        w.merge(D(5), 1, status="blocked", blocked="failing-check")

    w, versions = series_world(proj, [50, 51, 50, 52, 51, 53], extra=extra)
    e1 = w.events[-1]["event_id"]
    put_store(proj, [new_item(id="LI-bbbbbbbbbbbb", status="proposal-due", seen=3, last_seen_ts=D(55),
                              target="skills/other/SKILL.md"),
                     new_item(id="LI-aaaaaaaaaaaa", target="scripts/foo.py", rule="ci-fail", seen=3, last_seen_ts=D(55))])
    return {"add": ["item", "add", "--event", e1, "--target", TARGET, "--text", "lesson"],
            "propose": ["item", "propose", "LI-bbbbbbbbbbbb", "--pr-url", f"https://github.com/{REPO}/pull/70",
                        "--metric", "coverage_line_pct", "--now", D(60)],
            "curate": ["curate", versions[-1]],
            "analysis": None, "versions": versions}


def _analysis_file(tmp_path, version, sha):
    p = tmp_path / "analysis.json"
    p.write_text(json.dumps({
        "version": version, "report_core_sha256": sha,
        "findings": [{"id": "f1", "metric": "coverage_line_pct", "observation": "Coverage rose."}],
        "recommendations": [{"id": "r1", "finding_ids": ["f1"], "metric": "coverage_line_pct",
                             "target": "skills/other/SKILL.md", "text": "Add a coverage step."}]}))
    return str(p)


def _verb_args(tmp_path, proj, world):
    rc, out, _ = run("release", world["versions"][-1], "--json")
    sha = json.loads(out)["report_core_sha256"]
    world["analysis"] = ["analysis", world["versions"][-1], "--file", _analysis_file(tmp_path, world["versions"][-1], sha)]
    return {k: world[k] for k in ("add", "propose", "curate", "analysis")}


class _FakeTime:
    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        self.t += 1.0
        return self.t

    def sleep(self, _s):
        pass


def test_every_store_writer_uses_the_locked_atomic_protocol(proj, plug, tmp_path, monkeypatch):
    world = _store_world(proj, plug)
    verbs = _verb_args(tmp_path, proj, world)
    store_path = os.path.join(proj, ".foundry", "learning-items.json")
    lock_path = os.path.join(proj, ".foundry", "learning-items.lock")
    pristine = store_bytes(proj)
    # (a) the write is a temporary file in the same directory plus os.replace, under the held lock
    for name, argv in verbs.items():
        put_store(proj, json.loads(pristine)["items"])
        calls = []
        real = os.replace

        def spy(src, dst, _real=real, _calls=calls):
            probe = os.open(lock_path, os.O_RDWR)
            try:
                try:
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    held = False
                    fcntl.flock(probe, fcntl.LOCK_UN)
                except OSError:
                    held = True
            finally:
                os.close(probe)
            _calls.append((str(src), str(dst), held))
            return _real(src, dst)

        monkeypatch.setattr(os, "replace", spy)
        rc, out, err = run(*argv)
        monkeypatch.setattr(os, "replace", real)
        assert rc == 0, (name, err)
        store_calls = [c for c in calls if c[1] == store_path]
        assert len(store_calls) == 1, name
        src, _dst, held = store_calls[0]
        assert os.path.dirname(src) == os.path.dirname(store_path) and src != store_path
        assert held, name
        # (f) compact JSON, sorted keys, items sorted by id
        raw = store_bytes(proj).decode()
        obj = json.loads(raw)
        assert raw == fr.dumps(obj)
        ids = [i["id"] for i in obj["items"]]
        assert ids == sorted(ids)
    # (b) a held lock gives exit 2 "store locked" within the bound (patched clock)
    put_store(proj, json.loads(pristine)["items"])
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        real_time = fr.time
        monkeypatch.setattr(fr, "time", _FakeTime())
        for name, argv in verbs.items():
            rc, out, err = run(*argv)
            assert rc == 2 and err.strip() == "retro error: store locked", (name, err)
            assert store_bytes(proj) == pristine
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
        monkeypatch.setattr(fr, "time", real_time)
    # (c) unreadable stores
    good = json.loads(pristine)
    bad_item = {k: v for k, v in good["items"][0].items() if k != "seen"}
    for label, content in (("not json", b"{nope"), ("version 2", fr.dumps({"schema_version": 2, "items": []}).encode()),
                           ("missing key", fr.dumps({"schema_version": 1, "items": [bad_item]}).encode())):
        with open(store_path, "wb") as fh:
            fh.write(content)
        for name, argv in verbs.items():
            rc, out, err = run(*argv)
            assert rc == 2 and err.strip() == "retro error: store unreadable", (label, name, err)
            assert store_bytes(proj) == content  # (e)
    # (d) a symlinked store and a symlinked lock are refused
    os.unlink(store_path)
    real_store = os.path.join(proj, "elsewhere.json")
    with open(real_store, "wb") as fh:
        fh.write(pristine)
    os.symlink(real_store, store_path)
    for name, argv in verbs.items():
        rc, out, err = run(*argv)
        assert rc == 2 and err.startswith("retro error:"), (name, err)
        assert open(real_store, "rb").read() == pristine
    os.unlink(store_path)
    put_store(proj, good["items"])
    os.unlink(lock_path)
    os.symlink(os.path.join(proj, "lock-target"), lock_path)
    for name, argv in verbs.items():
        rc, out, err = run(*argv)
        assert rc == 2 and err.startswith("retro error:"), (name, err)
        assert store_bytes(proj) == pristine  # (e)
    os.unlink(lock_path)
    # (e) refusals before the store is opened also leave it identical
    rc, _o, err = run("item", "add", "--event", "evt_" + "0" * 32, "--target", TARGET, "--text", "t")
    assert rc == 2 and store_bytes(proj) == pristine
    rc, _o, err = run("curate", "9.9.9")
    assert rc == 2 and store_bytes(proj) == pristine


# ------------------------------------------------------------------------------------------ AC-RTR-4
WIN = (D(31), D(59))


def _delivery_world(proj):
    w = W(proj)
    T = lambda day, hr=0: D(day, hr)  # noqa: E731
    # PRs 1..5 merged by atoms with READY times; ci_first_pass and fix_rounds as stated
    w.ready(T(30), "a1")
    w.ready(T(30, 12), "a2")
    w.ready(T(28), "a3", "DRAFT")
    w.ready(T(29), "a3")
    w.ready(T(30, 1), "a4", "DRAFT")
    w.ready(T(33), "a5")
    w.ready(T(34, 12), "a8")
    w.merge(T(32), 1, ci=True, fix=0, atom="a1")      # lead 48 h
    w.merge(T(31, 12), 2, ci=True, fix=1, atom="a2")  # lead 24 h
    w.merge(T(32), 3, ci=True, fix=2, atom="a3")      # lead 72 h
    w.merge(T(33), 4, ci=False, fix=3, atom="a4")     # no READY: excluded from lead time
    w.merge(T(34, 12), 5, ci=True, fix=0, atom="a5", change_class="hotfix")  # lead 36 h
    w.merge(T(35), 6, change_class="revert", reverts=h(5))                   # no ci, no fix
    w.merge(T(35), 7, status="blocked", blocked="failing-check")             # not merged
    w.merge(T(34), 8, status="blocked", blocked="timeout")                   # first attempt
    w.merge(T(35), 8, ci=True, fix=0, atom="a8")                             # last attempt wins; lead 12 h
    w.merge(T(36), 9, change_class="revert", reverts=h(1050), ci=True, fix=0)  # improvement revert
    w.merge(T(37), 10, change_class="revert", reverts=h(1006))               # revert of a revert (PR 6)
    w.merge(T(38), 20, base_ref="main", head_ref="release/1.0", ci=True)     # release merge: excluded
    w.merge(T(38), 21, repo=OTHER, ci=False, fix=9)                          # another repo: excluded
    w.merge(T(5), 50)                                                        # the improvement PR (earlier)
    for r in (1, 2, 3, 2, 4):
        w.spec_review(T(36), r)
    w.spec_review(T(100), 9)  # outside the window
    for b in (0, 1, 0, 2, 0):
        w.review(T(36), 1, b)
    w.review(T(36), 1, 9, repo=OTHER)  # another repo
    for a in (3, 4, 5):
        w.tick(T(36), "d1", a)
    w.tick(T(36), "d2", 100)
    w.flush()
    return w


def test_delivery_metrics_with_window_filters_minimum_sample_and_advisory(proj):
    w = _delivery_world(proj)
    keys = {(REPO, 50)}
    m = fr.delivery_metrics(w.events, WIN, improvement_prs=keys)
    # (a) hand-computed: merged PRs are 1-6, 8, 9, 10 (nine); window PRs that are not release merges: 1-10
    assert m["lead_time_hours"] == {"value": 36.0, "sample": 5, "advisory": False}
    assert m["merge_rate"] == {"value": 0.9, "sample": 10, "advisory": False}
    assert m["ci_first_pass_rate"] == {"value": 0.86, "sample": 7, "advisory": False}  # 6 of 7
    assert m["spec_review_rounds"] == {"value": 2.4, "sample": 5, "advisory": False}
    assert m["fix_rounds_per_pr"] == {"value": 0.86, "sample": 7, "advisory": False}   # 6 over 7
    assert m["review_blocks_per_pr"] == {"value": 0.6, "sample": 5, "advisory": False}
    assert m["rework_rate"] == {"value": 0.22, "sample": 9, "advisory": False}         # PR 5 and 6 of 9
    assert m["cost_per_merged_pr"] == {"value": 12.44, "sample": 9, "advisory": False}
    # (g) decks filters deck.tick
    assert fr.delivery_metrics(w.events, WIN, decks=["d1"], improvement_prs=keys)["cost_per_merged_pr"]["value"] == 1.33
    # (h) without the improvement PR key, PR 9 is a plain revert and counts as rework
    plain = fr.delivery_metrics(w.events, WIN, improvement_prs=set())
    assert plain["rework_rate"]["value"] == round(3 / 9, 2)
    # the improvement PR is read from the store when the argument is absent
    put_store(proj, [new_item(status="adopted", proposal=proposal(pr=50))])
    assert fr.delivery_metrics(w.events, WIN)["rework_rate"]["value"] == 0.22
    # (b)(c) another repo, the release merge and the earlier attempt are excluded (checked above by counts);
    # the window bounds are start-exclusive, end-inclusive
    w2 = W(proj)
    for i in range(5):
        w2.merge(D(10 + i), 100 + i, ci=True, fix=0)
    edge = (D(10), D(14))
    assert fr.delivery_metrics(w2.events, edge, improvement_prs=set())["merge_rate"]["sample"] == 4
    # (d) a sample of 4 gives null with the sample; (e) a zero denominator gives null
    four = fr.delivery_metrics(w2.events, (D(9), D(13)), improvement_prs=set())
    assert four["merge_rate"] == {"value": None, "sample": 4, "advisory": False}
    assert four["ci_first_pass_rate"]["value"] is None and four["ci_first_pass_rate"]["sample"] == 4
    empty = fr.delivery_metrics(w2.events, (D(500), D(501)), improvement_prs=set())
    for name, res in empty.items():
        assert res["value"] is None and res["sample"] == 0 and res["advisory"] is False, name
    # (f) session-reported events set advisory; merge-derived metrics stay false
    w3 = W(proj)
    for i in range(5):
        w3.merge(D(11 + i), 200 + i, ci=True, fix=0)
        w3.spec_review(D(11 + i), 2, counted_by="caller")
        w3.review(D(11 + i), 200 + i, 1, basis="session-reported")
        w3.tick(D(11 + i), "dx", 2, basis="session-reported")
    adv = fr.delivery_metrics(w3.events, (D(10), D(20)), improvement_prs=set())
    assert adv["spec_review_rounds"]["advisory"] is True and adv["spec_review_rounds"]["value"] == 2.0
    assert adv["review_blocks_per_pr"]["advisory"] is True
    assert adv["cost_per_merged_pr"]["advisory"] is True and adv["cost_per_merged_pr"]["value"] == 2.0
    for name in ("lead_time_hours", "merge_rate", "ci_first_pass_rate", "fix_rounds_per_pr", "rework_rate"):
        assert adv[name]["advisory"] is False, name


# ------------------------------------------------------------------------------------------ AC-RTR-5
def test_quality_metrics_from_release_and_pr_snapshots(proj, monkeypatch):
    w = W(proj)
    w.tag(D(10), "1.0.0")
    w.tag(D(40), "1.1.0")
    w.snap(D(10), "release", h(1), {"coverage_line_pct": 70, "duplication_pct": "unavailable"}, release="v1.0.0", version="1.0.0")
    w.snap(D(40), "release", h(2), {"coverage_line_pct": 1, "tests_failed": 9}, release="v1.1.0", version="1.1.0")
    w.snap(D(41), "release", h(3), {"coverage_line_pct": 80.5, "tests_failed": 0, "static_findings": "unavailable",
                                    "complex_functions": 3, "duplication_pct": 12.5, "size_lines": 1000}, release="v1.1.0", version="1.1.0")
    w.snap(D(42), "release", h(4), {"coverage_line_pct": 5}, repo=OTHER, release="v1.1.0", version="1.1.0")
    # six merged PRs in the window of 1.1.0 (day 10 .. 40)
    cov = [10.0, 20.0, 30.0, 40.0, 50.55, None]
    for i in range(6):
        pr = 1 + i
        w.merge(D(20 + i), pr, ci=True, head=h(500 + pr))
    # head snapshots (and base snapshots) by head commit and base_commit
    for i in range(5):
        pr = 1 + i
        w.snap(D(20 + i), "pr-base", h(600 + pr), {"new_code_coverage_pct": 1, "new_static_findings": 1})
        w.snap(D(20 + i), "pr-head", h(500 + pr), {"new_code_coverage_pct": cov[i],
                                                   "new_static_findings": "unavailable" if i == 4 else i},
               base=h(600 + pr))
    # PR 6 has no snapshot; a head snapshot of another repo for PR 6 is ignored
    w.snap(D(26), "pr-head", h(506), {"new_code_coverage_pct": 99, "new_static_findings": 99}, repo=OTHER,
           base=h(606))
    w.flush()
    calls = []

    def stub(project_dir, version, prev_version=None):
        calls.append((project_dir, version, prev_version))
        return {"stub": True}

    monkeypatch.setattr(fq, "release_delta", stub)
    window = (D(10), D(40))
    q = fr.quality_metrics(w.events, window, version="1.1.0", project_dir=proj, improvement_prs=set())
    # (a) last release snapshot of the foundry repo; unavailable and missing give null
    assert q["coverage_line_pct"] == {"value": 80.5, "sample": 1, "advisory": False}
    assert q["tests_failed"]["value"] == 0 and q["size_lines"]["value"] == 1000
    assert q["static_findings"] == {"value": None, "sample": 0, "advisory": False}
    assert q["complex_functions"]["value"] == 3
    # duplication_pct is read from the same snapshot; "unavailable" gives no value
    assert q["duplication_pct"] == {"value": 12.5, "sample": 1, "advisory": False}
    assert fr.DIRECTION["duplication_pct"] == "lower"
    # (c) quality_release_delta is the stub's value for (project_dir, version, prev)
    assert q["quality_release_delta"] == {"stub": True} and calls == [(proj, "1.1.0", "1.0.0")]
    stub_none = lambda *a, **k: None  # noqa: E731
    monkeypatch.setattr(fq, "release_delta", stub_none)
    assert fr.quality_metrics(w.events, window, "1.1.0", proj, set())["quality_release_delta"] is None
    calls.clear()
    monkeypatch.setattr(fq, "release_delta", stub)
    first = fr.quality_metrics(w.events, (None, D(10)), "1.0.0", proj, set())
    assert first["quality_release_delta"] is None and calls == []  # no previous release: no call
    assert first["duplication_pct"] == {"value": None, "sample": 0, "advisory": False}
    # (b) a provisional window: null release values and a null delta
    prov = fr.quality_metrics(w.events, window, None, proj, set())
    assert prov["quality_release_delta"] is None and calls == []
    for name in ("coverage_line_pct", "tests_failed", "static_findings", "complex_functions", "duplication_pct",
                 "size_lines"):
        assert prov[name] == {"value": None, "sample": 0, "advisory": False}
    # (d) per merged PR, sorted by PR key, exact keys, null fields when a snapshot is missing
    pq = q["pr_quality"]
    assert [p["pr"] for p in pq] == [1, 2, 3, 4, 5, 6]
    for p in pq:
        assert set(p) == {"repo", "pr", "head", "new_code_coverage_pct", "new_static_findings", "delta"}
    assert pq[1] == {"repo": REPO, "pr": 2, "head": h(502), "new_code_coverage_pct": 20.0,
                     "new_static_findings": 1,
                     "delta": fq.delta({"new_code_coverage_pct": 20.0, "new_static_findings": 1},
                                       {"new_code_coverage_pct": 1, "new_static_findings": 1})}
    assert pq[1]["delta"]["new_code_coverage_pct"] == 19.0
    assert pq[4]["new_static_findings"] is None and pq[4]["new_code_coverage_pct"] == 50.55  # unavailable -> null
    assert pq[5] == {"repo": REPO, "pr": 6, "head": h(506), "new_code_coverage_pct": None,
                     "new_static_findings": None, "delta": None}
    # a head snapshot without its base snapshot gives a null delta
    # (e) the means are rounded and null below a sample of 5
    assert q["new_code_coverage_pct_mean"] == {"value": 30.11, "sample": 5, "advisory": False}
    assert q["new_static_findings_per_pr"] == {"value": None, "sample": 4, "advisory": False}
    assert set(q) == {"coverage_line_pct", "tests_failed", "static_findings", "complex_functions", "duplication_pct",
                      "size_lines",
                      "quality_release_delta", "pr_quality", "new_code_coverage_pct_mean",
                      "new_static_findings_per_pr"}


# ------------------------------------------------------------------------------------------ AC-RTR-6
def test_xmr_signal_rules_post_run_and_assessment():
    noisy = [10, 12] * 6
    # (a) a flat series gives none
    assert fr.xmr_signal([3] * 8, "higher")["signal"] == "none"
    r = fr.xmr_signal([3] * 8, "higher")
    assert r["centre"] == 3 and r["lower"] == 3 and r["upper"] == 3 and r["assessment"] == "none"
    assert set(r) == {"signal", "assessment", "centre", "lower", "upper"}
    # (b) a step change gives above and below
    base = [10, 11, 10, 11, 10, 11, 10]
    assert fr.xmr_signal(base + [30], "higher")["signal"] == "above"
    assert fr.xmr_signal(base + [-30], "higher")["signal"] == "below"
    # (c) a drift of 8 gives run-above and run-below
    up = fr.xmr_signal(noisy + [12.5] * 8, "higher")
    assert up["signal"] == "run-above" and up["assessment"] == "improving"
    dn = fr.xmr_signal(noisy + [9.5] * 8, "higher")
    assert dn["signal"] == "run-below" and dn["assessment"] == "worsening"
    assert fr.xmr_signal(noisy + [10] + [12.5] * 7, "higher")["signal"] == "none"  # a run of 7 is not a signal
    # (d) fewer than 5 baseline values
    assert fr.xmr_signal([1, 2, 1, 2, 2], "higher")["signal"] == "insufficient-baseline"
    assert fr.xmr_signal([1, 2, 1, 2, 1, 2], "higher")["signal"] != "insufficient-baseline"
    assert fr.xmr_signal([1, None, 2, None, 1, 2, 3], "higher")["signal"] == "insufficient-baseline"
    # (e) the baseline is capped at 20 values
    long = [100] * 5 + [10, 12] * 10 + [11]
    r = fr.xmr_signal(long, "higher")
    assert r["centre"] == 11.0  # the five old values fall out of the baseline
    # (f) baseline_end is honoured
    series = [10, 12, 10, 12, 10, 12, 50, 50, 50, 12]
    assert fr.xmr_signal(series, "higher", baseline_end=5)["centre"] == 11.0
    assert fr.xmr_signal(series, "higher")["centre"] != 11.0
    # (g) a null point gives no-data
    assert fr.xmr_signal(base + [None], "higher")["signal"] == "no-data"
    assert fr.xmr_signal(base + [None], "higher")["assessment"] == "none"
    # (h) post_run counts only the values after baseline_end
    pre = [2, 3, 4, 5, 6, 7]  # a trend inside the baseline; A is index 5
    seven = pre + [5.5] * 7
    eight = pre + [5.5] * 8
    assert fr.xmr_signal(seven, "higher", baseline_end=5)["signal"] == "run-above"  # the trend counts
    assert fr.xmr_signal(seven, "higher", baseline_end=5, post_run=True)["signal"] == "none"
    r8 = fr.xmr_signal(eight, "higher", baseline_end=5, post_run=True)
    assert r8["signal"] == "run-above" and r8["assessment"] == "improving"
    # (i) assessment per direction
    assert fr.xmr_signal(base + [30], "lower")["assessment"] == "worsening"
    assert fr.xmr_signal(base + [-30], "lower")["assessment"] == "improving"
    assert fr.xmr_signal(base + [30], "higher")["assessment"] == "improving"
    assert fr.xmr_signal(base + [-30], "higher")["assessment"] == "worsening"
    assert fr.xmr_signal(base + [30], "none")["assessment"] == "none"
    assert fr.xmr_signal(base + [30], "none")["signal"] == "above"


# ------------------------------------------------------------------------------------------ AC-RTR-7
def _report_world(proj):
    cov = [50, 52, 50, 52, 50, 52, 50, 90]

    def extra(w, versions):
        w.tag(D(41), "1.3.0")                      # a later ok tag-pin event: T(1.3.0) is the last one
        w.tag(D(60), "1.3.0", ok=False)            # a failed one is ignored
        w.merge(D(41), 90, base_ref="main", head_ref="release/1.3", ci=True)  # a release merge in W(1.3.0)
        w.merge(D(35), 72)                         # the improvement PR of LI-0d, merged in W(1.3.0)
        w.review(D(38), 91, 1)                     # an unlinked trigger

    w, versions = series_world(proj, cov, extra=extra)
    items = [
        new_item(id="LI-0a", status="open", text="open one"),
        new_item(id="LI-0b", status="proposal-due", seen=3, text="due one", rule="review-block"),
        new_item(id="LI-0c", status="proposed", proposal=proposal(pr=71, metric="tests_failed")),
        new_item(id="LI-0d", status="adopted", trending=True, proposal=proposal(pr=72), adopted_release="1.2.0",
                 checked_releases=[{"version": "1.3.0", "result": "none"}]),
        new_item(id="LI-0e", status="adopted", trending=False, proposal=proposal(pr=73)),
        new_item(id="LI-0f", status="flagged-revert", proposal=proposal(pr=74),
                 checked_releases=[{"version": "1.3.0", "result": "none"}]),
        new_item(id="LI-0g", status="adopted", unmeasured=True, proposal=proposal(pr=75)),
        new_item(id="LI-0h", status="effective", trending=True, proposal=proposal(pr=76)),
    ]
    put_store(proj, items)
    return w, versions


def test_release_report_shape_order_and_core_hash(proj):
    w, versions = _report_world(proj)
    top = {"version", "provisional", "repo", "window", "metrics", "quality_release_delta", "pr_quality",
           "release_merges", "report_core_sha256", "analysis", "signoff", "open_items", "improvement_prs",
           "flagged_revert", "trending", "unmeasured", "unlinked_triggers",
           "repos", "release_source", "ledger"}   # the last three: adopter-retro-data / release-windows
    before = tree(proj)
    rc, out, err = run("release", "1.3.0", "--json", "--now", D(90))
    assert rc == 0, err
    rep = json.loads(out)
    # (a) exact key sets; (b) sorted keys
    assert set(rep) == top
    assert out.strip() == fr.dumps(rep)
    assert list(rep["metrics"]) == sorted(fr.METRIC_NAMES)
    for name, m in rep["metrics"].items():
        base_keys = {"value", "sample", "advisory", "centre", "lower", "upper", "signal", "assessment"}
        if name in fr.STAGE_METRICS:
            base_keys = base_keys | {"excluded"}
        assert set(m) == base_keys, name
    assert set(rep["window"]) == {"start", "end"}
    # (c) fixed window: T(1.3.0) is the last of the two ok tag-pin events
    assert rep["version"] == "1.3.0" and rep["provisional"] is False and rep["repo"] == REPO
    assert rep["window"] == {"start": D(30), "end": D(41)}
    assert rep["metrics"]["coverage_line_pct"]["value"] == 52 and rep["metrics"]["size_lines"]["assessment"] == "none"
    assert rep["metrics"]["coverage_line_pct"]["signal"] == "insufficient-baseline"
    assert rep["quality_release_delta"] == fq.release_delta(None, "1.3.0", "1.2.0")
    # (g) the release merge is counted apart
    assert rep["release_merges"] == 1
    # lists: order and content
    assert [i["id"] for i in rep["open_items"]] == ["LI-0a", "LI-0b"]
    assert set(rep["open_items"][0]) == {"id", "rule", "target", "text", "seen", "status"}
    assert [(p["item_id"], p["state"]) for p in rep["improvement_prs"]] == [("LI-0c", "open"), ("LI-0d", "merged")]
    assert set(rep["improvement_prs"][0]) == {"item_id", "repo", "pr", "metric", "state", "touches_measurement"}
    assert [f["item_id"] for f in rep["flagged_revert"]] == ["LI-0f"]
    assert set(rep["flagged_revert"][0]) == {"item_id", "metric", "checked_releases"}
    assert [t["item_id"] for t in rep["trending"]] == ["LI-0d"]  # (k) adopted with trending true only
    assert set(rep["trending"][0]) == {"item_id", "metric", "checked_releases"}
    assert rep["unmeasured"] == ["LI-0g"]
    assert rep["unlinked_triggers"] == len(fr.list_triggers(None, D(90)))
    # (f) sign-off: every entry advisory, ascending, derived
    assert [s["version"] for s in rep["signoff"]] == versions
    assert all(s["advisory"] is True and set(s) == {"version", "outcome", "advisory"} for s in rep["signoff"])
    assert [s["outcome"] for s in rep["signoff"]] == ["accepted"] * (len(versions) - 1) + ["pending"]
    # (d) the core hash
    core = {k: rep[k] for k in ("version", "metrics", "quality_release_delta", "pr_quality")}
    assert rep["report_core_sha256"] == hashlib.sha256(fr.dumps(core).encode()).hexdigest()
    # (e) analysis is null, then the stored file
    assert rep["analysis"] is None
    # (j) read-only
    assert tree(proj) == before
    # the hash does not change with --now, items, or a later release (sign-off)
    items = get_store(proj)["items"]
    put_store(proj, items + [new_item(id="LI-0z", text="another")])
    w.tag(D(95), "1.8.0")
    w.snap(D(95), "release", h(300), {"coverage_line_pct": 60}, release="v1.8.0", version="1.8.0")
    w.flush()
    rep2 = json.loads(run("release", "1.3.0", "--json", "--now", D(300))[1])
    assert rep2["report_core_sha256"] == rep["report_core_sha256"]
    assert rep2["signoff"][-2]["outcome"] == "accepted" and rep2["signoff"][-1]["version"] == "1.8.0"
    stored = {"version": "1.3.0", "report_core_sha256": "x", "findings": [], "recommendations": []}
    os.makedirs(os.path.join(proj, ".foundry", "retro", "1.3.0"))
    with open(os.path.join(proj, ".foundry", "retro", "1.3.0", "analysis.json"), "w") as fh:
        json.dump(stored, fh)
    assert json.loads(run("release", "1.3.0", "--json")[1])["analysis"] == stored
    # the provisional window: from T(highest) to --now, with the analysis of the highest tagged release
    prov = json.loads(run("release", "--json", "--now", D(120))[1])
    assert prov["provisional"] is True and prov["version"] is None
    assert prov["window"] == {"start": D(95), "end": D(120)}
    assert prov["analysis"] is None
    assert prov["metrics"]["coverage_line_pct"]["signal"] == "no-data"
    assert prov["quality_release_delta"] is None
    assert [p["item_id"] for p in prov["improvement_prs"]] == ["LI-0c"]
    # (h) text form
    rc, out, _ = run("release", "1.3.0", "--now", D(90))
    lines = out.strip().split("\n")
    assert rc == 0 and [ln.split("\t")[0] for ln in lines] == list(fr.METRIC_NAMES)
    assert all(len(ln.split("\t")) == 4 for ln in lines)
    cov = next(ln for ln in lines if ln.startswith("coverage_line_pct")).split("\t")
    assert cov[1] == "52" or cov[1] == "52.0"
    # (i) an untagged version exits 2
    rc, _out, err = run("release", "9.9.9", "--json")
    assert rc == 2 and err.startswith("retro error:")
    # the fixture ledger file under test/fixtures/retro is a valid ledger that yields a report
    fx = os.path.join(REPO_ROOT, "test", "fixtures", "retro", "ledger.jsonl")
    events = [json.loads(line) for line in open(fx, encoding="utf-8") if line.strip()]
    assert events and all(fo.structural_errors(e) == [] for e in events)


# ------------------------------------------------------------------------------------------ AC-RTR-8
def _valid_analysis(version, sha, **over):
    d = {"version": version, "report_core_sha256": sha,
         "findings": [{"id": "f1", "metric": "coverage_line_pct", "observation": "Coverage rose."},
                      {"id": "f2", "metric": "none", "observation": "No other change."}],
         "recommendations": [{"id": "r1", "finding_ids": ["f1"], "metric": "coverage_line_pct",
                              "target": "skills/other/SKILL.md", "text": "Add a coverage step."}]}
    d.update(over)
    return d


def _sha(version):
    return json.loads(run("release", version, "--json")[1])["report_core_sha256"]


def test_analysis_is_bound_to_the_report_core_and_feeds_items(proj, tmp_path):
    w, versions = series_world(proj, [50, 52, 50, 52, 50, 52])
    put_store(proj, [])
    path = tmp_path / "a.json"

    def go(version, obj_or_text):
        path.write_text(obj_or_text if isinstance(obj_or_text, str) else json.dumps(obj_or_text))
        return run("analysis", version, "--file", str(path))

    iid = "LI-" + hashlib.sha256(b"release-analysis\0skills/other/SKILL.md").hexdigest()[:12]
    # (a) a valid file is written to .foundry/retro/<v>/analysis.json
    obj = _valid_analysis("1.5.0", _sha("1.5.0"))
    rc, out, err = go("1.5.0", obj)
    assert rc == 0, err
    stored = os.path.join(proj, ".foundry", "retro", "1.5.0", "analysis.json")
    assert json.load(open(stored)) == obj
    # (b) the recommendation becomes a release-analysis item
    item = get_store(proj)["items"][0]
    assert item["id"] == iid and item["rule"] == "release-analysis" and item["target"] == "skills/other/SKILL.md"
    assert item["text"] == "Add a coverage step." and item["metric"] == "coverage_line_pct"
    assert item["source_event_ids"] == [] and item["created_ts"] == item["last_seen_ts"] == D(60)
    assert item["analysis_refs"] == [{"version": "1.5.0", "recommendation_id": "r1", "finding_ids": ["f1"]}]
    assert item["seen"] == 1 and item["status"] == "open"
    # the report now shows the analysis
    assert json.loads(run("release", "1.5.0", "--json")[1])["analysis"] == obj
    # (c) a second run for the same version adds no second ref and keeps seen
    assert go("1.5.0", obj)[0] == 0
    item = get_store(proj)["items"][0]
    assert len(item["analysis_refs"]) == 1 and item["seen"] == 1
    # a second version updates the same item: a second ref, seen 2, a new text goes to later_texts
    obj2 = _valid_analysis("1.4.0", _sha("1.4.0"))
    obj2["recommendations"][0]["text"] = "Another wording."
    assert go("1.4.0", obj2)[0] == 0
    item = get_store(proj)["items"][0]
    assert item["seen"] == 2 and len(item["analysis_refs"]) == 2 and item["later_texts"] == ["Another wording."]
    assert item["text"] == "Add a coverage step."
    # (d) each refusal exits 2 and writes nothing
    sha = _sha("1.3.0")
    good = _valid_analysis("1.3.0", sha)

    def mut(fn):
        o = json.loads(json.dumps(good))
        fn(o)
        return o

    secret = "AKIA" + "IOSFODNN7EXAMPLE"
    bad = {
        "wrong sha": mut(lambda o: o.update(report_core_sha256="0" * 64)),
        "extra key": mut(lambda o: o.update(extra="x")),
        "missing key": mut(lambda o: o.pop("findings")),
        "number": mut(lambda o: o["recommendations"][0].update(finding_ids=["f1", 2])),
        "unknown metric": mut(lambda o: o["recommendations"][0].update(metric="nope")),
        "finding unknown metric": mut(lambda o: o["findings"][0].update(metric="nope")),
        "direction none": mut(lambda o: o["recommendations"][0].update(metric="size_lines")),
        "unknown finding id": mut(lambda o: o["recommendations"][0].update(finding_ids=["f9"])),
        "empty finding ids": mut(lambda o: o["recommendations"][0].update(finding_ids=[])),
        "duplicate id": mut(lambda o: o["findings"][1].update(id="f1")),
        "bad id": mut(lambda o: o["findings"][1].update(id="bad id!")),
        "bad target": mut(lambda o: o["recommendations"][0].update(target="skills/nope/SKILL.md")),
        "secret": mut(lambda o: o["findings"][0].update(observation=f"key {secret}")),
        "newline": mut(lambda o: o["recommendations"][0].update(text="a\nb")),
        "too many findings": mut(lambda o: o.update(findings=[{"id": f"f{i}", "metric": "none", "observation": "x"}
                                                              for i in range(11)])),
        "too many recommendations": mut(lambda o: o.update(recommendations=[
            {"id": f"r{i}", "finding_ids": ["f1"], "metric": "tests_failed", "target": "scripts/foo.py", "text": "x"}
            for i in range(6)])),
        "extra finding key": mut(lambda o: o["findings"][0].update(score="x")),
        "wrong version": mut(lambda o: o.update(version="1.2.0")),
        "not an object": ["x"],
    }
    snap_store = store_bytes(proj)
    for label, o in bad.items():
        rc, out, err = go("1.3.0", o)
        assert rc == 2 and err.startswith("retro error:"), (label, err)
        assert store_bytes(proj) == snap_store, label
        assert not os.path.exists(os.path.join(proj, ".foundry", "retro", "1.3.0")), label
    rc, _o, err = go("1.3.0", "{not json")
    assert rc == 2 and err.startswith("retro error:")
    # (e) an untagged version exits 2
    rc, _o, err = go("9.9.9", _valid_analysis("9.9.9", sha))
    assert rc == 2 and err.startswith("retro error:")
    assert store_bytes(proj) == snap_store
    # the good file for 1.3.0 is accepted (the refusals above were about the changes, not the base)
    assert go("1.3.0", good)[0] == 0


# ------------------------------------------------------------------------------------------ AC-RTR-9
def test_curate_transitions_in_order_and_is_idempotent(proj):
    def extra(w, versions):
        w.merge(D(15), 50)             # improvement PR of LI-a1 and LI-b2: in the window of 1.1.0
        w.merge(D(35), 51)             # merges after T(1.2.0)
        w.merge(D(12), 60)             # improvement PR of LI-r1
        w.merge(D(25), 61, change_class="revert", reverts=h(1060))  # its improvement revert

    w, versions = series_world(proj, [50, 50, 50], extra=extra)
    items = [
        new_item(id="LI-e1", seen=3, last_seen_ts=D(-100)),
        new_item(id="LI-e2", status="proposal-due", seen=3, last_seen_ts=D(-100)),
        new_item(id="LI-d1", seen=3, last_seen_ts=D(25)),
        new_item(id="LI-d2", seen=2, last_seen_ts=D(25)),
        new_item(id="LI-a1", status="proposed", proposal=proposal(pr=50)),
        new_item(id="LI-b2", status="proposed", proposal=proposal(pr=50, proposed_ts=D(-100))),
        new_item(id="LI-a2", status="proposed", proposal=proposal(pr=51)),
        new_item(id="LI-b1", status="proposed", proposal=proposal(pr=99, proposed_ts=D(-100))),
        new_item(id="LI-r1", status="adopted", adopted_release="1.0.0", proposal=proposal(pr=60)),
    ]
    put_store(proj, items)
    rc, out, err = run("curate", "1.2.0")
    assert rc == 0, err
    # (d) the printed object lists changed ids per new status, each list sorted
    assert json.loads(out) == {"abandoned": ["LI-b1"], "adopted": ["LI-a1", "LI-b2"], "expired": ["LI-e1", "LI-e2"],
                               "proposal-due": ["LI-d1"], "reverted": ["LI-r1"]}
    assert out.strip() == fr.dumps(json.loads(out))
    st = {i["id"]: i for i in get_store(proj)["items"]}
    # (a) each transition; (b) order: an item that expires is not marked due; adopt wins over abandon
    assert st["LI-e1"]["status"] == "expired" and st["LI-e2"]["status"] == "expired"
    assert st["LI-d1"]["status"] == "proposal-due" and st["LI-d2"]["status"] == "open"
    assert st["LI-a1"]["status"] == "adopted" and st["LI-a1"]["adopted_release"] == "1.1.0"
    assert st["LI-b2"]["status"] == "adopted"
    assert st["LI-a2"]["status"] == "proposed"
    assert st["LI-b1"]["status"] == "abandoned"
    assert st["LI-r1"]["status"] == "reverted" and st["LI-r1"]["checked_releases"] == []
    # (c) the effect check runs last: the item adopted in this run is already checked
    assert st["LI-a1"]["checked_releases"] == [{"version": "1.2.0", "result": "unmeasured"}]
    assert st["LI-a1"]["unmeasured"] is True
    # (e) a second run leaves the store byte-identical
    snap_store = store_bytes(proj)
    rc, out, _ = run("curate", "1.2.0")
    assert rc == 0 and json.loads(out) == {} and store_bytes(proj) == snap_store
    # (f) an untagged version exits 2
    rc, _o, err = run("curate", "9.9.9")
    assert rc == 2 and err.startswith("retro error:") and store_bytes(proj) == snap_store
    # a curate that changes nothing creates no store
    os.unlink(os.path.join(proj, ".foundry", "learning-items.json"))
    assert run("curate", "1.2.0")[0] == 0 and store_bytes(proj) is None


# ------------------------------------------------------------------------------------------ AC-RTR-10
def test_item_propose_accepts_one_measurable_target(proj):
    def extra(w, versions):
        for i, v in enumerate(versions):  # five session-reported spec reviews in each window
            for _ in range(5):
                w.spec_review(D(10 + 10 * i, -1), 2, counted_by="caller")
        w.merge(D(5), 80)

    w, versions = series_world(proj, [50, 51, None, 52, None, 53], extra=extra)
    items = [new_item(id="LI-p1", status="proposal-due", seen=3, target="scripts/foundry_quality.py",
                      rule="review-block"),
             new_item(id="LI-p2", status="proposal-due", seen=3, target="skills/other/SKILL.md"),
             new_item(id="LI-p3", status="open")]
    put_store(proj, items)
    url = f"https://github.com/{REPO}/pull/70"
    # (a) a valid call sets proposal with all six keys and status proposed; proposed_ts equals --now
    rc, out, err = run("item", "propose", "LI-p1", "--pr-url", url, "--metric", "tests_failed", "--now", D(70))
    assert rc == 0 and out.strip() == "LI-p1", err
    st = {i["id"]: i for i in get_store(proj)["items"]}
    assert st["LI-p1"]["status"] == "proposed"
    assert st["LI-p1"]["proposal"] == {"repo": REPO, "pr": 70, "pr_url": url, "metric": "tests_failed",
                                       "proposed_ts": D(70), "touches_measurement": True}
    # (b) touches_measurement is false for an ordinary target
    assert run("item", "propose", "LI-p2", "--pr-url", f"https://github.com/{REPO}/pull/71",
               "--metric", "tests_failed", "--now", D(70))[0] == 0
    st = {i["id"]: i for i in get_store(proj)["items"]}
    assert st["LI-p2"]["proposal"]["touches_measurement"] is False
    # (c) refusals exit 2 and leave the store unchanged
    put_store(proj, items)
    snap_store = store_bytes(proj)
    refusals = [
        ("LI-p3", url, "tests_failed"),                                              # wrong status
        ("LI-p1", f"https://github.com/{REPO}/issues/70", "tests_failed"),           # not a PR URL
        ("LI-p1", f"https://github.com/{OTHER}/pull/70", "tests_failed"),            # another repo
        ("LI-p1", f"https://github.com/{REPO}/pull/80", "tests_failed"),             # already merged
        ("LI-p1", url, "size_lines"),                                                # direction none
        ("LI-p1", url, "nope"),                                                      # unknown metric
        ("LI-p1", url, "coverage_line_pct"),                                         # 4 usable values
        ("LI-p1", url, "spec_review_rounds"),                                        # advisory
        ("LI-zz", url, "tests_failed"),                                              # no such item
    ]
    for iid, u, metric in refusals:
        rc, out, err = run("item", "propose", iid, "--pr-url", u, "--metric", metric, "--now", D(70))
        assert rc == 2 and err.startswith("retro error:") and out == "", (iid, u, metric, err)
        assert store_bytes(proj) == snap_store
    # a --now that is not a timestamp is refused too
    assert run("item", "propose", "LI-p1", "--pr-url", url, "--metric", "tests_failed", "--now", "x")[0] == 2


# ------------------------------------------------------------------------------------------ AC-RTR-11
BASE_COV = [50, 52, 50, 52, 50, 52]  # A is index 5 (version 1.5.0); centre 51, limits 45.68 .. 56.32


def _effect(proj, post, upto=None, metric="coverage_line_pct", base=None, a_idx=5, status="adopted", **item_kw):
    cov = list(base or BASE_COV) + list(post)
    w, versions = series_world(proj, cov)
    put_store(proj, [new_item(id="LI-fx", status=status, proposal=proposal(metric=metric),
                              adopted_release=versions[a_idx], **item_kw)])
    k = len(versions) - 1 if upto is None else upto
    assert run("curate", versions[k])[0] == 0
    return {i["id"]: i for i in get_store(proj)["items"]}["LI-fx"], versions


def test_effect_check_votes_and_flags_after_three_measured_releases(proj, monkeypatch):
    calls = []
    real = fr.xmr_signal

    def spy(values, direction, baseline_end=None, post_run=False):
        calls.append({"baseline_end": baseline_end, "post_run": post_run})
        return real(values, direction, baseline_end=baseline_end, post_run=post_run)

    monkeypatch.setattr(fr, "xmr_signal", spy)
    # (a) a rule-1 point on the improving side: helpful, effective, and later checks stop
    it, vs = _effect(proj, [80, 20])
    assert it["status"] == "effective" and it["helpful"] == 1 and it["harmful"] == 0
    assert it["checked_releases"] == [{"version": "1.6.0", "result": "improving"}]
    # (k) a pre-adoption trend is not credited: post_run is passed, with baseline_end at the index of A
    assert calls and all(c == {"baseline_end": 5, "post_run": True} for c in calls)
    # (b) a post-adoption run of 8 does the same (and (e) entries are ascending)
    it, vs = _effect(proj, [53] * 8)
    assert it["status"] == "effective" and it["helpful"] == 1
    assert [c["version"] for c in it["checked_releases"]] == vs[6:]
    assert [c["result"] for c in it["checked_releases"]] == ["none"] * 7 + ["improving"]
    # 7 values are not a run
    it, _ = _effect(proj, [53] * 7)
    assert it["status"] == "adopted" and it["helpful"] == 0 and it["trending"] is True
    # (c) worsening adds a harmful vote and the item stays adopted
    it, _ = _effect(proj, [20])
    assert it["harmful"] == 1 and it["status"] == "adopted" and it["helpful"] == 0
    assert it["checked_releases"][0]["result"] == "worsening"
    # (d) an advisory value records unmeasured
    def adv(w, versions):
        for i in range(len(versions)):
            for _ in range(5):
                w.spec_review(D(10 + 10 * i, -1), 3 if i == 6 else 2 + (i % 2),
                              counted_by="caller" if i == 6 else "review-dir")

    w, versions = series_world(proj, [50] * 7, extra=adv)
    put_store(proj, [new_item(id="LI-fx", status="adopted", adopted_release="1.5.0",
                              proposal=proposal(metric="spec_review_rounds"))])
    assert run("curate", "1.6.0")[0] == 0
    it = get_store(proj)["items"][0]
    assert it["checked_releases"] == [{"version": "1.6.0", "result": "unmeasured"}]
    assert it["unmeasured"] is True and it["helpful"] == 0 and it["harmful"] == 0 and it["status"] == "adopted"
    # (d) insufficient baseline; (j) three unmeasured results keep adopted
    it, vs = _effect(proj, [60, 61, 62], base=[50, 52, 50, 52], a_idx=3)
    assert [c["result"] for c in it["checked_releases"]] == ["unmeasured"] * 3
    assert it["status"] == "adopted" and it["unmeasured"] is True
    # (d) A outside the series of 20 releases
    cov = [50 + (i % 3) for i in range(22)]
    w, versions = series_world(proj, cov)
    put_store(proj, [new_item(id="LI-fx", status="adopted", adopted_release="1.0.0", proposal=proposal())])
    assert run("curate", versions[-1])[0] == 0
    it = get_store(proj)["items"][0]
    assert it["status"] == "adopted" and it["unmeasured"] is True
    assert it["checked_releases"][-1] == {"version": versions[-1], "result": "unmeasured"}
    # (f) three measured releases, no signal, not all on the improving side: flagged-revert
    it, _ = _effect(proj, [53, 49, 52])
    assert it["status"] == "flagged-revert" and it["trending"] is False and it["helpful"] == 0
    # (g) three measured releases all on the improving side, no signal: trending, no vote, adopted
    it, _ = _effect(proj, [53, 53.5, 52.5])
    assert it["status"] == "adopted" and it["trending"] is True and it["helpful"] == 0
    assert [c["result"] for c in it["checked_releases"]] == ["none"] * 3
    # (h) 8 measured releases and neither a rule-1 point nor a run: flagged-revert, one release at a time
    cov = BASE_COV + [53] * 7 + [51]
    w, versions = series_world(proj, cov)
    put_store(proj, [new_item(id="LI-fx", status="adopted", adopted_release=versions[5], proposal=proposal())])
    for k in range(6, 14):
        assert run("curate", versions[k])[0] == 0
        it = get_store(proj)["items"][0]
        if k < 13:
            assert it["status"] == "adopted", k
            assert it["trending"] is (k >= 8), k
        else:
            assert it["status"] == "flagged-revert" and it["helpful"] == 0
    # (i) trending returns to false when a later value leaves the improving side
    cov = BASE_COV + [53, 53.5, 52.5, 49]
    w, versions = series_world(proj, cov)
    put_store(proj, [new_item(id="LI-fx", status="adopted", adopted_release=versions[5], proposal=proposal())])
    assert run("curate", versions[8])[0] == 0
    assert get_store(proj)["items"][0]["trending"] is True
    assert run("curate", versions[9])[0] == 0
    it = get_store(proj)["items"][0]
    assert it["trending"] is False and it["status"] == "flagged-revert"
    # a repeat curate does not vote twice (the checked releases are skipped)
    it, vs = _effect(proj, [80])
    assert run("curate", vs[-1])[0] == 0
    assert get_store(proj)["items"][0]["helpful"] == 1


# ------------------------------------------------------------------------------------------ AC-RTR-12
def _signoff(build, improvement=()):
    import tempfile
    d = tempfile.mkdtemp()
    w = W(d)
    w.tag(D(10), "1.0.0")
    w.tag(D(40), "1.1.0")
    w.merge(D(5), 3)    # in W(1.0.0); merge commit h(1003)
    w.merge(D(20), 1)   # in W(1.1.0); merge commit h(1001)
    w.merge(D(30), 10, change_class="revert", reverts=h(2))  # a revert inside the window; commit h(1010)
    build(w)
    return fr.signoff_outcome(w.events, "1.1.0", improvement_prs=set(improvement), repo=REPO)


def test_signoff_outcome_by_commit_containment_and_hotfix_window():
    # (a) a revert of a merge commit from W(v) within 14 days gives failed
    assert _signoff(lambda w: w.merge(D(45), 20, change_class="revert", reverts=h(1001))) == "failed"
    assert _signoff(lambda w: w.merge(D(54), 20, change_class="revert", reverts=h(1001))) == "failed"  # day 14
    assert _signoff(lambda w: w.merge(D(55), 20, change_class="revert", reverts=h(1001))) == "pending"  # day 15
    # (b) a revert of an older release's commit does not
    assert _signoff(lambda w: w.merge(D(45), 20, change_class="revert", reverts=h(1003))) == "pending"
    # a revert that was not merged does not
    assert _signoff(lambda w: w.merge(D(45), 20, status="blocked", change_class="revert", reverts=h(1001),
                                      blocked="timeout")) == "pending"
    # (c) an improvement revert and a revert of a revert do not
    assert _signoff(lambda w: w.merge(D(45), 20, change_class="revert", reverts=h(1001)),
                    improvement=[(REPO, 1)]) == "pending"
    assert _signoff(lambda w: w.merge(D(45), 20, change_class="revert", reverts=h(1010))) == "pending"
    # (d) a hotfix within 14 days gives failed, one at day 15 does not
    assert _signoff(lambda w: w.merge(D(45), 21, head_ref="hotfix/x", change_class="hotfix")) == "failed"
    assert _signoff(lambda w: w.merge(D(55), 21, head_ref="hotfix/x", change_class="hotfix")) == "pending"
    # a hotfix after a newer release is tagged belongs to the newer release
    def newer(w):
        w.tag(D(42), "1.2.0")
        w.merge(D(45), 21, head_ref="hotfix/x", change_class="hotfix")
    assert _signoff(newer) == "accepted"
    # (e) another repo's revert or hotfix does not
    assert _signoff(lambda w: w.merge(D(45), 22, repo=OTHER, change_class="revert", reverts=h(1001))) == "pending"
    assert _signoff(lambda w: w.merge(D(45), 22, repo=OTHER, change_class="hotfix")) == "pending"
    # (f) accepted when a higher tagged release exists; (g) pending otherwise
    assert _signoff(lambda w: w.tag(D(60), "1.2.0")) == "accepted"
    assert _signoff(lambda w: None) == "pending"
    # an event before the release time does not count
    assert _signoff(lambda w: w.merge(D(39), 20, change_class="revert", reverts=h(1001))) == "pending"
    with pytest.raises(fr.RetroError):
        fr.signoff_outcome([], "1.1.0", improvement_prs=set(), repo=REPO)


# ------------------------------------------------------------------------------------------ AC-RTR-13
def _sections(text):
    out, cur = {}, None
    for line in text.split("\n"):
        m = re.match(r"^## (.+?)\s*$", line)
        if m:
            cur = m.group(1)
            out[cur] = []
        elif cur is not None:
            out[cur].append(line)
    return {k: "\n".join(v) for k, v in out.items()}


def _read(rel):
    return open(os.path.join(REPO_ROOT, rel), encoding="utf-8").read()


def _steps(body, indent):
    """Split a body into its numbered steps (a line that starts with `<indent><n>. `)."""
    steps, cur = [], None
    for line in body.split("\n"):
        if re.match(r"^" + indent + r"\d+\. ", line):
            cur = [line]
            steps.append(cur)
        elif cur is not None:
            cur.append(line)
    return ["\n".join(s) for s in steps]


def _tick_blocks(text):
    return [b for b in re.split(r"\n\s*\n", text)]


def test_retro_skill_text_and_wiring():
    text = _read("skills/retro/SKILL.md")
    fm = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert fm and re.search(r"^name: retro$", fm.group(1), re.M)
    sec = _sections(text)
    for name in ("Event retro", "Release retro", "Analysis", "What the model writes"):
        assert name in sec, name
    ev, rel, an, wm = (sec[n] for n in ("Event retro", "Release retro", "Analysis", "What the model writes"))
    assert re.search(r'foundry-retro\.py"? triggers', ev) and "item add" in ev
    for word in ("what happened", "contributing cause", "prevention", "no person", "280"):
        assert re.search(word, ev, re.I), word
    for word in ("curate", "item propose", "release"):
        assert word in rel, word
    assert re.search(r"foundry-retro\.py\"? release", rel)
    assert re.search(r"one improvement PR", rel, re.I)
    assert "item id" in rel and "target metric" in rel
    assert re.search(r"merge-when-green|merge on green", rel, re.I) and "merge floor" in rel
    assert re.search(r"no revert PR for a `flagged-revert` item", rel, re.I)
    assert re.search(r'foundry-retro\.py"? analysis', an) and "release <version> --json" in an
    assert "report_core_sha256" in an and re.search(r"reads only that output", an)
    assert re.search(r"only item text, analysis text and PR content, and never a number", wm)
    # (b) no old machinery names, and the no-history wording rule
    assert not re.search(r"foundry-distill|session-learnings|retro-capture", text)
    assert not re.search(r"\b(now|no longer|newly|formerly|previously|retired)\b", text, re.I)
    # (c) the tick template step
    tick = _read("skills/command-deck/tick-prompt.template.md")
    hits = [b for b in _tick_blocks(tick) if re.search(r'foundry-retro\.py"? triggers', b) and "/foundry:retro" in b]
    assert len(hits) == 1
    assert not re.search(r"\b(now|no longer|newly|formerly|previously|retired)\b", hits[0], re.I)
    # (d) the certification tail: review-list < retro release < accept
    tail = _sections(_read("skills/release/SKILL.md"))
    key = next(k for k in tail if k.startswith("Certification tail"))
    steps = _steps(tail[key], "")
    idx = lambda pat: [i for i, s in enumerate(steps) if re.search(pat, s)]  # noqa: E731
    i_list, i_retro, i_accept = idx(r"review-list"), idx(r'foundry-retro\.py"? release'), idx(r"/foundry:release accept")
    assert len(i_list) == 1 and len(i_retro) == 1 and len(i_accept) == 1
    assert i_list[0] < i_retro[0] < i_accept[0]
    assert not re.search(r"\b(now|no longer|newly|formerly|previously|retired)\b", steps[i_retro[0]], re.I)
    # (e) cut-release: after the --verify-tag step the quality capture step precedes the retro step
    cut = _steps(_read("skills/cut-release/SKILL.md"), r"\s+")
    idx = lambda pat: [i for i, s in enumerate(cut) if re.search(pat, s)]  # noqa: E731
    i_verify = idx(r"--verify-tag` ")
    i_cap = idx(r'foundry-quality\.py"? capture --scope release')
    i_ret = [i for i in idx(r'foundry-retro\.py"? curate') if re.search(r'foundry-retro\.py"? release', cut[i])
             and re.search(r'foundry-retro\.py"? analysis', cut[i])]
    assert i_verify and len(i_cap) == 1 and len(i_ret) == 1
    assert i_verify[0] < i_cap[0] < i_ret[0]
    # (f) the VERBS-QUICK-REF row, found by its first cell
    rows = [ln for ln in _read("docs/VERBS-QUICK-REF.md").split("\n") if ln.startswith("| `/foundry:retro` |")]
    assert len(rows) == 1
    cells = [c.strip() for c in rows[0].strip().strip("|").split("|")]
    assert cells[0] == "`/foundry:retro`" and "event retro" in cells[1] and "release retro" in cells[1]
    # (g) the permission floor
    floor = json.load(open(os.path.join(REPO_ROOT, "cli", "permission-floor.json")))
    allow = [e for e in floor["entries"] if e.get("rule", "").endswith("/scripts/foundry-retro.py:*)")]
    assert len(allow) == 1 and allow[0]["tier"] == "allow"
    assert [e for e in floor["not_invoked"] if e.get("script") == "foundry_retro.py"]
    assert open(os.path.join(REPO_ROOT, "cli", "permission-floor.json"), "rb").read() == \
        open(os.path.join(REPO_ROOT, "docs", "permission-floor.json"), "rb").read()


# ------------------------------------------------------------------------------------------ AC-RTR-14
def _strip_texts(store):
    out = json.loads(json.dumps(store))
    for it in out["items"]:
        it["text"] = "T"
        it["later_texts"] = ["T"] * len(it["later_texts"])
    return out


def _strip_report(rep):
    out = json.loads(json.dumps(rep))
    for it in out["open_items"]:
        it["text"] = "T"
    out["analysis"] = "A" if out["analysis"] is not None else None
    return out


def _world_run(proj, tmp_path, monkeypatch, label, texts):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", proj)
    ids = []

    def extra(w, versions):
        for k in range(3):
            ids.append(w.merge(D(55 + k), 300 + k, status="blocked", blocked="failing-check"))
            ids.append(w.review(D(55 + k), 300 + k, 1))

    w, versions = series_world(proj, BASE_COV, extra=extra)
    ci_ids = ids[0::2]
    rcs, reports = [], []

    def step(*argv):
        rc, out, _err = run(*argv)
        rcs.append(rc)
        return out

    rcs_trig = json.loads(step("triggers", "--json", "--now", D(61)))
    for i, ev in enumerate(ci_ids):
        step("item", "add", "--event", ev, "--target", TARGET, "--text", texts["items"][i])
    step("item", "add", "--event", ids[1], "--target", "skills/other/SKILL.md", "--text", texts["items"][3])
    step("curate", "1.5.0")
    iid = "LI-" + hashlib.sha256(f"ci-fail\0{TARGET}".encode()).hexdigest()[:12]
    step("item", "propose", iid, "--pr-url", f"https://github.com/{REPO}/pull/70", "--metric", "coverage_line_pct",
         "--now", D(61))
    rep = json.loads(step("release", "1.5.0", "--json", "--now", D(61)))
    reports.append(rep)
    f = tmp_path / f"analysis-{label}.json"
    f.write_text(json.dumps(_valid_analysis("1.5.0", rep["report_core_sha256"],
                                            findings=[{"id": "f1", "metric": "none", "observation": texts["obs"]}],
                                            recommendations=[{"id": "r1", "finding_ids": ["f1"],
                                                              "metric": "tests_failed",
                                                              "target": "scripts/foo.py", "text": texts["rec"]}])))
    step("analysis", "1.5.0", "--file", str(f))
    step("curate", "1.5.0")
    reports.append(json.loads(step("release", "1.5.0", "--json", "--now", D(61))))
    reports.append(json.loads(step("release", "--json", "--now", D(70))))
    return rcs, rcs_trig, get_store(proj), reports


def test_no_decision_reads_model_written_text(tmp_path, monkeypatch):
    pa, pb = str(tmp_path / "pa"), str(tmp_path / "pb")
    os.makedirs(pa)
    os.makedirs(pb)
    ta = {"items": ["alpha one", "alpha two", "alpha three", "alpha four"], "obs": "first view", "rec": "first advice"}
    tb = {"items": ["Zulu 1 " + "z" * 200, "x", "Different words here", "y" * 280], "obs": "other view",
          "rec": "other advice entirely"}
    ra = _world_run(pa, tmp_path, monkeypatch, "a", ta)
    rb = _world_run(pb, tmp_path, monkeypatch, "b", tb)
    assert ra[0] == rb[0] and set(ra[0]) == {0}                      # (a) equal exit codes
    assert ra[1] == rb[1] and len(ra[1]) >= 4                         # triggers
    assert ra[2] != rb[2]                                             # the texts did differ
    assert _strip_texts(ra[2]) == _strip_texts(rb[2])                 # (b) equal except the text fields
    for x, y in zip(ra[3], rb[3]):                                    # (c) reports equal except text and analysis
        assert _strip_report(x) == _strip_report(y)
    assert any(r["open_items"] for r in ra[3]) and ra[3][1]["analysis"] != rb[3][1]["analysis"]
    # the world did reach every verb: an item is proposed, and the analysis fed an item
    st = {i["id"]: i for i in ra[2]["items"]}
    assert any(i["status"] == "proposed" for i in st.values())
    assert any(i["rule"] == "release-analysis" for i in st.values())
    # the only operations on model text are the valid-text checks: a text is stored verbatim
    assert any(i["text"] == ta["items"][0] for i in st.values())


def test_analysis_refuses_a_symlinked_retro_directory(proj, tmp_path):
    """review:rtr-pr Risk 1: a symlinked .foundry/retro or <version> directory is refused; nothing is
    written outside the project and the store stays byte-identical."""
    w, versions = series_world(proj, [50, 52, 50, 52, 50, 52])
    put_store(proj, [])
    outside = tmp_path / "outside"
    outside.mkdir()
    retro = os.path.join(proj, ".foundry", "retro")
    if os.path.isdir(retro) and not os.path.islink(retro):
        import shutil
        shutil.rmtree(retro)
    os.symlink(str(outside), retro)
    store = os.path.join(proj, ".foundry", "learning-items.json")
    before = open(store, "rb").read() if os.path.exists(store) else None
    path = tmp_path / "a.json"
    path.write_text(json.dumps(_valid_analysis("1.5.0", _sha("1.5.0"))))
    rc, out, err = run("analysis", "1.5.0", "--file", str(path))
    assert rc == 2 and "symlink" in err
    assert list(outside.iterdir()) == []
    if before is not None:
        assert open(store, "rb").read() == before


# ------------------------------------------------------------------ analysis_present (charter retro-release-invocation, AC-RRI-3)
class TestAnalysisPresent:
    def _put(self, root, key, doc):
        p = root / ".foundry" / "retro" / key / "analysis.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(doc if isinstance(doc, str) else json.dumps(doc))
        return p

    def test_present_missing_and_invalid(self, tmp_path):
        good = {"version": "2.0.1", "findings": [], "recommendations": []}
        assert fr.analysis_status(str(tmp_path), "2.0.1") == "missing"
        self._put(tmp_path, "2.0.1", good)
        assert fr.analysis_present(str(tmp_path), "2.0.1") is True
        self._put(tmp_path, "2.0.2", dict(good, version="2.0.1"))           # names another version
        assert fr.analysis_status(str(tmp_path), "2.0.2") == "invalid"
        self._put(tmp_path, "2.0.3", dict(good, version="2.0.3", findings="x"))
        assert fr.analysis_status(str(tmp_path), "2.0.3") == "invalid"
        self._put(tmp_path, "2.0.4", "[1, 2]")
        assert fr.analysis_status(str(tmp_path), "2.0.4") == "invalid"

    def test_a_release_id_key_works_and_a_traversal_key_does_not(self, tmp_path):
        self._put(tmp_path, "rel-a.1", {"version": "rel-a.1", "findings": [], "recommendations": []})
        assert fr.analysis_present(str(tmp_path), "rel-a.1") is True
        assert fr.analysis_present(str(tmp_path), "../rel-a.1") is False
        assert fr.analysis_present(str(tmp_path), "Rel") is False

    def test_a_symlink_anywhere_in_the_path_is_invalid_and_nothing_is_written(self, tmp_path):
        p = self._put(tmp_path, "3.0.0", {"version": "3.0.0", "findings": [], "recommendations": []})
        (tmp_path / ".foundry" / "retro" / "3.0.1").symlink_to(p.parent)
        assert fr.analysis_status(str(tmp_path), "3.0.1") == "invalid"
        link_dir = tmp_path / "other"
        link_dir.mkdir()
        (link_dir / ".foundry").symlink_to(tmp_path / ".foundry")
        assert fr.analysis_status(str(link_dir), "3.0.0") == "invalid"
        assert sorted(os.listdir(tmp_path / ".foundry" / "retro")) == ["3.0.0", "3.0.1"]

    def test_a_directory_or_an_oversized_file_is_not_present(self, tmp_path):
        d = tmp_path / ".foundry" / "retro" / "4.0.0" / "analysis.json"
        d.mkdir(parents=True)
        assert fr.analysis_present(str(tmp_path), "4.0.0") is False
        p = self._put(tmp_path, "4.0.1", {"version": "4.0.1", "findings": [], "recommendations": []})
        p.write_text(json.dumps({"version": "4.0.1", "findings": ["x" * (fr.ANALYSIS_MAX_BYTES + 1)],
                                 "recommendations": []}))
        assert fr.analysis_status(str(tmp_path), "4.0.1") == "invalid"


# ------------------------------------------------------------------------------------------ AC-RAI-3, -4
def audit_finding(w, ts, fid, target, decision="defer", run_id="1.29.0", severity="medium"):
    return w.add("audit.finding", ts,
                 {"run_id": run_id, "id": fid, "audit": "harness-audit", "target": target, "severity": severity,
                  "decision": decision, "text": "an old instruction", "claude_code_version": "2.1.340"}, {})


def test_audit_finding_triggers_list_only_deferred_findings_on_plugin_files(proj, plug):
    now = D(100)
    w = W(proj)
    ok = audit_finding(w, D(90), "f1", TARGET)
    audit_finding(w, D(90), "f2", TARGET, decision="accept")
    audit_finding(w, D(90), "f3", TARGET, decision="reject")
    audit_finding(w, D(90), "f4", "CLAUDE.md")                # a workspace file: recorded, never an item
    audit_finding(w, D(90), "f5", "skills/missing/SKILL.md")  # not an existing plugin file
    audit_finding(w, D(1), "f6", TARGET)                      # older than the trigger window
    linked = audit_finding(w, D(91), "f7", "skills/other/SKILL.md")
    w.flush()
    put_store(proj, [new_item(source_event_ids=[linked], rule="audit-finding", target="skills/other/SKILL.md")])
    rows = fr.list_triggers(proj, now)
    assert [(r["event_id"], r["rule"]) for r in rows] == [(ok, "audit-finding")]


def test_audit_finding_item_add_needs_the_event_target_and_reaches_proposal_due(proj, plug):
    w = W(proj)
    ids = [audit_finding(w, D(90 + i), f"f{i}", TARGET, run_id=f"1.{i}.0") for i in range(3)]
    w.tag(D(150), "1.0.0")
    w.flush()
    rc, _o, err = run("item", "add", "--event", ids[0], "--target", "skills/other/SKILL.md", "--text", "t")
    assert rc != 0 and "target must equal" in err
    assert not os.path.exists(os.path.join(proj, ".foundry", "learning-items.json")) \
        or get_store(proj)["items"] == []
    for eid in ids:
        assert run("item", "add", "--event", eid, "--target", TARGET, "--text", "old instruction")[0] == 0
    (item,) = get_store(proj)["items"]
    assert item["rule"] == "audit-finding" and item["seen"] == 3 and item["status"] == "open"
    assert run("curate", "1.0.0")[0] == 0
    (item,) = get_store(proj)["items"]
    assert item["status"] == "proposal-due"
