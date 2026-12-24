"""tests/test_doctor_managed_deny.py - feat-foundry-managed-git-deny, AC-MGD-8..11 (the `managed-deny` doctor row).

The row is called in process with a temporary system folder. `trusted_uid` is the uid of the test user,
because a temporary file is never owned by root; one test passes a different uid to show the owner check bites.
"""
from __future__ import annotations

import builtins
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys

import pytest

from conftest import REPO_ROOT

DOCTOR_PATH = os.path.join(REPO_ROOT, "scripts", "foundry-doctor.py")
TEMPLATE = json.load(open(os.path.join(REPO_ROOT, "managed-settings", "managed-settings.json")))["permissions"]["deny"]
HOWTO = "install-managed-git-deny.md"


@pytest.fixture
def doctor():
    spec = importlib.util.spec_from_file_location("foundry_doctor_managed_under_test", DOCTOR_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _folder(tmp_path, name="sys"):
    d = tmp_path / name
    (d / "managed-settings.d").mkdir(parents=True)
    os.chmod(d, 0o755)
    os.chmod(d / "managed-settings.d", 0o755)
    return d


def _write(path, deny=None, raw=None, key="deny"):
    path.write_text(raw if raw is not None else json.dumps({"permissions": {key: deny}}), encoding="utf-8")
    os.chmod(path, 0o644)
    return path


def _row(doctor, d, **kw):
    kw.setdefault("trusted_uid", os.getuid())
    return doctor.check_managed_deny(plugin_root=REPO_ROOT, managed_dir=str(d), **kw)



class TestMissing:
    def test_no_file_is_missing_and_names_the_how_to(self, doctor, tmp_path):
        ok, detail = _row(doctor, tmp_path / "nothing-here")
        assert ok is doctor.ADVISORY and detail.startswith("MISSING") and HOWTO in detail

    def test_empty_folder_is_missing(self, doctor, tmp_path):
        ok, detail = _row(doctor, _folder(tmp_path))
        assert ok is doctor.ADVISORY and detail.startswith("MISSING")

    def test_paths_for_darwin_and_linux(self, doctor, tmp_path, monkeypatch):
        assert doctor._MD_PATHS["Darwin"] == "/Library/Application Support/ClaudeCode"
        assert doctor._MD_PATHS["Linux"] == "/etc/claude-code"
        mac, lin = _folder(tmp_path, "mac"), _folder(tmp_path, "lin")
        _write(lin / "managed-settings.json", TEMPLATE)
        monkeypatch.setattr(doctor, "_MD_PATHS", {"Darwin": str(mac), "Linux": str(lin)})
        kw = dict(plugin_root=REPO_ROOT, trusted_uid=os.getuid())
        assert doctor.check_managed_deny(system="Darwin", **kw)[1].startswith("MISSING")
        assert doctor.check_managed_deny(system="Linux", **kw)[1].startswith("OK")

    def test_other_system_is_not_applicable_never_missing(self, doctor, tmp_path):
        ok, detail = doctor.check_managed_deny(plugin_root=REPO_ROOT, system="Windows")
        assert ok is None and detail.startswith("n/a") and "MISSING" not in detail

    def test_only_org_entries_is_missing(self, doctor, tmp_path):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", ["Bash(terraform apply *)"])
        ok, detail = _row(doctor, d)
        assert ok is doctor.ADVISORY and detail.startswith("MISSING")

    def test_template_strings_under_allow_is_missing(self, doctor, tmp_path):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", TEMPLATE, key="allow")
        ok, detail = _row(doctor, d)
        assert ok is doctor.ADVISORY and detail.startswith("MISSING")

    def test_row_is_rendered_by_the_doctor_run(self, doctor, tmp_path, monkeypatch, capsys):
        out = _run_main(doctor, tmp_path, monkeypatch, capsys)[1]
        assert re.search(r"^  \[adv \] managed-deny: MISSING", out, re.M)


class TestDrift:
    def test_partial_union_names_each_missing_entry(self, doctor, tmp_path):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", TEMPLATE[:-2])
        ok, detail = _row(doctor, d)
        assert ok is doctor.ADVISORY and detail.startswith("DRIFT")
        for e in TEMPLATE[-2:]:
            assert f"missing: {e}" in detail
        assert f"missing: {TEMPLATE[0]}" not in detail

    def test_invalid_json_main_file(self, doctor, tmp_path):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", raw="{not json")
        ok, detail = _row(doctor, d)
        assert detail.startswith("DRIFT") and "managed-settings.json: not valid JSON" in detail

    def test_invalid_dropin_file(self, doctor, tmp_path):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", TEMPLATE)
        _write(d / "managed-settings.d" / "10-bad.json", raw="[[[")
        ok, detail = _row(doctor, d)
        assert detail.startswith("DRIFT") and "10-bad.json: not valid JSON" in detail

    def test_non_object_json(self, doctor, tmp_path):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", raw="[1, 2]")
        ok, detail = _row(doctor, d)
        assert detail.startswith("DRIFT") and "not a JSON object" in detail

    def test_complete_union_plus_one_bad_dropin_is_drift(self, doctor, tmp_path):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", TEMPLATE)
        _write(d / "managed-settings.d" / "99-bad.json", raw="nope")
        ok, detail = _row(doctor, d)
        # The doctor shortens the detail line, and a long temporary path (a parallel run) can cut the
        # file extension, so check the stem and the reason, not the full file name.
        assert detail.startswith("DRIFT") and "99-bad" in detail and "missing:" not in detail
        assert "not valid JSON" in detail or "1 file problem(s)" in detail

    def test_file_not_owned_by_root(self, doctor, tmp_path):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", TEMPLATE)
        ok, detail = _row(doctor, d, trusted_uid=os.getuid() + 1)
        assert detail.startswith("DRIFT") and "not owned by root" in detail and "managed-settings.json" in detail

    @pytest.mark.parametrize("mode", [0o664, 0o646])
    def test_group_or_world_writable_file(self, doctor, tmp_path, mode):
        d = _folder(tmp_path)
        f = _write(d / "managed-settings.json", TEMPLATE)
        os.chmod(f, mode)
        ok, detail = _row(doctor, d)
        assert detail.startswith("DRIFT") and "managed-settings.json: group-writable or world-writable" in detail

    def test_group_writable_parent_folder(self, doctor, tmp_path):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", TEMPLATE)
        os.chmod(d, 0o775)
        ok, detail = _row(doctor, d)
        assert detail.startswith("DRIFT") and f"{d}: group-writable or world-writable" in detail

    def test_symlink_out_of_the_system_folder(self, doctor, tmp_path):
        d = _folder(tmp_path)
        elsewhere = _write(tmp_path / "elsewhere.json", TEMPLATE)
        os.symlink(elsewhere, d / "managed-settings.json")
        ok, detail = _row(doctor, d)
        assert detail.startswith("DRIFT") and "symbolic link out of the system folder" in detail

    def test_symlink_inside_the_folder_is_allowed(self, doctor, tmp_path):
        d = _folder(tmp_path)
        real = _write(d / "managed-settings.d" / "real.json", TEMPLATE)
        os.symlink(real, d / "managed-settings.json")
        ok, detail = _row(doctor, d)
        assert detail.startswith("OK")


class TestOk:
    def test_full_file_is_ok(self, doctor, tmp_path):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", TEMPLATE)
        ok, detail = _row(doctor, d)
        assert ok is True and detail.startswith("OK")

    def test_entries_split_across_file_and_dropin_is_ok(self, doctor, tmp_path):
        d = _folder(tmp_path)
        half = len(TEMPLATE) // 2
        _write(d / "managed-settings.json", TEMPLATE[:half])
        _write(d / "managed-settings.d" / "20-foundry.json", TEMPLATE[half:])
        ok, detail = _row(doctor, d)
        assert ok is True and detail.startswith("OK")

    def test_extra_organisation_entry_does_not_change_ok(self, doctor, tmp_path):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", TEMPLATE + ["Bash(terraform apply *)"])
        ok, detail = _row(doctor, d)
        assert ok is True and detail.startswith("OK")

    def test_one_entry_removed_is_drift(self, doctor, tmp_path):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", TEMPLATE[1:])
        ok, detail = _row(doctor, d)
        assert detail.startswith("DRIFT") and f"missing: {TEMPLATE[0]}" in detail


def _run_main(doctor, tmp_path, monkeypatch, capsys, row=None, args=()):
    proj = tmp_path / "proj"
    (proj / ".claude").mkdir(parents=True, exist_ok=True)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(sys, "argv", ["foundry-doctor.py", *args])
    empty = tmp_path / "no-managed-folder"
    monkeypatch.setattr(doctor, "_MD_PATHS", {"Darwin": str(empty), "Linux": str(empty)})
    if row is not None:
        monkeypatch.setattr(doctor, "check_managed_deny", lambda **kw: row)
    code = 0
    try:
        doctor.main()
    except SystemExit as e:
        code = e.code or 0
    cap = capsys.readouterr()
    out = cap.out + cap.err
    verdict = [ln for ln in out.splitlines() if ln in ("DOCTOR-GREEN", "DOCTOR-RED")]
    return code, out, verdict


class TestRowSafety:
    def test_missing_leaves_verdict_and_exit_unchanged(self, doctor, tmp_path, monkeypatch, capsys):
        base = _run_main(doctor, tmp_path, monkeypatch, capsys, row=(True, "OK; stub"))
        with_row = _run_main(doctor, tmp_path, monkeypatch, capsys, row=(doctor.ADVISORY, "MISSING; stub"))
        assert with_row[0] == base[0] and with_row[2] == base[2]

    def test_drift_leaves_verdict_and_exit_unchanged(self, doctor, tmp_path, monkeypatch, capsys):
        base = _run_main(doctor, tmp_path, monkeypatch, capsys, row=(True, "OK; stub"))
        with_row = _run_main(doctor, tmp_path, monkeypatch, capsys, row=(doctor.ADVISORY, "DRIFT; stub"))
        assert with_row[0] == base[0] and with_row[2] == base[2]

    def test_a_crashing_row_leaves_verdict_unchanged(self, doctor, tmp_path, monkeypatch, capsys):
        base = _run_main(doctor, tmp_path, monkeypatch, capsys, row=(True, "OK; stub"))

        def boom(**kw):
            raise RuntimeError("boom")
        monkeypatch.setattr(doctor, "check_managed_deny", boom)
        code, out, verdict = _run_main(doctor, tmp_path, monkeypatch, capsys, row=None)
        assert verdict == base[2]

    def test_opens_files_read_only_and_only_at_managed_paths_and_template(self, doctor, tmp_path, monkeypatch):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", TEMPLATE)
        _write(d / "managed-settings.d" / "x.json", ["Bash(x *)"])
        opened = []
        real_open = builtins.open

        def spy(file, mode="r", *a, **k):
            opened.append((os.fspath(file), mode))
            return real_open(file, mode, *a, **k)
        monkeypatch.setattr(builtins, "open", spy)
        assert _row(doctor, d)[1].startswith("OK")
        template = os.path.join(REPO_ROOT, "managed-settings", "managed-settings.json")
        assert opened
        for path, mode in opened:
            assert set(mode) <= set("rbt"), (path, mode)
            assert path == template or path.startswith(str(d)), path

    def test_no_network_and_no_subprocess(self, doctor, tmp_path, monkeypatch):
        d = _folder(tmp_path)
        _write(d / "managed-settings.json", TEMPLATE[:3])

        def forbid(*a, **k):
            raise AssertionError("the managed-deny row must not use the network or start a process")
        monkeypatch.setattr(socket, "socket", forbid)
        monkeypatch.setattr(socket, "create_connection", forbid)
        monkeypatch.setattr(subprocess, "Popen", forbid)
        monkeypatch.setattr(subprocess, "run", forbid)
        monkeypatch.setattr(os, "system", forbid)
        assert _row(doctor, d)[1].startswith("DRIFT")
        assert _row(doctor, tmp_path / "none")[1].startswith("MISSING")

    def test_row_is_advisory_never_a_failure(self, doctor, tmp_path):
        for d in (tmp_path / "none", _folder(tmp_path)):
            ok, _ = _row(doctor, d)
            assert ok is not False
