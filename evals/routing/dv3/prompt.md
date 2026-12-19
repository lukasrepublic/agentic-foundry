---
name: routing-dv3
description: "Should-trigger: this vague request should route to foundry:dev-verify."
tags: [routing, should-trigger, foundry-dev-verify]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

quick sanity pass on my code changes, no tests yet
