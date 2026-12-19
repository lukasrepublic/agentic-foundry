---
name: routing-he3
description: "Should-trigger: this vague request should route to foundry:help."
tags: [routing, should-trigger, foundry-help]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

how do i use the dispatch thing?
