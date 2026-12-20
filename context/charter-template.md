# Charter template — the one-page spec for a small change

A **charter** is the one-page spec for a single small atom. It is deliberately NOT an atomic spec
plus acceptance contract: no deep-audit ceremony. The charter passes `/foundry:spec-review` and is
committed to the workspace before the build starts (Definition of Ready) — the commit IS the
record (git history is the ledger). Its **Scope** section
names the paths the build may touch. Requirements changed mid-build? Edit the charter and
commit again — a fresh history entry.

Copy the block below; keep it under a page. Delete guidance comments, but keep the two
`normative` fence lines around the acceptance criteria: the spec lint (`foundry-spec-lint.py`)
requires them, and runs the same checks on a charter as on an atomic spec.

```markdown
# Charter: <imperative one-line goal>

**Date:** <YYYY-MM-DD> · **Repo:** <target repo>

## Goal
<2-4 sentences: what exists when this is done, and why now.>

<!-- normative -->
## Acceptance criteria
<!-- EARS-phrased, singular, testable. 3-7 criteria; more means this is not one atom.
     Each criterion starts with a stable ID: - **AC-<TOKEN>-<n>** -->
- **AC-<TOKEN>-1**: WHEN <trigger>, THE SYSTEM SHALL <measurable behavior>.
- **AC-<TOKEN>-2**: WHILE <state>, THE SYSTEM SHALL <invariant>.
- **AC-<TOKEN>-3**: IF <unwanted condition>, THEN THE SYSTEM SHALL <required response>.
<!-- /normative -->

## Non-functional requirements
<!-- Name the qualities that matter for this change: performance, security, accessibility and
     reliability. A requirement that must be verified becomes an acceptance criterion above.
     The section may say `None.` when no quality applies. -->
None.

## Done when
<!-- >=1 machine-checkable locator: test:<path>[::name] | cli:<command> | file:<path> |
     checkpoint:AC-<TOKEN>-<n>. The driver (a command-deck tick) yields on these — a
     stop with none met and no escalate_when hit is a silent yield, not a finish. -->
- <locator>

## Escalate when
<!-- closed set only: external-provisioning | credential-step | no-consensus-after-research |
     security-widening | irreversible-action. Omit a member that does not apply; add none new. -->
- <member>

## Requires capabilities
<!-- OPTIONAL: what this build needs (network egress, a credential, a cloud CLI). A later change
     here is a boundary widening (AC-AMND-1(b)). -->
- <capability>

## Out of scope
<!-- what a reasonable implementer might assume is included, but is not -->
- <explicitly excluded item>

## Architecture conformance

<!-- Proof line: replace <roots>, <N> and <M>. Add "; reason: <text>" after <M> when <N> is greater
than 0 and <M> is 0 (the clause is required in that case). -->
Searched: <roots>; found <N>; relied on <M>

<!-- Decisions: refactor-now = this atom changes the code to follow the rule; refactor-later = the code
keeps the gap, and a follow-up (<owner>/<repo>#<n>, an https:// URL or a repository path) tracks it;
exception = the gap stays, with a stated reason. Only the operator chooses; UNDECIDED parks the choice
and the spec lint refuses it. With no gap, replace the table with the line
"No gaps found against: <skills>." (or "No gaps found against: none." when found is 0). -->
| Rule | Code location | Gap | Behaviour to keep | Covering AC | Decision | Follow-up or reason |
|---|---|---|---|---|---|---|
| <skill or card path> | <path:line> | <what departs, in your own words> | <behaviour that stays> | AC-<TOKEN>-1 | UNDECIDED | <follow-up or reason> |

## Scope (write boundary)
<!-- literal paths only — no globs; these become the light marker's allowed/denied paths -->
allowed_paths:
  - <path/to/file-or-dir>
denied_paths: []          # security surfaces are refused by the charter size itself; list extras here

## Verification
<!-- how "done" is demonstrated: the test/command a reviewer or CI runs -->
- <command or test name> → <expected outcome>

## Merge
operator-merges            # or: auto-merge-on-green (explicit opt-in, per PR)

## Status
Status: Draft | Ready | Done. After Done the spec is not edited; a new change gets a new spec.
```

## Rules for a charter

- Use a charter for a small change. An atom that needs the full spec and acceptance contract (see
  `skills/spec-new/SKILL.md` "Spec size") does not use this template.
- The charter passes `/foundry:spec-review` and is committed (Definition of Ready) before build.
- Security surfaces (auth / secrets / floor machinery) can never ride a charter — use the full
  spec, and the `security-path` CI gate flags the realized diff.
- Build in an isolated worktree (native Agent `isolation: worktree`); PR-then-merge; CI green +
  a fresh-context `pr-reviewer` pass before merge.
