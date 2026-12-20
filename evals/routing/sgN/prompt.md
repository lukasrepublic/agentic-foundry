---
name: routing-sgN
description: "Near-miss for foundry:grounding-conformance: the request belongs to foundry:spec-review, so foundry:grounding-conformance must not fire."
tags: [routing, near-miss, foundry-grounding-conformance]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

read through the draft spec I just wrote and tell me if the criteria are testable
