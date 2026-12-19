---
name: routing-ir3
description: "Should-trigger: this vague request should route to foundry-infra:review."
tags: [routing, should-trigger, foundry-infra-review]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

can someone eyeball the tofu changes on this branch
