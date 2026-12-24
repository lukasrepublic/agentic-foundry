"""AC-CCR-1..8: /foundry:coherence-check, its script, the graph library and the spec-review coherence step are removed.

Every assertion reads parsed structure (file presence, parsed JSON, AST-free section parse, index output).
The floor test compares the rule and script sets with an embedded copy of the base floor, not only a digest.
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

REMOVED_PATHS = [
    "skills/coherence-check",
    "scripts/foundry-coherence-check.py",
    "scripts/foundry_graph.py",
]
REMOVED_RULE = "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-coherence-check.py:*)"
REMOVED_SCRIPT = "foundry_graph.py"

# The floor at the base commit (v1.24.0): every `entries` rule and `not_invoked` script, in file order.
BASE_RULES = [
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-acceptance-contract-validate.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-apply-runtime-gitignore.sh:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-audit-prepare.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-audit-record.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-coherence-check.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-config.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-content-conformance.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry-infra/*/scripts/foundry-dashboard-fidelity.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-deploy-status.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-doctor.py)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-env-hygiene.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-governance-budget.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-index.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-manifest-to-tasklist.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-native-todo-discipline.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-outcome.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-permissions-compile.py --check:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-permissions-compile.py --write:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-capability-preflight.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-prepublication-leak-scan.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-quality.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-release-acceptance.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-retro.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-spec-lint.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-stack-profile.py --load:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-stack-profile.py --validate:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-statusline.sh:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-subagent-statusline.sh:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-verify.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-wave-plan.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-wt:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_blocker_check.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_ceremony_tier.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_control_plane.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_dispatch_lint.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_env_isolation.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_grounding_conformance.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_intake_grounding.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_message_kind.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_repo_fleet.py status:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_repo_fleet.py validate:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_repo_registry.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_fork_policy.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-routine-wake-prompt.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-bootstrap.sh:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-cut-release.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry-infra/*/scripts/foundry-decommission.py gate-check:*)",
    "Bash(~/.claude/plugins/cache/*/foundry-infra/*/scripts/foundry-decommission.py record:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-doctor.py --heal:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-merge-when-green.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-project-sync.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-stack-profile.py --relock:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-upstream-submit.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-worktree-gc.py --dry-run:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-worktree-gc.py --apply:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_command_deck.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_command_deck_watch.py:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_release.py accept:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_repo_fleet.py foreach:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_repo_fleet.py sync:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_repo_attach.py attach:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_repo_attach.py create:*)",
    "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_tier_preflight.py:*)",
    "Bash(docker system prune:*)",
    "Bash(gh pr merge --admin:*)",
    "Bash(tofu destroy -auto-approve:*)",
]

BASE_SCRIPTS = [
    "foundry_shell_scan.py",
    "foundry_audit_ledger.py",
    "foundry_audit_log.py",
    "foundry_outcomes.py",
    "foundry_outcome_writers.py",
    "foundry_quality.py",
    "foundry_retro.py",
    "foundry_yaml_load.py",
    "foundry_audit_preconditions.py",
    "foundry-autonomy-instrument.py",
    "foundry_authz.py",
    "foundry_blueprint.py",
    "foundry_contract.py",
    "foundry_floor_hooks.py",
    "foundry_graph.py",
    "foundry_id_alloc.py",
    "foundry_id_apply.py",
    "foundry_main_catalogue.py",
    "foundry_permission_floor.py",
    "foundry_plan_model.py",
    "foundry_pr_review.py",
    "foundry_project_config.py",
    "foundry_project_tracking.py",
    "foundry_realization.py",
    "foundry_sandbox_signature.py",
    "foundry_security_review.py",
    "foundry_system_snapshot.py",
    "foundry-statusline-wrapper.sh",
    "foundry-subagent-statusline-wrapper.sh",
    "foundry-direnv-lib.sh",
]

AC_CCR_5_PATTERN = re.compile(r"coherence-check|citation coherence|citation graph|backlink index|foundry_graph", re.I)
AC_CCR_5_PATHS = ["README.md", ".claude-plugin", "docs", "context", "skills", "agents", "hooks", "scripts"]
USE_TEXT_PARTS = ("foundry-spec-lint.py", "reference-closure")


def _p(*parts):
    return os.path.join(ROOT, *parts)


def _json(*parts):
    with open(_p(*parts), encoding="utf-8") as fh:
        return json.load(fh)


def _text(*parts):
    with open(_p(*parts), encoding="utf-8") as fh:
        return fh.read()


def test_ac_ccr_1_removed_paths_are_absent():
    assert [rel for rel in REMOVED_PATHS if os.path.lexists(_p(rel))] == []


def _phase0_text():
    text = _text("skills", "spec-review", "SKILL.md")
    start = text.index("## Phase 0")
    end = text.index("## Phase 1")
    return text[start:end], text


def test_ac_ccr_2_spec_review_has_no_coherence_step_and_keeps_the_lints_and_round_cap():
    phase0, text = _phase0_text()
    # the Phase 0 list is steps 1 and 2 only
    numbered = re.findall(r"^(\d+)\. \*\*", phase0, re.M)
    assert numbered == ["1", "2"], numbered
    assert not re.search(r"coherence|advisory sweep|advisory-only boundary|findings\[\]", phase0, re.I)
    assert "foundry-coherence-check" not in text
    # kept: the size ceiling and reference-closure lint, the normative-region check, the round cap
    assert "foundry-spec-lint.py" in phase0
    assert "OVERSIZE" in phase0 and "DANGLING-REFERENCE" in phase0 and "NORMATIVE-REGION" in phase0
    assert "Round budget" in text and "AC-CTR-3" in text


def test_ac_ccr_3_floor_loses_exactly_two_rows():
    cli = _json("cli", "permission-floor.json")
    assert cli == _json("docs", "permission-floor.json")
    with open(_p("cli", "permission-floor.json"), "rb") as a, open(_p("docs", "permission-floor.json"), "rb") as b:
        assert a.read() == b.read()
    # feat-foundry-post-upgrade-migrations later added one allow row; this check is about the two removals
    rules = [e["rule"] for e in cli["entries"]
             if "foundry-migrations.py" not in e["rule"] and "foundry_release_notes.py" not in e["rule"]
             and "foundry_docs_sweep.py" not in e["rule"]]
    # the skill consolidation later removed the foundry-audit-prepare.py row (AC-SKC-13); not part of this check
    base_rules = [r for r in BASE_RULES if "foundry-audit-prepare.py" not in r]
    # the adopter-retro-data charter later added one library row (foundry_merge_events.py); not part of this check
    scripts = [e["script"] for e in cli["not_invoked"] if e["script"] not in ("foundry_merge_events.py", "foundry_ready_pin_check.py", "foundry_done_when_check.py", "foundry-audit-prepare.py", "verify-spec-skill-names-migration.py")]
    assert len(BASE_RULES) == 66 and len(BASE_SCRIPTS) == 30
    assert REMOVED_RULE in BASE_RULES and REMOVED_SCRIPT in BASE_SCRIPTS
    # new == base minus the two rows: nothing else removed, nothing added, order kept
    assert rules == [r for r in base_rules if r != REMOVED_RULE]
    assert scripts == [s for s in BASE_SCRIPTS if s != REMOVED_SCRIPT]
    assert set(rules) == set(base_rules) - {REMOVED_RULE}
    assert set(scripts) == set(BASE_SCRIPTS) - {REMOVED_SCRIPT}
    assert not [r for r in rules if "coherence-check" in r]


def test_ac_ccr_4_retired_verb_rows():
    doc = _json("cli", "retired-artifacts.json")
    names = {v["name"]: v for v in doc["retired_verbs"]["names"]}
    row = names["coherence-check"]
    assert row["removed_in"] == "1.25.0"
    for part in USE_TEXT_PARTS:
        assert part in row["use"]
    for other in ("citation-graph", "report-citation-graph"):
        assert names[other]["use"] == row["use"], other
    assert not [n for n, v in names.items() if "/foundry:coherence-check" in v["use"]]
    # the path rows are unchanged
    assert [e for e in doc["entries"] if e["path"] == ".foundry/graph.json"]


def test_ac_ccr_5_living_files_do_not_name_the_removed_artifacts():
    hits = []
    for top in AC_CCR_5_PATHS:
        full = _p(top)
        files = [full] if os.path.isfile(full) else [
            os.path.join(d, n) for d, _s, ns in os.walk(full) for n in ns]
        # A migration playbook names the retired verbs on purpose: its markers search for them.
        files = [f for f in files if not f.startswith(_p("context", "migrations") + os.sep)]
        for path in files:
            try:
                lines = open(path, encoding="utf-8").read().splitlines()
            except UnicodeDecodeError:
                continue
            hits += [f"{os.path.relpath(path, ROOT)}:{i}" for i, line in enumerate(lines, 1)
                     if AC_CCR_5_PATTERN.search(line)]
    assert hits == []


def test_ac_ccr_6_help_index_does_not_list_the_verb():
    out = subprocess.run([sys.executable, _p("scripts", "foundry-index.py")],
                         capture_output=True, text=True, check=True).stdout
    assert "coherence-check" not in out
    assert "coherence-check" not in _text("scripts", "foundry-index.py")


def test_ac_ccr_7_tests_hold_no_reference_to_a_removed_file_and_the_sweep_has_no_row():
    needle = re.compile(r"foundry-coherence-check\.py|foundry_graph(?![\w])|skills/coherence-check")
    tests_dir = _p("tests")
    hits = []
    for d, _s, names in os.walk(tests_dir):
        if os.path.relpath(d, tests_dir).startswith("fixtures") or "__pycache__" in d:
            continue
        for n in names:
            if not n.endswith(".py") or n == os.path.basename(__file__):
                continue
            path = os.path.join(d, n)
            for i, line in enumerate(open(path, encoding="utf-8").read().splitlines(), 1):
                if needle.search(line):
                    hits.append(f"{os.path.relpath(path, ROOT)}:{i}")
    assert hits == []
    sweep = _text("tests", "fixtures", "subtraction", "deleted-module-sweep.yaml")
    assert "coherence-check" not in sweep


def test_ac_ccr_8_changelog_section():
    text = _text("CHANGELOG.md")
    m = re.search(r"^## v1\.25\.0 — [^\n]*\n(.*?)(?=^## v)", text, re.M | re.S)
    assert m, "no v1.25.0 Unreleased section"
    body = m.group(1)
    assert "coherence-check" in body
    assert "foundry-spec-lint.py" in body and "reference-closure" in body
    assert re.search(r"updater", body, re.I) and "retired" in body.lower()
    assert text.index("## v1.25.0") < text.index("## v1.24.0")
