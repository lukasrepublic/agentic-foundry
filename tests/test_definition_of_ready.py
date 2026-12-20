"""tests/test_definition_of_ready.py — feat-foundry-process-definition-of-ready (AC-DOR-1..14).

One named test per acceptance criterion. Every check runs against throwaway temporary git
repositories and fixture files; nothing touches the network or the live tree.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys

import pytest
import yaml

from conftest import REPO_ROOT, load_module

authz = load_module("scripts/foundry_authz.py", "foundry_authz")
fr = load_module("scripts/foundry_release.py", "foundry_release")
fc = load_module("scripts/foundry_contract.py", "foundry_contract")
sl = load_module("scripts/foundry-spec-lint.py", "foundry_spec_lint")

LINT = os.path.join(REPO_ROOT, "scripts", "foundry-spec-lint.py")
VALIDATE = os.path.join(REPO_ROOT, "scripts", "foundry-acceptance-contract-validate.py")
RELEASE = os.path.join(REPO_ROOT, "scripts", "foundry_release.py")
NO_HISTORY = re.compile(r"\b(now|no longer|newly|formerly|previously|retired)\b", re.I)

SPEC_TEXT = """# T

<!-- normative -->
- **AC-T-1** (Requirement): When X, the system SHALL Y.
<!-- /normative -->

## Architecture conformance

Searched: tests; found 0; relied on 0

No gaps found against: none.
"""


# ------------------------------------------------------------------------------------ fixtures ---

def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def _contract(extra=None, spec_ref="specs/x/feat-x.md", surface="test:t.py"):
    doc = {
        "spec_ref": spec_ref,
        "spec_sha256": "0" * 64,
        "scope": {"allowed_paths": ["scripts/foo.py"]},
        "checkpoints": [{"ac_id": "AC-T-1", "surface": surface, "locator": "t.py::t",
                         "expect": {"op": "count_gte", "value": 1, "baseline": "pre-change"}}],
    }
    doc.update(extra or {})
    return yaml.safe_dump(doc, sort_keys=False)


@pytest.fixture(autouse=True)
def _own_modules(monkeypatch):
    """Other test modules re-load these scripts under the same names. Point the lazy imports of the
    modules under test at the instances this file drives, so spies and caches line up."""
    for name, mod in (("foundry_authz", authz), ("foundry_release", fr), ("foundry_contract", fc)):
        monkeypatch.setitem(sys.modules, name, mod)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    (root / "README.md").write_text("x\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    fr._LANDED_DIGESTS.clear()
    yield root
    fr._LANDED_DIGESTS.clear()


def commit(root, msg="c"):
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", msg)


def mk(root, name, extra=None, spec_text=SPEC_TEXT, do_commit=False):
    d = root / "specs" / name
    d.mkdir(parents=True, exist_ok=True)
    spec, con = d / f"feat-{name}.md", d / "acceptance-contract.yaml"
    spec.write_text(spec_text)
    con.write_text(_contract(extra, spec_ref=f"specs/{name}/feat-{name}.md"))
    if do_commit:
        commit(root, name)
    return spec, con


def ref(name):
    return f"specs/{name}/feat-{name}.md"


def state(root, name, release_id=None):
    d = root / "specs" / name
    return authz.spec_state(str(d / f"feat-{name}.md"), str(d / "acceptance-contract.yaml"),
                            project_dir=str(root), release_id=release_id)


def pre(spec_ref="MISSING", kind="dependency-merged", **kw):
    item = {"id": "p1", "kind": kind}
    if spec_ref != "MISSING":
        item["spec_ref"] = spec_ref
    item.update(kw)
    return {"preconditions": [item]}


def land(root, *contract_paths):
    """Commit a provenance marker on main that lists each contract hash."""
    auths = [{"contract_sha256": fc.contract_sha256(str(p))} for p in contract_paths]
    d = root / ".foundry"
    d.mkdir(exist_ok=True)
    (d / "build-provenance.yaml").write_text(yaml.safe_dump({"authorizations": auths}))
    _git(root, "add", "-f", ".foundry/build-provenance.yaml")
    _git(root, "commit", "-q", "-m", "provenance")
    fr._LANDED_DIGESTS.clear()


def reasons_text(st):
    return "\n".join(st[1])


def lint_findings(spec, root):
    ok, findings = sl.lint_spec(str(spec), project_dir=str(root))
    return ok, findings


def has_prefix(findings, prefix):
    return any(f.startswith(prefix) for f in findings)


def run_lint(spec, root):
    return subprocess.run([sys.executable, LINT, str(spec), "--project-dir", str(root)],
                          capture_output=True, text=True)


def section(text, heading, level="## "):
    """Body from the `heading` line to the next heading of the same level."""
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith(heading))
    out = []
    for l in lines[start + 1:]:
        if l.startswith(level):
            break
        out.append(l)
    return "\n".join(out)


def read(rel):
    with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------------------------- AC-DOR-1 ---

def test_schema_declares_precondition_spec_ref(tmp_path):
    schema = json.loads(read("schema/acceptance-contract.schema.json"))
    prop = schema["properties"]["preconditions"]["items"]["properties"]["spec_ref"]
    assert prop["type"] == "string" and prop["minLength"] == 1
    assert "spec_ref" not in schema["properties"]["preconditions"]["items"]["required"]

    good = tmp_path / "good.yaml"
    good.write_text(_contract(pre(ref("p"))))
    bad = tmp_path / "bad.yaml"
    bad.write_text(_contract(pre(7)))
    r = subprocess.run([sys.executable, VALIDATE, str(good)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run([sys.executable, VALIDATE, str(bad)], capture_output=True, text=True)
    assert r.returncode == 1, r.stdout + r.stderr

    # jsonschema made unimportable: the hand-rolled floor still refuses a non-string spec_ref.
    code = ("import sys, runpy; sys.modules['jsonschema'] = None; "
            f"sys.argv = ['v', {str(bad)!r}]; runpy.run_path({VALIDATE!r}, run_name='__main__')")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 1, r.stdout + r.stderr
    code_good = code.replace(str(bad), str(good))
    r = subprocess.run([sys.executable, "-c", code_good], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


# ---------------------------------------------------------------------------------- AC-DOR-2 ---

def test_uncheckable_prerequisite_refused_by_lint_and_ready_check(ws, tmp_path):
    mk(ws, "p", do_commit=True)
    outside = tmp_path / "outside.md"
    outside.write_text("# o\n")
    (ws / "specs" / "link.md").symlink_to(outside)
    (ws / "docs").mkdir()
    (ws / "docs" / "x.md").write_text("# x\n")
    cases = {
        "a-absent": pre(),
        "b-not-string": pre(5),
        "c-absolute": pre(str(ws / ref("p"))),
        "d-escape": pre("specs/../../outside.md"),
        "e-symlink": pre("specs/link.md"),
        "f-outside-specs": pre("docs/x.md"),
        "g-missing": pre("specs/nope/feat-nope.md"),
    }
    for kind in ("dependency-merged", "spec-authorized"):
        for label, extra in cases.items():
            extra = json.loads(json.dumps(extra))
            extra["preconditions"][0]["kind"] = kind
            if kind == "spec-authorized" and label == "a-absent":
                continue  # an unreferenced spec-authorized item does not gate Ready (test_legacy_spec_authorized.py)
            spec, _ = mk(ws, "s", extra=extra, do_commit=True)
            ok, findings = lint_findings(spec, ws)
            assert not ok and has_prefix(findings, "PREREQUISITE-UNCHECKABLE:"), (label, findings)
            assert any("p1" in f for f in findings), (label, findings)
            r = run_lint(spec, ws)
            assert r.returncode == 1 and "PREREQUISITE-UNCHECKABLE:" in r.stderr, label
            st = state(ws, "s")
            assert st[0] == "DRAFT", (label, st)
            assert any(x.startswith("prerequisite uncheckable:") and "p1" in x for x in st[1]), (label, st)

    # (h) an unparsable sibling contract fails the lint with the prefix.
    spec, con = mk(ws, "s", do_commit=True)
    con.write_text("a: [unclosed\n")
    ok, findings = lint_findings(spec, ws)
    assert not ok and has_prefix(findings, "PREREQUISITE-UNCHECKABLE:")

    # (i) a non-gated item changes neither result.
    for extra in (pre(blocking=False), pre(kind="custom"), pre(kind="clean-worktree")):
        spec, _ = mk(ws, "s", extra=extra, do_commit=True)
        ok, findings = lint_findings(spec, ws)
        assert ok, findings
        assert state(ws, "s")[0] == "READY"


# ---------------------------------------------------------------------------------- AC-DOR-3 ---

def test_ready_refused_until_dependency_merged_on_main(ws, monkeypatch):
    _, pcon = mk(ws, "p", do_commit=True)
    mk(ws, "s", extra=pre(ref("p")), do_commit=True)
    # (a) DRAFT before the provenance commit
    st = state(ws, "s")
    assert st[0] == "DRAFT" and any(r.startswith("prerequisite not met:") and ref("p") in r for r in st[1])
    # (b) READY after local main holds P's contract hash
    land(ws, pcon)
    assert state(ws, "s")[0] == "READY"

    # (c) P's contract is uncommitted: the hash is on main, the file edit is not committed.
    pcon.write_text(pcon.read_text() + "note_field_ignored: 1\n")
    land(ws, pcon)
    _git(ws, "reset", "-q")
    st = state(ws, "s")
    assert st[0] == "DRAFT" and any(ref("p") in r for r in st[1])
    _git(ws, "checkout", "-q", "--", str(pcon))
    land(ws, pcon)
    assert state(ws, "s")[0] == "READY"

    # (d) P's target_repo names no repos{} key: no bare-path fallback to a directory of that name.
    (ws / "nokey").mkdir()
    _, pcon2 = mk(ws, "p2", extra={"target_repo": "nokey"}, do_commit=True)
    mk(ws, "s2", extra=pre(ref("p2")), do_commit=True)
    land(ws, pcon2)
    st = state(ws, "s2")
    assert st[0] == "DRAFT" and any(r.startswith("prerequisite not met:") for r in st[1])
    # a repos{} key resolves it
    (ws / ".claude").mkdir()
    (ws / ".claude" / "foundry-project.json").write_text(json.dumps({"repos": {"nokey": {"path": "."}}}))
    commit(ws, "cfg")
    fr._LANDED_DIGESTS.clear()
    assert state(ws, "s2")[0] == "READY"

    # (e) a git call that times out makes the precondition not met, and every git call made by
    # the release module carries a 10-second timeout.
    seen = []
    real_run = subprocess.run

    def spy(cmd, *a, **kw):
        if cmd and cmd[0] == "git" and "--first-parent" in cmd:
            seen.append(kw.get("timeout"))
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
        return real_run(cmd, *a, **kw)

    fr._LANDED_DIGESTS.clear()
    monkeypatch.setattr(subprocess, "run", spy)
    st = state(ws, "s")
    assert st[0] == "DRAFT" and any(r.startswith("prerequisite not met:") for r in st[1])
    assert seen == [10]
    monkeypatch.undo()

    timeouts = []

    def spy2(cmd, *a, **kw):
        if cmd and cmd[0] == "git":
            timeouts.append(kw.get("timeout"))
        return real_run(cmd, *a, **kw)

    fr._LANDED_DIGESTS.clear()
    monkeypatch.setattr(subprocess, "run", spy2)
    assert state(ws, "s")[0] == "READY"
    assert timeouts and all(t == 10 for t in timeouts), timeouts


# ---------------------------------------------------------------------------------- AC-DOR-4 ---

def test_spec_authorized_prerequisite_is_transitive_and_cycle_safe(ws):
    pspec, _ = mk(ws, "p", do_commit=True)
    mk(ws, "s", extra=pre(ref("p"), kind="spec-authorized"), do_commit=True)
    assert state(ws, "s")[0] == "READY"                       # (b) P is Ready

    pspec.write_text(SPEC_TEXT + "\nedit\n")                  # (a) P is not Ready (uncommitted edit)
    st = state(ws, "s")
    assert st[0] == "DRAFT" and any(r.startswith("prerequisite not met:") and ref("p") in r for r in st[1])
    commit(ws, "p edit")
    assert state(ws, "s")[0] == "READY"

    # (c) transitive: P needs Q, and Q is not Ready.
    qspec, _ = mk(ws, "q", do_commit=True)
    mk(ws, "p", extra=pre(ref("q"), kind="spec-authorized"), do_commit=True)
    assert state(ws, "s")[0] == "READY"
    qspec.write_text(SPEC_TEXT + "\nedit q\n")
    st = state(ws, "s")
    assert st[0] == "DRAFT" and any(r.startswith("prerequisite not met:") for r in st[1])
    commit(ws, "q edit")

    # (d) a cycle S -> P -> S terminates with a cycle reason.
    mk(ws, "p", extra=pre(ref("s"), kind="spec-authorized"), do_commit=True)
    st = state(ws, "s")
    assert st[0] == "DRAFT"
    assert any(r.startswith("prerequisite cycle:") for r in st[1]), st
    # a spec with no sibling contract is Ready when committed
    nc = ws / "specs" / "nc"
    nc.mkdir()
    (nc / "feat-nc.md").write_text("# nc\n")
    commit(ws, "nc")
    mk(ws, "s", extra=pre("specs/nc/feat-nc.md", kind="spec-authorized"), do_commit=True)
    assert state(ws, "s")[0] == "READY"


# ---------------------------------------------------------------------------------- AC-DOR-5 ---

def _manifest(ws, rid, edge=True, release_state="active", commit_it=True):
    d = ws / ".foundry" / "releases" / rid
    d.mkdir(parents=True, exist_ok=True)
    atoms = [
        {"id": "a", "spec_ref": ref("s"), "contract_ref": "specs/s/acceptance-contract.yaml",
         "depends_on": ["b"] if edge else []},
        {"id": "b", "spec_ref": ref("p"), "contract_ref": "specs/p/acceptance-contract.yaml",
         "depends_on": []},
    ]
    (d / "release.yaml").write_text(yaml.safe_dump(
        {"id": rid, "description": "d", "state": release_state, "atoms": atoms}, sort_keys=False))
    if commit_it:
        _git(ws, "add", "-f", ".foundry/releases")
        _git(ws, "commit", "-q", "-m", f"manifest {rid}")


def test_same_release_exemption_needs_committed_manifest_edge_and_release_context(ws, monkeypatch):
    mk(ws, "p", do_commit=True)
    mk(ws, "s", extra=pre(ref("p")), do_commit=True)
    assert state(ws, "s")[0] == "DRAFT"                       # baseline: P is not merged

    _manifest(ws, "r1")
    assert state(ws, "s", release_id="r1")[0] == "READY"      # (a)
    assert state(ws, "s")[0] == "READY"                       # (e) active, no release id

    _manifest(ws, "r1", edge=False)                           # (b) no edge
    assert state(ws, "s", release_id="r1")[0] == "DRAFT"
    assert state(ws, "s")[0] == "DRAFT"

    _manifest(ws, "r1", commit_it=False)                      # (c) the edge exists but is uncommitted
    assert state(ws, "s", release_id="r1")[0] == "DRAFT"
    _git(ws, "checkout", "-q", "--", ".foundry/releases/r1/release.yaml")
    _manifest(ws, "r2", edge=False)                           # (d) the other manifest holds no edge
    _manifest(ws, "r1")
    assert state(ws, "s", release_id="r2")[0] == "DRAFT"
    assert state(ws, "s", release_id="r1")[0] == "READY"

    _manifest(ws, "r1", release_state="planned")              # (e) without a release id only active counts
    assert state(ws, "s")[0] == "DRAFT"
    assert state(ws, "s", release_id="r1")[0] == "READY"
    _manifest(ws, "r1")

    # (f) run-state and closure pass the release id of the release they evaluate.
    calls = []
    real = authz.spec_state

    def spy(spec, contract, *a, **kw):
        calls.append(kw.get("release_id"))
        return real(spec, contract, *a, **kw)

    monkeypatch.setattr(authz, "spec_state", spy)
    rel = fr.load_release("r1", project_dir=str(ws))
    fr.derive_run_state(rel, project_dir=str(ws))
    assert calls and set(calls) == {"r1"}
    calls.clear()
    fr.derive_closure(rel, project_dir=str(ws), merged_fn=lambda a: True)
    assert calls and set(calls) == {"r1"}
    calls.clear()
    fr._require_all_authorized(rel, str(ws))
    assert calls and set(calls) == {"r1"}


# ---------------------------------------------------------------------------------- AC-DOR-6 ---

def _spec_with(body):
    return SPEC_TEXT + "\n" + body


def test_lint_requires_design_input_for_ui_trigger(ws):
    # a `ui:` checkpoint surface is a trigger
    spec, con = mk(ws, "u", do_commit=False)
    con.write_text(_contract(surface="ui:/home", spec_ref=ref("u")))
    ok, findings = lint_findings(spec, ws)
    assert not ok and has_prefix(findings, "DESIGN-INPUT-MISSING:")
    # a valid design input clears it: https target
    spec.write_text(_spec_with("See [Design-asset: https://example.invalid/d.png]\n"))
    assert lint_findings(spec, ws)[0]
    # a file relative to the spec directory, then one relative to the project dir
    spec.write_text(_spec_with("See [Design-asset: design/d.png]\n"))
    assert has_prefix(lint_findings(spec, ws)[1], "DESIGN-INPUT-MISSING:")
    (spec.parent / "design").mkdir()
    (spec.parent / "design" / "d.png").write_text("x")
    assert lint_findings(spec, ws)[0]
    spec.write_text(_spec_with("See [Design-asset: docs/d.png]\n"))
    (ws / "docs").mkdir()
    (ws / "docs" / "d.png").write_text("x")
    assert lint_findings(spec, ws)[0]
    # a non-https URL and a missing file are not valid
    spec.write_text(_spec_with("See [Design-asset: http://example.invalid/d.png]\n"))
    assert has_prefix(lint_findings(spec, ws)[1], "DESIGN-INPUT-MISSING:")
    # a citation inside a comment or a fenced block does not count
    spec.write_text(_spec_with("<!-- [Design-asset: https://example.invalid/d.png] -->\n"))
    assert has_prefix(lint_findings(spec, ws)[1], "DESIGN-INPUT-MISSING:")

    # the Journeys trigger (no contract surface needed)
    con.write_text(_contract(spec_ref=ref("u")))
    spec.write_text(_spec_with("## Journeys\n\n- **Journey: `a`** — a path\n"))
    assert has_prefix(lint_findings(spec, ws)[1], "DESIGN-INPUT-MISSING:")
    # a Journeys heading without a Journey line, or a Journey line after the next `## `, is no trigger
    spec.write_text(_spec_with("## Journeys\n\nnone\n\n## Other\n\n- **Journey: `a`** — x\n"))
    assert lint_findings(spec, ws)[0]
    # a Journeys heading inside a code fence is no trigger
    spec.write_text(_spec_with("```\n## Journeys\n- **Journey: `a`** — x\n```\n"))
    assert lint_findings(spec, ws)[0]


# ---------------------------------------------------------------------------------- AC-DOR-7 ---

def test_lint_refuses_unresolved_clarification_marker(tmp_path):
    spec = tmp_path / "feat-c.md"
    spec.write_text(SPEC_TEXT + "\n## Clarifications\n\n[NEEDS CLARIFICATION: which store?]\n")
    ok, findings = lint_findings(spec, tmp_path)
    assert not ok
    hit = [f for f in findings if f.startswith("UNRESOLVED-CLARIFICATION:")]
    assert len(hit) == 1 and "line 15" in hit[0], hit
    assert run_lint(spec, tmp_path).returncode == 1
    # placeholders, and markers in comments or fences, are accepted
    for body in ("flag gaps as `[NEEDS CLARIFICATION: <question>]`.",
                 "[NEEDS CLARIFICATION: …]", "[NEEDS CLARIFICATION: ...]",
                 "<!-- [NEEDS CLARIFICATION: which store?] -->",
                 "```\n[NEEDS CLARIFICATION: which store?]\n```"):
        spec.write_text(SPEC_TEXT + "\n" + body + "\n")
        assert lint_findings(spec, tmp_path)[0], body
    # multi-line comment and the exact placeholder with spaces
    spec.write_text(SPEC_TEXT + "\n<!--\n[NEEDS CLARIFICATION: q?]\n-->\n[NEEDS CLARIFICATION:   <question>  ]\n")
    assert lint_findings(spec, tmp_path)[0]
    # the lint's own spec text (the definition of the marker) never matches itself
    spec.write_text(SPEC_TEXT + "\nregex `\\[NEEDS[ ]CLARIFICATION:\\s*([^\\]]*)\\]`\n")
    assert lint_findings(spec, tmp_path)[0]


# ---------------------------------------------------------------------------------- AC-DOR-8 ---

def test_lint_checks_normative_region_and_unterminated_blocks(tmp_path):
    spec = tmp_path / "feat-n.md"
    # no normative open fence
    spec.write_text("# T\n\n- **AC-T-1** (Requirement): When X, the system SHALL Y.\n")
    ok, findings = lint_findings(spec, tmp_path)
    assert not ok and has_prefix(findings, "NORMATIVE-REGION:")
    # unbalanced fences
    spec.write_text(SPEC_TEXT + "\n<!-- normative -->\nmore\n")
    assert has_prefix(lint_findings(spec, tmp_path)[1], "NORMATIVE-REGION:")
    # zero AC-IDs
    spec.write_text("# T\n\n<!-- normative -->\nno criteria here\n<!-- /normative -->\n")
    assert has_prefix(lint_findings(spec, tmp_path)[1], "NORMATIVE-REGION:")
    assert run_lint(spec, tmp_path).returncode == 1
    # a clean file passes
    spec.write_text(SPEC_TEXT)
    assert lint_findings(spec, tmp_path) == (True, [])

    # an unterminated HTML comment: names the opener line, skips the clarification check
    spec.write_text(SPEC_TEXT + "\n[NEEDS CLARIFICATION: open?]\n\n<!-- never closed\n")
    ok, findings = lint_findings(spec, tmp_path)
    ub = [f for f in findings if f.startswith("UNTERMINATED-BLOCK:")]
    assert not ok and len(ub) == 1 and "line 15" in ub[0], findings
    assert not has_prefix(findings, "UNRESOLVED-CLARIFICATION:")
    # an unterminated fence line: same
    spec.write_text(SPEC_TEXT + "\n[NEEDS CLARIFICATION: open?]\n\n```python\ncode\n")
    ok, findings = lint_findings(spec, tmp_path)
    ub = [f for f in findings if f.startswith("UNTERMINATED-BLOCK:")]
    assert not ok and len(ub) == 1 and "line 15" in ub[0], findings
    assert not has_prefix(findings, "UNRESOLVED-CLARIFICATION:")
    # an unterminated block also skips the design-input check
    spec.write_text(SPEC_TEXT + "\n## Journeys\n- **Journey: `a`** — p\n\n<!-- open\n")
    assert not has_prefix(lint_findings(spec, tmp_path)[1], "DESIGN-INPUT-MISSING:")
    # a closed comment and a closed fence are no finding
    spec.write_text(SPEC_TEXT + "\n<!-- ok -->\n\n```\ncode\n```\n")
    assert lint_findings(spec, tmp_path)[0]


# ---------------------------------------------------------------------------------- AC-DOR-9 ---

def test_templates_and_doc_rows_carry_nfr_and_prerequisites():
    charter = read("context/charter-template.md")
    feat = read("context/feat-spec-template.md")
    for label, text in (("charter", charter), ("feat", feat)):
        body = section(text, "## Non-functional requirements")
        for word in ("performance", "security", "accessibility", "reliability"):
            assert word in body.lower(), (label, word)
        assert "acceptance criterion" in body, label
        assert "None." in body, label
        assert not NO_HISTORY.search(body), (label, NO_HISTORY.search(body))

    # the charter code block holds a normative fence pair around lines that start with "- **AC-"
    m = re.search(r"```markdown\n(.*?)\n```\n", charter, re.S)
    block = m.group(1)
    o, c = block.find(fc._FENCE_OPEN.decode()), block.find(fc._FENCE_CLOSE.decode())
    assert 0 <= o < c
    region = block[o + len(fc._FENCE_OPEN):c]
    ac_lines = [l for l in region.splitlines() if re.match(r"^- \*\*AC-", l)]
    assert len(ac_lines) >= 3
    assert all(re.match(r"^- \*\*AC-<TOKEN>-\d+\*\*", l) for l in ac_lines)
    assert not NO_HISTORY.search(region)

    pre_body = section(feat, "## Prerequisites")
    for token in ("preconditions[].spec_ref", "dependency-merged", "spec-authorized"):
        assert token in pre_body, token
    assert not NO_HISTORY.search(pre_body)

    rows = {}
    for rel, first in (("docs/TERMINOLOGY.md", "**Definition of Ready**"),
                       ("docs/architecture.md", "Approval gate (Definition of Ready)")):
        for line in read(rel).splitlines():
            cells = [x.strip() for x in line.strip().strip("|").split("|")]
            if line.startswith("|") and cells and cells[0] == first:
                rows[rel] = line
    assert len(rows) == 2
    for rel, line in rows.items():
        assert "named prerequisites" in line, rel
        assert not NO_HISTORY.search(line), rel


# --------------------------------------------------------------------------------- AC-DOR-10 ---

def test_atom_flags_derive_security_irreversible_charter_unreadable(ws):
    def atom(**kw):
        d = dict(id="a", spec_ref=None, contract_ref=None, depends_on=[])
        d.update(kw)
        return fr.Atom(**d)

    assert fr.atom_flags(atom(charter_ref="charters/c.md"), str(ws)) == ["charter"]
    assert fr.atom_flags(atom(spec_ref="s.md", contract_ref="nope.yaml"), str(ws)) == ["unreadable"]
    (ws / "bad.yaml").write_text("a: [unclosed\n")
    assert fr.atom_flags(atom(spec_ref="s.md", contract_ref="bad.yaml"), str(ws)) == ["unreadable"]
    (ws / "list.yaml").write_text("- 1\n")
    assert fr.atom_flags(atom(spec_ref="s.md", contract_ref="list.yaml"), str(ws)) == ["unreadable"]

    def flags(extra):
        (ws / "c.yaml").write_text(_contract(extra))
        return fr.atom_flags(atom(spec_ref="s.md", contract_ref="c.yaml"), str(ws))

    assert flags({}) == []
    assert flags({"mandatory_review": [{"review": "security", "required": True}]}) == ["security"]
    assert flags({"mandatory_review": [{"review": "security", "required": False}]}) == ["security"]
    assert flags({"escalate_when": ["irreversible-action"]}) == ["irreversible"]
    assert flags({"escalate_when": ["credential-step"]}) == []
    both = {"escalate_when": ["irreversible-action"],
            "mandatory_review": [{"review": "security", "required": True}]}
    assert flags(both) == ["security", "irreversible"]

    # spec_state is the same with and without the two fields
    mk(ws, "f", do_commit=True)
    base = state(ws, "f")
    mk(ws, "f", extra=both, do_commit=True)
    assert state(ws, "f") == base


# --------------------------------------------------------------------------------- AC-DOR-11 ---

def _tree_snapshot(root):
    out = {}
    for dp, dn, fn in os.walk(root):
        if ".git" in dn:
            dn.remove(".git")
        for f in fn:
            p = os.path.join(dp, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = fh.read()
    return out


def test_release_review_list_output_and_release_skill_step(ws):
    mk(ws, "p", extra={"escalate_when": ["irreversible-action"]})
    mk(ws, "s", extra={"mandatory_review": [{"review": "security", "required": True}]})
    mk(ws, "q")
    (ws / "charters").mkdir()
    (ws / "charters" / "c.md").write_text("# c\n")
    d = ws / ".foundry" / "releases" / "rl"
    d.mkdir(parents=True)
    atoms = [
        {"id": "zeta", "spec_ref": ref("s"), "contract_ref": "specs/s/acceptance-contract.yaml", "depends_on": []},
        {"id": "alpha", "spec_ref": ref("p"), "contract_ref": "specs/p/acceptance-contract.yaml", "depends_on": []},
        {"id": "plain", "spec_ref": ref("q"), "contract_ref": "specs/q/acceptance-contract.yaml", "depends_on": []},
        {"id": "char", "charter_ref": "charters/c.md", "depends_on": []},
        {"id": "gone", "spec_ref": "specs/g/feat-g.md", "contract_ref": "specs/g/acceptance-contract.yaml", "depends_on": []},
    ]
    (d / "release.yaml").write_text(yaml.safe_dump(
        {"id": "rl", "description": "d", "state": "backlog", "atoms": atoms}, sort_keys=False))
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(ws))

    def run(*args):
        return subprocess.run([sys.executable, RELEASE, "review-list", *args],
                              capture_output=True, text=True, env=env, cwd=str(ws))

    before = _tree_snapshot(ws)
    r = run("rl", "--json")
    assert r.returncode == 0, r.stderr
    rows = json.loads(r.stdout)
    assert [x["atom"] for x in rows] == ["zeta", "alpha", "plain", "char", "gone"]
    assert all(set(x) == {"atom", "spec_ref", "flags"} for x in rows)
    assert rows[0]["flags"] == ["security"] and rows[1]["flags"] == ["irreversible"]
    assert rows[3]["spec_ref"] == "charters/c.md"

    r = run("rl")
    assert r.returncode == 0, r.stderr
    lines = [l.split("\t") for l in r.stdout.splitlines()]
    assert lines == [["zeta", ref("s"), "security"], ["alpha", ref("p"), "irreversible"],
                     ["plain", ref("q"), "none"], ["char", "charters/c.md", "charter"],
                     ["gone", "specs/g/feat-g.md", "unreadable"]]
    assert _tree_snapshot(ws) == before

    r = run("nosuch")
    assert r.returncode == 2 and "release error:" in r.stderr
    (d / "release.yaml").write_text("id: rl\nstate: nope\n")
    r = run("rl", "--json")
    assert r.returncode == 2 and "release error:" in r.stderr

    # the release skill lists review-list before the accept step in "Certification tail"
    body = section(read("skills/release/SKILL.md"), "## Certification tail")
    steps = re.split(r"(?m)^(?=\d+\. )", body)
    steps = [s for s in steps if re.match(r"\d+\. ", s)]
    rl = next(i for i, s in enumerate(steps) if "foundry_release.py" in s and "review-list" in s)
    acc = next(i for i, s in enumerate(steps) if re.search(r"\baccept\b", s))
    assert rl < acc
    assert not NO_HISTORY.search(steps[rl])


# --------------------------------------------------------------------------------- AC-DOR-12 ---

def test_spec_review_phase0_and_phase3_sections_name_the_lint():
    text = read("skills/spec-review/SKILL.md")
    p0 = section(text, "## Phase 0")
    for prefix in ("NORMATIVE-REGION:", "UNTERMINATED-BLOCK:", "PREREQUISITE-UNCHECKABLE:",
                   "DESIGN-INPUT-MISSING:", "UNRESOLVED-CLARIFICATION:"):
        assert prefix in p0, prefix
    flat = " ".join(p0.split())
    assert re.search(r"charter runs the same Phase 0 and the same tier-selected Phase 1 as an atomic spec",
                     flat)
    p3 = section(text, "## Phase 3")
    assert "foundry-spec-lint.py" in p3 and "foundry-audit-record.py" in p3
    assert p3.index("foundry-spec-lint.py") < p3.index("foundry-audit-record.py")
    assert not NO_HISTORY.search(p0)
    assert not NO_HISTORY.search(p3.split("foundry-audit-record.py")[0])


# --------------------------------------------------------------------------------- AC-DOR-13 ---

def test_dead_signing_code_removed():
    for rel in ("scripts/foundry-authorize.py", "scripts/foundry-amend.py",
                "tests/test_retired_signing_stubs.py"):
        assert not os.path.exists(os.path.join(REPO_ROOT, rel)), rel
    tree = ast.parse(read("scripts/foundry_authz.py"))
    defined = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert "authorize" not in defined and "_yaml_trailer" not in defined
    floor = json.loads(read("cli/permission-floor.json"))
    scripts = {row.get("script") for row in floor["not_invoked"]}
    assert not scripts & {"foundry-authorize.py", "foundry-amend.py"}
    assert read("docs/permission-floor.json").encode() == read("cli/permission-floor.json").encode()
    names = json.loads(read("cli/retired-artifacts.json"))["retired_verbs"]["names"]
    got = {n["name"]: n for n in names if n["name"] in ("authorize", "amend")}
    assert got == {
        "authorize": {"name": "authorize", "removed_in": "1.21.0", "use": "/foundry:spec-review"},
        "amend": {"name": "amend", "removed_in": "1.21.0", "use": "a new spec"},
    }


# --------------------------------------------------------------------------------- AC-DOR-14 ---

def test_charter_gets_the_same_lints_as_a_spec(tmp_path):
    def charter(name, text):
        d = tmp_path / name
        d.mkdir()
        p = d / "charter.md"
        p.write_text(text)
        assert not (d / "acceptance-contract.yaml").exists()
        return p

    clean = charter("clean", SPEC_TEXT)
    r = run_lint(clean, tmp_path)
    assert r.returncode == 0, r.stderr

    big = "# T\n\n<!-- normative -->\n" + "".join(
        f"- **AC-BIG-{i}** (Requirement): When x{i}, the system SHALL y. {'word ' * 60}\n"
        for i in range(1, 16)) + "<!-- /normative -->\n"
    cases = {
        "OVERSIZE:": big,
        "DANGLING-REFERENCE:": SPEC_TEXT.replace("When X", "See [[feat-does-not-exist]]; when X"),
        "NORMATIVE-REGION:": "# T\n\n- **AC-T-1** (Requirement): When X, the system SHALL Y.\n",
        "UNTERMINATED-BLOCK:": SPEC_TEXT + "\n<!-- open\n",
        "UNRESOLVED-CLARIFICATION:": SPEC_TEXT + "\n[NEEDS CLARIFICATION: which?]\n",
        "DESIGN-INPUT-MISSING:": SPEC_TEXT + "\n## Journeys\n\n- **Journey: `a`** — path\n",
    }
    for prefix, text in cases.items():
        p = charter("c" + prefix[:4], text)
        r = run_lint(p, tmp_path)
        assert r.returncode == 1 and prefix in r.stderr, (prefix, r.stderr)


def test_builtin_check_rejects_non_bool_blocking_and_unknown_kind():
    """review:366 Risk 1: without jsonschema, a string `blocking` or a misspelled `kind`
    must not silently un-gate a precondition."""
    import importlib.util, pathlib
    path = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "foundry_contract.py"
    spec = importlib.util.spec_from_file_location("fc_risk1", path)
    fc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fc)
    bad = {"preconditions": [{"id": "p", "kind": "dependency-merged", "blocking": "true", "spec_ref": "specs/x.md"},
                             {"id": "q", "kind": "dependncy-merged", "blocking": True, "spec_ref": "specs/y.md"}]}
    errs = fc._preconditions_spec_ref_errors(bad)
    assert any("preconditions[0].blocking must be a boolean" in e for e in errs)
    assert any("preconditions[1].kind" in e for e in errs)
    good = {"preconditions": [{"id": "p", "kind": "dependency-merged", "blocking": True, "spec_ref": "specs/x.md"}]}
    assert fc._preconditions_spec_ref_errors(good) == []
