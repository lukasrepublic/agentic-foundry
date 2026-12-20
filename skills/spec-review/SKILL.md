---
name: spec-review
description: 'Review a spec before Definition of Ready, from a quick once-over to a hard red-team: pre-lints, three fresh-context reviewer questions (prior art, adversarial, per-AC), at most two fix rounds. Use for "review this spec", "poke holes in the ACs", "is this Story Ready", "tear the spec apart".'
---

# /foundry:spec-review — the single-pass review (the default before Ready)

> **Scope and triggers** (kept out of the frontmatter description so the skill listing stays small): Glossary term Refinement. Also trigger on "refine this Story". The single-pass spec review (/foundry:spec-review) — the default review verb before Definition of Ready, the multi-pass deep audit was retired in 1.27.0 (measured: multi-pass runs did not converge, and paying findings landed in rounds 1-2). Also the verb for a deep, adversarial or red-team spec review: the steel-man+adversarial question is that lens. Phase 0 deterministic pre-lints (the CONSTITUTION.md §12 binding size ceiling, no override; reference-closure; normative-region presence) — a REFUSE stops here, before any LLM spend. Phase 1 fans out three fresh-context questions via the spec-reviewer agent (prior-art / steel-man+adversarial consolidated / per-AC rubric) plus a conditional one-shot security question for security-flagged specs. Phase 2 caps remediation at two rounds — a third requires an operator decision recorded in the spec Clarifications — and downgrades a locator-less Block to Risk. Phase 3 records the review evidence; the committed spec is Ready when it meets the Definition of Ready. Trigger when a spec is drafted/refined and needs review before it is Ready.

The single-pass review follows the industry-consensus shape (Spec-Kit/Kiro).
The multi-pass remediate-between-passes engine was **retired in 1.27.0** —
the measured record: multi-pass runs do not converge, rounds 3+ regenerate rather than
resolved findings, and every documented paying catch landed in rounds 1–2 (87% ≤2 rounds), which
is why the single-pass review is the default.
**`/foundry:spec-review` is the one spec review verb**, also for a request for a deep,
adversarial or red-team review: its steel-man+adversarial question is that lens, and a third
round needs a recorded operator decision (Phase 2).

**CONSTITUTION.md is the checked standard.** Every criterion below cites the CONSTITUTION.md
section it enforces (§12 the size ceiling, §13 EARS/AC quality, §14 prior art, §15 out-of-scope,
§16 UI/UX intent, §17 executable checkpoints). An adopter workspace ships its own copy from
`context/constitution-template.md`.

## When to trigger

- A spec is drafted or refined (via `/foundry:spec-new` or a direct edit) and needs review before
  committing the spec as Ready (for a code atom) or before merging to the workspace `main` (Definition of Ready, CONSTITUTION.md §I.1).
- "/foundry:spec-review `<spec>`", "review this spec", "is this spec Ready".
- **Default on** for any non-`trivial`-tier atom.

### The `trivial` tier (feat-foundry-ceremony-tiering, AC-CTR-13)

When the classified ceremony tier is trivial, the review is skipped only when the operator supplies the verbatim token `skip review; reason: <one-line>` — never framed as optional, numbered, or scope-conditional, and never inferred from the tier alone.

The fallback: absent that token, run the small-tier mask (the consolidated steel-man + adversarial question) instead of skipping — `trivial` is operator-gated, never a silent skip.

## Phase 0 — deterministic pre-lints (before any LLM dispatch, zero token cost)

Run these checks, in order, over the target `<spec>` (and its sibling `acceptance-contract.yaml`
if one exists). **Any REFUSE stops here** — fix the spec, re-run Phase 0 before spending any LLM
budget on Phase 1 (the "cheap, deterministic, zero-token, run first" lesson,
the deep audit engine's G-2/G-3/G-4 preconditions).

1. **Every deterministic lint — by command, not by describing an import.** Run:
   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-spec-lint.py" <spec> [--project-dir <dir>]
   ```
   `foundry-spec-lint.py` is a small, dedicated CLI wrapping the reused deterministic checks
   below — never re-implementing them, and never inlining an ad-hoc Python import into this skill.
   A charter runs the same Phase 0 and the same tier-selected Phase 1 as an atomic spec. A charter
   is a file with no sibling `acceptance-contract.yaml`. The lint skips only the contract-reading
   checks for a charter (`PREREQUISITE-UNCHECKABLE:` and the `ui:` checkpoint trigger).
   - **Size ceiling — CONSTITUTION.md §12, binding, no override.** `spec_size_metrics(spec_text)`
     (`scripts/foundry-audit-prepare.py` — distinct normative AC-IDs + total word count) against a
     ceiling **HARDCODED at 14 ACs / 8,000 words** — deliberately not the adopter-tunable
     `.claude/foundry-project.json` `gates.audit_size` resolution the old deep spec audit
     engine read (that knob soft-tuned the deep audit engine's own warn/hard thresholds; the ceiling
     this lint enforces is a constitution-bound floor, not an adopter dial). **Oversize fails
     unconditionally** — `foundry-spec-lint.py` exposes no override flag, full stop (the size
     ceiling is the one control the data fully validates — it is made binding, not advisory). The
     remedy is **decomposition into smaller atoms**, never a bypass.
   - **Reference-closure — CONSTITUTION.md §14 (grounding integrity).**
     `gate_reference_closure(spec_path, project_dir=...)` (`scripts/foundry_audit_preconditions.py`,
     the deep audit engine's G-4 gate, used here as a cheap deterministic lint).
     Every `[[feat-slug]]` / `[Atom: <id>]` / bare `AC-<PREFIX>-<N>` reference in the spec's
     normative region must resolve to a live, non-superseded corpus atom (Ready if the
     reference is load-bearing) — a dangling reference fails, naming it.

   - **Normative region.** `NORMATIVE-REGION:` — the spec carries a balanced
     `<!-- normative -->` … `<!-- /normative -->` region with at least one stable AC-ID. An absent
     or empty region refuses — there is nothing to review.
   - **Unterminated block.** `UNTERMINATED-BLOCK:` — an HTML comment or a code fence that never
     closes. The lint names the line of the opener and skips the design-input and clarification
     checks.
   - **Named prerequisites.** `PREREQUISITE-UNCHECKABLE:` — a gated `preconditions[]` item
     (`dependency-merged` or `spec-authorized`, `blocking` absent or true) with no valid
     `spec_ref`, or a sibling contract that does not parse.
   - **Design input.** `DESIGN-INPUT-MISSING:` — a UI trigger (a `ui:` checkpoint surface, or a
     `## Journeys` section with a `**Journey:` line) with no `[Design-asset: <target>]` citation
     that points to an `https://` URL or an existing file.
   - **Open clarification.** `UNRESOLVED-CLARIFICATION:` — a `[NEEDS CLARIFICATION: <question>]`
     marker that still holds a real question. Resolve it, or record the decision in Clarifications.
   - **Architecture conformance.** `ARCH-CONFORMANCE:` — the `## Architecture conformance` section is
     missing, malformed, has no valid proof line, or holds a gap row with no valid decision. A gap with
     decision `UNDECIDED` is refused too: the operator must choose.

   `foundry-spec-lint.py` exits 0 (`OK`, every check clean) or 1 (prints each finding to stderr,
   prefixed `OVERSIZE:`, `DANGLING-REFERENCE:`, `NORMATIVE-REGION:`, `UNTERMINATED-BLOCK:`,
   `PREREQUISITE-UNCHECKABLE:`, `DESIGN-INPUT-MISSING:`, `UNRESOLVED-CLARIFICATION:` or
   `ARCH-CONFORMANCE:`) — treat a
   non-zero exit as a Phase-0 REFUSE. A `NOTE:` line on stderr (for example `NOTE: LEGACY-PRECONDITION:`)
   is not a finding and does not change the exit status; read it, and do not count it as a finding.
2. **Corpus-wide checks that the lint does not run.** The Ready check
   (`foundry_authz.is_ready`) reads each named prerequisite itself. It is not part of the lint.

## Phase 1 — the ceremony-tiered question fan-out (fresh context each, via `spec-reviewer`)

**Phase-1 question mask (feat-foundry-ceremony-tiering).** Before dispatching, read the tier
`/foundry:spec-new` printed (`scripts/foundry_ceremony_tier.py`'s one-line classification, carried
forward from discovery exit) and dispatch **exactly the questions that tier's mask names** —
never all three unconditionally:

- **`trivial`** — no Phase-1 questions dispatched; see "the `trivial` tier" below (the review is
  skipped, token-gated).
- **`small`** — the consolidated **steel-man + adversarial** question only (question 2 below);
  prior-art and the per-AC rubric are skipped for this tier.
- **`standard`** — all three questions below.
- **`large`** — all three questions below, plus the mandatory decomposition check (see below).

The conditional one-shot security question is bound to the sensitivity trigger, not the tier —
dispatch it whenever the classifier's mask marked `security_question` required, independent of
which tier fired the mask above (see "Conditional — one-shot security question" below).

Dispatch the **`spec-reviewer` agent** (`agents/spec-reviewer.md`) as **separate, fresh-context
invocations**, each scoped to exactly one question — never one combined mega-prompt (a single
dispatch answering multiple questions loses the fresh-context independence that makes each lens
honest; this is the same "critic ≠ reviser, separate fresh context" principle the retired deep audit engine
enforced, applied to three high-yield lenses instead of a five-phase loop). Every
dispatched question reads the **same** spec text (there is no between-question remediation in
Phase 1 — that is Phase 2's job):

1. **Prior-art** (CONSTITUTION.md §14) — *"Is this the approach the best agentic-engineering /
   platform / domain shops actually build, or a category error — a bespoke re-invention of a
   solved problem?"* The proactive complement to `research-first` at intake (which should already
   have produced the spec's `## Prior art / industry grounding` section); this question checks
   whether that grounding actually holds up, not whether the section merely exists. The
   highest-value lens in the retrospective (the `gitops-surfaces` category error, the phantom-atom
   postmortem) — kept as a one-shot question (it never needed a loop; it terminates clean from the
   first pass).
2. **Steel-man + adversarial, consolidated** (CONSTITUTION.md §13/§17) — *"Assume the design is
   right: where is it under-specified? Assume an adversary: where does it fail open, what's a
   vacuous-pass hole?"* Check the "## Architecture conformance" section: read the architecture rules for the spec's scope, and name each departure in that code that has no gap row. One consolidated dispatch — the data showed these two
   lenses catalogue mostly the same finds (taxonomy, not yield); they stay merged.
3. **Per-AC rubric** (CONSTITUTION.md §13, advisory) — score **each acceptance criterion once**
   against completeness / clarity / measurability / consistency. Grade the **requirement's prose**,
   never the code or runtime behavior — that boundary belongs to the merge floor's CI checks +
   certification. This is
   **advisory**: it sharpens the spec, it never blocks by itself (the deep audit engine's
   `requirement-quality` class is non-gating too; it is scored once instead
   of on a treadmill).

**Conditional — one-shot security question.** A **security-flagged** spec (an auth / secrets /
supply-chain path in `scope.allowed_paths`, or a blast-radius keyword in the spec text) adds **one
additional** one-shot security-focused dispatch (*"attack the security/trust floor of this
design"*) — never a loop, never repeated across rounds. The real, enforcing security floor stays
the **`security-reviewer`** subagent at PR-diff time (CONSTITUTION.md §I.3) — this spec-time
question is a proactive front-load, not a substitute for it.

## Phase 2 — the remediation rounds (capped at two; a third is the operator's fork)

Consolidate every finding from Phase 1 (dedupe overlapping Block/Risk findings across the three
questions) and revise the spec, addressing each — or explicitly deferring a non-blocking one,
naming it in the spec's `## Clarifications` or `## Residuals` section (CONSTITUTION.md §15).

**Write the round files (outcome ledger).** Before round 1, clear
`.foundry/spec-reviews/<spec file name without .md>/` (remove the dir if it exists, then create it).
After each round n, write the consolidated findings of that round as a findings file
`.foundry/spec-reviews/<spec file name without .md>/round-<n>.json`: a JSON array of objects with `id`
(a non-empty string, unique in the file), `severity` (`Block`, `Risk` or `Nit`) and `status` (`open`,
`resolved` or `deferred`). Phase 3 passes this dir to the recorder, and the script counts the rounds
and the findings from the files.

**Round budget (charter `coherence-and-two-rounds`, AC-CTR-3).** Phase 2's first pass is **round
1**. If findings remain unresolved after round 1, **exactly one further remediation round (round
2)** is allowed — dispatch it the same way, addressing what round 1 left open. **There is no
automatic third round.** A third round requires an **operator decision recorded in the spec's
`## Clarifications` section** (naming what rounds 1 and 2 left open and why a third is warranted)
before it runs — absent that recorded decision, a spec still contested after round 2 is either
**decomposed** (it was probably oversize/multi-capability to begin with) or gets an
**operator-directed disposition** (ship with the residual named, or park) — never a silent
automatic loop. This is the same "no re-litigating" discipline the
value-density curve motivates (87% of real findings resolved in ≤2 rounds, convergence never
actually reached beyond that; a prior run reached 4 rounds / 26 Blocks and never converged) —
codified here as a hard cap rather than a norm.

**A finding unchanged across two rounds is reported once, as "unresolved" — never re-raised
verbatim a third time** (AC-CTR-5). If round 2 leaves a finding exactly where round 1 left it,
record it once in the review evidence as unresolved and let the operator-fork decision above
(or decomposition/park) dispose of it — do not spend a round restating an already-recorded
finding.

**Block requires a locator, or it downgrades to Risk (AC-CTR-4/-5).** When consolidating
findings, any finding categorised **Block** that cites **neither** a checkpoint id
(`AC-<TOKEN>-<n>`) **nor** a `file:line` locator is **downgraded to Risk** — record why in the
review evidence (e.g. "downgraded: no AC-ID/file:line locator given"). `agents/spec-reviewer.md`
states this rule directly to the reviewer persona so it is applied at the source; Phase 2
re-applies it defensively when consolidating, in case a Block without a locator slipped through.

**Dedup before you re-litigate a finding twice** (feat-foundry-review-fanout-hardening,
AC-RFH-12/-13 — the human/agent-run mirror of `workflows/release-wave.js`'s
`consolidateFindings`/`assembleReviewResult` for the code-side `release-wave` fan-out). Two
questions quoting the same defect pay for the same fix twice if you triage them separately:

- **The dedup key is the whitespace-normalized evidence snippet, file path, and category —
  not the finding title or line number.** Two findings merge only when all three match (a
  divergent category or a divergent file never merges — same text in two files, or two
  categories at one site, are two distinct findings, not one). When findings merge, keep the
  **strictest** severity and note every location the finding was raised at; never let a merge
  soften a finding or silently drop a distinct one.
- **A Block that could not be verified remains a Block, tagged `could not be verified` —
  never silently demoted to a non-blocking note.** A reviewer/verifier that fails, times out, or
  cannot reach a verdict is an absence of evidence, not evidence of absence; only an explicit,
  well-formed refutation (a concrete reason the finding does not hold) demotes it, and only that
  one finding.

## Phase 3 — record the review evidence, then commit = Ready

**Re-run the lint on the final text.** Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-spec-lint.py" <spec>`
after the last remediation edit. A non-zero exit means the spec is not ready to record.

**Record the review, content-bound to the spec (before the spec is committed as Ready).** A
single-pass review is the normal case, not an exception — so it earns its own evidence row,
the same way the old deep audits did, rather than routing through the operator-exception
skip token every time. Run:

```bash
CLAUDE_PROJECT_DIR=<workspace> python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-audit-record.py" \
  --spec <spec> --review-dir .foundry/spec-reviews/<spec file name without .md> \
  --operator <op_id> --tier single-pass-review --verdict plateau-clean
```

The script reads `round-1.json` to `round-<k>.json` in the review dir and counts `rounds` and the
findings itself. It also appends one `spec_review.result` event to the outcome ledger.

This writes a row to `.foundry/audit-ledger.jsonl` bound to the spec's current `spec_sha256` (the
same evidence file the retired deep audit engine wrote to — `scripts/foundry_audit_ledger.py`).
`--tier` is a free-form string (no enum constraint on the CLI) so `single-pass-review` names this
disposition honestly rather than overloading one of the deep audit engine's own tier aliases (T0–T3)
or model aliases; `--verdict plateau-clean` is a real `V2_VERDICTS` member (a clean terminus, no
open Critical/High/Medium) — the correct verdict for a review that completed its one remediation
round with nothing left open (a review that halted with a real blocker unresolved should not
record `plateau-clean`; escalate to the operator instead, per the Anti-patterns below).
**This row is what `foundry_audit_ledger.find_audit` reads** — it matches on `spec_sha256` +
`rounds >= 1` + a verdict in the explicit PASS allowlist (`converged`, `plateau-clean`,
`plateau-security`, `plateau`; audit-ledger-allowlist), which a `plateau-clean` row satisfies with no
special-casing. The row is **informational** to the Definition of Ready check; it proceeds either way.
Record the row regardless — it is the audit's own evidence trail.

**Then commit.** The operator reviews the consolidated findings + the revised spec
diff, and **a spec that passes spec-review and is committed is Ready** (CONSTITUTION.md
§I.1 — "approval is the spec merged to the workspace main; git history is the ledger"). For a code
atom that also carries a sibling `acceptance-contract.yaml`, `foundry_authz.is_ready` checks the contract's
testable ACs and `done_when` (no hash freeze, no signature).

## Anti-patterns

- **Re-introducing a remediate-between-passes loop.** At most two remediation rounds, by
  default — that is the measured knee of value, not a corner cut. A third round without a
  recorded operator decision in `## Clarifications` is the loop this default exists to prevent.
- **Re-raising a finding round 2 already restated verbatim.** Record it once as "unresolved" and
  dispose of it via decomposition, park, or the operator fork — do not spend a round on it twice.
- **Letting a locator-less Block through as a Block.** No AC-ID and no `file:line` → downgrade to
  Risk and say why (AC-CTR-4/-5) — never wave it through un-downgraded because it "sounds severe."
- **Combining the three Phase-1 questions into one dispatch.** Fresh context per question is what
  makes each lens honest; a combined prompt reintroduces the same-context bias the deep audit engine's
  critic/reviser split exists to avoid.
- **Passing `allow_oversize`/an override to the size ceiling.** There is none, by design — decompose.
- **Rebuilding a multi-pass audit loop.** The multi-pass engine was retired in 1.27.0 because
  its runs did not converge; a request for a deeper review gets this single pass, with the
  operator deciding on a third round.
- **Treating the per-AC rubric as gating.** It is advisory (CONSTITUTION.md §III), same as the
  deep audit engine's `requirement-quality` phase.
- **Recording `--verdict plateau-clean` over a genuinely unresolved Block/Risk finding.** The
  ledger row is evidence the review actually happened and concluded clean — a review that halts
  with a real blocker needs the operator's judgment: escalate it per the shared blocker schema
  (`schema/blocker.schema.json`, feat-foundry-blocker-requires-evidence — `claim`, `evidence[]`,
  `attempted[]`, `why_operator`), don't launder the row.
- **Reaching for `--skip-audit-reason` as the routine path.** That flag is the operator-only
  exception (an atom that skipped review outright); the normal path is the evidence row this
  Phase records, which `find_audit` reads exactly like a deep-spec-audit row always satisfied it.

## Inputs / Outputs

- In: `<spec>` (+ its sibling `acceptance-contract.yaml` if present).
- Out: a Phase-0 pass/REFUSE, the three (or four, security-flagged) Phase-1 findings sets
  (categorized Block/Risk/Nit per `spec-reviewer`'s convention), the Phase-2 revised spec, and the
  Phase-3 Ready state (the spec committed).
