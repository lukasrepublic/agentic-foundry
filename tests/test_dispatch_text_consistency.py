"""tests/test_dispatch_text_consistency.py — pins the fixes for five text defects found in an audit.

Each test checks one claim that a skill, agent or workflow makes about itself against the file it
names, so the claim and the file cannot drift apart again.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

import pytest

from conftest import REPO_ROOT


def _read(rel):
    with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as f:
        return f.read()


def test_spec_author_never_told_to_run_a_command():
    """The intake authoring reference (formerly the spec authoring agent's brief) must not tell the
    session to run a command while it drafts (feat-foundry-agents-roster-trim, AC-ART-2)."""
    text = _read("skills/spec-new/references/spec-author.md")
    assert "You do not run any command while you draft." in text
    assert "--check <your-spec>.md" not in text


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
    start = wave.index("const _SHA_RE")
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


# ------------------------------------------------- release 1.27.0 review: the base-sha block -----
# Run the real base-sha block of workflows/release-wave.js in node with a stubbed `agent` and `log`.

NODE = shutil.which("node")


def _run_base_sha_block(args, probe_sha):
    wave = _read("workflows/release-wave.js")
    start = wave.index("const _SHA_RE")
    marker = "log(`foundry-release-wave: dispatch-recorded base sha"
    end = wave.index("\n", wave.index(marker))
    block = wave[start:end]
    script = (
        "const logs = []; const log = (m) => logs.push(String(m)); let probes = 0;\n"
        "const agent = async () => { probes += 1; return { base_sha: %s } };\n"
        "const _args = %s;\n"
        "(async () => {\n%s\n"
        "process.stdout.write(JSON.stringify({ sha: dispatchBaseSha, probes, logs }))\n"
        "})()\n" % (json.dumps(probe_sha), json.dumps(args), block))
    p = subprocess.run([NODE, "--input-type=module", "-"], input=script, capture_output=True,
                       text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


SHA1 = "a" * 40
SHA256 = "b" * 64


@pytest.mark.skipif(NODE is None, reason="node not on PATH")
def test_wave_base_sha_accepts_sha256_from_the_caller_and_the_probe():
    out = _run_base_sha_block({"atoms": ["x"], "base_sha": SHA256}, SHA1)
    assert out["sha"] == SHA256 and out["probes"] == 0, out
    out = _run_base_sha_block({"atoms": ["x"]}, SHA256)
    assert out["sha"] == SHA256 and out["probes"] == 1, out
    out = _run_base_sha_block({"atoms": ["x"], "base_sha": SHA1}, SHA256)
    assert out["sha"] == SHA1 and out["probes"] == 0, out
    for bad in ("c" * 41, "c" * 63, "c" * 65, "C" * 40):
        out = _run_base_sha_block({"atoms": ["x"]}, bad)
        assert out["sha"] is None, (bad, out)


@pytest.mark.skipif(NODE is None, reason="node not on PATH")
def test_wave_invalid_caller_base_sha_is_logged_and_falls_back_to_the_probe():
    bad = "d" * 39
    out = _run_base_sha_block({"atoms": ["x"], "base_sha": bad}, SHA1)
    assert out["sha"] == SHA1 and out["probes"] == 1, out
    lines = [m for m in out["logs"] if "base_sha" in m and "39" in m and "probe" in m]
    assert lines, out["logs"]
    assert not any(bad in m for m in out["logs"]), "the rejected value itself must not be logged"
    text = _read("skills/dispatch/SKILL.md")
    assert "invalid `base_sha`" in text and "falls back to the probe" in text


def test_wave_implement_brief_has_no_comma_splice():
    wave = _read("workflows/release-wave.js")
    impl = wave[wave.index("const implFn"):wave.index("const verifyFn")]
    assert "checkpoint locator, `" not in impl
    assert "checkpoint locator, ` +\n    `Follow" not in impl
    assert not re.search(r"locator, ` \+\s*`Follow", impl)
