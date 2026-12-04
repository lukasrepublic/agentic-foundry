# Design rationale & trust model

The *why* behind what ships — including, precisely, what Foundry protects you from and what
it deliberately does not. If you evaluate governance tools by their honesty about limits,
start here.

## The problem

LLM code factories fail predictably: an agent produces something that compiles, passes
shape-tests, and is marked "done" — but is broken at runtime (**status ≠ functional**).
More prompting doesn't fix this; a delivery discipline does. The industry data made it
mainstream: individual output up, review time up sharply, trust in AI-written code low —
the constraint is verification, not generation.

## The trust model

Foundry is a harness extension for spec-first agentic software delivery. Claude Code is the agent
harness. Foundry adds controls around it. The trust model uses three kinds of control, named in the
standard terms of harness engineering (see [TERMINOLOGY.md §7.2](TERMINOLOGY.md#72-agentic-layer-terms)):

1. **Deterministic controls enforce.** Hooks, tests, CI jobs and required checks run code and give the
   same result each time. They block. Examples: the PreToolUse git-discipline and write-jail hooks, the
   `TaskCompleted` evidence gate, the Definition of Ready check, and required checks + branch
   protection (the merge floor).
2. **Inferential controls advise.** LLM reviewers (`spec-reviewer`, `pr-reviewer`,
   `security-reviewer`) run in a fresh context and report Block / Risk / Nit findings. A finding does
   not approve or merge anything. A deterministic check or a human acts on it.
3. **Human approval is risk-tiered.** The human decision scales with the risk of the change:
   - **per Story** — the Definition of Ready. The operator commits a reviewed spec. Implementation
     starts only from a Ready spec.
   - **per security-path PR** — a head-pinned security review. A diff that touches auth, secrets or
     supply-chain paths needs a `security-reviewed:<head12>-<base8>` label for its exact head commit.
     A new push makes the label invalid.
   - **per release** — operator sign-off, last. The operator tests the release and gives the final
     judgement.

### The four floors

Four floors are never relaxed. Each floor names exactly what it enforces:

1. **Definition of Ready.** Specs are authored atomically (stable AC-IDs, a hard 14-AC/8k-word
   ceiling) and single-pass reviewed (three fresh-context lenses). A spec is Ready when spec-review
   is done, its testable ACs are covered by checkpoints, `done_when` is well-formed, and its current
   content is committed. In the factory flow a spec that is not Ready cannot start implementation.
   Foundry is spec-first: after release, code and tests are the source of truth, and
   **git history is the ledger**.
2. **The merge floor.** Required checks + branch protection (the merge floor) — your platform's own
   enforcement, tiered honestly (see [merge-floor.md](merge-floor.md)): required status checks where
   your plan supports rulesets (Tier A); always-reporting checks + a fail-closed client-side
   git-discipline hook where it does not (Tier B — *labeled* advisory, never silently overclaimed).
3. **Security review** on any diff that touches auth, secrets or supply-chain surfaces. A
   separate-context reviewer persona is routed by path (inferential). The head-pinned label is the
   approval gate (deterministic).
4. **Typed contracts + git discipline.** Acceptance contracts are schema-validated YAML. No
   force-push to protected branches. PR-then-merge, always.

Then the tail: **acceptance testing** (the `certify-local` command deploys the release once and runs
every [Story](TERMINOLOGY.md#71-agile-layer-terms) (`atom`)'s real Playwright journeys against that
instance — it refuses, and never passes vacuously, when journeys are missing) and the **operator's
terminal sign-off**, a recorded practice note that is deliberately **not** machine-enforced.

```
  deterministic controls      inferential controls       human approval
  ENFORCE                     ADVISE                     (risk-tiered)
 ┌──────────────────────┐   ┌──────────────────────┐   ┌──────────────────────────┐
 │ hooks (git, jail)    │   │ spec-reviewer        │   │ per Story:   Definition  │
 │ Definition of Ready  │   │ pr-reviewer          │   │              of Ready    │
 │ the merge floor      │   │ security-reviewer    │   │ per security-path PR:    │
 │   (tiered)           │   │                      │   │   head-pinned review     │
 │ typed contracts      │   │ findings: Block /    │   │ per release:             │
 │ acceptance testing   │   │   Risk / Nit         │   │   operator sign-off,     │
 │  (refuses if vacuous)│   │                      │   │   last                   │
 └──────────────────────┘   └──────────────────────┘   └──────────────────────────┘
        the automation makes every human decision INFORMED — it never replaces it
```

There is no signing step. Front-authorization, signed specs, frozen hashes and spec amendment were
retired in 1.20.0.

## Gates make problems visible, not impossible

The doctrine that shapes every design decision: prefer outcome-level controls that cannot
be dodged by implementation choice over mechanism-level bans that must enumerate every
bypass. A control whose only justification is "an adversarial agent could…" gets priced
against the human review it supposedly replaces — and usually loses. The operator tests
and signs off last; the automation's job is to make that judgment *informed*, not to
replace it. This bounds how much anti-gaming machinery is ever worth building.

**What this deliberately does not guarantee:** on a single host the agent is co-resident
with the operator, so any client-side mechanism is, in principle, gameable by the agent.
Tier B names this instead of hiding it. If you need adversarial-grade enforcement, use
Tier A (server-side required checks) — the platform's enforcement, not ours, is the part
an agent cannot edit.

## Every gate earns its keep

The design method, stated as the rule it is: **every gate must name the observed failure it
prevents, or it does not ship.** Governance here is treated as a cost to be justified by
evidence, not a virtue to be accumulated:

- A review pipeline runs the number of passes the data says pays for itself — not more.
- Enforcement the platform already provides (branch protection, required checks) is *used*,
  never duplicated — a bespoke copy of a server-side control is strictly weaker than the
  original, minus the platform's tamper resistance.
- Ceremony is tiered to blast radius: a small change earns a small process, with the
  zero-ceremony interactive mode as a first-class, documented lane — not a workaround.

The result is a deliberately small enforcement core with a large *optional* catalog around
it. What ships is what earned its place.

## The layer model

```
BRAND       "Agentic Foundry"           ← metaphor lives ONLY here
NAMESPACE   foundry                      ← the plugin namespace
PRIMITIVES  [foundry]  the governance semantics: contracts, readiness,
                       wave planning, acceptance testing, the floor discipline
            [native]   Anthropic primitives — Agent · Workflow · Skill · hook · MCP
            [external] git · gh · your CI · your branch protection
```

**Native-primitive-first.** Dispatch is the `Agent` tool; fan-out is the `Workflow` tool;
review personas are subagents; retrieval is MCP. `[foundry]` exists only where the platform
has no opinion: what a spec is, when it is Ready, what acceptance testing proves, and how a
release earns the operator's sign-off.

## Further reading

- [merge-floor.md](merge-floor.md) — the tier model and the exact hook semantics.
- [comparison.md](comparison.md) — honest positioning vs the alternatives, including when
  not to use this.
- [architecture.md](architecture.md) — the workspace ⟷ factory split.
- [glossary.md](glossary.md) — the vocabulary (atom, contract, floor, journey…).
