---
name: routing-drN
description: "Near-miss for foundry-infra:impact: the request belongs to foundry:review, so foundry-infra:impact must not fire."
tags: [routing, near-miss, foundry-infra-impact]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

review the iam module change under infra/
