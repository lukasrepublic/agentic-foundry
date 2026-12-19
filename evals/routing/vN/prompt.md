---
name: routing-vN
description: "Near-miss for foundry:verify: the request belongs to foundry:deploy-status, so foundry:verify must not fire."
tags: [routing, near-miss, foundry-verify]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

did my merge go out yet?
