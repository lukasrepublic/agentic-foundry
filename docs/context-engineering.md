# Context engineering in Foundry

**Context engineering** is the practice of giving the model the smallest set of high-signal
tokens that it needs for the next step
([Anthropic: effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)).
A long context does not make an agent better. As the context grows, recall gets worse
(*context rot*), and every token uses part of a limited *attention budget*.

This page maps each standard context-engineering principle to the Foundry file that implements
it. It also states where Foundry is weak. Foundry builds on Claude Code's own context features
(`CLAUDE.md`, skills, subagents, `/compact`, auto memory). It does not replace them.

Three defaults lower the token cost of a long session: an earlier compaction window, a warning on
foreground waits, and a smaller model for general-purpose subagents. See
[Token-cost controls](how-to/token-cost-controls.md).

## Sources

The principles on this page come from these sources:

- [Anthropic: effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
  — context rot, attention budget, just-in-time retrieval, compaction, tool-result clearing,
  structured note-taking, sub-agent context isolation.
- [Anthropic: effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)
  — progress files, clean state, context reset with a handoff artifact.
- [LangChain: context engineering for agents](https://www.langchain.com/blog/context-engineering-for-agents)
  — the four strategies: write, select, compress, isolate.
- [Manus: context engineering lessons](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
  — KV-cache stability, recitation, keep errors in context.
- [Claude Code: prompt caching](https://code.claude.com/docs/en/prompt-caching)
  — which actions keep or break the cache; hook `additionalContext` cap.
- [HumanLayer: Twelve-Factor Agents](https://github.com/humanlayer/12-factor-agents)
  — own your context window; compact errors into context.
- [OpenAI: harness engineering](https://openai.com/index/harness-engineering) — agent legibility:
  the repository is the system of record.
- [Thoughtworks Technology Radar](https://www.thoughtworks.com/radar) — progressive disclosure
  and context engineering (Adopt); sub-agent context isolation (Trial); agent instruction bloat
  and naive context compression (Caution).

## The map

| Principle | What it means | Where Foundry implements it |
|---|---|---|
| Layered instructions (guides) | Steer the agent before it acts, from general to specific. | Claude Code loads user `CLAUDE.md`, then project `CLAUDE.md`; this repo ships `AGENTS.md`. `SessionStart` hooks in `hooks/hooks.json` add the health status. |
| Progressive disclosure | Load a short summary first. Load the detail only when it is needed. | Each skill loads its `description` first and its body only when it runs (`skills/*/SKILL.md`). `/foundry:help` lists the catalog. [docs/README.md](README.md) is a map, not a manual. |
| Just-in-time retrieval | Keep references (paths, IDs) in context. Fetch the content on demand. | Specs carry paths and AC-IDs, not copied content. `scripts/foundry-spec-lint.py` resolves each cited path and AC when it runs. |
| Compaction with re-injection | Summarise a long session, then restore what must not be lost. | Native `/compact`. After it, `hooks/foundry-compact-reinject.sh` restores the pinned context: the active release and its state, and the active contract path. |
| Structured note-taking (agentic memory) | Write state to files outside the context window. Read it back later. | Claude Code auto memory (a `MEMORY.md` index, one fact per file). Release wave state in `.foundry/releases/<id>/state.yaml` (`schema/wave-state.schema.json`). |
| Context reset with a handoff artifact | End a long run cleanly. Start the next one from a short written state. | `/foundry:context` snapshot and resume (`skills/context/SKILL.md`). Each `/foundry:command-deck` tick re-reads state from disk, not from the transcript. |
| Sub-agent context isolation | Run a focused task in a fresh context. Return only a summary. | The reviewer subagents (`agents/spec-reviewer.md`, `agents/pr-reviewer.md`, `agents/security-reviewer.md`) run in fresh contexts. Workers return summaries to the orchestrator. |
| Recitation | Restate the plan often, so the goal stays in recent attention. | `scripts/foundry-native-todo-discipline.py` (a `SessionStart` hook) tells the agent to keep a native todo list. |
| Keep errors in context | Keep the failed attempt and its evidence. Do not hide it. | The blocker schema (`schema/blocker.schema.json`, checked by `scripts/foundry_blocker_check.py`) requires `evidence[]` and `attempted[]`. |
| Attention-budget sensor | Show how much of the context window is used. Act before it is full. | The statusline token bar (`scripts/foundry-statusline.sh`). The warning threshold is read from `.foundry/context-threshold` in the workspace. |
| Agent legibility | Put the knowledge the agent needs in the repository, where it can read it. | The workspace is the system of record: specs, acceptance contracts, decision records (ADR-style) and research notes (`skills/research-capture/SKILL.md`). |

## Cache-safe actions

Claude Code reuses the cached prompt prefix while the start of the context does not change. Some
actions keep the cache. Other actions break it, and the next turn pays for the full prompt again
([Claude Code: prompt caching](https://code.claude.com/docs/en/prompt-caching)).

| Action | Cache | What Foundry does |
|---|---|---|
| Edit a skill, agent or hook of a plugin | Kept. Plugin skills, agents and hooks are appended. | Nothing is needed. |
| Edit `CLAUDE.md` | Kept. The edit applies from the next session. | Nothing is needed. |
| Switch the model | Broken. | No hook changes the model. `tests/test_skill_listing_budget.py` scans the entry script of every hook for `claude mcp` and `--model`. It does not scan the helper modules that a script imports. |
| Run a skill with `model:` and without `context: fork` | Broken. The skill switches the model of the main conversation. | The same test requires `context: fork` on every skill that sets `model:`. Agents are exempt: an agent runs in its own context. |
| Run `/compact` | Broken. The history is rewritten. | Foundry cannot prevent it. `hooks/foundry-compact-reinject.sh` restores the pinned context after it. |
| Add or remove an MCP server with tool search off | Broken. | Foundry ships no MCP server. No hook adds or removes a server. |
| Enable or disable a plugin that ships an MCP server | Broken. | Foundry ships no MCP server. Toggle any plugin that ships one between sessions, not inside one. |

The `SessionStart` hooks add text at the start of a session. That text must be the same on every
run, and it must stay far under the `10,000`-character cap on hook `additionalContext`.
`tests/test_session_start_cache_stability.py` runs each `SessionStart` command twice and checks
that the output is byte-identical and under a pinned size ceiling.

## Weaknesses, stated

Foundry does not solve every context problem. This is the state after the context-diet work:

- **Instruction bloat is measured and reduced; one part is open.** The skill listing that Claude
  Code loads at session start fell from `55,584` to about `10,835` characters. A CI ceiling of `11,918`
  characters in `tests/test_skill_listing_budget.py` keeps it there. Twelve operator-started
  verbs carry `disable-model-invocation`, so they are not in the listing. Still open: `/foundry:help` does not yet mark the core-loop skills apart from the
  optional catalog. That tiering waits for the `foundry-infra` plugin split, in progress in this
  release. The Thoughtworks Radar lists agent instruction bloat as an anti-pattern.
- **KV-cache stability is followed and guarded by CI.** `SessionStart` hook output is
  deterministic and size-capped (`tests/test_session_start_cache_stability.py`). No skill
  switches the model without `context: fork`, and no hook changes the model or toggles an MCP
  server (`tests/test_skill_listing_budget.py`). See "Cache-safe actions" above. `/compact`
  still breaks the cache. Foundry cannot prevent that.
- **No worker tool-call cap is shipped.** A long worker run can fill its context. A cap with a
  short state note for the next worker is an operating practice, not a Foundry control.
