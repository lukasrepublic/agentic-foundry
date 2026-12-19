"""tests/test_skill_listing_budget.py — the skill-listing budget lint (context-diet-r1, decision D2).

Claude Code loads the `name` + `description` of every model-invocable skill into context at session
start. The listing has a budget (about 1% of the context window). Over budget, Claude Code drops the
descriptions of the least-used skills, and Claude is less likely to choose those skills on its own.
A skill with `disable-model-invocation: true` is not in the listing. Sources: the Agent Skills
specification (agentskills.io/specification: `description` is 1 to 1,024 characters) and the Claude
Code skills and prompt-caching docs (a skill `model:` without `context: fork` switches the model in
the main conversation and breaks the prompt cache).

Three rules, each a real assertion over the shipped skills/ tree:

1. Every skills/*/SKILL.md `description` is at most 1,024 characters.
2. The total description characters of the skills WITHOUT `disable-model-invocation: true` is at
   most LISTING_CEILING_CHARS.
3. A skill that sets `model:` also sets `context: fork`.

Cache-safety guards (context-diet-r1, decision D2, part B), same source (prompt-caching doc):

4. No script that hooks/hooks.json runs changes the model or toggles an MCP server. Both break the
   prompt cache. The check is a static scan for `claude mcp` and `--model`.

Agents (agents/*.md) are deliberately NOT held to rule 3. An agent that sets `model:` runs as a
subagent in its own context window, so the main conversation keeps its model and its cache. Only a
skill without `context: fork` runs in the main loop and so switches the main model.

Each rule has a meta-test: a fixture tree that breaks the rule must produce a violation, and a clean
fixture tree must produce none. A green real-tree run therefore cannot be vacuous.
"""
from __future__ import annotations

import glob
import json
import os
import re

import yaml

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS_DIR = os.path.join(REPO_ROOT, "skills")

# Agent Skills specification limit for `description`.
MAX_DESCRIPTION_CHARS = 1024

# Pinned 2026-12-04 (context-diet-r1, D2 + D4): measured total of model-invocable descriptions after
# the trim and the stub removal = 10,835 chars (54 skills). Baseline before the trim was 55,584 chars.
# Ceiling = 10,835 + 10%, rounded down = 11,918. Raise it only by a deliberate, reviewed edit.
#
# Re-pinned 2026-12-04 (feat-foundry-packaging-infra-plugin-split, AC-FIS-3): 22 infra skills moved to the
# optional foundry-infra plugin, so the always-loaded core set is now measured at 7,481 chars (37
# model-invocable skills; the 22 forwarding stubs carry disable-model-invocation and add nothing).
# Ceiling = 7,481 + 10%, rounded down = 8,229.
LISTING_CEILING_CHARS = 8229

# The foundry-infra plugin's own skills get their own measured ceiling (the same rules apply to them).
# Measured 2026-12-04: 3,366 chars over 17 model-invocable skills (22 skills). Ceiling = 3,366 + 10%,
# rounded down = 3,702.
INFRA_SKILLS_DIR = os.path.join(REPO_ROOT, "plugins", "foundry-infra", "skills")
INFRA_LISTING_CEILING_CHARS = 3702

_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)


def load_skills(skills_dir):
    """Return [(name, frontmatter_dict)] for every skills/*/SKILL.md, name-sorted."""
    out = []
    for path in sorted(glob.glob(os.path.join(skills_dir, "*", "SKILL.md"))):
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        m = _FRONTMATTER.match(text)
        assert m, f"{path}: no YAML frontmatter block"
        fm = yaml.safe_load(m.group(1))
        assert isinstance(fm, dict), f"{path}: frontmatter is not a mapping"
        out.append((os.path.basename(os.path.dirname(path)), fm))
    return out


def is_model_invocable(fm):
    return fm.get("disable-model-invocation") is not True


def listing_total(skills):
    return sum(len(fm.get("description") or "") for _, fm in skills if is_model_invocable(fm))


def violations(skills, ceiling=LISTING_CEILING_CHARS):
    """All rule violations as (rule, skill-or-None, detail) tuples; empty means compliant."""
    found = []
    for name, fm in skills:
        desc = fm.get("description") or ""
        if len(desc) == 0 or len(desc) > MAX_DESCRIPTION_CHARS:
            found.append(("description-length", name, len(desc)))
        if "model" in fm and fm.get("context") != "fork":
            found.append(("model-without-fork", name, fm.get("context")))
    total = listing_total(skills)
    if total > ceiling:
        found.append(("listing-ceiling", None, total))
    return found


# ── the real tree ────────────────────────────────────────────────────────────────────────────

def test_shipped_skills_tree_is_not_empty():
    skills = load_skills(SKILLS_DIR)
    assert len(skills) >= 35, f"expected the shipped skills tree, found {len(skills)} skills"
    assert listing_total(skills) > 0


def test_every_description_is_within_the_agent_skills_limit():
    bad = [v for v in violations(load_skills(SKILLS_DIR)) if v[0] == "description-length"]
    assert bad == [], f"descriptions over {MAX_DESCRIPTION_CHARS} chars: {bad}"


def test_model_invocable_listing_total_is_within_the_pinned_ceiling():
    skills = load_skills(SKILLS_DIR)
    total = listing_total(skills)
    assert total <= LISTING_CEILING_CHARS, (
        f"model-invocable description total {total} > ceiling {LISTING_CEILING_CHARS}; trim a "
        "description, move prose into the body, or set disable-model-invocation on an operator verb")


def test_infra_plugin_skills_are_within_the_same_rules_and_their_own_ceiling():
    skills = load_skills(INFRA_SKILLS_DIR)
    # 22 moved in 1.21.0; the 1.27.0 skill consolidation removed review, test and sandboxed-apply
    assert len(skills) == 19, f"expected the 19 infra skills, found {len(skills)}"
    found = violations(skills, ceiling=INFRA_LISTING_CEILING_CHARS)
    assert found == [], f"foundry-infra skills violate the listing rules: {found}"


def test_every_skill_with_model_also_forks_context():
    bad = [v for v in violations(load_skills(SKILLS_DIR)) if v[0] == "model-without-fork"]
    assert bad == [], f"skills with model: but no context: fork: {bad}"


# ── meta-tests: each rule must fire on a fixture that breaks it ─────────────────────────────────

def _write_skill(root, name, frontmatter):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8") as fh:
        fh.write("---\n" + yaml.safe_dump(frontmatter, sort_keys=False) + "---\n\n# " + name + "\n")


def _clean_tree(root):
    _write_skill(root, "alpha", {"name": "alpha", "description": "Do alpha. Use when alpha."})
    _write_skill(root, "beta", {"name": "beta", "description": "Do beta.",
                                "disable-model-invocation": True})
    _write_skill(root, "gamma", {"name": "gamma", "description": "Do gamma.",
                                 "model": "haiku", "context": "fork"})


def test_meta_clean_fixture_has_no_violations(tmp_path):
    _clean_tree(str(tmp_path))
    skills = load_skills(str(tmp_path))
    assert len(skills) == 3
    assert violations(skills, ceiling=100) == []


def test_meta_overlong_description_is_convicted(tmp_path):
    _clean_tree(str(tmp_path))
    _write_skill(str(tmp_path), "long", {"name": "long", "description": "x" * (MAX_DESCRIPTION_CHARS + 1),
                                         "disable-model-invocation": True})
    found = violations(load_skills(str(tmp_path)), ceiling=100)
    assert found == [("description-length", "long", MAX_DESCRIPTION_CHARS + 1)]


def test_meta_empty_description_is_convicted(tmp_path):
    _clean_tree(str(tmp_path))
    _write_skill(str(tmp_path), "empty", {"name": "empty", "description": "",
                                          "disable-model-invocation": True})
    found = violations(load_skills(str(tmp_path)), ceiling=100)
    assert found == [("description-length", "empty", 0)]


def test_meta_exactly_the_limit_is_allowed(tmp_path):
    _write_skill(str(tmp_path), "edge", {"name": "edge", "description": "x" * MAX_DESCRIPTION_CHARS,
                                         "disable-model-invocation": True})
    assert violations(load_skills(str(tmp_path)), ceiling=0) == []


def test_meta_listing_over_ceiling_is_convicted(tmp_path):
    _clean_tree(str(tmp_path))
    skills = load_skills(str(tmp_path))
    total = listing_total(skills)
    # alpha (25) + gamma (9); beta is hidden by disable-model-invocation and must not count.
    assert total == len("Do alpha. Use when alpha.") + len("Do gamma.")
    assert violations(skills, ceiling=total) == []
    assert violations(skills, ceiling=total - 1) == [("listing-ceiling", None, total)]


def test_meta_disable_model_invocation_must_be_literal_true(tmp_path):
    # A string "true" is not the boolean the harness reads; the skill must still count.
    _write_skill(str(tmp_path), "s", {"name": "s", "description": "Do s.",
                                      "disable-model-invocation": "true"})
    assert listing_total(load_skills(str(tmp_path))) == len("Do s.")


def test_meta_model_without_fork_is_convicted(tmp_path):
    _clean_tree(str(tmp_path))
    _write_skill(str(tmp_path), "switcher", {"name": "switcher", "description": "Do s.", "model": "opus"})
    found = violations(load_skills(str(tmp_path)), ceiling=100)
    assert found == [("model-without-fork", "switcher", None)]


# ── cache-safety: no hook changes the model or toggles an MCP server ────────────────────────────

HOOKS_JSON = os.path.join(REPO_ROOT, "hooks", "hooks.json")
_BREAKS_CACHE = re.compile(r"\bclaude\s+mcp\b|--model\b")


def hook_scripts(hooks_json_path=HOOKS_JSON, plugin_root=REPO_ROOT):
    """Absolute paths of every script a hook command runs (first token of the command)."""
    with open(hooks_json_path, encoding="utf-8") as fh:
        doc = json.load(fh)
    out = []
    for groups in doc["hooks"].values():
        for group in groups:
            for h in group["hooks"]:
                first = h["command"].split("\"/", 1)[-1].split()[0] if "${CLAUDE_PLUGIN_ROOT}" in h["command"] else None
                if first:
                    out.append(os.path.join(plugin_root, first))
    return sorted(set(out))


def cache_breaking_lines(paths):
    """(path, line-number) for each non-comment line that runs `claude mcp` or passes `--model`."""
    found = []
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if line.lstrip().startswith("#"):
                    continue
                if _BREAKS_CACHE.search(line):
                    found.append((path, n))
    return found


def test_hook_scripts_are_found():
    paths = hook_scripts()
    assert len(paths) >= 10, paths
    assert all(os.path.isfile(p) for p in paths), [p for p in paths if not os.path.isfile(p)]


def test_no_hook_changes_the_model_or_toggles_an_mcp_server():
    assert cache_breaking_lines(hook_scripts()) == []


def test_meta_hook_scan_convicts_a_model_switch_and_an_mcp_toggle(tmp_path):
    bad = tmp_path / "bad.sh"
    bad.write_text("#!/bin/sh\n# claude mcp add x (comment, ignored)\nclaude mcp add foo\n"
                   "claude --model opus -p hi\n", encoding="utf-8")
    good = tmp_path / "good.sh"
    good.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    assert cache_breaking_lines([str(bad), str(good)]) == [(str(bad), 3), (str(bad), 4)]
    assert cache_breaking_lines([str(good)]) == []
