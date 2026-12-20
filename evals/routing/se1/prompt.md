---
name: routing-se1
description: "Should-trigger: this request should route to foundry:extract-spec."
tags: [routing, should-trigger, foundry-extract-spec]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

the billing module has no spec at all, work out what it actually guarantees and write that down
