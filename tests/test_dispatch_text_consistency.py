"""tests/test_dispatch_text_consistency.py — pins the fixes for five text defects found in an audit.

Each test checks one claim that a skill, agent or workflow makes about itself against the file it
names, so the claim and the file cannot drift apart again.
"""
from __future__ import annotations

import os
import re

from conftest import REPO_ROOT


def _read(rel):
    with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as f:
        return f.read()


def test_spec_author_never_told_to_run_a_command():
    """spec-author has no Bash tool, so its brief must not tell it to run the conformance script."""
    text = _read("agents/spec-author.md")
    assert "you do not run any command" in text
    assert "--check <your-spec>.md" not in text
    assert "docs/feat-spec.conformance.yaml" in text


def test_command_deck_merge_authority_pointer_direction():
    text = _read("skills/command-deck/SKILL.md")
    pointer = text.index("Merge authority is the *Merge authority* section ")
    section = text.index("\n## Merge authority\n")
    direction = "below" if section > pointer else "above"
    assert f"Merge authority is the *Merge authority* section {direction}." in text


def test_dispatch_merge_routing_points_at_merge_authority():
    text = _read("skills/dispatch/SKILL.md")
    assert "merge_autonomy_mode" not in text
    assert "Regular →" not in text
    assert "*Merge authority* section of `skills/command-deck/SKILL.md`" in text


def test_return_pointers_rule_is_in_the_wave_implement_brief():
    rule = "RETURN POINTERS ONLY: a status enum and evidence PATHS — NEVER return a full file body."
    assert rule in _read("skills/dispatch/SKILL.md")
    wave = _read("workflows/release-wave.js")
    impl = wave[wave.index("const implFn"):wave.index("const verifyFn")]
    assert rule in impl
    assert "release/<version> (never main)" in impl


def test_wave_base_sha_from_args_and_cheap_probe():
    wave = _read("workflows/release-wave.js")
    start = wave.index("const _SHA40_RE")
    block = wave[start:wave.index("const dispatchBaseSha")]
    # the caller's base_sha skips the probe agent entirely
    assert "_args.base_sha" in block
    assert re.search(r"_baseShaProbe = _argBaseSha \? null : await agent\(", block)
    # the fallback probe is the cheap tier, never a full Sonnet session for one git command
    assert "model: 'haiku'" in block
    assert "model: 'sonnet'" not in block


def test_cwd_enforce_never_prints_json_on_stdout_at_exit_2():
    """On exit 2 Claude Code reads only stderr; every block line must write to stderr."""
    hook = _read("hooks/foundry-cwd-enforce.sh")
    for line in hook.splitlines():
        if "exit 2" in line and "printf" in line:
            assert ">&2" in line, line
            assert '"decision"' not in line, line
