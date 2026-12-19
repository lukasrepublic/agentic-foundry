---
name: routing-itN
description: "Near-miss for foundry-infra:validate: the request belongs to foundry-infra:drift, so foundry-infra:validate must not fire."
tags: [routing, near-miss, foundry-infra-validate]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

is prod different from what's in git?
