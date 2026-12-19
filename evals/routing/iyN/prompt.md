---
name: routing-iyN
description: "Near-miss for foundry-infra:verify: the request belongs to foundry-infra:sync, so foundry-infra:verify must not fire."
tags: [routing, near-miss, foundry-infra-verify]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

argo app still out of sync after the merge, push it through
