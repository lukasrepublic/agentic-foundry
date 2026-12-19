---
name: routing-di3
description: "Should-trigger: this vague request should route to foundry:dispatch."
tags: [routing, should-trigger, foundry-dispatch]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

hand feat-idle-timeout off to an agent to code it
