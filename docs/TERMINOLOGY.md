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
| **command** | User-invoked control (the Claude Code docs name; do not say "slash command"): `/<name>` (or `/<plugin>:<name>`) explicitly runs a skill. The *user* decides, vs the model deciding by `description`. | Same artifact as a **skill**, two trigger modes: explicit (`/cut-release`) vs model-matched. | ADOPT |
| **verb** | The action token of a command (`kubectl <verb> <resource>`, `git <verb>`) — the learnable CLI shape. | A **verb** is the *intent*; the **object/resource** is the *target*. | ADOPT |
| **hook** | A command/prompt that fires **deterministically on a lifecycle event** (edit, tool call, session start, stop). | A **hook** is *event-triggered + deterministic*; a **skill/playbook** is *task-triggered + model-mediated*. | ADOPT |
| **MCP** | Open protocol exposing server **primitives** — tools (executable), resources (read-only data), prompts (templates). | An MCP **resource** ≠ a **tool**: resource = read, no side effects; tool = action. | ADOPT |
| **primitive** | A first-class platform building block (MCP: tools/resources/prompts; Claude Code: skills/subagents/commands/hooks). | A **primitive** is a *capability type*; an **atom** is a *unit of work built from them*. | ADOPT |
| **gate** | A **quality gate**: a checkpoint enforcing a codified threshold before progression ("standards made automatic"). | A **gate** *blocks progression on a check* (a required status check on `main`); a **floor** is *which invariants it enforces*. | ADOPT |
| **floor** | An **always-on, non-relaxable invariant/control** (Definition of Ready in the factory lane, the merge floor, security review, typed contracts). Industry referent: **guardrail / baseline control**. | A **floor** is the *standing invariant*; a **gate** is the *enforcement point* where a floor is re-derived. | GLOSS — "always-on guardrail" |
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

| Machinery | How it triggers | Explicit command form | Natural-language trigger (lives in the `description`) |
|---|---|---|---|
| **Playbook** (guarded looping skill) | Model-invoked by `description` match; loops to its exit criteria | `/foundry:cut-release v0.7.0` | "cut the v0.7.0 release" · "ship the release" |
| **Skill** (model-invoked) | Model reads `description`, decides to load | `/foundry:intake` (also user-invocable) | "turn this PRD into a spec" → `intake` · "capture this session's learnings" → `retro-capture` |
| **Command** (explicit) | The **user** decides; deterministic | `/foundry:spec-review <spec-path>` | "review the spec at `<path>`" (the natural-language alias of the same skill) |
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
| **Definition of Ready** | The check that a Story passes before work starts (an agile practice; not in the Scrum Guide). In foundry: a spec is `ready` (`foundry_authz.is_ready`): spec-review done, testable ACs covered by checkpoints, `done_when` well-formed, content committed. Not a signature. | `ready`, `foundry_authz.is_ready` |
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

Foundry is a harness extension for spec-first agentic software delivery. Claude Code is the agent harness.
Foundry extends it. Each row names one primary source. Short source names are expanded in the key below
the table.

| Term | Definition in foundry | Internal key | Primary source |
|---|---|---|---|
| **spec** | The complete written input for an agent: requirements and design. | spec file (`feat-<slug>.md`) | Böckeler SDD |
| **plan** | The ordered approach that is approved before work starts. | release plan, waves | Anthropic long-running apps |
| **task** | The unit that one agent executes. | dispatch, `TaskCreated` hook | Claude Code docs |
| **run** | One execution of an agent or loop, from start to stop. | session, tick | OpenAI Agents SDK |
| **budget** | A limit on spend or effort: tokens, tool calls, turns, cost. It replaces the calendar timebox. | call cap, wait cap, review-round cap | Anthropic context engineering |
| **guardrail** | A check on input, output or tool use that can stop a run (a tripwire). In Foundry, guardrails are deterministic hooks and deny rules. | hooks, deny rules, git guard | OpenAI Agents SDK guardrails |
| **eval** | A repeatable measurement of agent quality (task, trial, grader, transcript, outcome). | `evals/` | Anthropic evals |
| **agent harness** | Everything around the model that makes it an agent: loop, tools, context, state, permissions, guardrails and verification. "Agent = model + harness". Claude Code is the harness. Foundry is a harness extension. | the foundry plugin | Claude Code glossary; Anthropic effective harnesses |
| **harness engineering** | The design of guides, sensors and feedback loops around agents. | hooks, skills, reviewer agents, CI jobs | OpenAI harness engineering; Böckeler |
| **guide** | A feedforward control. It steers the agent before it acts. | CLAUDE.md, skills, spec + contract, SessionStart hooks | Böckeler |
| **sensor** | A feedback control. It shows the agent a result so that it can correct itself. | tests, `verify`, CI jobs, `TaskCompleted` hook | Böckeler |
| **deterministic control** | A check that code runs, with the same result each time (tests, linters, hooks, CI). It enforces. | PreToolUse hooks, required checks | Böckeler; Claude Code features overview |
| **inferential control** | A check that an LLM runs (LLM-as-judge). It advises. A deterministic check or a human acts on its findings. | reviewer agent findings (Block / Risk / Nit) | Böckeler |
| **agentic loop** | Gather context, act, verify, repeat. | the session | Claude Code glossary |
| **routing** | Classify an input and send it to the correct handler. | `intake` lane and persona choice | Anthropic building effective agents |
| **parallelization** | Run independent parts at the same time (sectioning), or run one task more than once and compare (voting). | `workflows/release-wave.js`, `dispatch` worktrees | Anthropic building effective agents |
| **orchestrator-workers** | One agent splits the work and sends the parts to worker agents. | `command-deck`, `mode-autonomous` | Anthropic building effective agents |
| **evaluator-optimizer** | One agent produces, a second agent evaluates, the first one improves, in a loop. | spec-review rounds; build, review, fix | Anthropic building effective agents |
| **handoff** | One agent passes control and state to another agent. | `context` snapshot/resume, wave `state.yaml` `next_action`, blocker handoff | OpenAI Agents SDK handoffs |
| **verification loop** | The machine checks that run on every change (tests, CI, guardrails) before human review. | `verify`, `merge-when-green`, merge floor | Claude Code glossary |
| **backpressure** | Sensors that push a failure back to the agent, so that it corrects the work before it continues. | red tests and CI, `TaskCompleted` evidence gate | Thoughtworks Radar |
| **approval gate** | A point where a named human decision is necessary before work continues. | Ready spec commit, security review label, operator sign-off | Thoughtworks Radar |
| **risk-tiered oversight** | Human approval effort increases with the risk of the change. Name the decision; do not say "human-in-the-loop" alone. | Tier A/B checks, head-pinned security label, operator sign-off | Thoughtworks Radar |
| **reviewer agent** | A separate agent in a fresh context that reviews work. Its findings advise. It does not approve or merge. | `pr-reviewer`, `security-reviewer` | Anthropic building effective agents |
| **context** | The information in the model window. It is a limited resource (an attention budget) that must be managed. | `skill:context`, compact hooks | Anthropic context engineering |
| **context engineering** | Select the smallest set of high-signal tokens for each step. | CLAUDE.md layers, skills, citation graph | Anthropic context engineering |
| **progressive disclosure** | Load a short description first and the full content only when it is necessary. | skill `description` vs body, `help` | Anthropic Agent Skills; Thoughtworks Radar |
| **just-in-time retrieval** | Keep references (paths, IDs) in context and load the content when it is necessary. | `foundry-graph` MCP server | Anthropic context engineering |
| **compaction** | Summarize a long context and continue from the summary. | `/compact`, `hooks/foundry-compact-reinject.sh` | Anthropic context engineering |
| **agentic memory** | Structured notes that the agent writes outside the context window and reads later. | auto memory, wave `state.yaml` | Anthropic context engineering |
| **sub-agent isolation** | A delegate agent works in its own context window and returns only a summary. | fresh-context reviewers, builder personas | Anthropic context engineering |
| **spec-first** | Write and review a spec before the code, and use it for the task at hand. Foundry is spec-first. After release, code and tests are the source of truth. | Ready spec | Böckeler SDD |
| **spec-anchored** | Keep the spec and update it with the code for the life of the feature. Foundry does not do this. | (none) | Böckeler SDD |
| **spec-as-source** | The spec is the only artifact that humans edit, and code is generated from it. Foundry does not do this. | (none) | Böckeler SDD |

Definition of Ready and Definition of Done are Agile-layer terms. See §7.1.

Source key:

- **Claude Code glossary** — <https://code.claude.com/docs/en/glossary>
- **Claude Code features overview** — <https://code.claude.com/docs/en/features-overview>
- **Anthropic effective harnesses** — <https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents>
- **Anthropic long-running apps** — <https://www.anthropic.com/engineering/harness-design-long-running-apps>
- **Anthropic building effective agents** — <https://www.anthropic.com/engineering/building-effective-agents>
- **Anthropic context engineering** — <https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents>
- **Anthropic evals** — <https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents>
- **Anthropic Agent Skills** — <https://agentskills.io>
- **OpenAI harness engineering** — <https://openai.com/index/harness-engineering>
- **OpenAI Agents SDK** — <https://openai.github.io/openai-agents-python/> (handoffs, guardrails)
- **Böckeler** — <https://martinfowler.com/articles/harness-engineering.html>
- **Böckeler SDD** — <https://martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html>
- **Thoughtworks Radar** — <https://www.thoughtworks.com/radar>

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

### Terms we do not use

These words are not used for current behaviour. Use the replacement.

| Term | Use instead | Reason |
|---|---|---|
| **slash command** | command, or skill | The Claude Code docs say "command". |
| **routine** | scheduled task | The Claude Code docs say "scheduled task". |
| **headless** | non-interactive mode | The Claude Code docs say "non-interactive mode". |
| **swarm** | orchestrator-workers, parallelization | "Coding agent swarms" is a Thoughtworks Radar Caution item. Name the pattern. |
| **human-in-the-loop** (alone) | approval gate, risk-tiered oversight | Name the decision that the human makes. A bare label invites "human-in-the-loop theater" (Radar Caution). |
| **spec-as-source** | spec-first | Foundry does not generate code from a spec that humans maintain. See §7.2. |
| **control plane**, **AgentOps**, **loop engineering** (undefined) | name the thing | Use these words only with a definition at first use. |
| **self-healing** | verification loop, backpressure | Name the sensor and the correction. |
| **front-authorization**, **authorize** | Definition of Ready | Retired in 1.20.0. A committed, Ready spec is the gate. |
| **signing**, **signed spec**, **frozen hashes** | Ready spec | Retired in 1.20.0. There is no signature and no hash freeze. |
| **amendment** | a new spec | Retired in 1.20.0. A shipped spec is a frozen record. A later change gets a new spec. |
| **reconcile spec to code** | (none) | Retired in 1.20.0. After release, code and tests are the source of truth. |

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

The infra-delivery skills ship in the `foundry-infra` plugin. The plugin name is the group. Each skill name is a bare step verb. The `foundry-infra` skills are: `apply`, `architect`, `baseline`, `discover`, `document`, `drift`, `impact`, `implement`, `import`, `plan`, `promote`, `review`, `rollback`, `simulate`, `sync`, `test`, `validate`, `verify`, `sandboxed-apply`. Use them as `/foundry-infra:<leaf>`.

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

The agentic-layer rows in §7.2 each name a primary source in their own column. This table does not
record a fetch status for those sources.

## Sources

Anthropic *Building Effective Agents* (workflow-vs-agent; the five patterns) · Anthropic *Agent Skills*
(`SKILL.md`, `description` as trigger, progressive disclosure) · Claude Code docs (skills / subagents /
slash-commands / hooks) · Model Context Protocol spec (tools / resources / prompts) · OpenAI Agents SDK
(handoffs, guardrails, run/stop) · NLU intent/utterance/slot (Microsoft, Rasa) · kubectl verb-noun
reference · Google SRE workbook (SLO/SLI/error-budget/toil/runbook/playbook/postmortem) · ArgoCD/Flux
(drift/reconciliation) · Sonar/Perforce quality-gates · SLSA + in-toto (provenance/attestation) ·
M. Feathers *Working Effectively with Legacy Code* ("seam").
