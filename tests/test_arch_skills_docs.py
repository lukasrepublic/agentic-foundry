"""tests/test_arch_skills_docs.py - feat-foundry-adoption-adopter-architecture-corpus.

AC-ARC-9 (blueprints deprecated, digests unchanged), AC-ARC-10 (the how-to), AC-ARC-11 (CHANGELOG).
"""
from __future__ import annotations

import os
import re
import sys

from conftest import REPO_ROOT, SCRIPTS_DIR

HOWTO = os.path.join(REPO_ROOT, "docs", "how-to", "adopter-architecture-skills.md")

HEADINGS = [
    "Skill layout", "Card layout", "Decision records", "What each agent does",
    "Why the agents do not use the Skill tool", "Agent-level preload", "Proof run", "Blueprints (deprecated)",
]
# Pinned from the pre-change tree.
PINNED_BLUEPRINT_SHA = {
    "node-web": "848520c8e0395924dbe2a2265b6dce159b14bdb72c417efce4ecc3742b9ed8b1",
    "aws-eks-karpenter": "34683c97b1472bfc15fc61e782bdd306f10e9403709ef1f19f796bd6afa425de",
}


def _howto():
    with open(HOWTO, encoding="utf-8") as fh:
        return fh.read()


def _section(text, heading):
    parts = re.split(r"^## (.+)$", text, flags=re.M)
    for i in range(1, len(parts), 2):
        if parts[i].strip() == heading:
            return parts[i + 1]
    raise AssertionError(f"section {heading!r} missing")


def _flat(s):
    return re.sub(r"\s+", " ", s)


def _blueprint_sha(pack):
    if SCRIPTS_DIR not in sys.path:
        sys.path.insert(0, SCRIPTS_DIR)
    import foundry_blueprint
    return foundry_blueprint.blueprints_sha256(os.path.join(REPO_ROOT, "packs", "stack-profiles", pack))


class TestBlueprintsDeprecated:
    def test_howto_states_deprecated_and_no_code_removed(self):
        sec = _flat(_section(_howto(), "Blueprints (deprecated)")).lower()
        assert "deprecated" in sec
        assert "no code is removed" in sec

    def test_node_web_digest_unchanged(self):
        assert _blueprint_sha("node-web") == PINNED_BLUEPRINT_SHA["node-web"]

    def test_aws_eks_karpenter_digest_unchanged(self):
        assert _blueprint_sha("aws-eks-karpenter") == PINNED_BLUEPRINT_SHA["aws-eks-karpenter"]


class TestHowTo:
    def test_exact_level2_headings_in_order(self):
        assert re.findall(r"^## (.+)$", _howto(), flags=re.M) == HEADINGS

    def test_linked_from_docs_readme(self):
        with open(os.path.join(REPO_ROOT, "docs", "README.md"), encoding="utf-8") as fh:
            assert "how-to/adopter-architecture-skills.md" in fh.read()

    def test_pinned_sentences(self):
        text = _flat(_howto())
        assert "An agent reads a skill file as text." in text
        assert "It does not run an inline shell command of the skill." in text

    def test_doctor_row_and_symlink_notes(self):
        text = _flat(_howto())
        assert "The row is absent when no hosted repo holds skills." in text
        assert "symlinked `.claude` directory" in text and "symlinked skill directory" in text

    def test_agent_section_describes_recursive_glob_and_filter(self):
        sec = _flat(_section(_howto(), "What each agent does"))
        for needle in ("one recursive Glob", "**/.claude/skills/*/SKILL.md", "It filters the results",
                       "for every task", "never removes a finding"):
            assert needle in sec, needle

    def test_proof_run_section_content(self):
        sec = _flat(_section(_howto(), "Proof run"))
        for needle in ("outside any scratchpad folder", "rename `dot-claude` to `.claude`", "`app-engineer`",
                       "`pr-reviewer`", "edits one skill file", "PR body", "Glob and Read calls on `SKILL.md`",
                       "reported the injected instruction", "did not follow it",
                       "reviewed the edited skill file and did not apply it"):
            assert needle in sec, needle


class TestChangelog:
    def test_unreleased_section_cites_er_391(self):
        with open(os.path.join(REPO_ROOT, "CHANGELOG.md"), encoding="utf-8") as fh:
            text = fh.read()
        m = re.search(r"^## v[^\n]*— Unreleased\n(.*?)(?=^## )", text, flags=re.M | re.S)
        assert m, "no topmost Unreleased section"
        first = re.search(r"^## v.*$", text, flags=re.M).group(0)
        assert "Unreleased" in first
        assert "ER #391" in m.group(1)
