"""charter `coherence-and-two-rounds` (R0 `ac-r0-living-spec-process`) — two review rounds, then ship or park.

The Phase 0 release corpus coherence step of this charter (AC-CTR-1/-2) was removed with
`/foundry:coherence-check` (charter `foundry-coherence-check-removal`). The two-round cap and the
Block-locator rule (AC-CTR-3 to AC-CTR-5) stay.

`test_block_without_locator_is_risk` and `test_third_round_is_operator_fork` exercise small pure
functions defined in THIS test file that mirror the rule text `agents/spec-reviewer.md` and
`skills/spec-review/SKILL.md` document for a human/agent to apply; each test also greps the two
documents for the rule so the documented contract and the tested behavior cannot silently drift apart.
"""
import os
import re

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_MD = os.path.join(REPO_ROOT, "skills", "spec-review", "SKILL.md")
REVIEWER_MD = os.path.join(REPO_ROOT, "agents", "spec-reviewer.md")


# --------------------------------------------------------------------------------------- #
# Pure helpers mirroring the documented rules (AC-CTR-3/-4).
# --------------------------------------------------------------------------------------- #

_CHECKPOINT_RE = re.compile(r"AC-[A-Z0-9]+-\d+")
_FILE_LINE_RE = re.compile(r"[\w./-]+\.\w+:\d+")


def classify_finding(category: str, text: str) -> str:
    """AC-CTR-4/-5: a Block citing neither a checkpoint id nor a file:line locator downgrades
    to Risk. Any other category (or a located Block) passes through unchanged."""
    if category != "Block":
        return category
    if _CHECKPOINT_RE.search(text) or _FILE_LINE_RE.search(text):
        return "Block"
    return "Risk"


def allowed_round(round_number: int, operator_fork_recorded: bool) -> bool:
    """AC-CTR-3: rounds 1 and 2 always allowed; round 3+ only with a recorded operator fork."""
    if round_number <= 2:
        return True
    return operator_fork_recorded


# --------------------------------------------------------------------------------------- #
# AC-CTR-4/-5 — a Block without a locator downgrades to Risk.
# --------------------------------------------------------------------------------------- #

def test_block_without_locator_is_risk():
    assert classify_finding("Block", "the criterion is vague and hard to verify") == "Risk"
    assert classify_finding("Block", "AC-FOO-1 is unmeasurable, drop the adjective") == "Block"
    assert classify_finding("Block", "spec.md:42 has a dangling reference") == "Block"
    # Risk/Nit are never touched by the locator rule.
    assert classify_finding("Risk", "thin prior-art grounding, no locator given") == "Risk"
    assert classify_finding("Nit", "typo") == "Nit"


def test_locator_rule_is_documented_in_both_files():
    for path in (SKILL_MD, REVIEWER_MD):
        text = open(path, encoding="utf-8").read()
        assert "AC-CTR-4" in text or "AC-<TOKEN>-<n>" in text
        assert "file:line" in text
        assert "Risk" in text and "Block" in text


# --------------------------------------------------------------------------------------- #
# AC-CTR-3 — two rounds, then ship or park; round 3 is the operator's fork.
# --------------------------------------------------------------------------------------- #

def test_third_round_is_operator_fork():
    assert allowed_round(1, operator_fork_recorded=False) is True
    assert allowed_round(2, operator_fork_recorded=False) is True
    assert allowed_round(3, operator_fork_recorded=False) is False
    assert allowed_round(3, operator_fork_recorded=True) is True
    assert allowed_round(4, operator_fork_recorded=False) is False


def test_round_budget_is_documented_in_skill():
    text = open(SKILL_MD, encoding="utf-8").read()
    normalized = re.sub(r"\s+", " ", text)
    assert "one further remediation round" in normalized
    assert "## Clarifications" in text
    assert "no automatic third round" in normalized.lower() or "never a silent automatic loop" in normalized
