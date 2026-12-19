---
name: routing-au2
description: "Should-trigger: this vague request should route to foundry:spec-review."
tags: [routing, should-trigger, foundry-spec-review]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

i want the heavy multi-round treatment on the billing spec, not the quick look
