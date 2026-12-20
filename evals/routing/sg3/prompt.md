---
name: routing-sg3
description: "Should-trigger: this request should route to foundry:grounding-conformance."
tags: [routing, should-trigger, foundry-grounding-conformance]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

sweep the spec corpus and tell me which ones have gone stale against the schema
