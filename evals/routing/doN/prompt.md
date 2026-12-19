---
name: routing-doN
description: "Near-miss for foundry:doctor: the request belongs to foundry:help, so foundry:doctor must not fire."
tags: [routing, near-miss, foundry-doctor]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

what commands do I have?
