---
name: routing-irN
description: "Near-miss for foundry-infra:review: the request belongs to foundry-infra:impact, so foundry-infra:review must not fire."
tags: [routing, near-miss, foundry-infra-review]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

how bad is it if this tf change goes sideways?
