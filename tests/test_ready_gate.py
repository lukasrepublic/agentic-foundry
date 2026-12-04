"""spec-first-r1 — readiness replaces authorization (foundry_authz.is_ready / spec_state).

READY = spec + contract exist, the Definition of Ready passes (validate_spec_contract), and both are
committed. No hash comparison, no signature: an edited, committed spec stays READY (the "no reconcile"
rule), and a legacy `authorized:` trailer is ignored.
"""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)

import foundry_authz as fa  # noqa: E402
import foundry_contract as fc  # noqa: E402


def _git(d, *args):
    return subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, check=True)


@pytest.fixture
def repo(tmp_path):
    d = str(tmp_path)
    _git(d, "init", "-q")
    _git(d, "config", "user.email", "t@t")
    _git(d, "config", "user.name", "t")
    return d


def _atom(d, covered=True):
    spec = os.path.join(d, "feat-x.md")
    contract = os.path.join(d, "acceptance-contract.yaml")
    with open(spec, "w") as f:
        f.write("# X\n\n<!-- normative -->\n- **AC-X-1** (Requirement): x holds.\n<!-- /normative -->\n")
    cps = ('checkpoints:\n  - {ac_id: AC-X-1, surface: "cli:x", locator: "true", '
           'expect: {op: matches, value: "x", baseline: pre-change}}\n') if covered else "checkpoints: []\n"
    with open(contract, "w") as f:
        f.write(f'spec_ref: feat-x.md\nspec_sha256: "{fc.spec_sha256(spec)}"\n'
                'scope:\n  allowed_paths: ["dummy/**"]\n' + cps)
    return spec, contract


def _commit(d, msg="c"):
    _git(d, "add", "-A")
    _git(d, "commit", "-q", "-m", msg)


def test_uncommitted_valid_spec_is_draft(repo):
    spec, contract = _atom(repo)
    state, reasons = fa.spec_state(spec, contract)
    assert state == fa.DRAFT and any("not committed" in r for r in reasons), reasons
    assert fa.is_ready(spec, contract) is False


def test_committed_dor_failure_is_draft_with_reason(repo):
    spec, contract = _atom(repo, covered=False)
    _commit(repo)
    state, reasons = fa.spec_state(spec, contract)
    assert state == fa.DRAFT
    assert any("Definition of Ready failed" in r for r in reasons), reasons


def test_missing_contract_is_draft(repo):
    spec, contract = _atom(repo)
    os.remove(contract)
    assert fa.spec_state(spec, contract)[0] == fa.DRAFT


def test_committed_valid_spec_is_ready_and_alias_agrees(repo):
    spec, contract = _atom(repo)
    _commit(repo)
    assert fa.spec_state(spec, contract)[0] == fa.READY
    assert fa.is_ready(spec, contract) is True
    assert fa.is_authorized(spec, contract) is True


def test_edited_committed_spec_stays_ready_no_resign(repo):
    spec, contract = _atom(repo)
    _commit(repo)
    with open(spec, "a") as f:
        f.write("\nMore text.\n")
    with open(spec, "r+") as f:
        t = f.read().replace("x holds", "x holds and is documented")
        f.seek(0)
        f.truncate()
        f.write(t)
    _commit(repo, "edit")
    assert fa.is_ready(spec, contract) is True


def test_legacy_authorized_trailer_with_wrong_hash_is_ignored(repo):
    spec, contract = _atom(repo)
    with open(contract, "a") as f:
        f.write(f"{fc.SENTINEL}\nauthorized:\n  operator_id: op\n  authorized_at: 2026-01-01T00:00:00Z\n"
                f"  auth_seq: 1\n  spec_sha256: {'ab' * 32}\n  contract_sha256: {'cd' * 32}\n"
                "  merge_autonomy_mode: lean\n")
    _commit(repo)
    assert fa.is_ready(spec, contract) is True


def test_committed_spec_with_uncommitted_edit_is_draft(repo):
    """review:340 Risk: 'has git history' is not 'is committed' — a dirty working copy is DRAFT."""
    spec, contract = _atom(repo)
    _commit(repo)
    with open(spec, "a") as f:
        f.write("\nUncommitted edit.\n")
    state, reasons = fa.spec_state(spec, contract)
    assert state == fa.DRAFT and any("not committed" in r for r in reasons), reasons
    _commit(repo, "commit the edit")
    assert fa.is_ready(spec, contract) is True
