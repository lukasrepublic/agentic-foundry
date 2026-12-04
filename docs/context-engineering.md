# Context engineering in Foundry

**Context engineering** is the practice of giving the model the smallest set of high-signal
tokens that it needs for the next step
([Anthropic: effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)).
A long context does not make an agent better. As the context grows, recall gets worse
(*context rot*), and every token uses part of a limited *attention budget*.

This page maps each standard context-engineering principle to the Foundry file that implements
it. It also states where Foundry is weak. Foundry builds on Claude Code's own context features
(`CLAUDE.md`, skills, subagents, `/compact`, auto memory). It does not replace them.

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
| Layered instructions (guides) | Steer the agent before it acts, from general to specific. | Claude Code loads user `CLAUDE.md`, then project `CLAUDE.md`; this repo ships `AGENTS.md`. `SessionStart` hooks in `hooks/hooks.json` add the session posture and health status. |
| Progressive disclosure | Load a short summary first. Load the detail only when it is needed. | Each skill loads its `description` first and its body only when it runs (`skills/*/SKILL.md`). `/foundry:help` lists the catalog. [docs/README.md](README.md) is a map, not a manual. |
| Just-in-time retrieval | Keep references (paths, IDs) in context. Fetch the content on demand. | The citation graph (`scripts/foundry-build-citation-graph.py`) is served by the `foundry-graph` MCP server (`scripts/foundry-graph-mcp.py`) with `graph_node`, `graph_neighbors` and `graph_backlinks`. Specs carry paths and AC-IDs, not copied content. |
| Compaction with re-injection | Summarise a long session, then restore what must not be lost. | Native `/compact`. After it, `hooks/foundry-compact-reinject.sh` restores the pinned context: the active release and its state, the session posture, and the active contract path. |
| Structured note-taking (agentic memory) | Write state to files outside the context window. Read it back later. | Claude Code auto memory (a `MEMORY.md` index, one fact per file). Release wave state in `.foundry/releases/<id>/state.yaml` (`schema/wave-state.schema.json`). |
| Context reset with a handoff artifact | End a long run cleanly. Start the next one from a short written state. | `/foundry:context` snapshot and resume (`skills/context/SKILL.md`). Each `/foundry:command-deck` tick re-reads state from disk, not from the transcript. |
| Sub-agent context isolation | Run a focused task in a fresh context. Return only a summary. | The reviewer subagents (`agents/spec-reviewer.md`, `agents/pr-reviewer.md`, `agents/security-reviewer.md`) run in fresh contexts. Workers return summaries to the orchestrator. |
| Recitation | Restate the plan often, so the goal stays in recent attention. | `scripts/foundry-native-todo-discipline.py` (a `SessionStart` hook) tells the agent to keep a native todo list. |
| Keep errors in context | Keep the failed attempt and its evidence. Do not hide it. | The blocker schema (`schema/blocker.schema.json`, checked by `scripts/foundry_blocker_check.py`) requires `evidence[]` and `attempted[]`. |
| Attention-budget sensor | Show how much of the context window is used. Act before it is full. | The statusline token bar (`scripts/foundry-statusline.sh`). The warning threshold is read from `.foundry/context-threshold` in the workspace. |
| Agent legibility | Put the knowledge the agent needs in the repository, where it can read it. | The workspace is the system of record: specs, acceptance contracts, decision records (ADR-style) and research notes (`skills/research-capture/SKILL.md`). |

## Weaknesses, stated

Foundry does not solve every context problem. These are the known gaps:

- **Instruction bloat risk.** A long `CLAUDE.md` and a catalog of about eighty skills add
  tokens to every session. The Thoughtworks Radar lists agent instruction bloat as an
  anti-pattern. Foundry does not yet measure this cost.
- **KV-cache stability is not designed for.** Hooks inject dynamic text at session start and
  after compaction. Foundry does not keep the prompt prefix stable for cache reuse.
- **Core and optional skills are not tiered.** `/foundry:help` lists every skill at the same
  level. The six core-loop skills are not marked apart from the optional catalog. This is on
  the roadmap.
- **No worker tool-call cap is shipped.** A long worker run can fill its context. A cap with a
  short state note for the next worker is an operating practice, not a Foundry control.
