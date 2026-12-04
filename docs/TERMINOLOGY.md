# Foundry Terminology Standard

> The canonical, industry-grounded vocabulary and trigger grammar for agentic-foundry. Every **skill**,
> **agent**, and **playbook** conforms to this. Terms are rooted in authoritative sources (Anthropic
> *Building Effective Agents* / Agent Skills, Claude Code, the Model Context Protocol spec, SLSA/in-toto,
> the Google SRE workbook, GitOps/ArgoCD, kubectl); foundry coinages are kept only where they carry a
> precise referent, which is glossed inline. See [Sources](#sources).

## 1. Why this exists

A shared vocabulary is load-bearing for an agentic factory: the **`description` field of a skill is the
only surface the model matches a request against**, so imprecise or non-standard terms degrade triggering
and onboarding. This standard fixes (a) what each primitive *is*, (b) how the operator *targets* it, and
(c) how new machinery is *named* — so the library stays guessable and the triggers stay unambiguous.

## 2. The lexicon

Legend — **ADOPT**: foundry already uses the standard term correctly · **GLOSS**: a foundry coinage kept
for its precise referent (named here) · **RESERVED/RENAMED**: usage corrected to remove a collision.

| Term | Definition (industry-grounded) | Boundary vs nearest sibling | Status |
|---|---|---|---|
| **skill** | A `SKILL.md` (YAML frontmatter `name` + `description` + instructions) packaging a procedure the model loads on demand; the `description` is pre-loaded so the model knows *when* to use it (progressive disclosure). | A **skill** is *procedural knowledge the model pulls in*; a **tool** is *an executable function it calls*; a **subagent** is *a separate context that runs it*. | ADOPT |
| **agent** | A system where the LLM *dynamically directs its own process and tool use* in a loop on environmental feedback. | An **agent** decides its own path; a **workflow** follows a predefined one. | ADOPT |
| **subagent** | A specialized agent instance running in its **own context window**; only its summary returns to the main thread. | A **subagent** is an *isolated-context delegate* (foundry's `pr-reviewer`, `security-reviewer`); a **skill** is the *instructions* it may run. | ADOPT |
| **tool** | An executable, model-invoked function that acts or fetches data. In MCP, one of three server primitives. | A **tool** *does* (side effects); an MCP **resource** *reads* (no side effects); a **skill** *instructs*. | ADOPT |
| **workflow** | "LLMs and tools orchestrated through **predefined code paths**" (patterns: prompt-chaining, routing, parallelization, orchestrator-workers, evaluator-optimizer). | A **workflow** = fixed orchestration code (foundry's `release-wave` fan-out); an **agent** = model-directed. | ADOPT — **reserved** for the predefined-path sense |
| **playbook** | A **task-triggered, model-invoked skill that loops to an EXIT CRITERION**, with governance floors orthogonal. The artifact is a `SKILL.md`; the *pattern* is what SRE calls a **playbook** (judgment-bearing procedural guidance) vs a **runbook** (fixed steps). | A **playbook** is *judgment-bearing + looping* (foundry's `cut-release`); a **workflow** is *a fixed code path*; a plain **skill** need not loop. | **NEW** (replaces "micro-workflow") |
| **command / slash-command** | User-invoked control: `/<name>` (or `/<plugin>:<name>`) explicitly runs a skill. The *user* decides, vs the model deciding by `description`. | Same artifact as a **skill**, two trigger modes: explicit (`/cut-release`) vs model-matched. | ADOPT |
| **verb** | The action token of a command (`kubectl <verb> <resource>`, `git <verb>`) — the learnable CLI shape. | A **verb** is the *intent*; the **object/resource** is the *target*. | ADOPT |
| **hook** | A command/prompt that fires **deterministically on a lifecycle event** (edit, tool call, session start, stop). | A **hook** is *event-triggered + deterministic*; a **skill/playbook** is *task-triggered + model-mediated*. | ADOPT |
| **MCP** | Open protocol exposing server **primitives** — tools (executable), resources (read-only data), prompts (templates). | An MCP **resource** ≠ a **tool**: resource = read, no side effects; tool = action. | ADOPT |
| **primitive** | A first-class platform building block (MCP: tools/resources/prompts; Claude Code: skills/subagents/commands/hooks). | A **primitive** is a *capability type*; an **atom** is a *unit of work built from them*. | ADOPT |
| **gate** | A **quality gate**: a checkpoint enforcing a codified threshold before progression ("standards made automatic"). | A **gate** *blocks progression on a check* (a required status check on `main`); a **floor** is *which invariants it enforces*. | ADOPT |
| **floor** | An **always-on, non-relaxable invariant/control** (Definition of Ready, the merge floor, security review, typed contracts). Industry referent: **guardrail / baseline control**. | A **floor** is the *standing invariant*; a **gate** is the *enforcement point* where a floor is re-derived. | GLOSS — "always-on guardrail" |
| **exit-gate** | The **loop-termination condition (exit criteria / stop condition)** of a playbook. | An **exit-gate** *ends a loop*; the **merge floor** *blocks a merge*. | GLOSS — "exit criteria / stop condition" |
| **engine** | A **pure, total, fail-closed decision function** (`decide_apply`, `classify_gitops`). Industry referent: **decision / policy engine** (cf. OPA). | An **engine** is *deterministic computation over inputs*; a **gate** *uses* its verdict to block. | GLOSS — "decision/policy engine" |
| **atom** | The **atomic unit of delivered change** — one Ready spec, built to merge in one PR. Industry referents: **work item / change unit / increment**. | An **atom** is a *unit of change*; a **primitive** is a *capability type*; a **floor** is an *invariant over atoms*. | GLOSS — "atomic work-item" |
| **live-seam** | The **runtime verification surface** (run the app/infra, observe behavior) that certification exercises — journeys against the deployed release. Industry referents: **acceptance / smoke / end-to-end verification**; Feathers' **"seam"**. | The **live-seam** is *the surface*; **certify-local** is *the verb that exercises it*. "live" = against a running system, not static analysis. | GLOSS — "runtime acceptance-verification seam" |
| **provenance** | Verifiable record of where/when/how an artifact was produced; SLSA provenance in the in-toto attestation format. | **Provenance** = *the committed record* (foundry's `build-provenance.yaml`); an **attestation** = *the envelope*. | ADOPT |

## 3. The trigger grammar

All four authoritative trigger models converge on the **imperative verb-object** form — the CLI
`<verb> <object>` (kubectl/git/docker), the NLU **intent (verb) + slot (object)** model, and the Agent
Skills **`description`-match** surface.

**Canonical shape:** `<verb> <object> [<qualifier>]`
- **verb** — from the standard palette (§5), the *intent*.
- **object** — a named artifact: `spec`, `atom`, `release`, `feature`, `PR`, `drift`, `incident`, `doctor-red`.
- **qualifier** — the disambiguator: a path, an id, a version, an env.

**The description rule (mandatory for every skill/playbook):** because the `description` is the only
surface the model matches on, every `description` MUST enumerate **(1) the canonical verb-object** and
**(2) 2–3 natural-language trigger phrases**. Docs always show **both** so the operator learns the
verb-object form and the model learns the natural-language aliases.

## 4. Example prompts per machinery type

| Machinery | How it triggers | Explicit / slash form | Natural-language trigger (lives in the `description`) |
|---|---|---|---|
| **Playbook** (guarded looping skill) | Model-invoked by `description` match; loops to its exit criteria | `/foundry:cut-release v0.7.0` | "cut the v0.7.0 release" · "ship the release" |
| **Skill** (model-invoked) | Model reads `description`, decides to load | `/foundry:intake` (also user-invocable) | "turn this PRD into a spec" → `intake` · "capture this session's learnings" → `retro-capture` |
| **Slash-command** (explicit) | The **user** decides; deterministic | `/foundry:spec-review <spec-path>` | "review the spec at `<path>`" (the natural-language alias of the same skill) |
| **Subagent** (delegated) | Dispatched into an isolated context; summary returns | (via the dispatch/Agent path) | "run a security review on the PR #51 diff" → `security-reviewer` · "give me a fresh code-review pass" → `pr-reviewer` |

**Verb-object ⟷ natural-language, side by side** (the unprefixed names below illustrate the
naming SHAPE for playbooks an adopter authors — only `/foundry:`-prefixed names are shipped
verbs; `implement-feature`, `drift-reconcile`, `diagnose-doctor-red`, `respond-to-incident`
are naming-standard examples, not shipped commands):

```
INTENT(verb)  OBJECT(slot)   QUALIFIER     canonical                  natural-language variant
review        spec           <path>        /foundry:spec-review <path>  "review the spec at <path>"
cut           release        <version>     cut-release v0.7.0         "cut the v0.7.0 release"
implement     feature|atom   <id>          implement-feature #50      "build atom #50"
reconcile     drift          <env>         drift-reconcile staging    "fix the drift in staging"
diagnose      doctor-red     —             diagnose-doctor-red        "doctor is red — figure out why"
respond       incident       <ref>         respond-to-incident <ref>  "we have an incident on <svc>"
```

## 5. Library naming standard

**Convention:** `verb-object`, hyphenated imperative; **verb from the standard palette**, object a
recognized artifact — the kubectl verb-noun shape, so the library is *guessable*.

**Standard verb palette** (sourced, recognizable): `specify · plan · implement · test · review · verify ·
audit · cut · deploy · observe · diagnose · reconcile · revert · document · postmortem ·
respond`.

| Proposed playbook name (naming review — these are naming verdicts, not shipped verbs) | Verdict | Grounding |
|---|---|---|
| `specify` (← was `develop-spec`) | **RENAME** | SDLC "specification" phase; "develop" was vague (cf. Spec Kit `/specify`). |
| `cut-release` | KEEP | "cut a release" — canonical release-engineering idiom. |
| `implement-feature` | KEEP | "implement" — standard SDLC build verb. |
| `debug-fix` / `diagnose-fix` | KEEP | "debug" standard; "diagnose" matches SRE triage. |
| `diagnose-doctor-red` | KEEP | "diagnose/triage" SRE-standard; "doctor" = the named health check (proper noun). |
| `drift-reconcile` | KEEP | exact ArgoCD/Flux terms (desired vs live state). |
| `deploy-verify` | KEEP | "deploy" + "verify" both standard; matches the observe-only deploy posture. |
| `respond-to-incident` | KEEP | "incident response" — exact SRE term. |

## 6. The playbook authoring convention

A **playbook** is a `SKILL.md` that declares the four-part shape (this is the template extracted from the
first playbook, `cut-release`):

- **TRIGGER** — "when the operator is doing ___" (description-matched; carries the verb-object + NL phrases per §3).
- **ENGINE** — the reusable pattern it runs (e.g. `deterministic-seam-drive`, `disposition-loop`, `plateau-audit`).
- **EXIT CRITERIA** (exit-gate) — one of: **deterministic-seam** (a machine verdict flips PASS) · **convergence-plateau** (K rounds no-new) · **disposition-complete** (every item routed) · **completeness-bar** (a threshold met) · **advisory** (surfaces, doesn't block).
- **FLOORS TOUCHED** — which always-on guardrails its *actions* trip (Definition of Ready? merge floor? security?). Floors are **orthogonal** — declared, never inlined as steps.

## 7. The two-layer dictionary

Foundry uses two layers of words. The sections above define the machinery words (skill, hook, gate).
The sections from here to the sources define the words for the work itself.

- **The Agile layer (layer one)** names planning, people and outcomes.
- **The agentic layer (layer two)** names execution.

Rule: write the term people read, then the internal key in brackets, for example "Story (`atom`)". The
internal key is the name in files, schema keys and commands. The key does not change (only readable text changes; file names, schema keys and commands stay). The only renames are the skill renames in the renames section.

### 7.1 Agile layer terms

| Term | Definition in foundry | Internal key |
|---|---|---|
| **Epic** | A large body of work that is split into Stories. In foundry: a programme. | `program:` key in `release.yaml` |
| **Story** | One small change that can finish on its own. In foundry: an atom, with its spec file. | `atom`, `atoms:` in `release.yaml` |
| **Acceptance Criteria** | The conditions that one Story must meet. Each has a stable AC-ID. In foundry they are also machine-testable. | AC-IDs, contract `checkpoints` |
| **Definition of Ready** | The check that a Story passes before work starts. In foundry: a spec is `ready` (`foundry_authz.is_ready`): spec-review done, testable ACs covered by checkpoints, `done_when` well-formed, content committed. Not a signature. | `ready`, `foundry_authz.is_ready` |
| **Definition of Done** | The team-wide quality standard that every Increment meets. In foundry: the merge floor. | merge floor (`docs/merge-floor.md`) |
| **Increment** | A usable, Done result that could be released. In foundry: a shipped version. | release tag |
| **Release review** | The inspection of the Increment with the Product Owner. In foundry: certify, then operator sign-off. | `certify-local`, `certify-staging`, operator sign-off |
| **Retrospective** | The inspection of the way of working, with improvements. In foundry: the learning loop. | `retro`, its report `.foundry/learnings/DISTILL_REPORT-<date>.md` |
| **Product Owner** | The person who is accountable for value and who accepts the work. In foundry: the operator. | operator, `.claude/foundry-operators.json` |
| **WIP limit** | A cap on how many items are in progress at one time. In foundry: the deck slots and one build agent per atom. | deck slots |
| **Spike** | A short research task that reduces uncertainty before building. | `research-first`, `research-capture` |
| **Impediment** | Something that blocks progress. | blocker (`schema/blocker.schema.json`) |
| **Class of service** | A policy for how one type of work flows. | atom `lane` in `release.yaml` (`factory`, `charter`); the PR label `lane:light` marks a charter-lane PR |
| **Throughput** | The number of items finished per unit of time. | the `throughput` field of the command-deck tick cost line (`skills/command-deck/tick-prompt.template.md`) |

### 7.2 Agentic layer terms

| Term | Definition in foundry | Internal key |
|---|---|---|
| **spec** | The complete written input for an agent: requirements and design. | spec file (`feat-<slug>.md`) |
| **plan** | The ordered approach that is approved before work starts. | release plan, waves |
| **task** | The unit that one agent executes. | dispatch, `TaskCreated` hook |
| **run** | One execution of an agent or loop, from start to stop. | session, tick |
| **budget** | A limit on spend or effort: tokens, tool calls, turns, cost. It replaces the calendar timebox. | call cap, wait cap, review-round cap |
| **guardrail** | A deterministic limit that the model cannot override. | hooks, deny rules, git guard |
| **eval** | A repeatable measurement of agent quality. | `evals/` |
| **harness** | The code around the model: loop, tools, context, state, guardrails and verification. Foundry is a harness. | the foundry plugin |
| **verification loop** | The machine checks that run on every change (tests, CI, guardrails) before human review. | `verify`, merge floor |
| **reviewer agent** | A separate agent in a fresh context that reviews work. It can block. It cannot certify. | `pr-reviewer`, `security-reviewer` |
| **context** | The information in the model window. It is a limited resource that must be managed. | `skill:context`, compact hooks |

### 7.3 Terms that stay

- **wave** stays. A wave is a group of items whose dependencies are all done. A wave is **not** an Increment.
  An Increment is a Done result. A wave is a planning group.
- **intake** stays. It is already a Kanban term for work that enters the flow.

## 8. Terms not adopted

| Term | Reason |
|---|---|
| **Sprint** | A fixed time box fits human capacity planning. Agent work runs as continuous flow with budgets. |
| **velocity** | Story points estimate human effort. For agents the useful measures are throughput and cost per item. |
| **Bolt** | The term comes from one vendor (AWS AI-DLC). Other sources do not share it. |
| **Unit of Work** | The term comes from one vendor (AWS AI-DLC). Other sources keep "Epic". |

## 9. Planned renames (one table)

This is the only table of renames for this release. Each old name stays for one release as a stub skill.
The stub says "renamed to X" and does nothing else. Later atoms update this table, not the prose.

| Old name | New name |
|---|---|
| `sd-discover` | `dev-discover` |
| `sd-plan-tests` | `dev-plan-tests` |
| `sd-test` | `dev-test` |
| `sd-verify` | `dev-verify` |
| `sd-debug` | `dev-debug` |
| `sd-review` | `dev-review` |
| `sd-document` | `dev-document` |
| `report-citation-graph` | `citation-graph` |
| `learn-distill` | `retro` |
| `learn-capture` | `retro-capture` |
| `index` | `help` |

Planned for a later release, not this one: the `id-*` skills become `infra-*`.

## 10. Source status

Each source below was fetched when this dictionary was written and used to check the Agile layer definitions.

| Source | Status |
|---|---|
| [Scrum Guide](https://scrumguides.org/scrum-guide.html) | Fetched. Confirms Definition of Done, Increment, Product Owner, Retrospective and impediment. |
| [Kanban Guide](https://kanbanguides.org/english/) | Fetched. Confirms WIP and throughput. It does not define "class of service". |
| [Agile Alliance glossary](https://www.agilealliance.org/agile101/agile-glossary/) | Fetched. Confirms Epic, Definition of Ready and Retrospective. It has no entry for Spike. |
| [SAFe glossary](https://framework.scaledagile.com/glossary/) | Not readable: the server refused the request. No definition relies on it. |
| [Building effective agents](https://www.anthropic.com/research/building-effective-agents) | Fetched. Confirms the workflow and agent definitions and the evaluator-optimizer pattern. |

"Spike" and "Class of service" use the common practitioner meaning. No fetched source defines them.

## Sources

Anthropic *Building Effective Agents* (workflow-vs-agent; the five patterns) · Anthropic *Agent Skills*
(`SKILL.md`, `description` as trigger, progressive disclosure) · Claude Code docs (skills / subagents /
slash-commands / hooks) · Model Context Protocol spec (tools / resources / prompts) · OpenAI Agents SDK
(handoffs, guardrails, run/stop) · NLU intent/utterance/slot (Microsoft, Rasa) · kubectl verb-noun
reference · Google SRE workbook (SLO/SLI/error-budget/toil/runbook/playbook/postmortem) · ArgoCD/Flux
(drift/reconciliation) · Sonar/Perforce quality-gates · SLSA + in-toto (provenance/attestation) ·
M. Feathers *Working Effectively with Legacy Code* ("seam").
