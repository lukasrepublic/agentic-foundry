"""Hardening follow-ups from the 1.25 and 1.26 reviews (AC-HFU-1 to AC-HFU-7).

Charter: workspace `.foundry/command-deck/rnst/charter-foundry-hardening-followups.md`.
"""
from __future__ import annotations

import os
import sys

import pytest
import yaml

from conftest import REPO_ROOT, load_module
from test_outcome_writers import (SPEC_NAME, audit, audit_rows, events, finding, make_spec,
                                  review_dir, write_findings)

SCRIPTS = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import foundry_outcome_writers as ow  # noqa: E402
import foundry_outcomes as fo  # noqa: E402

fc = load_module("scripts/foundry_contract.py", "foundry_contract")
sl = load_module("scripts/foundry-spec-lint.py", "foundry_spec_lint_hfu")


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)


@pytest.fixture
def proj(tmp_path):
    return tmp_path / "proj"


def _refused(proj, p, needle=None):
    assert p.returncode == 1, (p.stdout, p.stderr)
    last = p.stderr.splitlines()[-1]
    assert last.startswith("FAIL: review-dir:"), p.stderr
    if needle:
        assert needle in last, last
    assert audit_rows(proj) == []
    assert events(proj) == []


# ------------------------------------------------------------------------ AC-HFU-1 / 2
def test_mixed_case_request_for_a_lowercase_dir_is_refused(proj):
    lower = "feat-case-demo"
    spec = make_spec(proj, "Feat-Case-Demo")
    write_findings(os.path.join(review_dir(proj, lower), "round-1.json"), [finding("F1")])
    asked = review_dir(proj, "Feat-Case-Demo")
    _refused(proj, audit(proj, spec, "--review-dir", asked), "exact-case")


def test_exact_case_dir_is_accepted(proj):
    spec = make_spec(proj)
    write_findings(os.path.join(review_dir(proj), "round-1.json"), [finding("F1")])
    p = audit(proj, spec, "--review-dir", review_dir(proj))
    assert p.returncode == 0, p.stderr


@pytest.mark.parametrize("name", ["con", "COM3", "Nul", "lpt9", "AUX", "prn"])
def test_device_names_are_refused(proj, name):
    spec = make_spec(proj, name)
    write_findings(os.path.join(review_dir(proj, name), "round-1.json"), [finding("F1")])
    _refused(proj, audit(proj, spec, "--review-dir", review_dir(proj, name)), "device name")


def test_console_is_accepted(proj):
    spec = make_spec(proj, "console")
    write_findings(os.path.join(review_dir(proj, "console"), "round-1.json"), [finding("F1")])
    p = audit(proj, spec, "--review-dir", review_dir(proj, "console"))
    assert p.returncode == 0, p.stderr


# ------------------------------------------------------------------------ AC-HFU-3
def _home(monkeypatch, tmp_path, config):
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True, exist_ok=True)
    if config is not None:
        (home / ".ssh" / "config").write_bytes(config if isinstance(config, bytes) else config.encode())
    monkeypatch.setenv("HOME", str(home))

    def boom(*a, **kw):
        raise AssertionError("no process may start")
    monkeypatch.setattr(ow.subprocess, "run", boom)
    monkeypatch.setattr(ow.subprocess, "Popen", boom)


def test_host_line_with_other_patterns_and_ssh_github_com(monkeypatch, tmp_path):
    _home(monkeypatch, tmp_path, "Host gh-work other\n  HostName ssh.github.com\n")
    assert ow._is_github_host("gh-work") is True
    assert ow._is_github_host("OTHER") is True


def test_equals_form_and_quoted_value(monkeypatch, tmp_path):
    _home(monkeypatch, tmp_path, 'host = gh-q\n  hostname="github.com"\n')
    assert ow._is_github_host("gh-q") is True


def test_hostname_under_a_later_match_block_is_not_credited(monkeypatch, tmp_path):
    _home(monkeypatch, tmp_path, "Host gh-m\n  User git\nMatch host gh-m\n  HostName github.com\n")
    assert ow._is_github_host("gh-m") is False


def test_hostname_of_another_block_is_ignored(monkeypatch, tmp_path):
    _home(monkeypatch, tmp_path, "Host a\n  HostName github.com\nHost b\n  HostName gitlab.example\n")
    assert ow._is_github_host("b") is False
    assert ow._is_github_host("a") is True


@pytest.mark.parametrize("pattern", ["*", "gh-*", "gh-?", "!gh-w"])
def test_wildcard_and_negated_patterns_give_false(monkeypatch, tmp_path, pattern):
    _home(monkeypatch, tmp_path, f"Host {pattern}\n  HostName github.com\n")
    assert ow._is_github_host("gh-w") is False


def test_missing_file_and_undecodable_bytes(monkeypatch, tmp_path):
    _home(monkeypatch, tmp_path, None)
    assert ow._is_github_host("gh-w") is False
    _home(monkeypatch, tmp_path, b"# \xff\xfe\nHost gh-w\n  HostName github.com\n")
    assert ow._is_github_host("gh-w") is True


def test_github_com_needs_no_file(monkeypatch, tmp_path):
    _home(monkeypatch, tmp_path, None)
    assert ow._is_github_host("GitHub.com") is True


# ------------------------------------------------------------------------ AC-HFU-4
def test_version_shapes():
    for ok in ("1.26.0", "r28-workspace-migration-cleanup-sweep", "v" * 64):
        assert fo.sanitize_string(ok, "version") == (ok, False)


def test_mixed_case_random_token_under_version_is_redacted():
    tok = "aB3xK9mQ2zLp7WvR4tYn8HcD5fGj1sUe6oXi0bNk"
    assert len(tok) == 40
    assert fo.sanitize_string(tok, "version") == ("[redacted]", True)
    split = "-".join(tok[i:i + 5] for i in range(0, 40, 5))
    assert fo.sanitize_string(split, "version") == ("[redacted]", True)


def test_long_version_value_gets_whole_value_steps():
    text, red = fo.sanitize_string("abcdefghijklmnopqrstuvwxyz0123456789-abcdefghijklmnopqrstuvwxyz0123456789",
                                   "version")
    assert red is True


def test_other_identifier_keys_keep_their_rule():
    assert fo.sanitize_string("release-1.2.3", "release") == ("release-1.2.3", False)


# ------------------------------------------------------------------------ AC-HFU-5
def test_check_reports_too_few_keys():
    errs = []
    fo._check({}, {"type": "object", "minProperties": 1}, "$", errs)
    assert errs and "too few keys" in errs[0]
    errs = []
    fo._check({"a": 1}, {"type": "object", "minProperties": 1}, "$", errs)
    assert errs == []


def test_empty_stage_times_event_is_refused():
    errs = fo.validate_event({
        "schema_version": 1, "event_id": "evt_" + "a" * 32, "ts": "2026-01-01T00:00:00Z",
        "type": "merge.result", "source": "t", "provenance": {},
        "data": {"stage_times": {}}})
    assert errs


# ------------------------------------------------------------------------ AC-HFU-6
def _lint_note(monkeypatch, ids):
    items = [{"id": i, "kind": "spec-authorized"} for i in ids]
    monkeypatch.setattr(sl, "_read_sibling_contract", lambda p: (True, {"preconditions": items}))
    monkeypatch.setattr(sl.fa, "gated_preconditions", lambda c: c["preconditions"])
    monkeypatch.setattr(sl.fa, "legacy_unreferenced", lambda p: True)
    (line,) = sl._legacy_precondition_notes("x.md")
    return line


def test_note_replaces_control_characters(monkeypatch):
    line = _lint_note(monkeypatch, ["a\x1b[31mb\nc"])
    assert "\x1b" not in line and "\n" not in line
    assert "a?[31mb?c" in line


def test_note_cuts_a_long_id(monkeypatch):
    line = _lint_note(monkeypatch, ["z" * 200])
    assert "z" * 64 in line and "z" * 65 not in line


def test_note_prints_ten_ids_and_an_ellipsis(monkeypatch):
    line = _lint_note(monkeypatch, [f"id{n:02d}" for n in range(12)])
    assert "id09" in line and "id10" not in line and "…" in line
    assert "…" not in _lint_note(monkeypatch, [f"id{n:02d}" for n in range(10)])


# ------------------------------------------------------------------------ AC-HFU-7
def _contract_bytes(extra):
    doc = {
        "spec_ref": "specs/x/feat-x.md", "spec_sha256": "0" * 64,
        "scope": {"allowed_paths": ["scripts/foo.py"]},
        "checkpoints": [{"ac_id": "AC-T-1", "surface": "test:t.py", "locator": "t.py::t",
                         "expect": {"op": "count_gte", "value": 1, "baseline": "pre-change"}}],
    }
    doc.update(extra)
    return yaml.safe_dump(doc, sort_keys=False).encode()


def test_unknown_top_level_key_refused_without_jsonschema(monkeypatch):
    monkeypatch.setitem(sys.modules, "jsonschema", None)
    ok, errors, _w = fc.validate_contract_bytes(_contract_bytes({"bogus_key": 1}))
    assert "schema: unknown top-level key 'bogus_key'" in errors
    _ok, errors, _w = fc.validate_contract_bytes(_contract_bytes({}))
    assert not any("unknown top-level key" in e for e in errors)


def test_unreadable_schema_is_one_error(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "jsonschema", None)
    monkeypatch.setattr(fc, "_schema_path", lambda: str(tmp_path / "missing.json"))
    _ok, errors, _w = fc.validate_contract_bytes(_contract_bytes({"bogus_key": 1}))
    assert errors.count("schema: the contract schema is unreadable") == 1
    assert not any("unknown top-level key" in e for e in errors)


# --- security review of PR 387: bounded regular-file read; `key = value` spacing -------------------
def _home_with_config(tmp_path, monkeypatch, text=None, fifo=False):
    ssh = tmp_path / ".ssh"
    ssh.mkdir(parents=True, exist_ok=True)
    cfg = ssh / "config"
    if fifo:
        os.mkfifo(cfg)
    elif text is not None:
        cfg.write_text(text)
    monkeypatch.setenv("HOME", str(tmp_path))
    return cfg


def test_spaced_equals_hostname_is_github(tmp_path, monkeypatch):
    import foundry_outcome_writers as ow2
    _home_with_config(tmp_path, monkeypatch, "Host gh-eq\n  HostName = github.com\n")
    assert ow2._is_github_host("gh-eq") is True


def test_fifo_config_does_not_block(tmp_path, monkeypatch):
    import foundry_outcome_writers as ow2
    if not hasattr(os, "mkfifo"):
        pytest.skip("no FIFOs here")
    _home_with_config(tmp_path, monkeypatch, fifo=True)
    assert ow2._is_github_host("gh-fifo") is False


def test_config_read_is_capped(tmp_path, monkeypatch):
    import foundry_outcome_writers as ow2
    filler = "# " + "x" * 1000 + "\n"
    _home_with_config(tmp_path, monkeypatch, filler * 1100 + "Host gh-late\n  HostName github.com\n")
    assert ow2._is_github_host("gh-late") is False
