---
name: routing-rfN
description: "Near-miss for foundry:research-first: the request belongs to foundry:research-capture, so foundry:research-first must not fire."
tags: [routing, near-miss, foundry-research-first]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

write down what we found on the queue research so we don't lose it
