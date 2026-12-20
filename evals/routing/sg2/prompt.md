---
name: routing-sg2
description: "Should-trigger: this request should route to foundry:spec-grounding."
tags: [routing, should-trigger, foundry-spec-grounding]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

list the contracts that still need a grounding block backfilled
