---
name: routing-rf1
description: "Should-trigger: this vague request should route to foundry:research-first."
tags: [routing, should-trigger, foundry-research-first]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

what do people usually do for rate limiting? check before we pick
