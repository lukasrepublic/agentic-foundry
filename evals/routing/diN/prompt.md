---
name: routing-diN
description: "Near-miss for foundry:dispatch: the request belongs to foundry:foundry-release-wave, so foundry:dispatch must not fire."
tags: [routing, near-miss, foundry-dispatch]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

build all the ready stories in this release at once
