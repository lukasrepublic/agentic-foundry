"""tests/test_release_ruleset_template.py: the shipped `release/*` ruleset template
(feat-foundry-git-discipline-hook-shrink, AC-GDS-13)."""
from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RELEASE = REPO / "rulesets" / "tier-a-merge-floor-release-branches.json"
DEFAULT = REPO / "rulesets" / "tier-a-merge-floor.json"


def _load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def _contexts(doc):
    return [c["context"] for r in doc["rules"] if r["type"] == "required_status_checks"
            for c in r["parameters"]["required_status_checks"]]


class TestReleaseRuleset:
    def test_include_is_exactly_release_branches(self):
        assert _load(RELEASE)["conditions"]["ref_name"]["include"] == ["refs/heads/release/*"]

    def test_bypass_actors_empty(self):
        assert _load(RELEASE)["bypass_actors"] == []

    def test_rule_types_equal_default_template(self):
        assert sorted(r["type"] for r in _load(RELEASE)["rules"]) == sorted(r["type"] for r in _load(DEFAULT)["rules"])

    def test_only_required_context_is_placeholder(self):
        assert _contexts(_load(RELEASE)) == ["<MERGE-GATE-CONTEXT>"]

    def test_checks_not_enforced_on_branch_create(self):
        # a `release/*` branch is cut from a `main` squash commit, which carries no PR checks;
        # without this flag GitHub refuses to create the branch
        params = [r["parameters"] for r in _load(RELEASE)["rules"] if r["type"] == "required_status_checks"]
        assert len(params) == 1 and params[0]["do_not_enforce_on_create"] is True
        assert "do_not_enforce_on_create" in (REPO / "docs" / "merge-floor.md").read_text(encoding="utf-8")

    def test_init_step_5_names_both_files(self):
        text = (REPO / "skills" / "init" / "SKILL.md").read_text(encoding="utf-8")
        m = re.search(r"^5\. .*?(?=^6\. )", text, re.M | re.S)
        assert m, "no step 5 in skills/init/SKILL.md"
        assert "rulesets/tier-a-merge-floor.json" in m.group(0)
        assert "rulesets/tier-a-merge-floor-release-branches.json" in m.group(0)
