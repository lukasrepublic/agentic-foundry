---
name: routing-seN
description: "Near-miss for foundry:spec-extract: the request belongs to foundry:spec-new, so foundry:spec-extract must not fire."
tags: [routing, near-miss, foundry-spec-extract]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

new Story: admins can download the audit log as CSV
