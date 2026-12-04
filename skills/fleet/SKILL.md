---
name: fleet
description: 'Session roster (/foundry:fleet): native /list-agents annotated with each session''s foundry programme. Read-only. Use to see all parallel sessions and what each one is doing.'
---

# /foundry:fleet

> **Scope and triggers** (moved from the frontmatter description in context-diet-r1, so the skill listing stays small): The session roster (/foundry:fleet) — native `/list-agents` annotated with each row's foundry programme, over the NATIVE session/container list. Read-only/advisory. Trigger to see all your parallel sessions and containers at a glance with their foundry context, or when supervising many sessions and asking "what is each one doing".

Run `/list-agents` — the native enumerator (this machine's sessions, plus container sessions
while both sides are on Remote Control). Foundry adds ONE overlay: for a row whose name matches a
known container/session name, annotate it with that workspace's programme — `next_action` read
from `.foundry/releases/<programme>/state.yaml`. Nothing else; the prior registry-based roster
scripts were retired in R4 (v1.15.0) — this skill is the only surface left.

Read-only, never acts. For the cross-session message-kind convention (`FINDING` /
`NEEDS-INTERFACE` / `CHALLENGE` / `HANDOFF`), see `docs/how-to/deck-and-containers.md` and
`scripts/foundry_message_kind.py`.
