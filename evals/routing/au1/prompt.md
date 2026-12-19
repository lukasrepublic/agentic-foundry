---
name: routing-au1
description: "Should-trigger: this vague request should route to foundry:spec-review."
tags: [routing, should-trigger, foundry-spec-review]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

tear the payments spec apart, every angle, take as long as you need
