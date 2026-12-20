---
name: routing-snN
description: "Near-miss for foundry:spec-new: the request belongs to foundry:spec-grounding, so foundry:spec-new must not fire."
tags: [routing, near-miss, foundry-spec-new]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

do our older acceptance contracts still match the live system?
