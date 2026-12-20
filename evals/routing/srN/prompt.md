---
name: routing-srN
description: "Near-miss for foundry:spec-review: the request belongs to foundry:spec-new, so foundry:spec-review must not fire."
tags: [routing, near-miss, foundry-spec-review]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

write up a spec for csv export
