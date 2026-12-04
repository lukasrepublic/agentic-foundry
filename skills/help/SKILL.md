---
name: help
description: 'Show all foundry machinery (/foundry:help [name|topic]): skills, agents, hooks, workflows, scripts and MCP servers by SDLC step, derived at run time. Use for "help", "what can I run", "what does <skill> do".'
---

# /foundry:help — the machinery catalogue

> **Scope and triggers** (moved from the frontmatter description in context-diet-r1, so the skill listing stays small): Show all foundry machinery in depth (/foundry:help) — every skill, playbook, agent, hook, workflow, script and MCP server, grouped by SDLC step, with triggers, tools, models, injected context and the settings foundry relies on. Pass a name or topic for one item in depth. Derived at run time, so it never drifts. Trigger when the operator asks "what can I run", "help", "list the foundry machinery / skills / commands", "what does <skill> do", "what hooks are installed", "/foundry:help".

A **read-only** view of everything foundry ships. It runs nothing and writes nothing. It replaces
`/foundry:index`.

The output is **derived at run time** from skill and agent frontmatter, `hooks/hooks.json`,
`.claude-plugin/plugin.json`, the MCP config, `workflows/` and `scripts/`. There is no stored catalogue,
so it cannot drift.

## When to trigger

- "what can I run?", "help", "list the foundry machinery / skills / commands".
- "what does `<name>` do?", "what hooks are installed?", "which MCP servers does foundry start?".

## Use

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-index.py"              # full catalogue
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-index.py" <name|topic> # one item in depth
```

The script keeps its file name `foundry-index.py`.

### No argument

Skills and agents are grouped by SDLC step. Each item shows its glossary term (skill, playbook, agent) and its
trigger phrases. Agents show tools and model. After that come:

- hooks, with event, matcher, and whether the script can block; a hook whose script is missing is flagged `MISSING`;
- workflows, scripts, and MCP servers;
- the context foundry injects (session-start and compaction hooks);
- the settings and permissions foundry relies on.

### With a name or topic

Shows one item: full description, triggers, files, what calls it, and what it calls. A topic word that is
not an exact name lists every item whose name or description matches.

## Rules

- Never run an item. Never write a file.
- An item that is missing from its source (for example a hook script named in `hooks.json` that does not
  exist) is listed as missing. It is never skipped.
- Checking that items work is the job of `/foundry:doctor`, not this skill.
