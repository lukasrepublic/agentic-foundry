# Glossary

The vocabulary, in one place. Terms link to the doc that owns them.
The Agile terms (Story, Epic, Definition of Ready and others) are defined in
[TERMINOLOGY.md](TERMINOLOGY.md#71-agile-layer-terms). The agentic-layer terms are listed
[below](#agentic-layer-terms), one line each. Their primary sources are in
[TERMINOLOGY.md](TERMINOLOGY.md#72-agentic-layer-terms). Terms that no longer describe current
behaviour are listed under [Retired terms](#retired-terms).

- **Atom / atomic spec** — a Story in the Agile layer (see
  [TERMINOLOGY.md](TERMINOLOGY.md#71-agile-layer-terms)): one spec file with stable
  AC-IDs, small enough to review honestly. Hard ceiling: 14 acceptance criteria / 8,000
  words (no override — oversize means decompose).
- **AC-ID** — a stable identifier for one acceptance criterion (`AC-EXPORT-3`). Checkpoints,
  reviews, tests, and journeys key to it; it never renumbers.
- **Acceptance contract** — the YAML sibling of a spec: scope (`allowed_paths`) +
  observable checkpoints per AC-ID. A spec is Ready (`ready`) when its ACs are covered by checkpoints (no hash freeze, no signature since 1.20.0) —
  the binding definition of done until release. See [QUICKSTART](QUICKSTART.md).
- **Definition of Ready (`ready`)** — (see
  [TERMINOLOGY.md](TERMINOLOGY.md#71-agile-layer-terms)): a factory-lane spec is Ready when spec-review is done,
  its testable ACs are covered by checkpoints, `done_when` is well-formed, and its current content is
  committed (`foundry_authz.is_ready`). Implementation starts only from a Ready spec. The old signing step
  (`authorize`, `amend`) is retired; after release, code and tests are the source of truth.
- **Operator** — the human who accepts and signs off. Registered in
  `.claude/foundry-operators.json`. The tool's terminal authority, by design.
- **Workspace vs factory** — the workspace repo holds the WHAT (specs, governance, corpus);
  the plugin is the HOW (verbs, process). See [architecture.md](architecture.md).
- **Wave / wave plan** — the parallel build schedule for a release: atoms grouped so no
  atom runs before its dependencies or beside a sibling touching overlapping paths.
- **Traceability ids (`feat-<slug>`, `AC-XXX-n`, gap ids)** — parenthetical anchors like
  `(feat-foundry-dispatch-on-native-workflow, AC-DNW-1..4)` cite the spec atoms and acceptance
  criteria that specified a behavior. For plugin-internal behaviors those specs live in the
  maintainer's self-hosting workspace (Foundry is built with Foundry) and do not ship in this
  repo — treat the ids as provenance stamps, not links. Your own atoms' ids resolve in YOUR
  workspace the same way.
- **The both-modes floor** — the four never-relaxed invariants that hold in every mode:
  Definition of Ready (factory lane), the merge floor, security review on sensitive paths, typed contracts +
  git discipline. "Both modes" is historical (attended/autonomous); the floor predates and
  outlives the mode names.
- **The merge floor** — required checks + branch protection (the merge floor), plus the
  git-discipline hook in the session. It is the tiered enforcement between a PR and `main`.
  Not a bespoke gate. See
  [merge-floor.md](merge-floor.md).
- **Tier A / Tier B** — server-enforced required checks vs always-reporting advisory
  checks (labeled as such), per your platform plan. See [merge-floor.md](merge-floor.md).
- **Journey** — a tagged end-to-end Playwright test exercising an atom's ACs against the
  real running app (`@AC-EXPORT-3`). Ordinary Playwright specs, no custom format.
- **Certification (certify-local)** — deploying a release once locally and running every
  atom's journeys against that single instance; refuses (never passes vacuously) when
  journeys or a boot recipe are missing.
- **Acceptance (release accept)** — the operator's recorded verdict on a release. A
  practice note, deliberately never a machine gate.
- **Stack profile** — a versioned pack describing how a stack boots, tests, and verifies
  (`packs/stack-profiles/`). The certify/verify verbs read it.
- **Stage mode (`lean` / `scale`)** — how much ceremony the workspace runs with; lean is
  the solo default, scale enforces the full gates.
- **Doctor** — the seven-probe health check (`/foundry:doctor`); `DOCTOR-GREEN` or a named
  failure, in under a second. See [QUICKSTART](QUICKSTART.md).
- **Intake** — the front door: fuzzy ask → interactive discovery → atomic spec + contract.
- **Spec-review** — the single-pass default review: deterministic pre-lints, three
  fresh-context reviewer questions, at most two remediation rounds, recorded content-bound.
- **Deep spec audit** — the multi-pass adversarial engine (`/foundry:audit`). Dormant,
  opt-in only — measured, multi-pass review does not out-find single-pass, so single-pass
  is the default.
- **Provenance (build-provenance)** — the record pinning a built atom to the exact
  workspace commit it was Ready against (multi-repo adopters).
- **"§8" / `btb-gates`** — internal code names that survive in shipped strings ("§8" in the
  deep-audit binder's output; `btb-gates.yml` as a workflow filename). Treat both as proper
  nouns — they carry no meaning beyond naming the thing that prints them.
- **Guarded-exec wrapper / `cloud_cli_exec_guard`** — an **adopter-supplied** wrapper convention
  the `hooks/foundry-cloud-cli-exec-guard.sh` hook matches bare `aws`/`kubectl`/`tofu` invocations
  against. The hook is **config-gated and fail-INERT**: with no wrapper declared, it blocks nothing.
  It is **defense-in-depth against the framework's own mistakes**, not a security boundary — the
  operator's **IAM restrictions on the AWS context they supply** are the control the framework
  actually relies on.
- **`software-delivery` / `infra-delivery` (dev-* / infra skills)** — two documented step SEQUENCES:
  procedure families the dev and infra skills form, walked by the operator/agent in order.
  "Step N" labels a skill's position in the sequence — there is no shipped workflow engine
  or state-machine file behind them.
- **Charter** — the one-page unit of work of the charter lane (the default lane): a Goal,
  acceptance criteria, `Done when`, `Escalate when`, the write scope, verification, the merge
  rule and a status — committed to the workspace, no separate spec/contract pair. See [context/charter-template.md](../context/charter-template.md).
- **Blocker** — a candidate escalation with a required shape (a claim, its evidence, what was
  attempted, and a `why_operator` drawn from the closed `escalate_when` set) — one without
  evidence is a Next Task, not a blocker. See
  [schema/blocker.schema.json](../schema/blocker.schema.json).
- **Handoff** — the DATA form of "the operator must run this themselves": a working directory,
  one bare non-chaining command, why, and what success looks like — never prose the operator has
  to parse. See [schema/blocker.schema.json](../schema/blocker.schema.json).
- **Message kind** — the closed vocabulary (`FINDING` / `NEEDS-INTERFACE` / `CHALLENGE` /
  `HANDOFF`) cross-session messages carry. See
  [deck-and-containers.md](how-to/deck-and-containers.md).
- **Integration branch** — the release's own branch (`release/<version>`, cut from `main` at
  intake) that every atom's PR targets instead of `main`, so a per-merge deploy trigger fires
  once per release rather than once per atom. See
  [branching-and-cleanup.md](how-to/branching-and-cleanup.md).
- **Evidence record** — the `done_when` evidence a builder writes to
  `.foundry/evidence/<atom-id>.json`; the `TaskCompleted` hook's gate reads it before letting a
  build report done. See `hooks/foundry-task-completed.py`.
- **`next_action`** — the optional single next thing to do, written to a wave's `state.yaml` so
  the next tick prompt or fresh session opens with it instead of re-deriving it; a write replaces
  it rather than accumulating. See [schema/wave-state.schema.json](../schema/wave-state.schema.json).

## Agentic layer terms

One line each: the standard term, then the Foundry thing it names. Primary sources are in
[TERMINOLOGY.md §7.2](TERMINOLOGY.md#72-agentic-layer-terms).

- **Agent harness** — everything around the model that makes it an agent: the loop, tools, context,
  state, permissions, guardrails and verification. Claude Code is the agent harness. Foundry (the
  `foundry` plugin) is a harness extension for spec-first agentic software delivery.
- **Harness engineering** — the design of guides, sensors and feedback loops around agents. In
  Foundry: the hooks, skills, reviewer agents and CI jobs.
- **Guide (feedforward control)** — a control that steers the agent before it acts. In Foundry:
  CLAUDE.md files, skills, the spec and its acceptance contract, SessionStart hooks.
- **Sensor (feedback control)** — a control that shows the agent a result so it can correct itself.
  In Foundry: tests, `verify`, CI jobs, reviewer findings, the `TaskCompleted` hook.
- **Deterministic control** — a check that code runs, with the same result each time. It enforces.
  In Foundry: PreToolUse hooks, the `TaskCompleted` evidence gate, tests, required checks.
- **Inferential control** — a check that an LLM runs (LLM-as-judge). It advises. In Foundry: the
  findings of the spec, PR and security reviewer agents.
- **Orchestrator-workers** — one agent splits the work and sends the parts to worker agents. In
  Foundry: `command-deck` (the session orchestrates; each tick dispatches workers) and
  `mode-autonomous`.
- **Evaluator-optimizer** — one agent produces, a second agent evaluates, and the first one improves,
  in a loop. In Foundry: spec-review with at most two remediation rounds; build, then review, then fix.
- **Parallelization** — run independent parts at the same time (sectioning), or run one task more than
  once and compare (voting). In Foundry: `workflows/release-wave.js` fans out a wave; `dispatch` gives
  each worker its own git worktree.
- **Routing** — classify an input and send it to the correct handler. In Foundry: `intake` selects
  the lane (charter or factory) and the builder persona.
- **Verification loop** — the machine checks that run on every change before human review. In
  Foundry: tests, `verify`, `merge-when-green`, CI jobs.
- **Backpressure** — sensors that push a failure back to the agent, so that it corrects the work
  before it continues. In Foundry: a red test or CI check goes back to the builder; the
  `TaskCompleted` hook refuses "done" without `done_when` evidence.
- **Approval gate** — a point where a named human decision is necessary before work continues. In
  Foundry: the commit of a reviewed, Ready spec; the security review label on security paths;
  operator sign-off.
- **Risk-tiered oversight** — the human approval effort increases with the risk of the change. In
  Foundry: Tier A/B required checks on every PR, a head-pinned security review on security paths,
  operator sign-off last on each release.
- **Context engineering** — select the smallest set of high-signal tokens for each step. In Foundry:
  layered CLAUDE.md files, skills, the citation graph, the compaction hook.
- **Progressive disclosure** — load a short description first and the full content only when it is
  necessary. In Foundry: each skill's `description` is always loaded and its body loads on use; `help`
  is the catalogue.
- **Just-in-time retrieval** — keep references (paths, IDs) in context and load the content when it is
  necessary. In Foundry: the `foundry-graph` MCP server (`graph_node`, `graph_neighbors`,
  `graph_backlinks`); specs cite paths and AC-IDs.
- **Compaction** — summarize a long context and continue from the summary. In Foundry: native
  `/compact`, then `hooks/foundry-compact-reinject.sh` restores the pinned context.
- **Agentic memory (structured note-taking)** — the agent writes notes outside the context window and
  reads them later. In Foundry: Claude Code auto memory, the wave `state.yaml`, command-deck notes.
- **Sub-agent isolation** — each subagent works in its own context window and returns only a summary.
  In Foundry: the fresh-context reviewer agents and the builder personas.
- **Handoff (agent to agent)** — one agent passes control and state to another agent. In Foundry: a
  `context` snapshot that a new session resumes, and a wave `state.yaml` with its `next_action`. For
  the handoff to the operator, see **Handoff** above.
- **Spec-first** — write and review a spec before the code, and use it for the task at hand. Foundry
  is spec-first: the spec guides its Story until release. After release, code and tests are the source
  of truth.
- **Spec-anchored** — keep the spec and update it with the code for the life of the feature. Foundry
  does not do this.
- **Spec-as-source** — the spec is the only artifact that humans edit, and code is generated from it.
  Foundry does not do this.
- **Definition of Ready** — the check that a Story passes before work starts. See the
  **Definition of Ready (`ready`)** entry above.
- **Definition of Done** — the team-wide quality standard that every Increment meets. In Foundry:
  the merge floor, plus each Story's `done_when` evidence.

## Retired terms

These terms do not describe current behaviour. They stay here so that old text can be read.

- **Front-authorization** — **Retired in 1.20.0.** The Definition of Ready replaced it.
- **Signing / signed spec / frozen hashes** — **Retired in 1.20.0.** There is no signature and no
  hash freeze. A committed, Ready spec is the gate.
- **Amendment** — **Retired in 1.20.0.** A shipped spec is a frozen historical record. A later change
  gets a new spec. The `/foundry:amend` stub was removed in 1.21.0.
- **Reconcile spec to code** — **Retired in 1.20.0.** After release, code and tests are the source of
  truth. Specs are not reconciled to code.
