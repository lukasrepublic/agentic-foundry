"""tests/test_arch_skills_doctor.py - feat-foundry-adoption-adopter-architecture-corpus.

AC-ARC-5 (the doctor row), AC-ARC-6 (read safety), AC-ARC-7 (exit invariance), AC-ARC-8 (back-compat).
The doctor runs in process, with the project dir and HOME pointed at temporary directories.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import signal
import sys

import pytest

from conftest import REPO_ROOT

DOCTOR_PATH = os.path.join(REPO_ROOT, "scripts", "foundry-doctor.py")

# Pinned from the pre-change tree: the ordered row names of a doctor run.
PRE_CHANGE_ROWS = [
    "python-deps", "manifest", "hooks", "skills-frontmatter", "stack-profile-lock", "operator-registry",
    "control-plane", "permissions-policy", "agent-teams", "branches", "statusline", "retired-artifacts",
    "infra-plugin", "outcome-ledger",
]
ROW = "architecture-skills"


def _load_doctor():
    spec = importlib.util.spec_from_file_location("foundry_doctor_arch_under_test", DOCTOR_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def doctor():
    return _load_doctor()


def _project(tmp_path, repos):
    proj = tmp_path / "proj"
    (proj / ".claude").mkdir(parents=True)
    (proj / ".claude" / "foundry-project.json").write_text(json.dumps({"repos": repos}), encoding="utf-8")
    return proj


def _skill(repo, dirname, text=None, name=None, description="Rules for a layer."):
    d = repo / ".claude" / "skills" / dirname
    d.mkdir(parents=True, exist_ok=True)
    if text is None:
        text = f"---\nname: {name or dirname}\ndescription: {description}\n---\n\nBody.\n"
    (d / "SKILL.md").write_text(text, encoding="utf-8")
    return d


def _hosted(tmp_path, key="app"):
    proj = _project(tmp_path, {key: {"path": "../" + key}} if key else {})
    repo = tmp_path / (key or "app")
    repo.mkdir(exist_ok=True)
    return proj, repo


def _run(doctor, proj, tmp_path, monkeypatch, capsys, args=()):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(exist_ok=True)
    monkeypatch.setattr(sys, "argv", ["foundry-doctor.py", *args])
    code = 0
    try:
        doctor.main()
    except SystemExit as e:
        code = e.code or 0
    cap = capsys.readouterr()
    out = cap.out + cap.err
    rows = [m.group(1) for m in re.finditer(r"^  \[(?:ok |adv|XX |skip)\s?\] ([a-z-]+):", out, re.M)]
    verdict = [ln for ln in out.splitlines() if ln in ("DOCTOR-GREEN", "DOCTOR-RED")]
    return code, out, rows, verdict


def _row_block(out):
    lines = out.splitlines()
    for i, ln in enumerate(lines):
        if re.match(rf"^  \[(?:ok |adv)\s?\] {ROW}:", ln):
            block = [ln]
            for extra in lines[i + 1:]:
                if extra.startswith("           "):
                    block.append(extra)
                else:
                    break
            return "\n".join(block)
    return None


def _go(doctor, proj, tmp_path, monkeypatch, capsys, args=()):
    code, out, rows, verdict = _run(doctor, proj, tmp_path, monkeypatch, capsys, args)
    return code, out, rows, verdict, _row_block(out)


class TestDoctorRow:
    def test_healthy_repo_ok_with_key_and_count(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        _skill(repo, "arch-index")
        _skill(repo, "arch-layer-api")
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert block and block.startswith(f"  [ok ] {ROW}:")
        assert "app: 2 skills" in block

    def test_name_differs_from_directory(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        _skill(repo, "arch-one", name="arch-two")
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert block.startswith(f"  [adv ] {ROW}:") and "arch-one" in block

    def test_no_frontmatter_mapping(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        _skill(repo, "arch-plain", text="# Just a heading\n")
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert block.startswith(f"  [adv ] {ROW}:") and "arch-plain" in block

    def test_yaml_alias_in_frontmatter(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        _skill(repo, "arch-alias", text="---\nbase: &a x\nname: *a\ndescription: d\n---\n")
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert block.startswith(f"  [adv ] {ROW}:") and "arch-alias" in block and "alias" in block

    def test_missing_and_non_string_name(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        _skill(repo, "arch-noname", text="---\ndescription: d\n---\n")
        _skill(repo, "arch-intname", text="---\nname: 7\ndescription: d\n---\n")
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert block.startswith(f"  [adv ] {ROW}:")
        assert "arch-noname" in block and "arch-intname" in block

    def test_directory_without_skill_md_not_counted(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        _skill(repo, "arch-index")
        (repo / ".claude" / "skills" / "empty-dir").mkdir()
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert "app: 1 skills" in block and "empty-dir" not in block

    def test_more_than_200_skills_capped(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        for i in range(201):
            _skill(repo, f"s{i:03d}")
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert "app: 200 skills" in block and "1 more skills not checked" in block

    def test_raising_check_gives_adv(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        _skill(repo, "arch-index")

        def boom(_path):
            raise RuntimeError("boom")

        monkeypatch.setattr(doctor, "_arch_list_skills", boom)
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert block.startswith(f"  [adv ] {ROW}:")

    def test_row_is_not_a_run_call_site(self):
        with open(DOCTOR_PATH, encoding="utf-8") as fh:
            src = fh.read()
        assert not re.search(r"_run\(\s*[\"']architecture-skills[\"']", src)

    def test_session_start_prints_finding_not_healthy_adv(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        _skill(repo, "arch-one", name="arch-two")
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys, args=("--session-start",))
        assert block and block.startswith(f"  [adv ] {ROW}:")
        healthy_tmp = tmp_path / "second"
        healthy_tmp.mkdir()
        proj2, repo2 = _hosted(healthy_tmp)
        _skill(repo2, "arch-index")
        _, out, _, _, block2 = _go(doctor, proj2, healthy_tmp, monkeypatch, capsys, args=("--session-start",))
        assert f"[adv ] {ROW}" not in out


class TestDoctorReadSafety:
    def test_symlinked_skill_directory_not_counted(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        real = _skill(repo, "arch-index")
        os.symlink(real, repo / ".claude" / "skills" / "arch-link")
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert "app: 1 skills" in block and "arch-link" not in block

    def test_symlinked_skill_md_not_followed(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        target = tmp_path / "outside.md"
        target.write_text("---\nname: arch-sym\ndescription: d\n---\n")
        d = repo / ".claude" / "skills" / "arch-sym"
        d.mkdir(parents=True)
        os.symlink(target, d / "SKILL.md")
        opened = []
        real_open = os.open

        def rec(path, *a, **k):
            opened.append(str(path))
            return real_open(path, *a, **k)

        monkeypatch.setattr(os, "open", rec)
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert not any(p.endswith("arch-sym/SKILL.md") or p == str(target) for p in opened)
        assert block.startswith(f"  [adv ] {ROW}:") and "arch-sym" in block

    def test_fifo_skill_md_never_opened(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        d = repo / ".claude" / "skills" / "arch-fifo"
        d.mkdir(parents=True)
        os.mkfifo(d / "SKILL.md")
        opened = []
        real_open = os.open

        def rec(path, *a, **k):
            opened.append(str(path))
            return real_open(path, *a, **k)

        monkeypatch.setattr(os, "open", rec)
        signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError("doctor blocked on a FIFO")))
        signal.alarm(5)
        try:
            *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        finally:
            signal.alarm(0)
        assert not any(p.endswith("arch-fifo/SKILL.md") for p in opened)
        assert block.startswith(f"  [adv ] {ROW}:") and "arch-fifo" in block

    def test_large_file_read_to_65536_bytes_only(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        text = "---\nname: arch-big\ndescription: d\n---\n" + ("x" * 70000)
        assert len(text.encode()) >= 70000
        _skill(repo, "arch-big", text=text)
        fds, total = {}, [0]
        real_open, real_read = os.open, os.read

        def rec_open(path, *a, **k):
            fd = real_open(path, *a, **k)
            if str(path).endswith("arch-big/SKILL.md"):
                fds[fd] = True
            return fd

        def rec_read(fd, n):
            data = real_read(fd, n)
            if fd in fds:
                total[0] += len(data)
            return data

        monkeypatch.setattr(os, "open", rec_open)
        monkeypatch.setattr(os, "read", rec_read)
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert 0 < total[0] <= 65536
        assert block.startswith(f"  [ok ] {ROW}:")

    def test_python_tag_not_constructed(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        marker = tmp_path / "constructed"
        _skill(repo, "arch-tag", text=f"---\nname: !!python/object/apply:os.mkdir [{str(marker)!r}]\n---\n")
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert not marker.exists()
        assert block.startswith(f"  [adv ] {ROW}:") and "arch-tag" in block

    def test_bidi_name_not_printed_but_counted(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        _skill(repo, "arch-bidi", text='---\nname: "arch\u202ebidi"\ndescription: d\n---\n')
        code, out, rows, verdict, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert "\u202e" not in out
        assert block.startswith(f"  [adv ] {ROW}:") and "1 names not printable" in block

    def test_long_directory_name_not_printed_but_counted(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        long_name = "d" * 201
        _skill(repo, long_name)
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert long_name not in block and "1 names not printable" in block

    def test_unsafe_repo_key_not_printed_but_counted(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path, key="bad key")
        _skill(repo, "arch-index")
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert "bad key" not in block and "1 names not printable" in block

    def test_all_safe_names_no_unprintable_line(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        _skill(repo, "arch-index")
        *_, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert "names not printable" not in block


class TestDoctorExitInvariance:
    def _compare(self, doctor, tmp_path, monkeypatch, capsys, make_repo, expect_mark, patch_raise=False):
        proj, repo = _hosted(tmp_path)
        make_repo(repo)
        if patch_raise:
            def boom(_path):
                raise RuntimeError("boom")
            monkeypatch.setattr(doctor, "_arch_list_skills", boom)
        code, out, rows, verdict, block = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert block.startswith(f"  [{expect_mark}] {ROW}:"), block
        # Same project without the hosted repo's skills.
        import shutil
        shutil.rmtree(repo / ".claude" / "skills")
        code2, out2, rows2, verdict2, block2 = _go(doctor, proj, tmp_path, monkeypatch, capsys)
        assert block2 is None
        assert code == code2 and verdict == verdict2

    def test_ok_row(self, doctor, tmp_path, monkeypatch, capsys):
        self._compare(doctor, tmp_path, monkeypatch, capsys, lambda r: _skill(r, "arch-index"), "ok ")

    def test_adv_row(self, doctor, tmp_path, monkeypatch, capsys):
        self._compare(doctor, tmp_path, monkeypatch, capsys, lambda r: _skill(r, "arch-a", name="arch-b"), "adv ")

    def test_raising_check(self, doctor, tmp_path, monkeypatch, capsys):
        self._compare(doctor, tmp_path, monkeypatch, capsys, lambda r: _skill(r, "arch-index"), "adv ",
                      patch_raise=True)


class TestDoctorBackCompat:
    def _assert_none(self, doctor, proj, tmp_path, monkeypatch, capsys, args=()):
        code, out, rows, verdict = _run(doctor, proj, tmp_path, monkeypatch, capsys, args)
        assert ROW not in rows and _row_block(out) is None
        assert rows == PRE_CHANGE_ROWS

    def test_no_repos(self, doctor, tmp_path, monkeypatch, capsys):
        self._assert_none(doctor, _project(tmp_path, {}), tmp_path, monkeypatch, capsys)

    def test_workspace_self_entry_only(self, doctor, tmp_path, monkeypatch, capsys):
        proj = _project(tmp_path, {"workspace": {"path": "."}})
        _skill(proj, "arch-index")  # skills in the project dir itself are not a hosted repo
        self._assert_none(doctor, proj, tmp_path, monkeypatch, capsys)

    def test_hosted_repo_without_skills_dir(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        (repo / ".claude").mkdir()
        self._assert_none(doctor, proj, tmp_path, monkeypatch, capsys)

    def test_skills_dir_is_symlink(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        real = tmp_path / "real-skills"
        (real / "arch-index").mkdir(parents=True)
        (real / "arch-index" / "SKILL.md").write_text("---\nname: arch-index\ndescription: d\n---\n")
        (repo / ".claude").mkdir()
        os.symlink(real, repo / ".claude" / "skills")
        self._assert_none(doctor, proj, tmp_path, monkeypatch, capsys)

    def test_claude_dir_is_symlink(self, doctor, tmp_path, monkeypatch, capsys):
        proj, repo = _hosted(tmp_path)
        real = tmp_path / "real-claude"
        (real / "skills" / "arch-index").mkdir(parents=True)
        (real / "skills" / "arch-index" / "SKILL.md").write_text("---\nname: arch-index\ndescription: d\n---\n")
        os.symlink(real, repo / ".claude")
        self._assert_none(doctor, proj, tmp_path, monkeypatch, capsys)

    def test_no_repos_session_start(self, doctor, tmp_path, monkeypatch, capsys):
        self._assert_none(doctor, _project(tmp_path, {}), tmp_path, monkeypatch, capsys, args=("--session-start",))
