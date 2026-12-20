---
name: routing-sn2
description: "Should-trigger: this request should route to foundry:spec-new."
tags: [routing, should-trigger, foundry-spec-new]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

here's the PRD for bulk export, turn it into something we can build
