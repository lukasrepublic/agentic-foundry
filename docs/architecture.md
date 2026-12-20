# Architecture — Workspace + Factory

An agentic project has **two components**, and the distinction is load-bearing:

> **The workspace holds the _WHAT_ to build. The plugin (factory) determines _HOW_ it gets built. The plugin is wired _into_ the workspace.**

- **Workspace** (a *handbook* repo) — the project's hub and system of record. It holds the
  specs, the acceptance contracts, the operator registry, the repo manifest and the
  project's decisions. It is project-specific.
- **Factory** (the **Foundry plugin**) — the commands, skills, subagents and hooks that turn
  the specs into merged, tested code. It is generic, versioned and shared. It is **wired into**
  the workspace.

In standard terms, Claude Code is the **agent harness**: the loop, tools, context, state,
permissions, guardrails and verification around the model
([Claude Code glossary](https://code.claude.com/docs/en/glossary);
[Anthropic: effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)).
Foundry is a **harness extension** for spec-first delivery. The workspace is the system of
record that the extended harness reads and writes.

## 1. The workspace holds the WHAT

Intent moves, in the workspace, from human language to a checkable instruction set. Each step
is more precise than the last:

```
human-readable intent           ← PRDs, user stories, requirements (human ↔ human)
        │  (intake · spec-review)
        ▼
atomic functional specs         ← stable AC-IDs, designs and design assets —
   + designs                       the instruction set, written FOR the agent
        │
        ▼
acceptance contracts            ← observable checkpoints {surface, locator, expect}
                                   and done_when locators — the definition of done
        │  (commit: Definition of Ready)
        ▼
READY                           ← reviewed, every AC covered, spec + contract committed
```

Foundry is **spec-first**: the spec comes before the build
([Böckeler, spec-driven development tools](https://martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html)).
It is not spec-anchored and not spec-as-source. After release, **the code is the truth**. The
spec stays as the record of intent. Foundry does not update it to match the code.

The workspace also holds what accumulates around the specs: the governance posture, the
spec and release taxonomy, the **citation corpus**, cross-repo coordination
(workspace ↔ code repo), the release state files, decision records, the outcome ledger and the learning items.

## 2. The plugin determines the HOW

The plugin contributes none of the *what*. It contributes the **process and the controls**:
how intent becomes a spec, how the spec becomes Ready, how it is built and checked, and how it
reaches `main`.

```
intake → spec-review → READY → wave-plan → build → review → done → MERGE FLOOR → acceptance → sign-off
```

Every stage names what controls it. The Definition of Ready is a deterministic gate with no
skip. Required checks + branch protection (the merge floor) decide the merge; see
[merge-floor.md](merge-floor.md). Acceptance tests run against the real running release. The
operator signs off last.

## 3. Component → pattern → mechanism

Each Foundry component implements a standard agentic pattern. The pattern names come from
[Anthropic: building effective agents](https://www.anthropic.com/engineering/building-effective-agents),
[Anthropic: harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps),
and [Böckeler: harness engineering](https://martinfowler.com/articles/harness-engineering.html).

| Pattern | Foundry component | Mechanism |
|---|---|---|
| Agent harness (extension) | The `foundry` plugin | Four subagents in `agents/` (the fifth, `infra-engineer`, ships in `plugins/foundry-infra/`), the core skills in `skills/` (the infra skills ship in `plugins/foundry-infra/`), hook handlers in `hooks/`, one workflow script (`workflows/release-wave.js`), a statusline (`scripts/foundry-statusline.sh`) |
| System of record (control plane) | The workspace repo | Specs, the operator registry, the repo manifest; hosted code repos are gitignored siblings |
| Orchestrator-workers (long-running) | `/foundry:command-deck` | The session is the orchestrator. A scheduled task (cron) wakes it. Each tick re-reads state from disk, dispatches workers and lands their results |
| Plan-and-execute | `/foundry:command-deck` | Drives one release wave by wave from a dependency graph (`scripts/foundry-wave-plan.py`) |
| Parallelization (sectioning) + worktree isolation | `workflows/release-wave.js`, `/foundry:dispatch` | A dynamic workflow fans out one worker per Story; each worker gets its own git worktree (`hooks/foundry-worktree-create.sh`) |
| Interactive spec authoring | `/foundry:spec-new` | Runs in the main session with the operator and Reads the reference `skills/spec-new/references/spec-author.md` before it drafts; selects the spec size and the implementer agent |
| Specialised workers | `app-engineer`, `infra-engineer` | Single writer, isolated worktree: one subagent per Story, with confined tools and paths |
| Evaluators (LLM-as-judge, separate context) | `spec-reviewer`, `pr-reviewer`, `security-reviewer` | Independent review, read-only tools: subagents that return Block / Risk / Nit findings. They advise. They never approve or merge |
| Evaluator-optimizer | `/foundry:spec-review`; build → review → fix | Three reviewer lenses, at most two remediation rounds |
| Approval gate (Definition of Ready) | `scripts/foundry_authz.py` (`is_ready`) | Every AC is covered by a checkpoint, `done_when` is well-formed, spec + contract are committed, its named prerequisites are met. The `WorktreeCreate` hook and `hooks/foundry-task-created.py` refuse a Story that is not Ready |
| Verification loop / feedback sensors | `hooks/foundry-task-completed.py`, `/foundry:verify`, `/foundry:merge-when-green`, CI | The `TaskCompleted` hook refuses completion without `done_when` evidence. CI jobs: `selftests`, `spec-link-base`, `security-path-base`, `shell-parse-bash32` |
| Deterministic tool guardrails | `PreToolUse` hooks | `hooks/foundry-git-discipline.sh` (an early warning: no force-push or deletion of a protected branch, no admin merge; the server ruleset is the control), `hooks/foundry-cwd-enforce.sh` (the write-jail), `hooks/foundry-cloud-cli-exec-guard.sh` |
| Least privilege / policy-as-code | The permission floor and standing grants | `docs/permission-floor.json` becomes settings deny rules; the workspace's `.foundry/permissions.yaml` compiles to policy (`scripts/foundry-permissions-compile.py`) |
| Risk-tiered human oversight | Required checks, security label, sign-off | Tier A/B required checks; a head-pinned security-review label on security paths; operator sign-off last |
| Acceptance testing / evals | `/foundry:certify-local`, `/foundry:certify-staging`, `evals/` | Playwright journeys against one deploy; a staging checklist; behaviour evals of the plugin itself |
| Handoff + escalation | The blocker schema | `schema/blocker.schema.json` and `scripts/foundry_blocker_check.py`: `claim`, `evidence[]`, `attempted[]`, a closed `why_operator` set; message kinds in `scripts/foundry_message_kind.py` |
| Harness health check | `/foundry:doctor` | `scripts/foundry-doctor.py`: manifest, hooks, skills, profile lock, operator registry, control plane |

For how Foundry manages what the model sees at each step, read
[context-engineering.md](context-engineering.md).

## 4. The wiring contract — how the factory plugs into the workspace

The plugin is **wired into** the workspace through native Claude Code mechanisms:

| Seam | Wiring |
|---|---|
| **Plugin load** | The workspace loads the plugin (`--plugin-dir` / marketplace / `enabledPlugins`). The `/foundry:*` skills, and the subagents become available in the workspace's sessions. |
| **Hooks** | The plugin's `hooks/hooks.json` composes into `PreToolUse`, `SessionStart` and the other events (additive; deduped). A gate fires because the plugin's hooks are wired into the workspace's tool events. |
| **Data flow** | **`${CLAUDE_PLUGIN_ROOT}`** = the factory's own files (scripts, schemas, templates); **`CLAUDE_PROJECT_DIR`** = the workspace (specs, the operator registry, the graph corpus). The factory's scripts read the workspace's artifacts. |

The last row is the core of the contract: **`${CLAUDE_PLUGIN_ROOT}` (the wired-in factory) ↔
`CLAUDE_PROJECT_DIR` (the host workspace).** The factory brings the commands; it reads the
workspace's specs and records. `/foundry:doctor` checks the wiring in under a second.

## 5. Two reusable deliverables

The two components are cleanly separated, so both are reusable:

- **The factory** → the `agentic-foundry` **plugin** (install via marketplace). It is shared across many projects. Bump the version to upgrade all of them.
- **The workspace** → the separate [`agentic-handbook`](https://github.com/lukasrepublic/agentic-handbook) **GitHub _template_ repo**: the spec and release taxonomy, the `CLAUDE.md`/`WORKFLOW.md` scaffolding, the dispatcher conventions, the directory layout and example specs and contracts. It is **pre-wired to install the plugin**.

**These are two repos by design, because a plugin and a workspace are different _kinds_
of artifact.** A plugin is a **dependency** you install and wire. It is versioned, shared and
generic. A workspace is a **repo you own**. You create it from a template and then evolve it:
your specs, governance and corpus grow in it. You cannot "install" a workspace, and the factory
does not write a repo skeleton into your directory. Separate repos let each one version on its
own cadence. They meet at the **wiring contract**: the template exposes the corpus and config
at the paths the plugin's hooks and scripts expect.

A **new agentic project** has two entry points:

```
GREENFIELD:  "Use this template" (agentic-handbook)  →  author specs  →  build via the factory
              (the WHAT structure, pre-wired to the plugin)   (fill the WHAT)    (the HOW)

EXISTING REPO:  /foundry:init wires the plugin in  →  author specs  →  build via the factory
                 (load + hooks + corpus paths)
```

`/foundry:init` does the **wiring** into a template or an existing repo. The **template repo**
provides the **workspace structure**. The two jobs do not overlap.

The **reference workspace** the template is distilled from is adopter #0: a full handbook that
*wires in* the factory plugin instead of in-lining the machinery.

## One-liner

**Workspace = the WHAT (the specs, contracts and records: the system of record). Plugin = the
HOW (the harness extension: commands, subagents, hooks and controls). The wiring
(`${CLAUDE_PLUGIN_ROOT}` ↔ `CLAUDE_PROJECT_DIR`, hook composition) plugs the
factory into the workspace.**
