# Agentic Foundry

**A harness extension for spec-first agentic software delivery — as a Claude Code plugin.**

Claude Code is an *agent harness*: the loop, tools, context, state, permissions, guardrails and
verification around the model. Foundry extends that harness with a governed delivery path: a
reviewed spec, a Definition of Ready, isolated builds, required checks, acceptance tests against
the running app, and your sign-off.

> Philosophy in one line: **gates make problems visible, not impossible** — and every gate has
> to earn its keep. A gate ships only if it names the observed failure it prevents; the
> operator's own judgment is what the automation serves, never what it replaces.

**Status: v1.18.5.** Built solo, dogfooded daily — Foundry is built *with* Foundry: every release
you can install was itself specced, Ready-gated, floor-gated, and acceptance-tested through it.

## The model

1. **Write a spec.** `/foundry:intake` turns a fuzzy ask into an atomic spec with stable
   acceptance-criteria IDs (AC-IDs) and an acceptance contract with observable checkpoints.
2. **Review the spec.** `/foundry:spec-review` runs fresh-context reviewers over it. You fix what
   they find.
3. **Commit the spec. Then it is Ready.** A reviewed spec and contract that pass the Definition of
   Ready and are committed are Ready. There is no signing step and no hash.
4. **Build, merge and accept.** Agents build Ready [Stories](docs/TERMINOLOGY.md#71-agile-layer-terms)
   (`atom` in identifiers) in isolated worktrees. Required checks + branch protection (the merge
   floor) decide the merge. Acceptance tests run against the running app. You sign off last.
5. **After release, the code is the truth.** The spec stays as the record of intent. Foundry does
   not update it to match the code, and it does not reconcile specs to code.

Foundry is **spec-first** in the terms of
[Böckeler's three levels of spec-driven development](https://martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html):
the spec comes before the build. It is not spec-anchored and not spec-as-source.

## The delivery loop

```
intake ─▶ spec-review ─▶ READY ─▶ build ─▶ review ─▶ done ─▶ merge ─▶ acceptance ─▶ sign-off
 (spec)   (evaluators)   (gate)   (workers) (evaluators) (sensor) (floor)  (outcome evals) (you)
```

| Stage | Command | Agentic pattern | Control type |
|---|---|---|---|
| intake | `/foundry:intake` | Routing to a planner (`spec-author` subagent) | Guide (feedforward) |
| spec-review | `/foundry:spec-review` | Evaluator-optimizer; LLM-as-judge in separate contexts | Inferential — advises |
| Ready | commit the reviewed spec + contract | Approval gate (Definition of Ready) | Deterministic — `WorktreeCreate` and `TaskCreated` hooks refuse a Story that is not Ready |
| build | `/foundry:dispatch`, `/foundry:mode-autonomous` | Orchestrator-workers; worktree isolation | Deterministic guardrails — `PreToolUse` hooks |
| review | `pr-reviewer`, `security-reviewer` subagents | Evaluator (LLM-as-judge, separate context) | Inferential — advises |
| done | `TaskCompleted` hook, `/foundry:verify` | Verification loop | Deterministic sensor — `done_when` evidence |
| merge | `/foundry:merge-when-green` | Approval gate | Deterministic — required checks + branch protection |
| acceptance | `/foundry:certify-local`, `/foundry:certify-staging` | Acceptance testing (outcome evals against the running app) | Deterministic sensor — the test runner's own output |
| sign-off | `/foundry:release accept` | Human approval gate | Your judgement — a practice, not a machine gate |

Two hard gates — **Ready** (the Definition of Ready) and **the merge floor** (your platform's) —
then acceptance testing produces machine evidence, and the final **sign-off** is yours. The agent
does the work between the gates.

## See it in action

The core loop, as you would type it:

```text
> /foundry:intake "rate-limit the public API"
  … interactive discovery → writes specs/features/<product>/api/rate-limit/feat-api-rate-limit.md
    + acceptance-contract.yaml (stable AC-IDs, observable checkpoints)

> /foundry:spec-review specs/features/<product>/api/rate-limit/feat-api-rate-limit.md
  … deterministic pre-lints → 3 fresh-context reviewer questions (prior-art,
    steel-man+adversarial, per-AC rubric) → at most two remediation rounds → review recorded

> git commit specs/features/<product>/api/rate-limit/   # the committed, reviewed spec + contract is Ready
  … the Definition of Ready passes: every AC has a checkpoint, done_when is well-formed,
    spec and contract are committed

> /foundry:dispatch feat-api-rate-limit
  … implementer persona builds it in an isolated worktree → opens a PR
  … your CI + branch protection decide the merge (the plugin's git-discipline hook
    refuses --admin bypasses and merges ahead of green checks — fail-closed)

> /foundry:certify-local api-v2
  … deploys the release ONCE locally, runs every Story's tagged Playwright journeys
    against that one instance → per-Story pass/fail from the runner's own output

> /foundry:release accept api-v2 --operator you --verdict accepted
  … records YOUR sign-off — a practice note, never a machine gate
```

The artifact the whole loop pivots on is an acceptance contract you can read:

```yaml
spec_ref: specs/features/<product>/api/rate-limit/feat-api-rate-limit.md
scope:
  allowed_paths: ["src/api/**"]
checkpoints:
  - ac_id: AC-RATE-1
    surface: "api:/v1/*"
    locator: "GET /v1/anything x101 within 60s"
    expect: { op: equals, value: "HTTP 429 on request 101" }
```

## Architecture

Foundry maps each part of the harness to a standard agentic pattern:

| Pattern | Foundry implementation |
|---|---|
| Agent harness (extension) | The `foundry` plugin: subagents, skills, hooks, workflow scripts, an MCP server, a statusline |
| System of record | The workspace repo: specs, operator registry, repo manifest |
| Orchestrator-workers (long-running) | `/foundry:command-deck`: a scheduled task wakes the session; each tick re-reads state from disk and dispatches workers |
| Plan-and-execute | `/foundry:mode-autonomous` drives one release wave by wave |
| Parallelization + worktree isolation | `workflows/release-wave.js`; `/foundry:dispatch` (one git worktree per worker) |
| Evaluators (LLM-as-judge) | `spec-reviewer`, `pr-reviewer`, `security-reviewer` subagents |
| Approval gate | The Definition of Ready, enforced by hooks |
| Deterministic guardrails | `PreToolUse` hooks: git discipline, the write-jail, the cloud-CLI guard |

The full component → pattern → mechanism map is in **[docs/architecture.md](docs/architecture.md)**.

## Context engineering

Foundry curates what the model sees at each step:

- **Progressive disclosure.** A skill loads its description first and its body only when it runs.
- **Just-in-time retrieval.** The `foundry-graph` MCP server answers "what cites X" on demand.
- **Compaction with re-injection.** After `/compact`, a hook restores the pinned context.
- **Structured notes.** Release wave state lives in a file on disk, not in the transcript.
- **Sub-agent context isolation.** Reviewers run in fresh contexts and return summaries.

Each principle, its source, the file that implements it, and the known weaknesses:
**[docs/context-engineering.md](docs/context-engineering.md)**.

## Guardrails and verification

Foundry uses three kinds of control:

- **Deterministic controls enforce.** Hooks, tests and CI checks block an action or a merge.
- **Inferential controls advise.** LLM reviewers report findings. They never approve or merge.
- **Risk-tiered approval decides.** Security paths need a security review. You sign off last.

Foundry does not ship a bespoke merge gate. Required checks + branch protection (the merge floor)
are your platform's own enforcement, honestly labeled:

| Tier | What enforces it | Who gets it |
|---|---|---|
| **A — enforced** | Branch protection / rulesets: required status checks on `main` | Public repos on any plan; private repos on paid plans |
| **B — advisory, labeled** | The same CI checks, always-reporting + the plugin's client-side git-discipline hook (refuses `--admin` bypass; admits plain merge only on live all-green checks; fail-closed on any error) | Private repos on plans without rulesets |

No tier is silently overclaimed: the `spec-link-base`, `security-path-base` and `shell-parse-bash32` gate jobs label their
tier in every summary. Why the
tiers are honest rather than uniform — and what a client-side hook can and cannot promise —
is the heart of the [trust model](docs/DESIGN.md). Full mechanics: **[docs/merge-floor.md](docs/merge-floor.md)**.

## Where you run it: one repo, or a control plane over many

Foundry works **inside a single repository**. Install it, run `/foundry:init`, and the loop is
live in that repo. That is the fastest way to try it, and the Quickstart takes that path.

Foundry is **designed to run from a control plane**: a small *workspace* repo that holds your
specs and hosts your code repos as gitignored siblings. The factory dispatches work into each of
them.

```
   SINGLE REPO                          CONTROL PLANE  (what it is built for)
   ───────────                          ─────────────

   your-app/                            acme-handbook/          ◀── specs live here; you run
   ├── .claude/  ← the wiring           ├── .claude/                Claude from HERE
   ├── specs/    ← the WHAT             ├── specs/features/…    ◀── the WHAT for every repo
   └── src/      ← the code             │
                                        ├── api/    ◀── its own git repo, gitignored
                                        ├── web/    ◀── its own git repo, gitignored
                                        └── infra/  ◀── its own git repo, gitignored
```

The control plane keeps **one corpus of specs** across the app, its services and its
infrastructure. Each repo keeps its own history, CI and merge floor. A contract names its repo
with `target_repo: api`, and the factory dispatches a worker into that repo's working tree.

> **If you use a control plane, start your Claude session at the control plane — never inside a
> hosted repo.** The plugin wiring, the operator registry, the repo manifest and your specs all
> resolve from the session's project directory. A session inside `api/` does not see that
> corpus. `claude plugin install` enables the plugin **user-wide**, so the `/foundry:*` commands
> still load there — pointed at the wrong root. The factory then *looks* available while the
> corpus, registry and manifest are absent.

Set it up: **[the control-plane guide](https://github.com/lukasrepublic/agentic-handbook/blob/main/docs/control-plane.md)**
— the on-disk layout, step-by-step multi-repo setup, and shipping a Story across two repos. The
workspace itself starts from the **[agentic-handbook](https://github.com/lukasrepublic/agentic-handbook)**
template.

## Quickstart

Starting from nothing? `npx create-agentic-workspace` is the pre-session bootstrap wizard — it
previews and writes the permission floor **before** a session exists, then hands off:

```bash
npx create-agentic-workspace --dir my-workspace
```

Already have a repo?

```bash
claude plugin marketplace add lukasrepublic/agentic-foundry
claude plugin install foundry@agentic-foundry
# in your repo's Claude Code session:
/foundry:init       # wire your repo (operator registry, hooks, project config)
```

Already installed, and want to be current? Run one command from inside the workspace:

```bash
npx update-agentic-workspace
```

It refreshes the marketplace (migrating a pre-v1.7.0 tag-pinned registration if it finds one),
updates the plugin in **every scope that enables it**, and re-runs the workspace and
permission-floor reconcile so your floor picks up rules a release added. It reads the marketplace
catalogue back to confirm it actually moved; the per-scope updates are not individually verified, so
if a session still loads the old version, check each scope's registration. `--cleanup` additionally removes stale registrations and retired
workspace files; without that flag it previews and removes nothing. Plugin-cache versions are never
removed by the updater, because a running session may still use one.

Then follow **[docs/QUICKSTART.md](docs/QUICKSTART.md)** — zero to your first governed merge.
Existing codebase? Start at `/foundry:extract-spec` (brownfield → spec, then the same loop).
Want the full guided build? The **[Acme Links tutorial](https://github.com/lukasrepublic/agentic-handbook/blob/main/docs/example-acme-links/README.md)**
takes an empty repo to a governed, live-proven merge in seven checkpointed steps.

## Optional plugin: `foundry-infra` (infrastructure delivery)

The infrastructure-delivery verbs ship as a second, optional plugin in the same marketplace. The core
`foundry` plugin does not load them. An application or framework workspace installs only `foundry`. A
workspace that does infrastructure work installs both:

```bash
claude plugin install foundry-infra@agentic-foundry
```

`foundry-infra` declares a dependency on `foundry`. The install command adds `foundry` when it is missing.
Both plugins ship from one commit and carry one version.

**The namespace changed.** These verbs moved from `/foundry:<name>` to `/foundry-infra:<name>`:
`/foundry-infra:id-apply`, `/foundry-infra:id-architect`, `/foundry-infra:id-baseline`, `/foundry-infra:id-discover`, `/foundry-infra:id-document`, `/foundry-infra:id-drift`, `/foundry-infra:id-impact`, `/foundry-infra:id-implement`, `/foundry-infra:id-import`, `/foundry-infra:id-plan`, `/foundry-infra:id-promote`, `/foundry-infra:id-review`, `/foundry-infra:id-rollback`, `/foundry-infra:id-simulate`, `/foundry-infra:id-sync`, `/foundry-infra:id-test`, `/foundry-infra:id-validate`, `/foundry-infra:id-verify`, `/foundry-infra:infra-sandboxed-apply`, `/foundry-infra:data-tier-cutover`, `/foundry-infra:dashboards-as-code`, `/foundry-infra:decommission-gate`.
The agent `foundry:infra-engineer` is now `foundry-infra:infra-engineer`.

**Migration for an existing infra adopter.**

1. Run `claude plugin install foundry-infra@agentic-foundry`, and enable it in the scopes that run infra work.
2. Use the `/foundry-infra:` names. In this release, each old `/foundry:<name>` verb is a forwarding stub that names the new verb and the install command. A stub costs no skill-listing context.
3. Update your own scripts, scheduled jobs and notes that name an old `/foundry:<name>` verb.
4. Check your permission rules. The scripts `foundry-decommission.py` and `foundry-dashboard-fidelity.py` moved with the plugin. A rule with the old path `~/.claude/plugins/cache/*/foundry/*/scripts/foundry-decommission.py` (or `.../foundry-dashboard-fidelity.py`) is now stale and matches nothing. The updater retires it. Do not add a new allow rule for `cache/*/foundry-infra/*/scripts/foundry-decommission.py`: that script runs shell commands, so it stays on your normal permission mode. The `foundry-infra` hook allows its other scripts.
5. Run `/foundry:doctor`. When a locked stack profile declares `infra_binding` and `foundry-infra` is not enabled, the doctor prints an advisory `infra-plugin` line with the install command. The line never changes the doctor result.

The forwarding stubs are removed in v1.22.0.

## Start here

Find your task below. Every shipped command, grouped by loop stage, is on
**[docs/VERBS-QUICK-REF.md](docs/VERBS-QUICK-REF.md)**.

| I want to... | Run this |
|---|---|
| Turn a fuzzy ask into a reviewable spec | `/foundry:intake` |
| Get a fresh-context review of a draft spec | `/foundry:spec-review` |
| Make a spec Ready before any code gets touched | `/foundry:spec-review`, then commit the spec |
| Have the Ready spec built in an isolated worktree | `/foundry:dispatch` |
| Prove a release works against a real running instance | `/foundry:certify-local` |
| Record my own sign-off on a release | `/foundry:release` |
| Check whether my repo is wired up correctly | `/foundry:doctor` |
| Turn an existing codebase into a candidate spec | `/foundry:extract-spec` |
| Recover from a red gate or a wedged install | [docs/how-to/](docs/how-to/) |

## The core loop is six verbs

`intake → spec-review → commit (Ready) → dispatch → certify-local → release accept`

That is the whole discipline. The other ~61 skills are an **optional catalog** — release-wave
fan-out, infra-delivery (`id-*`) craft for OpenTofu/K8s/ArgoCD shops, brownfield extraction,
citation-graph MCP, fleet/status tooling. Use six verbs, ignore the rest, and add lanes when you
need them. Want zero ceremony for a small change? `/foundry:mode-interactive` is the
documented escape hatch — pure native Claude Code, no pipeline.

## How it compares

| | Spec Kit / OpenSpec / BMAD | Review bots (CodeRabbit…) | Agent platforms (Devin, Cursor…) | **Foundry** |
|---|---|---|---|---|
| Spec artifacts | ✅ generate them | — | plans, ephemeral | ✅ + contracts with observable checkpoints |
| Spec lifecycle | varies | — | — | ✅ spec-first; the spec is not updated after release; the code is the truth |
| Definition of Ready before build | IDE/UX approvals at best | — | — | ✅ reviewed, committed, checkable spec; the factory lane has no skip<sup>†</sup> |
| Merge enforcement | prompt packs | advisory comments | — | ✅ tiered floor, honestly labeled |
| Acceptance testing vs the running app | — | — | — | ✅ deploy-once + real journey suite<sup>‡</sup> |
| Human authority | varies | — | sandbox-level | ✅ operator sign-off is terminal, by design |

<sup>‡</sup> **Reachability caveat, stated plainly.** The acceptance-testing machinery ships and works,
but a *fresh* adopter cannot currently reach it: `/foundry:certify-local` takes its boot recipe
only from an active stack profile, and no shipped code path creates the
`.foundry/stack-profile.lock` that a profile is resolved through. The `repos.<key>.boot_command`
field the schema advertises for this is read by nothing. Two Stories are specified to close this
(`boot-recipe-precedence`, `stack-profile-lock-create`) and are not yet Ready; until
they ship, read this row as "built and exercised in this repo", not "available on first install".

<sup>†</sup> The Definition of Ready check itself has no skip — it is unconditional
(no signing step since 1.20.0). Separately, the `spec-link-base` merge gate accepts a **declared light lane**
for changes that are not spec-driven, applied as the `lane:light` LABEL. It used to be a
`Lane: light` line in the PR body; that was removed because a PR body is written by its author,
so a fork could self-declare the light lane and skip the check entirely. A label can only be
applied by someone with write access — so the declaration is still discretionary, but it is no
longer self-asserted by an outside contributor.
So "nothing merges without a Ready spec" is a property of the factory lane, not of every possible
PR. The trade and how to remove it: [docs/merge-floor.md → *The two lanes*](docs/merge-floor.md#the-two-lanes-and-the-escape-hatch-you-should-know-about).

**When NOT to use Foundry:** exploratory prototyping (use plain Claude Code — our
interactive mode *is* that), teams not on Claude Code, GitLab (not yet supported), or if
you want an autonomous tool that merges without you — we built the opposite on purpose.
Honest full comparison: **[docs/comparison.md](docs/comparison.md)**.

## Built with itself (the numbers)

More than 2000 pytest tests · doctor green in under a second · every third-party GitHub Action
SHA-pinned · every release specced, reviewed, Ready-gated, floor-gated, and acceptance-tested
through the tool itself · the changelog documents every security-review disposition per release.
These claims are **CI-locked** — a doc-drift test fails the build when they stop being true.

## Docs

**[The docs home](docs/README.md)** — tutorials · how-to guides · reference · explanation.
Direct links: [Quickstart](docs/QUICKSTART.md) · [How-to guides](docs/how-to/) ·
[Architecture](docs/architecture.md) · [Context engineering](docs/context-engineering.md) ·
[Design & trust model](docs/DESIGN.md) · [Merge floor](docs/merge-floor.md) ·
[Comparison](docs/comparison.md) · [Glossary](docs/glossary.md) ·
[Troubleshooting](docs/troubleshooting.md) · [Changelog](CHANGELOG.md)

**Running it over several repositories** — the control-plane model, its on-disk layout, and the
step-by-step multi-repo setup live with the workspace template:
**[agentic-handbook → docs/control-plane.md](https://github.com/lukasrepublic/agentic-handbook/blob/main/docs/control-plane.md)**.

## Roadmap (near-term, honest)

- Compliance-evidence reporting (provenance pins → EU-AI-Act / SOC2 artifacts).
- Skill catalogue tiers: mark the core skills apart from the optional catalog in `/foundry:help`.
- GitLab: a go/no-go decision, stated openly rather than promised.
- More stack profiles (community-driven — see good first issues).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The floor: tests + doctor stay green; no claim ever
exceeds shipped enforcement; features to Foundry go through Foundry. Good first issues:
stack profiles and reference-agent generification.

## License

[MIT](LICENSE). The core plugin is and will remain open source.
