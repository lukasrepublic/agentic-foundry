---
name: routing-iy2
description: "Should-trigger: this vague request should route to foundry-infra:verify."
tags: [routing, should-trigger, foundry-infra-verify]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

applied the rds change an hour ago, make sure it settled
