---
name: routing-rc3
description: "Should-trigger: this vague request should route to foundry:research-capture."
tags: [routing, should-trigger, foundry-research-capture]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

log what panned out and what didn't from that investigation
