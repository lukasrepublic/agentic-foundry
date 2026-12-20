---
name: routing-se3
description: "Should-trigger: this request should route to foundry:spec-extract."
tags: [routing, should-trigger, foundry-spec-extract]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

we inherited this repo, capture its current behaviour as specs
