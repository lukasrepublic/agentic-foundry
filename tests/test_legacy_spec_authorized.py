"""tests/test_legacy_spec_authorized.py - feat-foundry-legacy-spec-authorized (AC-LSA-1..6).

A blocking `spec-authorized` precondition with no `spec_ref` does not gate Ready. Every check runs
against throwaway temporary git repositories.
"""
from __future__ import annotations
import re

import os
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
NOTE = "NOTE: LEGACY-PRECONDITION:"

SPEC_TEXT = """# T

<!-- normative -->
- **AC-T-1** (Requirement): When X, the system SHALL Y.
<!-- /normative -->

## Architecture conformance

Searched: tests; found 0; relied on 0

No gaps found against: none.
"""


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def _contract(name, extra):
    doc = {
        "spec_ref": f"specs/{name}/feat-{name}.md",
        "spec_sha256": "0" * 64,
        "scope": {"allowed_paths": ["scripts/foo.py"]},
        "checkpoints": [{"ac_id": "AC-T-1", "surface": "test:t.py", "locator": "t.py::t",
                         "expect": {"op": "count_gte", "value": 1, "baseline": "pre-change"}}],
    }
    doc.update(extra or {})
    return yaml.safe_dump(doc, sort_keys=False)


@pytest.fixture(autouse=True)
def _own_modules(monkeypatch):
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


def mk(root, name, preconditions=None):
    d = root / "specs" / name
    d.mkdir(parents=True, exist_ok=True)
    spec = d / f"feat-{name}.md"
    spec.write_text(SPEC_TEXT)
    extra = {"preconditions": preconditions} if preconditions is not None else None
    (d / "acceptance-contract.yaml").write_text(_contract(name, extra))
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", name)
    return spec


def state(root, name):
    d = root / "specs" / name
    return authz.spec_state(str(d / f"feat-{name}.md"), str(d / "acceptance-contract.yaml"),
                            project_dir=str(root))


def item(kind="spec-authorized", **kw):
    it = {"id": "spec-authorized", "kind": kind, "note": "Satisfied only by an authorized block"}
    it.update(kw)
    return it


def run_lint(spec, root):
    return subprocess.run([sys.executable, LINT, str(spec), "--project-dir", str(root)],
                          capture_output=True, text=True)


# --------------------------------------------------------------------------- AC-LSA-1 / 5 ---

def test_predicate_truth_table():
    f = authz.legacy_unreferenced
    assert f(item())
    assert f(item(blocking=True))
    assert not f(item(blocking=False))
    assert not f(item(blocking="true"))
    assert not f(item(blocking=1))
    assert not f(item(spec_ref="specs/x/feat-x.md"))
    assert not f(item(spec_ref=None))
    assert not f(item(spec_ref=""))
    assert not f(item(kind="dependency-merged"))
    assert not f(None) and not f("x")


@pytest.mark.parametrize("extra", [{}, {"blocking": True}], ids=["blocking-absent", "blocking-true"])
def test_unreferenced_spec_authorized_does_not_gate_ready(ws, extra):
    mk(ws, "s", [item(**extra)])
    st = state(ws, "s")
    assert st[0] == "READY", st


def test_unreferenced_item_adds_no_reason_without_project_dir(ws, monkeypatch):
    mk(ws, "s", [item()])
    d = ws / "specs" / "s"
    monkeypatch.setattr(authz, "resolve_project_dir", lambda *a, **k: None)
    st = authz.spec_state(str(d / "feat-s.md"), str(d / "acceptance-contract.yaml"))
    assert st[0] == "READY", st


def test_nested_prerequisite_with_legacy_item_is_ready(ws):
    mk(ws, "p", [item()])
    mk(ws, "s", [item("spec-authorized", id="p1", spec_ref="specs/p/feat-p.md")])
    assert state(ws, "p")[0] == "READY"
    st = state(ws, "s")
    assert st[0] == "READY", st


# --------------------------------------------------------------------------- AC-LSA-4 / 5 ---

@pytest.mark.parametrize("extra", [{}, {"blocking": True}], ids=["blocking-absent", "blocking-true"])
def test_lint_prints_note_and_exits_zero(ws, extra):
    spec = mk(ws, "s", [item(**extra), item(id="second")])
    ok, findings = sl.lint_spec(str(spec), project_dir=str(ws))
    assert ok, findings
    assert not any("PREREQUISITE-UNCHECKABLE" in f for f in findings)
    r = run_lint(spec, ws)
    assert r.returncode == 0, r.stderr
    assert "PREREQUISITE-UNCHECKABLE" not in r.stderr
    lines = [l for l in r.stderr.splitlines() if l.startswith(NOTE)]
    assert lines == [
        f"{NOTE} 2 spec-authorized precondition(s) with no spec_ref do not gate Ready "
        f"(spec-authorized, second); add spec_ref if one names another spec"], r.stderr


def test_lint_prints_no_note_without_legacy_items(ws):
    spec = mk(ws, "s", [item(blocking=False)])
    r = run_lint(spec, ws)
    assert r.returncode == 0 and NOTE not in r.stderr


# --------------------------------------------------------------------- regression guards ---

@pytest.mark.parametrize("bad", ["", None, ["specs/p/feat-p.md"], 5, "docs/x.md", "specs/nope/feat-nope.md"],
                         ids=["empty", "null", "list", "number", "bad-path", "missing-file"])
def test_present_spec_ref_of_any_shape_stays_draft(ws, bad):
    mk(ws, "p")
    spec = mk(ws, "s", [item(id="p1", spec_ref=bad)])
    st = state(ws, "s")
    assert st[0] == "DRAFT", st
    assert any(r.startswith("prerequisite uncheckable:") for r in st[1]), st
    ok, findings = sl.lint_spec(str(spec), project_dir=str(ws))
    assert not ok and any(f.startswith("PREREQUISITE-UNCHECKABLE:") for f in findings)
    assert NOTE not in run_lint(spec, ws).stderr


def test_dependency_merged_without_spec_ref_stays_draft(ws):
    spec = mk(ws, "s", [item("dependency-merged", id="p1")])
    st = state(ws, "s")
    assert st[0] == "DRAFT" and any(r.startswith("prerequisite uncheckable:") for r in st[1]), st
    ok, findings = sl.lint_spec(str(spec), project_dir=str(ws))
    assert not ok and any(f.startswith("PREREQUISITE-UNCHECKABLE:") for f in findings)


def test_non_boolean_blocking_stays_draft(ws):
    mk(ws, "s", [item(blocking="true")])
    st = state(ws, "s")
    assert st[0] == "DRAFT", st


# --------------------------------------------------------------------------- AC-LSA-4 / 6 docs ---

def test_spec_review_says_note_is_not_a_finding():
    text = open(os.path.join(REPO_ROOT, "skills", "spec-review", "SKILL.md"), encoding="utf-8").read()
    assert "`NOTE:` line" in text and "not a finding" in text


def test_changelog_and_guide_describe_the_change():
    cl = open(os.path.join(REPO_ROOT, "CHANGELOG.md"), encoding="utf-8").read()
    head = re.split(r"^## v1\.25\.0 — [^\n]*\n", cl, maxsplit=1, flags=re.M)[1].split("\n## v", 1)[0]
    assert "LEGACY-PRECONDITION" in head
    guide = open(os.path.join(REPO_ROOT, "docs", "how-to", "upgrade-from-the-signing-model.md"),
                 encoding="utf-8").read()
    assert "LEGACY-PRECONDITION" in guide
