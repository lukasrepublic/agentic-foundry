---
name: routing-rcN
description: "Near-miss for foundry:research-capture: the request belongs to foundry:research-first, so foundry:research-capture must not fire."
tags: [routing, near-miss, foundry-research-capture]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

look into how others do feature flags
