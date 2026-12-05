"""Tests for /foundry:help (scripts/foundry-index.py): AC-NM10-1 .. AC-NM10-6."""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "foundry-index.py")

_spec = importlib.util.spec_from_file_location("foundry_index", SCRIPT)
fi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fi)


def _w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


@pytest.fixture
def plugin(tmp_path):
    r = str(tmp_path)
    _w(f"{r}/skills/spec-review/SKILL.md",
       '---\nname: spec-review\ndescription: Gate. Trigger when the operator says "review <spec>" or "check it".\n---\n'
       "# spec-review\nSee /foundry:verify and scripts/tool.py. Ask qa-engineer.\n")
    _w(f"{r}/skills/verify/SKILL.md", "---\nname: verify\ndescription: Verify things.\n---\nCalls /foundry:spec-review.\n")
    _w(f"{r}/skills/oddball/SKILL.md", "---\nname: oddball\ndescription: Not in the map.\n---\nbody\n")
    _w(f"{r}/skills/index/SKILL.md",
       "---\nname: index\ndescription: Renamed to /foundry:help. Use that.\n---\n\nRenamed to /foundry:help. Use that.\n")
    _w(f"{r}/agents/qa-engineer.md", "---\nname: qa-engineer\ndescription: Tests.\ntools: Read, Bash\nmodel: haiku\n---\n")
    _w(f"{r}/hooks/hooks.json", json.dumps({"hooks": {
        "PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "\"${CLAUDE_PLUGIN_ROOT}\"/hooks/guard.sh"},
            {"type": "command", "command": "\"${CLAUDE_PLUGIN_ROOT}\"/hooks/gone.sh"}]}],
        "SessionStart": [{"hooks": [{"type": "command", "command": "\"${CLAUDE_PLUGIN_ROOT}\"/hooks/inject.sh"}]}]}}))
    _w(f"{r}/hooks/guard.sh", "#!/bin/sh\n# Refuses dangerous commands.\necho no >&2\nexit 2\n")
    _w(f"{r}/hooks/inject.sh", "#!/bin/sh\n# Injects context.\nexit 0\n")
    _w(f"{r}/workflows/wf.js", "export const meta = {\n  name: 'wf',\n  description: 'a workflow',\n}\n")
    _w(f"{r}/scripts/tool.py", '#!/usr/bin/env python3\n"""A tool."""\n')
    _w(f"{r}/.mcp.json", json.dumps({"mcpServers": {"srv": {
        "command": "python3", "args": ["${CLAUDE_PLUGIN_ROOT}/scripts/tool.py"], "env": {"X": "${CLAUDE_PROJECT_DIR}/x"}}}}))
    _w(f"{r}/docs/permission-floor.json", json.dumps({"entries": [{"rule": "a", "tier": "allow"}]}))
    return r


def snapshot(d):
    return {os.path.join(r_, f): open(os.path.join(r_, f), "rb").read()
            for r_, _, fs in os.walk(d) for f in fs}


def test_nm10_1_full_catalogue_sections(plugin):
    text, rc = fi.help_text(None, plugin)
    assert rc == 0
    for heading in ("### verify", "### specify", "### other", "## Hooks", "## Workflows", "## Scripts",
                    "## MCP servers", "## Context foundry injects", "## Settings and permissions"):
        assert heading in text
    cat = fi.build_catalogue(plugin)
    steps = {i["name"]: i["step"] for i in cat["skills"]}
    assert steps["spec-review"] == "specify" and steps["oddball"] == "other"
    assert "review <spec>" in text
    qa = next(a for a in cat["agents"] if a["name"] == "qa-engineer")
    assert qa["tools"] == "Read, Bash" and qa["model"] == "haiku"
    assert "tools: Read, Bash; model: haiku" in text
    guard = next(h for h in cat["hooks"] if h["name"] == "guard.sh")
    assert guard["event"] == "PreToolUse" and guard["matcher"] == "Bash" and guard["blocks"] is True
    assert [h["name"] for h in cat["injected"]] == ["inject.sh"]
    assert [w["name"] for w in cat["workflows"]] == ["wf.js"]
    assert [m["name"] for m in cat["mcp"]] == ["srv"]
    assert "allow" in text and "CLAUDE_PROJECT_DIR" in text


def test_nm10_2_detail_view(plugin):
    text, rc = fi.help_text("spec-review", plugin)
    assert rc == 0
    assert "Description:" in text and 'Triggers: "review <spec>"' in text
    assert "Files: skills/spec-review/SKILL.md" in text
    called = next(l for l in text.splitlines() if l.startswith("Called by:"))
    assert "skills/verify/SKILL.md" in called
    calls = next(l for l in text.splitlines() if l.startswith("Calls:"))
    assert "/foundry:verify" in calls and "scripts/tool.py" in calls and "agent qa-engineer" in calls


def test_nm10_2_topic_and_unknown(plugin):
    text, rc = fi.help_text("workflow", plugin)
    assert rc == 0 and "wf.js" in text
    text, rc = fi.help_text("zzz-nothing", plugin)
    assert rc == 1 and "No foundry item" in text


def test_nm10_3_derived_at_run_time(plugin):
    before, _ = fi.help_text(None, plugin)
    assert "newskill" not in before
    _w(f"{plugin}/skills/newskill/SKILL.md", "---\nname: newskill\ndescription: Fresh.\n---\n")
    after, _ = fi.help_text(None, plugin)
    assert "/foundry:newskill" in after


def test_nm10_4_reads_only(plugin):
    snap = snapshot(plugin)
    fi.help_text(None, plugin)
    fi.help_text("guard", plugin)
    assert snapshot(plugin) == snap


def test_nm10_5_stub_detected_in_fixture(plugin):
    # review:#347 Block 1: the stub detector is still live code; prove it on the fixture's stub.
    cat = fi.build_catalogue(plugin)
    assert next(s for s in cat["skills"] if s["name"] == "index")["stub"] is True
    text, _ = fi.help_text(None, plugin)
    assert "### renamed (stubs)" in text


def test_nm10_5_index_stub_removed_help_present():
    # 1.21.0 (context-diet-r1 D4): the 1.19.0 rename stubs are gone; /foundry:help is the verb.
    assert not os.path.exists(os.path.join(ROOT, "skills", "index"))
    assert os.path.isfile(os.path.join(ROOT, "skills", "help", "SKILL.md"))
    cat = fi.build_catalogue(ROOT)
    assert not [s["name"] for s in cat["skills"] if s.get("stub")]


def test_nm10_6_missing_hook_listed(plugin):
    cat = fi.build_catalogue(plugin)
    gone = next(h for h in cat["hooks"] if h["name"] == "gone.sh")
    assert gone["missing"] is True
    text, _ = fi.help_text(None, plugin)
    assert any("gone.sh" in l and "MISSING" in l for l in text.splitlines())
    detail, _ = fi.help_text("gone.sh", plugin)
    assert "MISSING" in detail


def test_nm10_6_missing_mcp_script(plugin):
    os.remove(f"{plugin}/scripts/tool.py")
    text, _ = fi.help_text(None, plugin)
    assert any("srv" in l and "MISSING" in l for l in text.splitlines())


def test_cli_real_tree():
    out = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True, check=True).stdout
    for d in sorted(os.listdir(os.path.join(ROOT, "skills"))):
        assert f"/foundry:{d}" in out, d
    for a in os.listdir(os.path.join(ROOT, "agents")):
        assert a[:-3] in out
    for w in os.listdir(os.path.join(ROOT, "workflows")):
        assert w in out
    assert "foundry-graph" not in out and "citation-graph" not in out
    detail = subprocess.run([sys.executable, SCRIPT, "spec-review"], capture_output=True, text=True, check=True).stdout
    assert detail.startswith("# spec-review") and "Called by:" in detail


def test_real_hooks_have_no_missing_script():
    assert not [h["name"] for h in fi.build_catalogue(ROOT)["hooks"] if h["missing"]]


def test_legacy_selftest_green():
    r = subprocess.run([sys.executable, SCRIPT, "--selftest"], capture_output=True, text=True)
    assert "INDEX-SELFTEST-GREEN" in r.stdout


# ---- fix round: PR-332 review findings -------------------------------------------------------------

@pytest.mark.parametrize("payload", [
    "{not json", "[]", '{"hooks": []}', '{"hooks": {"PreToolUse": "x"}}',
    '{"hooks": {"PreToolUse": ["x"]}}', '{"hooks": {"PreToolUse": [{"hooks": "x"}]}}',
    '{"hooks": {"PreToolUse": [{"hooks": [5]}]}}', '{"hooks": {"PreToolUse": [{"hooks": [{"command": 7}]}]}}',
])
def test_nm10_6_malformed_hooks_json_visible(plugin, payload):
    _w(f"{plugin}/hooks/hooks.json", payload)
    text, rc = fi.help_text(None, plugin)
    assert rc == 0
    assert any(l.startswith("- MALFORMED: hooks/hooks.json:") for l in text.splitlines())
    assert "(none: hooks/hooks.json" not in text


@pytest.mark.parametrize("payload", [
    "{oops", "[]", '{"mcpServers": []}', '{"mcpServers": {"s": "x"}}',
    '{"mcpServers": {"s": {"args": "x"}}}', '{"mcpServers": {"s": {"env": []}}}',
    '{"mcpServers": {"s": {"command": 3}}}',
])
def test_nm10_6_malformed_mcp_visible(plugin, payload):
    _w(f"{plugin}/.mcp.json", payload)
    text, rc = fi.help_text(None, plugin)
    assert rc == 0
    assert any(l.startswith("- MALFORMED: .mcp.json:") for l in text.splitlines())


def test_nm10_6_skill_without_skill_md_and_bad_agent(plugin):
    os.makedirs(f"{plugin}/skills/empty-dir")
    _w(f"{plugin}/agents/broken.md", "no frontmatter here\n")
    _w(f"{plugin}/skills/nofm/SKILL.md", "just text\n")
    text, _ = fi.help_text(None, plugin)
    lines = text.splitlines()
    assert any(l.startswith("- MISSING: skills/empty-dir/SKILL.md") for l in lines)
    assert any(l.startswith("- MALFORMED: agents/broken.md") for l in lines)
    assert any(l.startswith("- MALFORMED: skills/nofm/SKILL.md") for l in lines)


def test_nm10_4_hook_script_never_runs(plugin, tmp_path):
    marker = tmp_path / "ran.marker"
    _w(f"{plugin}/hooks/guard.sh", f"#!/bin/sh\n# Would write a marker.\ntouch '{marker}'\nexit 2\n")
    os.chmod(f"{plugin}/hooks/guard.sh", 0o755)
    _w(f"{plugin}/scripts/tool.py", f"open({str(marker)!r}, 'w').close()\n")
    fi.help_text(None, plugin)
    fi.help_text("guard", plugin)
    fi.help_text("tool", plugin)
    assert not marker.exists()


def test_block_claim_only_for_blocking_events(plugin):
    _w(f"{plugin}/hooks/hooks.json", json.dumps({"hooks": {
        "PostToolUse": [{"matcher": "Write", "hooks": [{"type": "command", "command": "${CLAUDE_PLUGIN_ROOT}/hooks/guard.sh"}]}],
        "PreToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "${CLAUDE_PLUGIN_ROOT}/hooks/guard.sh"}]}]}}))
    text, _ = fi.help_text(None, plugin)
    post = next(l for l in text.splitlines() if l.startswith("- PostToolUse"))
    pre = next(l for l in text.splitlines() if l.startswith("- PreToolUse"))
    assert "observes" in post and "can block" not in post
    assert "can block (scope: Edit)" in pre


def test_block_detects_json_deny(plugin):
    _w(f"{plugin}/hooks/inject.sh", '#!/bin/sh\n# Denies via JSON.\necho \'{"permissionDecision": "deny"}\'\n')
    _w(f"{plugin}/hooks/hooks.json", json.dumps({"hooks": {
        "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "${CLAUDE_PLUGIN_ROOT}/hooks/inject.sh"}]}]}}))
    hook = fi.build_catalogue(plugin)["hooks"][0]
    assert hook["blocks"] is True


def test_hook_arguments_shown(plugin):
    _w(f"{plugin}/scripts/doc.py", '"""Doctor."""\n')
    _w(f"{plugin}/hooks/hooks.json", json.dumps({"hooks": {"SessionStart": [{"hooks": [
        {"type": "command", "command": "\"${CLAUDE_PLUGIN_ROOT}\"/scripts/doc.py --heal"},
        {"type": "command", "command": "\"${CLAUDE_PLUGIN_ROOT}\"/scripts/doc.py --session-start"}]}]}}))
    text, _ = fi.help_text(None, plugin)
    assert any("doc.py --heal" in l for l in text.splitlines())
    assert any("doc.py --session-start" in l for l in text.splitlines())
    detail, _ = fi.help_text("doc.py", plugin)
    assert "Arguments: --heal" in detail and "Arguments: --session-start" in detail


def test_callers_include_hooks_json_and_mcp_json(plugin):
    hook, _ = fi.help_text("guard.sh", plugin)
    assert "hooks/hooks.json" in next(l for l in hook.splitlines() if l.startswith("Called by:"))
    tool, _ = fi.help_text("tool.py", plugin)
    assert ".mcp.json" in next(l for l in tool.splitlines() if l.startswith("Called by:"))


def test_workflow_found_by_meta_name(plugin):
    text, rc = fi.help_text("wf", plugin)
    assert rc == 0 and "wf.js" in text
    _w(f"{plugin}/workflows/other.js", "export const meta = {\n  name: 'foundry-other',\n}\n")
    text, rc = fi.help_text("foundry-other", plugin)
    assert rc == 0 and "other.js" in text and "Workflow name: foundry-other" in text


def test_json_flag_emits_catalogue():
    r = subprocess.run([sys.executable, SCRIPT, "--json"], capture_output=True, text=True, check=True)
    data = json.loads(r.stdout)
    assert {"skills", "agents", "hooks", "workflows", "mcp", "problems"} <= set(data)
    assert all("body" not in s for s in data["skills"])


def test_cli_no_traceback():
    for argv in ([], ["authorize"], ["no-such-thing"]):
        r = subprocess.run([sys.executable, SCRIPT, *argv], capture_output=True, text=True)
        assert "Traceback" not in r.stderr
