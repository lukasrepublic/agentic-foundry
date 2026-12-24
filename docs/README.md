# Foundry docs

Four kinds of page, four kinds of question. Start where your question lives:

```
            LEARNING it                          USING it
   ┌───────────────────────────┐      ┌───────────────────────────────┐
   │ TUTORIALS                 │      │ HOW-TO GUIDES                 │
   │  "teach me, step by step" │      │  "I need to do X, now"        │
   ├───────────────────────────┤      ├───────────────────────────────┤
   │ EXPLANATION               │      │ REFERENCE                     │
   │  "help me understand why" │      │  "look something up"          │
   └───────────────────────────┘      └───────────────────────────────┘
            UNDERSTANDING it                     CHECKING it
```

## Tutorials — learning, step by step

- **[Quickstart](QUICKSTART.md)** — zero to your first governed merge, six verbs, about ten minutes.
- **[The Acme Links tutorial](https://github.com/lukasrepublic/agentic-handbook/blob/main/docs/example-acme-links/README.md)**
  — the full guided build: an empty repo to a governed, live-proven merge in seven
  checkpointed steps, including watching the floor block a deliberately broken seam.

## How-to guides — one task each

- [Recover from a failed gate](how-to/recover-from-a-failed-gate.md)

- [Branching and cleanup](how-to/branching-and-cleanup.md) — [Stories](TERMINOLOGY.md#71-agile-layer-terms) (`atom`) into `release/<version>`, one PR to `main`, the worktree/branch gc
- [Adopt Foundry on an existing codebase](how-to/adopt-on-an-existing-codebase.md) (brownfield)
- [Run author/approver separation with CODEOWNERS](how-to/team-review-with-codeowners.md)
- [Token-cost controls](how-to/token-cost-controls.md) — the compaction window, the foreground-wait warning and the subagent model: what Foundry sets, how to change it, how to remove it
- [Run a multi-repo control plane](how-to/multi-repo-control-plane.md) — **the mode Foundry is built for**: one workspace governing several code repos, and why you run Claude from the control plane rather than inside a repo
- [Install the managed git deny rules](how-to/install-managed-git-deny.md) — a root-owned Claude Code managed-settings file that refuses force push, admin merge, hook bypass and history rewrite, and blocks agent edits of settings files
- [Recover from a guard hook that fails closed](how-to/guard-hook-fail-closed.md) — which four hooks block the action when they fail, the two messages, and the operator-only break-glass steps
- [Cut a release](how-to/cut-a-release.md)
- [Measure the factory and improve it](how-to/measure-and-improve.md) — the outcome ledger, quality snapshots, the event and release retros, improvement PRs
- [Migrate from Spec Kit](how-to/migrate-from-spec-kit.md) · [Migrate from OpenSpec](how-to/migrate-from-openspec.md)
- [Upgrade from the signing model (1.18.x or earlier)](how-to/upgrade-from-the-signing-model.md) — what changed, and the short list of your own files to change
- [Write architecture skills for the Foundry agents](how-to/adopter-architecture-skills.md) — the skill layout, the cards, and the step that the five agents and the intake reference follow
- [Finish a plugin upgrade](how-to/post-upgrade.md) — `npx update-agentic-workspace@latest` (the script half), then `/foundry:post-upgrade` (the judgement half)
- [Turn a standing grant into policy](how-to/standing-grants.md) — `.foundry/permissions.yaml` (seeded by the updater), compile, the capability preflight
- [Enable agent teams](how-to/agent-teams.md)
- [Wake the command deck with a scheduled task](how-to/routine-wake.md)
- [Run the plugin's native evals](how-to/plugin-evals.md)
- [Message across the command deck and containers](how-to/deck-and-containers.md)

## Reference — look it up

- **[Verb quick reference](VERBS-QUICK-REF.md)** — every `/foundry:*` verb, one line each,
  grouped by loop stage.
- **[Glossary](glossary.md)** — the vocabulary: atom, contract, floor, journey…
- **[Troubleshooting](troubleshooting.md)** — symptom-first runbooks. · **[FAQ](faq.md)**
- **[Terminology standard](TERMINOLOGY.md)** — the maintainer-facing naming standard every
  skill and agent conforms to.
- **Spec + contract formats** — the templates ship in [`context/`](../context/README.md).

## Explanation — why it's built this way

- **[Design & trust model](DESIGN.md)** — what the machine enforces, what stays human, and
  what Foundry deliberately does not guarantee.
- **[Architecture](architecture.md)** — the workspace ⟷ factory split, the component → pattern
  → mechanism map, and the wiring contract.
- **[Context engineering](context-engineering.md)** — how Foundry curates what the model sees
  at each step: each principle, its source, the file that implements it, and the known weaknesses.
- **[The merge floor](merge-floor.md)** — the honest tier model and exact hook semantics.
- **[How it compares](comparison.md)** — including when NOT to use Foundry.
- [Identity isolation](identity-isolation.md) · [GitHub Projects projection](github-projects-projection.md)
