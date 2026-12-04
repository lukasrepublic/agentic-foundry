"""tests/test_session_start_cache_stability.py — SessionStart output is deterministic and size-capped
(context-diet-r1, decision D7).

Claude Code caches the prompt prefix. A hook that injects different text on every run (a timestamp,
a duration, a PID, a random id, an unordered set, a temp path) changes the start of the context and
wastes the cache (Manus context-engineering lessons: keep the prefix stable, append only, no
timestamps at the start). Hook `additionalContext` is also capped at 10,000 characters by Claude
Code (prompt-caching and hooks docs).

Each command registered under `SessionStart` in hooks/hooks.json is run twice against the same
fixture project. The test asserts:

1. stdout and stderr are byte-identical between the two runs.
2. stdout is at most STDOUT_CEILING_CHARS, far under the 10,000-character hook cap.

The fixtures cover an empty project, and a project with an active release, a state.yaml and an
atom assignment marker (the largest output the hooks produce).

Measured 2026-12-04: the largest stdout of any SessionStart command over these fixtures is 419
characters (compact-reinject, `compact` source, release + state + assignment); the largest stderr
is 1,424 characters (doctor advisory). Pinned ceiling = 2,500 for stdout: that is the design bound
(the compact manifest has its own 2,048-byte ceiling, and the programme summary adds at most 12
lines of capped text). Raise it only by a deliberate edit.
"""
from __future__ import annotations

import json
import os
import re
import subprocess

import pytest
import yaml

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS_JSON = os.path.join(REPO_ROOT, "hooks", "hooks.json")

HOOK_CAP_CHARS = 10000          # Claude Code cap on hook additionalContext
STDOUT_CEILING_CHARS = 2500     # pinned; see the module docstring
STDERR_CEILING_CHARS = 4000     # advisory text is not injected, but keep it bounded too

_PLUGIN_ROOT_VAR = "${CLAUDE_PLUGIN_ROOT}"


def session_start_commands(hooks_json_path=HOOKS_JSON):
    """Every command string registered under SessionStart, in file order."""
    with open(hooks_json_path, encoding="utf-8") as fh:
        doc = json.load(fh)
    out = []
    for group in doc["hooks"]["SessionStart"]:
        for h in group["hooks"]:
            out.append(h["command"])
    return out


def run_command(command, project_dir, home, payload):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
    env.update({"CLAUDE_PLUGIN_ROOT": REPO_ROOT, "CLAUDE_PROJECT_DIR": str(project_dir),
                "HOME": str(home)})
    # The shipped command strings quote the plugin-root variable; the shell expands it.
    p = subprocess.run(["bash", "-c", command], input=json.dumps(payload), capture_output=True,
                       text=True, env=env, cwd=str(project_dir), timeout=120)
    return p


def stable_and_bounded(command, project_dir, home, payload, stdout_ceiling=STDOUT_CEILING_CHARS):
    """Return a list of problems (empty means stable and within the ceiling)."""
    a = run_command(command, project_dir, home, payload)
    b = run_command(command, project_dir, home, payload)
    problems = []
    if a.returncode != 0 or b.returncode != 0:
        problems.append(f"exit codes {a.returncode}/{b.returncode} (hooks must fail open)")
    if a.stdout != b.stdout:
        problems.append("stdout differs between two runs")
    if a.stderr != b.stderr:
        problems.append("stderr differs between two runs")
    if len(a.stdout) > stdout_ceiling:
        problems.append(f"stdout {len(a.stdout)} chars > ceiling {stdout_ceiling}")
    if len(a.stderr) > STDERR_CEILING_CHARS:
        problems.append(f"stderr {len(a.stderr)} chars > ceiling {STDERR_CEILING_CHARS}")
    return problems


def _make_rich_project(root):
    rel = root / ".foundry" / "releases" / "fixture-rel"
    rel.mkdir(parents=True)
    (rel / "release.yaml").write_text(yaml.safe_dump({
        "id": "fixture-rel", "description": "fixture", "state": "active",
        "atoms": [{"id": "atom-one", "spec_ref": "specs/f.md", "contract_ref": "specs/c.yaml",
                   "depends_on": []}],
    }, sort_keys=False), encoding="utf-8")
    (rel / "state.yaml").write_text(yaml.safe_dump({"next_action": "dispatch atom-one"}),
                                    encoding="utf-8")
    agent = root / ".agent"
    agent.mkdir()
    (agent / "assignment.json").write_text(json.dumps({"contract_ref": "specs/c.yaml"}),
                                           encoding="utf-8")


@pytest.fixture
def projects(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    rich = tmp_path / "rich"
    rich.mkdir()
    _make_rich_project(rich)
    home = tmp_path / "home"
    home.mkdir()
    return {"empty": empty, "rich": rich}, home


SOURCES = ("startup", "compact")


def test_session_start_commands_are_found():
    cmds = session_start_commands()
    assert len(cmds) >= 4
    assert any("foundry-compact-reinject.sh" in c for c in cmds)
    assert all(_PLUGIN_ROOT_VAR in c for c in cmds)


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("fixture_name", ["empty", "rich"])
def test_every_session_start_command_is_deterministic_and_capped(projects, fixture_name, source):
    dirs, home = projects
    project_dir = dirs[fixture_name]
    payload = {"source": source, "session_id": "cache-stability", "cwd": str(project_dir)}
    for command in session_start_commands():
        problems = stable_and_bounded(command, project_dir, home, payload)
        assert problems == [], f"{command} [{fixture_name}/{source}]: {problems}"


def test_ceiling_is_well_under_the_hook_cap():
    assert STDOUT_CEILING_CHARS < HOOK_CAP_CHARS // 2


def test_rich_fixture_actually_produces_output(projects):
    """Guards against a vacuous pass: the compact hook must print something on the rich fixture."""
    dirs, home = projects
    cmd = next(c for c in session_start_commands() if "compact-reinject" in c)
    p = run_command(cmd, dirs["rich"], home, {"source": "compact", "session_id": "s",
                                              "cwd": str(dirs["rich"])})
    assert "release: fixture-rel" in p.stdout, p.stdout + p.stderr
    assert 0 < len(p.stdout) <= STDOUT_CEILING_CHARS


# ── meta-tests: the determinism and size checks must be able to fail ──────────────────────────

def test_meta_a_timestamp_in_output_is_convicted(projects):
    dirs, home = projects
    cmd = "python3 -c \"import time; print(time.time_ns())\""
    problems = stable_and_bounded(cmd, dirs["empty"], home, {"source": "startup"})
    assert "stdout differs between two runs" in problems


def test_meta_a_pid_in_output_is_convicted(projects):
    dirs, home = projects
    problems = stable_and_bounded("echo $$", dirs["empty"], home, {"source": "startup"})
    assert "stdout differs between two runs" in problems


def test_meta_oversized_output_is_convicted(projects):
    dirs, home = projects
    cmd = f"python3 -c \"print('x' * {STDOUT_CEILING_CHARS + 1})\""
    problems = stable_and_bounded(cmd, dirs["empty"], home, {"source": "startup"})
    assert any("ceiling" in p for p in problems), problems


def test_meta_stable_small_output_is_clean(projects):
    dirs, home = projects
    assert stable_and_bounded("echo stable", dirs["empty"], home, {"source": "startup"}) == []


def test_meta_a_failing_hook_is_convicted(projects):
    dirs, home = projects
    problems = stable_and_bounded("exit 3", dirs["empty"], home, {"source": "startup"})
    assert any("fail open" in p for p in problems), problems
