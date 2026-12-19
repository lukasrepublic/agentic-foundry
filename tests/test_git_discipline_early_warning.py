"""tests/test_git_discipline_early_warning.py: feat-foundry-git-discipline-hook-shrink.

Drives the shipped hook `hooks/foundry-git-discipline.sh` as a subprocess over real hook-JSON stdin.
One test class per acceptance criterion (AC-GDS-1 to -10 and -14). The doctor rows (AC-GDS-11, -12)
are in tests/test_doctor_merge_floor_tier.py; the ruleset template (AC-GDS-13) is in
tests/test_release_ruleset_template.py.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "hooks" / "foundry-git-discipline.sh"
BASE_PATH = os.environ.get("PATH", "/usr/bin:/bin")
HOME = os.environ.get("HOME", "/tmp")
OBS_FIELDS = ("guard", "evidence", "retryable", "remediation")


def run(cmd, *args, cwd=None, env_extra=None, path_prefix=None, stdin=None, timeout=60):
    """Run the hook once. `args` default to the shipped hooks.json argument `--protected main`."""
    if stdin is None:
        body = {"tool_input": {"command": cmd}}
        if cwd is not None:
            body["cwd"] = str(cwd)
        stdin = json.dumps(body)
    env = {"PATH": (str(path_prefix) + os.pathsep if path_prefix else "") + BASE_PATH, "HOME": HOME}
    env.update(env_extra or {})
    argv = ["/bin/bash", str(HOOK)] + list(args or ("--protected", "main"))
    return subprocess.run(argv, input=stdin, capture_output=True, text=True, env=env, timeout=timeout)


def assert_block(p):
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    out = json.loads(p.stdout)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    for field in OBS_FIELDS:
        assert field in out["observation"], field
    assert out["observation"]["guard"] == "git-discipline"
    assert len(p.stderr.strip().splitlines()) == 1, p.stderr
    return out


def assert_admit(p):
    assert p.returncode == 0, (p.returncode, p.stdout, p.stderr)
    assert p.stdout == ""


def _git(repo, *a):
    subprocess.run(["git", "-C", str(repo)] + list(a), check=True, capture_output=True,
                   env={"PATH": BASE_PATH, "HOME": HOME, "GIT_CONFIG_NOSYSTEM": "1"})


def make_repo(path, branch, upstream=None):
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x")
    _git(path, "checkout", "-q", "-b", branch)
    if upstream:
        _git(path, "config", "branch.%s.remote" % branch, "origin")
        _git(path, "config", "branch.%s.merge" % branch, "refs/heads/" + upstream)
    return path


@pytest.fixture
def feat_repo(tmp_path):
    return make_repo(tmp_path / "feat", "feat/x", upstream="feat/x")


@pytest.fixture
def main_repo(tmp_path):
    return make_repo(tmp_path / "main", "main")


@pytest.fixture
def release_repo(tmp_path):
    return make_repo(tmp_path / "rel", "release/1.27.0")


def shim(dirpath, name, body):
    dirpath.mkdir(parents=True, exist_ok=True)
    f = dirpath / name
    f.write_text("#!/bin/sh\n" + body + "\n")
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return f


# The corpus every shape check runs: blocks and admits of every clause.
CORPUS = [
    "git push -f origin main", "git push --force origin release/1.27.0", "git push -f",
    "git push --force-with-lease", "git branch -D main", "git push origin :main",
    "gh pr merge 1 --admin", "gh pr merge 1 --squash", "gh pr merge 1 --auto --squash", "gh pr checks 1",
    "/usr/bin/gh pr merge 1 --admin", "git commit --no-verify -m x", "rm -rf .git", "git filter-repo",
    "git status && git push -f origin feat/x", "echo hi",
]


class TestShape:
    """AC-GDS-1: size, no tokenizer import, no gh process, only bounded git queries."""

    def test_line_and_column_caps(self):
        lines = HOOK.read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 300, len(lines)
        assert max(len(ln) for ln in lines) <= 120

    def test_no_shell_scan_tokenizer(self):
        assert "foundry_shell_scan" not in HOOK.read_text(encoding="utf-8")

    def test_gh_on_path_is_never_started(self, tmp_path, feat_repo):
        log = tmp_path / "gh.log"
        bindir = tmp_path / "bin"
        shim(bindir, "gh", 'echo "$@" >> %s; exit 0' % log)
        for cmd in CORPUS:
            run(cmd, cwd=feat_repo, path_prefix=bindir)
        assert not log.exists(), log.read_text()

    def test_absolute_path_gh_is_never_started(self, tmp_path):
        log = tmp_path / "gh.log"
        gh = shim(tmp_path / "abs", "gh", 'echo "$@" >> %s; exit 0' % log)
        for tail in ("pr merge 1 --admin", "pr merge 1 --squash", "pr checks 1", "api repos/o/r/pulls/1/merge"):
            run("%s %s" % (gh, tail))
        assert not log.exists()

    def test_git_calls_are_only_bounded_read_queries(self, tmp_path, feat_repo):
        log = tmp_path / "git.log"
        real = shutil.which("git", path=BASE_PATH)
        bindir = tmp_path / "bin"
        shim(bindir, "git", 'echo "$* | $(env | grep -c ^GIT_)" >> %s; exec %s "$@"' % (log, real))
        for cmd in CORPUS:
            run(cmd, cwd=feat_repo, path_prefix=bindir, env_extra={"GIT_DIR": "/nonexistent", "GIT_TRACE": "1"})
        calls = log.read_text().splitlines()
        assert calls, "the no-destination pushes must read the current branch"
        for c in calls:
            argv, n_git_vars = c.rsplit(" | ", 1)
            assert argv.startswith(("symbolic-ref", "config --get ")), argv
            assert n_git_vars.strip() == "0", c

    def test_slow_git_is_cut_off(self, tmp_path, feat_repo):
        bindir = tmp_path / "bin"
        shim(bindir, "git", "sleep 6; exit 0")
        t0 = time.monotonic()
        p = run("git push --force-with-lease", cwd=feat_repo, path_prefix=bindir)
        assert time.monotonic() - t0 < 9
        assert_block(p)


class TestForcePush:
    """AC-GDS-2: force pushes to protected branches, --all/--mirror, and no-destination pushes."""

    @pytest.mark.parametrize("flag", ["-f", "--force", "--force-with-lease", "--force-with-lease=main:abc",
                                      "--force-if-includes", "--forc", "--force-w", "-uf"])
    @pytest.mark.parametrize("branch", ["main", "release/1.27.0"])
    def test_force_spelling_to_protected(self, flag, branch):
        assert_block(run("git push %s origin %s" % (flag, branch)))

    @pytest.mark.parametrize("cmd", [
        "git push origin +main", "git push origin main -f", "git push origin feat:refs/heads/main --force",
        "git push --all -f origin", "git push --mirror origin", "/usr/bin/git push -f origin main",
        "GIT_DIR=/x git push -f", "git -C /tmp/elsewhere push -f", "git --git-dir=/x/.git push -f",
        "git --work-tree /x push -f",
        # review of #406: tags, branches and prune, git's abbreviations of the wide options, heads/<b>
        "git push -f origin --tags", "git push -f origin --branches", "git push -f origin --prune",
        "git push -f origin --al", "git push --mirro origin", "git push -f origin feat:heads/main",
    ])
    def test_blocks(self, cmd, feat_repo):
        assert_block(run(cmd, cwd=feat_repo))

    @pytest.mark.parametrize("ref", ["HEAD", "@"])
    def test_head_and_at_resolve_to_current_branch(self, ref, main_repo, feat_repo):
        assert_block(run("git push -f origin %s" % ref, cwd=main_repo))
        assert_admit(run("git push -f origin %s" % ref, cwd=feat_repo))

    def test_explicit_feature_refspec_admits(self):
        assert_admit(run("git push --force-with-lease origin feat/x"))

    def test_no_refspec_feature_branch_admits(self, feat_repo):
        assert_admit(run("git push --force-with-lease", cwd=feat_repo))

    def test_no_refspec_release_branch_blocks(self, release_repo):
        assert_block(run("git push -f", cwd=release_repo))

    def test_no_refspec_upstream_protected_blocks(self, tmp_path):
        repo = make_repo(tmp_path / "up", "feat/y", upstream="main")
        assert_block(run("git push -f", cwd=repo))

    @pytest.mark.parametrize("cmd", [
        "git push --force", "git push -f origin", "git push --force-with-lease=feat/x origin",
        "git rebase origin/main && git push --force-with-lease", "git add -A && git commit -m wip && git push -f",
        "(git push --force origin)",
    ])
    def test_no_refspec_feature_branch_forms_admit(self, cmd, feat_repo):
        assert_admit(run(cmd, cwd=feat_repo))

    @pytest.mark.parametrize("cmd", [
        'bash -c "git checkout main" && git push --force-with-lease', "./x.sh; git push -f",
        "gh pr checkout 7 && git push -f", "git rebase origin/main main && git push -f",
        "git stash branch main && git push --force", "git branch -u origin/main && git push -f",
        "HOME=/tmp git push -f", "git -c push.default=matching push -f", "cd ../other && git push -f",
    ])
    def test_earlier_clause_or_option_that_can_change_the_branch_blocks(self, cmd, feat_repo):
        assert_block(run(cmd, cwd=feat_repo))

    @pytest.mark.parametrize("key,value", [("remote.origin.mirror", "true"), ("remote.origin.push", "+refs/*:refs/*"),
                                           ("push.default", "matching")])
    def test_repo_config_that_decides_the_destination_blocks(self, feat_repo, key, value):
        _git(feat_repo, "config", key, value)
        assert_block(run("git push -f origin", cwd=feat_repo))

    def test_unreadable_repo_blocks(self, tmp_path):
        empty = tmp_path / "not-a-repo"
        empty.mkdir()
        assert_block(run("git push -f", cwd=empty))


class TestBranchDelete:
    """AC-GDS-3: deletion of a protected branch."""

    @pytest.mark.parametrize("cmd", [
        "git branch -D main", "git branch --delete --force main", "git branch -Df main", "git branch -df main",
        "git push --delete origin main", "git push -d origin release/1.27.0", "git push origin :main",
        "git update-ref -d refs/heads/release/1.27.0",
    ])
    def test_blocks(self, cmd):
        assert_block(run(cmd))

    def test_safe_delete_of_feature_branch_admits(self):
        assert_admit(run("git branch -d feat/x"))


class TestAdminMerge:
    """AC-GDS-4: `gh pr merge --admin` is the only merge refusal."""

    @pytest.mark.parametrize("cmd", [
        "gh pr merge 1 --admin", "gh pr merge 1 --admin=true", "gh -R o/r pr merge 1 --admin",
        "gh --repo=o/r pr merge 1 --admin", "/usr/bin/gh pr merge 1 --admin", "gh pr merge 1 --body x --admin",
        "gh pr merge 1 '--admin'", 'gh pr merge 1 --ad"min"',   # review of #406: quoting does not hide it
    ])
    def test_blocks(self, cmd):
        assert_block(run(cmd))

    def test_remediation_names_route_and_operator_action(self):
        rem = assert_block(run("gh pr merge 7 --admin"))["observation"]["remediation"]
        assert "/foundry:merge-when-green 7" in rem
        assert "operator" in rem and "own terminal" in rem and "web interface" in rem

    @pytest.mark.parametrize("cmd", ["gh pr merge 1", 'gh pr merge 1 --body "--admin"'])
    def test_no_admin_token_no_block(self, cmd):
        assert_admit(run(cmd))


class TestHistoryOps:
    """AC-GDS-5: --no-verify, filter-repo/branch, rm -rf .git, and the strict-history opt-in."""

    @pytest.mark.parametrize("cmd", [
        "git commit --no-verify -m x", "git commit -anm x", "git filter-repo --path x", "git filter-branch",
        "rm -rf .git", "rm -Rf path/.git", "rm --recursive --force .git",
    ])
    def test_blocks(self, cmd):
        assert_block(run(cmd))

    @pytest.mark.parametrize("cmd", ["git reset --hard", "git rebase -i HEAD~2", "git rebase --interactive main"])
    def test_strict_history_only_with_switch(self, cmd):
        assert_admit(run(cmd))
        assert_block(run(cmd, "--protected", "main", "--strict-history"))


class TestFailClosed:
    """AC-GDS-6: no command admits; a failed or undecided decision step blocks."""

    @pytest.mark.parametrize("stdin", ["", "not json", json.dumps({"tool_input": {}}),
                                       json.dumps({"tool_input": {"command": 42}})])
    def test_no_recovered_command_admits(self, stdin):
        assert_admit(run(None, stdin=stdin))

    @pytest.mark.parametrize("body", ["exit 1", "exit 2", "exit 0", "echo ALLOW; exit 0"])
    def test_failing_decision_step_blocks(self, tmp_path, body):
        bindir = tmp_path / "bin"
        shim(bindir, "python3", body)
        assert_block(run("git push -f origin main", path_prefix=bindir))

    def test_slow_git_with_guarded_verb_blocks(self, tmp_path, feat_repo):
        bindir = tmp_path / "bin"
        shim(bindir, "git", "sleep 6")
        assert_block(run("git push -f", cwd=feat_repo, path_prefix=bindir))


class TestConfigSource:
    """AC-GDS-7: configuration comes only from the hook's arguments, and only widens."""

    def test_protected_argument_adds_a_branch(self):
        assert_admit(run("git push -f origin staging"))
        assert_block(run("git push -f origin staging", "--protected", "main,staging"))

    def test_unknown_argument_does_not_unblock(self):
        assert_block(run("git push -f origin main", "--allow-force", "--no-protect", "--protected=foo"))

    @pytest.mark.parametrize("arg", ["--protected=foo", "--protected", "--protected="])
    def test_main_and_release_stay_protected(self, arg):
        assert_block(run("git push -f origin main", arg, "foo"))
        assert_block(run("git push -f origin release/9.9.9", arg, "foo"))

    def test_environment_does_not_change_a_verdict(self, feat_repo):
        noisy = {"GIT_DIR": "/nonexistent", "GIT_WORK_TREE": "/", "CLAUDE_PLUGIN_ROOT": "/nonexistent",
                 "PYTHONPATH": "/nonexistent", "GH_REPO": "o/r", "FOUNDRY_ALLOW_FORCE": "1", "LC_ALL": "C"}
        for cmd in CORPUS:
            a = run(cmd, cwd=feat_repo)
            b = run(cmd, cwd=feat_repo, env_extra=noisy)
            assert (a.returncode, a.stdout) == (b.returncode, b.stdout), cmd


HEREDOC_MSG = "git commit -m \"$(cat <<'EOF'\nDon't add --no-verify here.\nEOF\n)\""
HEREDOC_FILE = ("cat > notes.md <<'EOF'\nNever run git push --force origin main.\n"
                "Never run gh pr merge 1 --admin.\nEOF")
ADMIT_LIST = [
    "git push origin feat/x",
    "git push --force-with-lease origin feat/x",
    "NO_REFSPEC",
    'git commit -m "a; gh pr merge 1"',
    'git commit -m "x && git push -f origin main"',
    HEREDOC_MSG,
    HEREDOC_FILE,
    "gh pr view 1",
    "gh pr checks 1",
    "gh pr merge 1 --squash",
    "gh pr merge 1 --auto --squash",
    'gh pr merge 1 --squash --body "no --admin here"',
    "python3 /plugin/scripts/foundry-merge-when-green.py 1",
]


class TestAdmitList:
    """AC-GDS-8: the pinned admit list."""

    @pytest.mark.parametrize("cmd", ADMIT_LIST)
    def test_admits(self, cmd, feat_repo):
        if cmd == "NO_REFSPEC":
            cmd = "git push --force-with-lease"
        assert_admit(run(cmd, cwd=feat_repo))


class TestParsingRules:
    """AC-GDS-9: clause and heredoc parsing, and the pinned honest limits."""

    def test_heredoc_body_not_scanned(self):
        assert_admit(run("cat <<EOF > f\ngit push -f origin main\nEOF\necho done"))

    def test_clause_after_heredoc_is_scanned(self):
        assert_block(run("cat <<A <<-B\nx\nA\n\tgh pr merge 1 --admin\n\tB\ngit push -f origin main"))

    def test_unterminated_opener_scans_the_rest(self):
        assert_block(run("cat <<EOF\ngit push -f origin main"))

    @pytest.mark.parametrize("first", ['echo "<<EOF"', 'cat <<< "x"'])
    def test_no_opener(self, first):
        assert_block(run(first + "\ngit push -f origin main\nEOF"))

    @pytest.mark.parametrize("cmd", ['bash -c "git push -f origin main"', 'eval "git push -f origin main"'])
    def test_honest_limits_admit(self, cmd):
        assert_admit(run(cmd))

    @pytest.mark.parametrize("cmd", ["true;git push -f origin main", "true&&git push -f origin main",
                                     "(git push -f origin main)", "sudo -u x git push -f origin main",
                                     "env A=b git push -f origin main", "time git push -f origin main 2>&1",
                                     "echo $(git push -f origin main)", "echo `git push -f origin main`",
                                     "git push $(cat r) --force main", "git commit $(cat a) --no-verify",
                                     "rm -rf $(pwd)/.git", "gi\\\nt push -f origin main",
                                     "git push -f origin main # don't"])
    def test_clause_and_wrapper_forms_block(self, cmd):
        assert_block(run(cmd))

    @pytest.mark.parametrize("cmd", ["cd ~/src/git && make", "echo git push -f origin main", "gitk --all",
                                     "git push origin main 2>&1 | tee log", "ls $(git rev-parse --show-toplevel)"])
    def test_benign_forms_admit(self, cmd):
        assert_admit(run(cmd))


class TestRemovals:
    """AC-GDS-10: removed tests, keys and sentences; the sole tokenizer importer; hooks.json unchanged."""

    def test_merge_verify_context_tests_removed(self):
        assert not (REPO / "tests" / "test_merge_verify_context.py").exists()

    def test_digest_pin_test_removed(self):
        name = "test_git_discipline_config_comment_is_honest" + "_and_body_byte_unchanged"
        hits = [p for p in (REPO / "tests").rglob("*.py") if name in p.read_text(encoding="utf-8")]
        assert not hits, hits

    def test_hook_comment_expectation_key_removed(self):
        text = (REPO / "tests" / "fixtures" / "release" / "cut-release-reconcile-sweep.yaml").read_text()
        assert "hook_comment_expectation" not in text

    def test_agents_md_has_no_digest_pin_sentence(self):
        text = (REPO / "AGENTS.md").read_text(encoding="utf-8")
        assert "digest-pinned" not in text and "executable content" not in text

    def test_cloud_guard_is_sole_importer(self):
        pat = re.compile(r"^\s*(import|from)\s+foundry_shell_scan\b", re.M)
        hits = []
        for p in REPO.rglob("*"):
            rel = p.relative_to(REPO).as_posix()
            if not p.is_file() or rel.startswith(("tests/", ".git/")) or rel == "CHANGELOG.md":
                continue
            try:
                if pat.search(p.read_text(encoding="utf-8")):
                    hits.append(rel)
            except (UnicodeDecodeError, OSError):
                continue
        assert hits == ["hooks/foundry-cloud-cli-exec-guard.sh"], hits

    def test_hooks_json_byte_identical(self):
        digest = hashlib.sha256((REPO / "hooks" / "hooks.json").read_bytes()).hexdigest()
        assert digest == "59e25a1a765e256f3bb7aeaa6c46c7c61535d1aacc606b17fd57816c6ac0dc7f"


EARLY = "This hook is an early warning, not enforcement."
CONTROL = "The server ruleset is the control."
UNREAD = ["heredoc bodies", "`bash -c`", "`sh -c`", "`eval`", "variable indirection", "aliases",
          "scripts that the command writes and then runs", "wrappers outside the closed list",
          "`ssh`", "`watch`", "`find -exec`", "`parallel`"]
OLD_CLAUSE_DOCS = ["docs/merge-floor.md", "docs/QUICKSTART.md", "docs/architecture.md", "docs/faq.md", "AGENTS.md",
                   "SECURITY.md", "skills/init/SKILL.md", "skills/merge-when-green/SKILL.md",
                   "skills/command-deck/SKILL.md", "skills/command-deck/tick-prompt.template.md",
                   "scripts/foundry_floor_controls.json", "workflows/release-wave.js",
                   "scripts/foundry-merge-when-green.py"]


def _hook_section():
    text = (REPO / "docs" / "merge-floor.md").read_text(encoding="utf-8")
    m = re.search(r"^### The git-discipline hook\n(.*?)(?=^#{2,3} )", text, re.M | re.S)
    assert m, "no section 'The git-discipline hook' in docs/merge-floor.md"
    return m.group(1)


def _flat(text):
    return re.sub(r"\s*\n\s*(?:#\s*)?", " ", text)


class TestDocsAndChangelog:
    """AC-GDS-14: the two sentences and the unread list, no stale wording, the changelog entry."""

    @pytest.mark.parametrize("source", ["hook", "merge-floor"])
    def test_sentences_and_unread_list(self, source):
        text = _flat(HOOK.read_text(encoding="utf-8") if source == "hook" else _hook_section())
        assert EARLY in text and CONTROL in text
        for item in UNREAD:
            assert item in text, item

    @pytest.mark.parametrize("rel", OLD_CLAUSE_DOCS)
    def test_no_stale_wording(self, rel):
        text = _flat((REPO / rel).read_text(encoding="utf-8"))
        for s in ("already admits", "already-permitted", "live `gh pr checks` query", "inert sink"):
            assert s not in text, (rel, s)

    def test_changelog_names_the_five_items(self):
        text = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
        m = re.search(r"^## v1\.27\.0 — [^\n]*\n(.*?)(?=^## )", text, re.M | re.S)
        assert m, "no unreleased section at the top of CHANGELOG.md"
        # the topmost released (dated) section; a `— Unreleased` patch section may sit above it
        first_released = re.search(r"^## v(?!.*— Unreleased$).*$", text, re.M)
        assert m.start() == first_released.start(), "the v1.27.0 section is not the topmost released section"
        sec = _flat(m.group(1))
        for item in ("live-checks clause", "`gh pr merge --admin`", "`merge-floor-tier`", "`merge-floor-token`",
                     "rulesets/tier-a-merge-floor-release-branches.json"):
            assert item in sec, item
