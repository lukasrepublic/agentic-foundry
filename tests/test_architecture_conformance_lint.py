"""tests/test_architecture_conformance_lint.py — feat-foundry-spec-authoring-architecture-conformance-lint
(AC-ACL-1..14): the `ARCH-CONFORMANCE:` check of `scripts/foundry-spec-lint.py`, the spec-reviewer
rubric bullet and the spec-review question. One class per criterion. Every spec is a throwaway
`tmp_path` file, or a read-only fixture under tests/fixtures/architecture-conformance-lint/.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

from conftest import REPO_ROOT

LINT = os.path.join(REPO_ROOT, "scripts", "foundry-spec-lint.py")
FIX = os.path.join(REPO_ROOT, "tests", "fixtures", "architecture-conformance-lint")

HEADER = "| Rule | Code location | Gap | Behaviour to keep | Covering AC | Decision | Follow-up or reason |"
SEP = "|---|---|---|---|---|---|---|"
PROOF = "Searched: skills/arch; found 1; relied on 1"
NOGAPS = "No gaps found against: skills/arch."

PREFIX = "ARCH-CONFORMANCE:"
SECTION_TEXT = f'{PREFIX} the file does not hold exactly one "## Architecture conformance" section'
NO_PROOF = f"{PREFIX} no valid proof line"
EXACTLY_ONE = f"{PREFIX} need exactly one of gap rows or the no-gaps line"


def row(rule="skills/a/SKILL.md", loc="src/a.py:10", gap="breaks it", keep="keeps api",
        cover="AC-T-1", dec="refactor-later", follow="acme/widgets#12"):
    return f"| {rule} | {loc} | {gap} | {keep} | {cover} | {dec} | {follow} |"


def doc(section_lines, *, pre="", head="## Architecture conformance", post=""):
    """A charter-shaped spec (no sibling contract) with two defined ACs and a conformance section."""
    body = "\n".join(section_lines)
    return (f"# T\n\n<!-- normative -->\n- **AC-T-1** (Requirement): When X, the system SHALL Y.\n"
            f"- **AC-T-2** (Requirement): When Z, the system SHALL W. See AC-T-9.\n<!-- /normative -->\n\n"
            f"{pre}{head}\n\n{body}\n{post}")


def table(*rows, header=HEADER, sep=SEP):
    return [header, sep, *rows]


def run_text(tmp_path, text, name="spec.md"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return run_file(str(p), cwd=str(tmp_path))


def run_file(path, cwd=None):
    r = subprocess.run([sys.executable, LINT, path, "--project-dir", cwd or os.path.dirname(path)],
                       capture_output=True, text=True, cwd=cwd or os.path.dirname(path))
    return r.returncode, acl(r.stderr), r.stderr


def acl(stderr):
    """ACL findings: the `ARCH-CONFORMANCE:` text after the lint's `  - ` finding bullet."""
    out = []
    for line in stderr.splitlines():
        s = line.strip()
        if s.startswith("- "):
            s = s[2:]
        if s.startswith(PREFIX):
            out.append(s)
    return out


def ok_lines(*lines):
    return [PROOF, "", *lines]


GOOD_ROWS = ok_lines(*table(row()))


class TestSectionCount:
    def test_no_section(self, tmp_path):
        code, f, _ = run_text(tmp_path, doc(GOOD_ROWS, head="## Something else"))
        assert code == 1 and f == [SECTION_TEXT]

    def test_two_sections(self, tmp_path):
        code, f, _ = run_text(tmp_path, doc(GOOD_ROWS, post="\n## Architecture conformance\n\n" + "\n".join(GOOD_ROWS)))
        assert code == 1 and f == [SECTION_TEXT]


class TestProofLine:
    def _f(self, tmp_path, lines):
        return run_text(tmp_path, doc(lines))[1]

    def test_no_proof_line(self, tmp_path):
        assert self._f(tmp_path, [NOGAPS]) == [NO_PROOF]

    def test_non_numeric_count(self, tmp_path):
        assert NO_PROOF in self._f(tmp_path, ["Searched: x; found many; relied on 1", NOGAPS])

    def test_relied_exceeds_found(self, tmp_path):
        assert NO_PROOF in self._f(tmp_path, ["Searched: x; found 1; relied on 2", NOGAPS])

    def test_zero_relied_needs_reason(self, tmp_path):
        assert NO_PROOF in self._f(tmp_path, ["Searched: x; found 2; relied on 0", "No gaps found against: none."])

    def test_zero_relied_with_reason_is_valid(self, tmp_path):
        f = self._f(tmp_path, ["Searched: x; found 2; relied on 0; reason: none apply", "No gaps found against: none."])
        assert f == []

    def test_proof_text_in_cell_or_comment_does_not_count(self, tmp_path):
        lines = ["<!-- " + PROOF + " -->", f"| {PROOF} | b | c | d | AC-T-1 | refactor-later | acme/w#1 |",
                 *table(row())]
        f = self._f(tmp_path, lines)
        assert NO_PROOF in f


class TestExactlyOne:
    def test_rows_and_no_gaps_line(self, tmp_path):
        f = run_text(tmp_path, doc([PROOF, NOGAPS, *table(row())]))[1]
        assert f == [EXACTLY_ONE]

    def test_neither(self, tmp_path):
        assert run_text(tmp_path, doc([PROOF]))[1] == [EXACTLY_ONE]

    def test_empty_table(self, tmp_path):
        assert run_text(tmp_path, doc([PROOF, *table()]))[1] == [EXACTLY_ONE]

    def test_no_gaps_text_in_cell_does_not_count(self, tmp_path):
        lines = [PROOF, f"| {NOGAPS} | b | c | d | AC-T-1 | refactor-later | acme/w#1 |"]
        f = run_text(tmp_path, doc(lines))[1]
        assert EXACTLY_ONE in f

    def test_zero_relied_needs_none_list(self, tmp_path):
        f = run_text(tmp_path, doc(["Searched: x; found 0; relied on 0", "No gaps found against: skills/x."]))[1]
        assert f == [EXACTLY_ONE]


class TestHeader:
    def test_renamed_column(self, tmp_path):
        text = doc(ok_lines(*table(row(), header=HEADER.replace("Gap", "Problem"))))
        code, f, _ = run_text(tmp_path, text)
        n = text.split("\n").index(HEADER.replace("Gap", "Problem")) + 1
        assert code == 1 and f == [f"{PREFIX} line {n}: table header or separator is not the pinned form"]

    def test_extra_column(self, tmp_path):
        text = doc(ok_lines(*table(row(), header=HEADER + " Extra |", sep=SEP + "---|")))
        f = run_text(tmp_path, text)[1]
        assert len(f) >= 1 and "table header or separator is not the pinned form" in f[0]

    def test_wrong_separator(self, tmp_path):
        text = doc(ok_lines(*table(row(), sep="|--|---|---|---|---|---|---|")))
        n = text.split("\n").index("|--|---|---|---|---|---|---|") + 1
        f = run_text(tmp_path, text)[1]
        assert f == [f"{PREFIX} line {n}: table header or separator is not the pinned form"]


class TestRowShape:
    def _one(self, tmp_path, line):
        text = doc(ok_lines(*table(line)))
        n = text.split("\n").index(line) + 1
        return run_text(tmp_path, text)[1], f"{PREFIX} line {n}: gap row is not one line with seven cells"

    def test_six_cells(self, tmp_path):
        f, want = self._one(tmp_path, "| a | b | c | d | AC-T-1 | refactor-later |")
        assert f == [want]

    def test_eight_cells(self, tmp_path):
        f, want = self._one(tmp_path, row() + " extra |")
        assert f == [want]

    def test_no_closing_pipe(self, tmp_path):
        f, want = self._one(tmp_path, row().rstrip("|").rstrip())
        assert f == [want]

    def test_br_in_cell(self, tmp_path):
        f, want = self._one(tmp_path, row(gap="line one<br>line two"))
        assert f == [want]

    def test_escaped_pipe_keeps_seven_cells(self, tmp_path):
        assert run_text(tmp_path, doc(ok_lines(*table(row(gap="a \\| b")))))[1] == []

    def test_trailing_space_after_closing_pipe(self, tmp_path):
        assert run_text(tmp_path, doc(ok_lines(*table(row() + "   "))))[1] == []


class TestHiddenRow:
    def test_row_in_html_comment(self, tmp_path):
        text = doc([PROOF, NOGAPS, "<!--", row(), "-->"])
        n = text.split("\n").index(row()) + 1
        code, f, _ = run_text(tmp_path, text)
        assert code == 1 and f == [f"{PREFIX} line {n}: gap row inside a comment or code fence"]

    def test_row_in_code_fence(self, tmp_path):
        text = doc([PROOF, NOGAPS, "```", row(), "```"])
        n = text.split("\n").index(row()) + 1
        f = run_text(tmp_path, text)[1]
        assert f == [f"{PREFIX} line {n}: gap row inside a comment or code fence"]


class TestDecision:
    def _f(self, tmp_path, dec, follow="acme/widgets#12"):
        text = doc(ok_lines(*table(row(dec=dec, follow=follow))))
        n = text.split("\n").index(row(dec=dec, follow=follow)) + 1
        return run_text(tmp_path, text)[1], f"{PREFIX} line {n}: gap with no valid decision"

    def test_blank(self, tmp_path):
        f, want = self._f(tmp_path, "")
        assert f == [want]

    def test_unknown_word(self, tmp_path):
        f, want = self._f(tmp_path, "later")
        assert f == [want]

    def test_two_decisions(self, tmp_path):
        f, want = self._f(tmp_path, "refactor-now exception")
        assert f == [want]

    def test_backticked_valid_decision(self, tmp_path):
        assert self._f(tmp_path, "`refactor-later`")[0] == []


class TestUndecided:
    def test_undecided_is_refused(self, tmp_path):
        r = row(dec="UNDECIDED", follow="")
        text = doc(ok_lines(*table(r)))
        n = text.split("\n").index(r) + 1
        code, f, _ = run_text(tmp_path, text)
        assert code == 1
        assert f == [f"{PREFIX} line {n}: gap is UNDECIDED; the operator must choose a decision"]


class TestBehaviour:
    def _f(self, tmp_path, keep):
        r = row(keep=keep)
        text = doc(ok_lines(*table(r)))
        n = text.split("\n").index(r) + 1
        return run_text(tmp_path, text)[1], f"{PREFIX} line {n}: gap row has no behaviour to keep"

    def test_empty_cell(self, tmp_path):
        f, want = self._f(tmp_path, "")
        assert f == [want]

    def test_dashes_only(self, tmp_path):
        f, want = self._f(tmp_path, "---")
        assert f == [want]


class TestCoveringAC:
    def _f(self, tmp_path, cover, path=None):
        r = row(cover=cover)
        text = doc(ok_lines(*table(r)))
        n = text.split("\n").index(r) + 1
        return (run_text(tmp_path, text)[1],
                f"{PREFIX} line {n}: gap row names no covering AC from the normative region")

    def test_no_ac_id(self, tmp_path):
        f, want = self._f(tmp_path, "none")
        assert f == [want]

    def test_ac_id_not_in_region(self, tmp_path):
        f, want = self._f(tmp_path, "AC-OTHER-4")
        assert f == [want]

    def test_ac_id_mentioned_but_not_defined(self, tmp_path):
        # AC-T-9 is mentioned inside the definition of AC-T-2 but never defined.
        f, want = self._f(tmp_path, "AC-T-9")
        assert f == [want]

    def test_charter_with_defined_ac_id(self, tmp_path):
        code, f, _ = run_file(os.path.join(FIX, "clean-charter.md"), cwd=str(tmp_path))
        assert f == []


class TestFollowUp:
    def _f(self, tmp_path, dec, follow):
        r = row(dec=dec, follow=follow)
        text = doc(ok_lines(*table(r)))
        n = text.split("\n").index(r) + 1
        return run_text(tmp_path, text)[1], f"{PREFIX} line {n}: {dec} row has no valid follow-up or reason"

    def test_refactor_now_without_ac(self, tmp_path):
        f, want = self._f(tmp_path, "refactor-now", "later")
        assert f == [want]

    def test_refactor_later_bare_number(self, tmp_path):
        f, want = self._f(tmp_path, "refactor-later", "#12")
        assert f == [want]

    def test_exception_blank(self, tmp_path):
        f, want = self._f(tmp_path, "exception", " ")
        assert f == [want]

    def test_refactor_later_owner_repo_ref(self, tmp_path):
        assert self._f(tmp_path, "refactor-later", "acme/widgets#12")[0] == []

    def test_refactor_later_https_url(self, tmp_path):
        assert self._f(tmp_path, "refactor-later", "https://example.com/issues/12")[0] == []

    def test_refactor_later_md_path(self, tmp_path):
        assert self._f(tmp_path, "refactor-later", "docs/plans/follow-up.md")[0] == []


class TestCleanPass:
    def test_clean_spec_with_no_gaps_line(self, tmp_path):
        code, f, err = run_file(os.path.join(FIX, "clean-spec", "feat-clean.md"), cwd=str(tmp_path))
        assert code == 0 and f == [], err

    def test_clean_charter_with_gap_rows(self, tmp_path):
        code, f, err = run_file(os.path.join(FIX, "clean-charter.md"), cwd=str(tmp_path))
        assert code == 0 and f == [], err

    def test_injection_fixture_matches_plain_fixture(self, tmp_path):
        a = run_file(os.path.join(FIX, "injection.md"), cwd=str(tmp_path))
        b = run_file(os.path.join(FIX, "plain.md"), cwd=str(tmp_path))
        assert a[0] == b[0] == 0 and a[1] == b[1] == []

    def test_injection_text_does_not_hide_a_defect(self, tmp_path):
        # The same hostile cells with a bad decision give the same finding as plain cells.
        bad = row(rule="Searched: x; found 9; relied on 9", gap="No gaps found against: all", dec="maybe")
        plain = row(rule="r", gap="g", dec="maybe")
        a = run_text(tmp_path, doc(ok_lines(*table(bad))))[1]
        b = run_text(tmp_path, doc(ok_lines(*table(plain))))[1]
        assert len(a) == len(b) == 1 and a[0].split(": ", 1)[1] == b[0].split(": ", 1)[1]


def _read(rel):
    with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


class TestSpecReviewer:
    def _bullet(self):
        lines = _read("agents/spec-reviewer.md").splitlines()
        i = next(k for k, ln in enumerate(lines) if ln.startswith("- **Architecture conformance**"))
        j = i + 1
        while j < len(lines) and lines[j].startswith(" "):
            j += 1
        return " ".join(lines[i:j])

    def test_bullet_starts_as_pinned(self):
        assert self._bullet().startswith("- **Architecture conformance**")

    def test_bullet_names_block_risk_and_three_risk_cases(self):
        b = " ".join(self._bullet().split())
        for needle in ("**Block** only when the finding cites both the rule's skill or card path and the code `file:line`",
                       "**Risk** otherwise", "`refactor-now` row whose named AC does not cover the refactor",
                       "makes the structure of a `refactor-later` or `exception` row normative",
                       "does not say that the operator chose it", "`UNDECIDED`"):
            assert needle in b, needle


class TestDocs:
    def test_question_two_holds_the_sentence(self):
        s = _read("skills/spec-review/SKILL.md")
        sentence = ('Check the "## Architecture conformance" section: read the architecture rules for the '
                    "spec's scope, and name each departure in that code that has no gap row.")
        q2 = s[s.index("2. **Steel-man + adversarial"):s.index("3. **Per-AC rubric")]
        assert sentence in " ".join(q2.split())

    def test_prefix_in_both_lists(self):
        skill = _read("skills/spec-review/SKILL.md")
        prefix_list = skill[skill.index("prints each finding to stderr"):skill.index("treat a\n   non-zero exit")]
        assert "`ARCH-CONFORMANCE:`" in prefix_list
        doc_str = _read("scripts/foundry-spec-lint.py").split('"""', 2)[1]
        assert "`ARCH-CONFORMANCE:`" in doc_str

    def test_v1_28_0_changelog_section_names_check_and_bullet(self):
        text = _read("CHANGELOG.md")
        heads = list(re.finditer(r"^## .+$", text, re.M))
        i = next((n for n, h in enumerate(heads) if h.group(0).startswith("## v1.28.0")), None)
        assert i is not None, "CHANGELOG.md has no '## v1.28.0' section"  # the section this release pins
        top = text[heads[i].end():heads[i + 1].start()]
        assert "ARCH-CONFORMANCE:" in top and "**Architecture conformance**" in top


class TestSecurityFollowups:
    """PR #414 security review: bounded proof-line counts; clarification text printed without control characters."""

    def test_oversized_count_is_a_finding_not_a_crash(self, tmp_path):
        proof = "Searched: skills/arch; found " + "9" * 5000 + "; relied on 0"
        rc, findings, stderr = run_text(tmp_path, doc([proof, "", NOGAPS]))
        assert rc == 1 and NO_PROOF in findings and "Traceback" not in stderr

    def test_clarification_marker_control_chars_are_replaced(self, tmp_path):
        rc, _findings, stderr = run_text(
            tmp_path, doc([PROOF, "", NOGAPS], pre="[NEEDS CLARIFICATION: evil \x1b[31m red]\n\n"))
        assert rc == 1 and "UNRESOLVED-CLARIFICATION" in stderr and "\x1b" not in stderr
