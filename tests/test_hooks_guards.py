
"""Regression coverage for the live PreToolUse guards other than git-discipline, plus the
compact-reinject removal smoke (AC-SCW-14) and the uncovered hook selftests. These drive the real
shipped hooks:

- hooks/foundry-cloud-cli-exec-guard.sh via its hermetic `--eval` seam and real hook-JSON stdin.
- hooks/foundry-compact-reinject.sh via real `source: compact` hook-JSON stdin.
- hooks/foundry-cwd-enforce.sh (the write-jail) against real linked worktrees.
- The previously-uncovered hook selftests (env-reap / worktree-remove) as sentinel wrappers.

The git-discipline hook's coverage lives in tests/test_git_discipline_early_warning.py
(feat-foundry-git-discipline-hook-shrink).
"""
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

HOOKS = Path(__file__).resolve().parent.parent / "hooks"


def _run_hook(script, stdin_text="", extra_env=None, args=()):
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [str(HOOKS / script), *args],
        input=stdin_text, capture_output=True, text=True, env=env, timeout=60,
    )


# ---------------------------------------------------------------- cloud-cli-exec-guard
def _eval_guard(cmd, wrapper, tools="aws,kubectl,tofu,terraform,helm,argocd", exempt=""):
    p = _run_hook("foundry-cloud-cli-exec-guard.sh",
                  args=("--eval", cmd, wrapper, tools, exempt))
    return p.stdout.strip().splitlines()[-1] if p.stdout.strip() else f"rc={p.returncode}"


def test_cloud_guard_blocks_bare_cloud_cli():
    assert _eval_guard("aws s3 ls", wrapper="exec-wrapper run --").startswith("BLOCK")


def test_cloud_guard_allows_wrapped_invocation():
    assert _eval_guard("exec-wrapper run -- aws s3 ls", wrapper="exec-wrapper run --") == "ALLOW"


def test_cloud_guard_inert_without_wrapper():
    # No adopter wrapper configured => the guard is INERT by design (fail-inert, documented).
    assert _eval_guard("aws s3 ls", wrapper="") == "ALLOW"


# ==================================================================== AC-B32-3 ==================
# feat-foundry-bash32-parse-guard: the guard's command-position coverage over ALL ELEVEN members
# of SEPARATORS (line 235 — the code is authoritative; the guard's own header comment miscounts
# nine, omitting `)` and `}`), each row in the GLUED (no-whitespace) separator form — a spaced row
# still passes with the whole connector-normalization pass (lines 189-208) deleted, proving
# nothing about the defence that exists. This convicts the specific wrong "fix" for the
# bash-3.2 parse defect: dropping the backtick from SEPARATORS (or narrowing the set to the nine
# the stale header names), which would clear the parse error and silently widen the blind spot.
#
# The newline row is `\n` GLUED directly to the front of the guarded tool with nothing else
# before it (no separator preceding "x", unlike the other ten rows) — the shipped tokenizer
# (shlex, whitespace_split mode) treats an embedded "\n" purely as inter-token whitespace and
# never yields it as a standalone token, so a MID-command newline can never satisfy `is_sep`; this
# is a measured, pre-existing property of the unmodified evaluator (present before AND after this
# atom's parse-only fix — verified against the merge-base file), not something this atom may
# change (no behavioural change to any guard clause). A leading "\naws …" is still a literal,
# faithfully-glued newline-introduced command position (nothing between the separator and the
# adjacent token) and is what the shipped guard actually blocks on.
_SEPARATOR_MATRIX_GLUED = [
    ("&&", "true&&aws s3 ls"),
    ("||", "false||aws s3 ls"),
    (";", "true;aws s3 ls"),
    ("|", "echo hi|aws s3 ls"),
    ("&", "sleep.1&aws s3 ls"),
    ("(", "x(aws s3 ls)"),
    (")", "(true)aws s3 ls"),
    ("{", "x{aws s3 ls"),
    ("}", "true}aws s3 ls"),
    ("`", "x`aws s3 ls`"),
    ("\\n", "\naws s3 ls"),
]


@pytest.mark.parametrize("sep,cmd", _SEPARATOR_MATRIX_GLUED,
                         ids=[f"separator_matrix_glued[{sep}]" for sep, _ in _SEPARATOR_MATRIX_GLUED])
def test_separator_matrix_glued(sep, cmd):
    # Raw stdout, not the `_eval_guard` last-non-empty-LINE helper: the newline row's glued
    # separator is itself embedded (as `cmd`) inside the guard's own printed message, which would
    # otherwise corrupt a last-line split. The verdict word is always the message's FIRST token
    # (`cmd` is substituted only at the tail, after "Command: "), so a prefix check on raw stdout
    # is robust for every row, embedded newline included.
    p = _run_hook("foundry-cloud-cli-exec-guard.sh",
                  args=("--eval", cmd, "exec-wrapper run --", "aws,kubectl,tofu,terraform,helm,argocd", ""))
    assert p.stdout.startswith("BLOCK"), (
        f"separator {sep!r} (glued form {cmd!r}) did not BLOCK: stdout={p.stdout!r} stderr={p.stderr!r}"
    )
    assert p.returncode == 2, p.stdout + p.stderr


# ==================================================================== AC-B32-11 =================
# feat-foundry-bash32-parse-guard: the LIVE PreToolUse path (hook-JSON on stdin, no `--eval`) —
# the payload reader (lines 58-68), the config-seam resolution + three-line base64 protocol
# (lines 77-118) — none of which `--eval` exercises. `--eval` bypasses this path structurally, and
# every existing guard test above uses it; a restructuring that broke the live seam (or the
# payload reader) would make the guard a silent allow-all in production with the whole `--eval`
# suite green. The BLOCK half and the no-seam ADMIT half are the pair: a silent allow-all passes
# the second and fails the first.

def _write_exec_guard_seam(project_dir, wrapper, guarded_tools=None, offline_exempt=None):
    claude_dir = project_dir / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    doc = {"cloud_cli_exec_guard": {"wrapper": wrapper}}
    if guarded_tools is not None:
        doc["cloud_cli_exec_guard"]["guarded_tools"] = guarded_tools
    if offline_exempt is not None:
        doc["cloud_cli_exec_guard"]["offline_exempt"] = offline_exempt
    (claude_dir / "foundry-project.json").write_text(json.dumps(doc), encoding="utf-8")


def test_live_seam_blocks_configured(tmp_path):
    project_dir = tmp_path / "project-with-seam"
    project_dir.mkdir()
    _write_exec_guard_seam(project_dir, wrapper="exec-wrapper run --")
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "aws s3 ls"}})
    p = _run_hook("foundry-cloud-cli-exec-guard.sh", stdin_text=payload,
                 extra_env={"CLAUDE_PROJECT_DIR": str(project_dir)})
    assert p.returncode == 2, p.stdout + p.stderr


def test_live_seam_inert_without_seam(tmp_path):
    project_dir = tmp_path / "project-no-seam"
    project_dir.mkdir()  # no .claude/foundry-project.json at all
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "aws s3 ls"}})
    p = _run_hook("foundry-cloud-cli-exec-guard.sh", stdin_text=payload,
                 extra_env={"CLAUDE_PROJECT_DIR": str(project_dir)})
    assert p.returncode == 0, p.stdout + p.stderr


# ==================================================================== AC-B32-14 =================
# feat-foundry-bash32-parse-guard: the re-injector (SessionStart:compact, advisory, fail-open)
# still re-injects after the comment reword that clears its bash-3.2 parse defect. Advisory +
# fail-open hooks always exit 0 and print nothing when nothing resolves, so exit status alone
# cannot distinguish "healthy and quiet" from "did not run at all" — its parse defect made it
# silently DEAD on bash 3.2 rather than blocking. This is therefore an EMISSION check: the
# smallest input that forces a non-empty manifest without depending on any release state — a
# `.agent/assignment.json` dispatch/work marker naming a non-empty `contract_ref`.

def test_compact_reinject_emits_preserved(tmp_path):
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    cwd_dir = tmp_path / "worktree"
    agent_dir = cwd_dir / ".agent"
    agent_dir.mkdir(parents=True)
    contract_ref = "specs/features/foundry/fixture/acceptance-contract.yaml"
    (agent_dir / "assignment.json").write_text(
        json.dumps({"contract_ref": contract_ref}), encoding="utf-8",
    )

    payload = json.dumps({"source": "compact", "session_id": "b32-14-emit-session", "cwd": str(cwd_dir)})
    p = _run_hook("foundry-compact-reinject.sh", stdin_text=payload,
                 extra_env={"CLAUDE_PROJECT_DIR": str(project_dir)})
    assert p.returncode == 0, p.stdout + p.stderr
    assert "[foundry:compact-reinject]" in p.stdout, p.stdout
    assert not [l for l in p.stdout.splitlines() if l.startswith("posture:")], p.stdout
    assert contract_ref in p.stdout, p.stdout


def test_cloud_guard_block_emits_structured_observation_with_remediation(tmp_path):
    project_dir = tmp_path / "project-with-seam"
    project_dir.mkdir()
    _write_exec_guard_seam(project_dir, wrapper="exec-wrapper run --")
    payload_in = json.dumps({"tool_name": "Bash", "tool_input": {"command": "aws s3 ls"}})
    p = _run_hook("foundry-cloud-cli-exec-guard.sh", stdin_text=payload_in,
                 extra_env={"CLAUDE_PROJECT_DIR": str(project_dir)})
    assert p.returncode == 2, p.stdout + p.stderr
    payload = json.loads(p.stdout.strip().splitlines()[0])
    hso = payload["hookSpecificOutput"]
    assert hso["hookEventName"] == "PreToolUse"
    assert hso["permissionDecision"] == "deny"
    obs = payload["observation"]
    assert obs["status"] == "blocked"
    assert obs["guard"] == "cloud-cli-exec-guard"
    assert "exec-wrapper run -- exec aws" in obs["remediation"]
    assert "run it yourself outside the agent" not in p.stderr


# ==================================================================== PR #178 round 2 ===========
# feat-foundry-guards-guard-structured-observations: the bash wrapper built `observation.evidence`
# from its own RAW, unredacted `$cmd` shell variable while `reason`/`permissionDecisionReason`
# (built in python via `_redact()`) were already correctly scrubbed — a secret redacted out of
# the reason text leaked verbatim through the sibling `evidence` field. Mirrors
# `tests/test_cloud_guard_verb_path.py::test_refusal_redacts_inline_secrets`.

def test_cloud_guard_observation_json_redacts_inline_secrets(tmp_path):
    project_dir = tmp_path / "project-with-seam"
    project_dir.mkdir()
    _write_exec_guard_seam(project_dir, wrapper="exec-wrapper run --")
    payload_in = json.dumps({"tool_name": "Bash",
                              "tool_input": {"command": "AWS_SECRET_ACCESS_KEY=s3cr3tvalue aws s3 ls"}})
    p = _run_hook("foundry-cloud-cli-exec-guard.sh", stdin_text=payload_in,
                 extra_env={"CLAUDE_PROJECT_DIR": str(project_dir)})
    assert p.returncode == 2, p.stdout + p.stderr
    assert "s3cr3tvalue" not in p.stdout, f"the observation JSON leaked a secret: {p.stdout}"
    assert "s3cr3tvalue" not in p.stderr, f"stderr leaked a secret: {p.stderr}"
    payload = json.loads(p.stdout.strip().splitlines()[0])
    obs = payload["observation"]
    assert obs["evidence"] == ["AWS_SECRET_ACCESS_KEY=*** aws s3 ls"], obs["evidence"]
    assert "AWS_SECRET_ACCESS_KEY=***" in obs["reason"]


# ==================================================================== AC-SCW-14 =================

def test_compact_reinject_still_emits_release_and_no_posture_after_removal(tmp_path):
    """Post the AC-SCW-8 dead run-ledger-spawn removal: the real hook, driven as a subprocess
    over a `source: compact` payload against a fixture project dir holding exactly one active
    release, still exits 0 and still writes a manifest carrying the release line and no posture line."""
    project_dir = tmp_path / "project"
    release_dir = project_dir / ".foundry" / "releases" / "scw-fixture"
    release_dir.mkdir(parents=True)
    release_doc = {
        "id": "scw-fixture",
        "description": "AC-SCW-14 fixture release for the compact-reinject smoke.",
        "state": "active",
        "atoms": [{
            "id": "atom-one",
            "spec_ref": "specs/features/foundry/fixture/feat-fixture.md",
            "contract_ref": "specs/features/foundry/fixture/acceptance-contract.yaml",
            "depends_on": [],
        }],
    }
    (release_dir / "release.yaml").write_text(yaml.safe_dump(release_doc, sort_keys=False), encoding="utf-8")

    payload = json.dumps({"source": "compact", "session_id": "scw-14-smoke-session"})
    p = _run_hook("foundry-compact-reinject.sh", stdin_text=payload,
                 extra_env={"CLAUDE_PROJECT_DIR": str(project_dir)})
    assert p.returncode == 0, p.stdout + p.stderr
    assert "release: scw-fixture" in p.stdout, p.stdout
    assert not [l for l in p.stdout.splitlines() if l.startswith("posture:")], p.stdout


# ---------------------------------------------------------------- uncovered hook selftests
def test_env_reap_selftest_green():
    p = _run_hook("foundry-env-reap.sh", args=("--selftest",))
    assert p.returncode == 0, p.stdout + p.stderr


def test_worktree_remove_selftest_green():
    p = _run_hook("foundry-worktree-remove.sh", args=("--selftest",))
    assert p.returncode == 0, p.stdout + p.stderr


# ==================================================================== v1.18 fixtures ============
_GIT_ID = ["-c", "user.name=Foundry Test", "-c", "user.email=test@example.invalid",
           "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main"]


def _git(repo, *args):
    return subprocess.run(["git", *_GIT_ID, "-C", str(repo), *args], capture_output=True,
                          text=True, check=True)


def _make_repo(path, branch="main", upstream_merge=None, config=None):
    """A real repo with one commit, checked out on `branch`, optionally tracking an upstream whose
    merge ref is `refs/heads/<upstream_merge>`, plus any extra `config` key/values."""
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "commit", "-q", "--allow-empty", "-m", "init")
    _git(path, "branch", "-M", "main")
    if branch != "main":
        _git(path, "checkout", "-q", "-b", branch)
    _git(path, "remote", "add", "origin", "https://example.invalid/o/r.git")
    if upstream_merge:
        _git(path, "config", f"branch.{branch}.remote", "origin")
        _git(path, "config", f"branch.{branch}.merge", f"refs/heads/{upstream_merge}")
    for k, v in (config or {}).items():
        _git(path, "config", k, v)
    return path


# ==================================================================== AC-V118B-1 ================
# The write-jail blocks a linked-worktree session's write into a SIBLING checkout of the same
# repository and admits everything else (own worktree, ~/.claude, the temp dirs, unrelated paths).

def _cwd_enforce(target, cwd, tool="Write", extra_env=None):
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    payload = json.dumps({"tool_name": tool, "tool_input": {key: str(target)}})
    return subprocess.run([str(HOOKS / "foundry-cwd-enforce.sh")], input=payload,
                          capture_output=True, text=True, env=env, cwd=str(cwd), timeout=60)


@pytest.fixture
def repo_with_worktrees(tmp_path):
    main = _make_repo(tmp_path / "main-checkout", branch="main")
    wt = tmp_path / "wt-a"
    sib = tmp_path / "wt-b"
    nested = main / ".wt" / "nested"
    _git(main, "worktree", "add", "-q", "-b", "a", str(wt))
    _git(main, "worktree", "add", "-q", "-b", "b", str(sib))
    _git(main, "worktree", "add", "-q", "-b", "n", str(nested))
    return {"main": main, "wt": wt, "sib": sib, "nested": nested, "tmp": tmp_path}


def test_v118b1_own_worktree_admitted(repo_with_worktrees):
    r = repo_with_worktrees
    for t in (r["wt"] / "a.txt", r["wt"] / "new" / "deep" / "b.txt"):
        p = _cwd_enforce(t, cwd=r["wt"])
        assert p.returncode == 0, p.stdout + p.stderr


@pytest.mark.parametrize("which", ["main", "sib", "nested"])
def test_v118b1_sibling_checkout_blocked(repo_with_worktrees, which):
    r = repo_with_worktrees
    for t in (r[which] / "README.md", r[which] / "brand" / "new" / "file.py"):
        p = _cwd_enforce(t, cwd=r["wt"])
        assert p.returncode == 2, (t, p.stdout + p.stderr)
        # On exit 2 Claude Code feeds back only stderr (stdout is ignored), so the reason
        # must be on stderr for the agent to see why its write was blocked.
        assert "foundry-cwd-enforce:" in p.stderr and "write-jail" in p.stderr, p.stderr
        assert '"decision"' not in p.stdout, p.stdout


def test_review_cwd_enforce_message_has_one_prefix_and_the_raw_path(repo_with_worktrees):
    """Release 1.27.0 review: the block line carried the prefix twice on the canonicalization
    path and printed the path JSON-escaped (`\\"`, `\\u00e9`). Print both plainly."""
    r = repo_with_worktrees
    target = r["sib"] / 'odd "name" caf\u00e9.txt'
    p = _cwd_enforce(target, cwd=r["wt"])
    assert p.returncode == 2, p.stdout + p.stderr
    assert p.stderr.count("foundry-cwd-enforce:") == 1, p.stderr
    assert str(target.name) in p.stderr, p.stderr
    hook = (HOOKS / "foundry-cwd-enforce.sh").read_text(encoding="utf-8")
    assert 'block("foundry-cwd-enforce:' not in hook, "the shell already prints the prefix"


def test_review_cwd_enforce_message_escapes_control_characters(repo_with_worktrees):
    """PR #403 security review: printing the raw path let a file name add lines to the
    message or send terminal escapes. Control characters are escaped as \\xNN; the block
    decision is unchanged."""
    r = repo_with_worktrees
    target = r["sib"] / "evil\nforged line \x1b[31mred\x85.txt"
    p = _cwd_enforce(target, cwd=r["wt"])
    assert p.returncode == 2, p.stdout + p.stderr
    assert p.stderr.count("\n") == 1, repr(p.stderr)
    assert "\x1b" not in p.stderr and "\x85" not in p.stderr, repr(p.stderr)
    assert "\\x0a" in p.stderr and "\\x1b" in p.stderr and "\\x85" in p.stderr, repr(p.stderr)


def test_v118b1_shared_git_dir_and_traversal_blocked(repo_with_worktrees):
    r = repo_with_worktrees
    for t in (r["main"] / ".git" / "config",
              r["wt"] / ".." / "main-checkout" / "x.txt",
              r["wt"] / "sub" / ".." / ".." / "wt-b" / "y.txt"):
        p = _cwd_enforce(t, cwd=r["wt"])
        assert p.returncode == 2, (t, p.stdout + p.stderr)


def test_v118b1_symlink_into_sibling_resolved_physically(repo_with_worktrees):
    r = repo_with_worktrees
    link = r["tmp"] / "innocent-link"
    link.symlink_to(r["main"], target_is_directory=True)
    p = _cwd_enforce(link / "not-yet-existing.txt", cwd=r["wt"])
    assert p.returncode == 2, p.stdout + p.stderr
    # ...and a symlink INTO the own worktree is the own worktree.
    own_link = r["tmp"] / "own-link"
    own_link.symlink_to(r["wt"], target_is_directory=True)
    p = _cwd_enforce(own_link / "ok.txt", cwd=r["wt"])
    assert p.returncode == 0, p.stdout + p.stderr


def test_v118b1_nested_own_worktree_inside_main_admitted(repo_with_worktrees):
    r = repo_with_worktrees
    p = _cwd_enforce(r["nested"] / "mine.txt", cwd=r["nested"])
    assert p.returncode == 0, p.stdout + p.stderr
    p = _cwd_enforce(r["main"] / ".wt" / "not-a-worktree.txt", cwd=r["nested"])
    assert p.returncode == 2, p.stdout + p.stderr


def test_v118b1_home_claude_temp_and_unrelated_paths_admitted(repo_with_worktrees, tmp_path):
    r = repo_with_worktrees
    targets = [
        Path.home() / ".claude" / "projects" / "x" / "memory" / "new-note.md",   # (b)
        Path("/tmp") / "foundry-v118b1" / "scratch.txt",                          # (c)
        tmp_path / "unrelated" / "file.txt",                                      # (c) $TMPDIR / pytest tmp
        Path("/opt/foundry-v118b1-nonexistent/elsewhere.txt"),                    # (d)
    ]
    other_repo = _make_repo(tmp_path / "other-repo")                              # (d) a DIFFERENT repo
    targets.append(other_repo / "README.md")
    for t in targets:
        p = _cwd_enforce(t, cwd=r["wt"])
        assert p.returncode == 0, (t, p.stdout + p.stderr)
    p = _cwd_enforce(Path.home() / ".claude" / "plans" / "p.md", cwd=r["wt"], tool="Edit")
    assert p.returncode == 0, p.stdout + p.stderr


def test_v118b1_notebook_and_non_write_tools(repo_with_worktrees):
    r = repo_with_worktrees
    p = _cwd_enforce(r["main"] / "n.ipynb", cwd=r["wt"], tool="NotebookEdit")
    assert p.returncode == 2, p.stdout + p.stderr
    p = _cwd_enforce(r["main"] / "README.md", cwd=r["wt"], tool="Read")
    assert p.returncode == 0, p.stdout + p.stderr


def test_v118b1_main_clone_session_unjailed(repo_with_worktrees):
    r = repo_with_worktrees
    p = _cwd_enforce(r["sib"] / "x.txt", cwd=r["main"])
    assert p.returncode == 0, p.stdout + p.stderr


def test_v118_review_b5_case_variant_path_into_the_main_checkout_is_blocked(repo_with_worktrees):
    """v1.18.0 security review Block 5: on a case-insensitive volume a case-variant spelling of the
    main checkout is the SAME directory; containment is by (st_dev, st_ino), not by spelling."""
    r = repo_with_worktrees
    main = str(r["main"])
    variant = main[:-len("main-checkout")] + "MAIN-CHECKOUT"
    if not os.path.exists(variant):
        pytest.skip("case-sensitive filesystem: the variant is a different path")
    p = _cwd_enforce(os.path.join(variant, "README.md"), cwd=str(r["wt"]))
    assert p.returncode == 2, p.stdout + p.stderr


