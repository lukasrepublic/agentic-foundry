---
name: routing-sn3
description: "Should-trigger: this request should route to foundry:spec-new."
tags: [routing, should-trigger, foundry-spec-new]
# Both plugins, explicitly: a `plugins:` list replaces the target plugin, and
# foundry-infra declares foundry as a dependency. Paths are relative to this case dir.
plugins: [../../.., ../../../plugins/foundry-infra]
runs: 1
max_turns: 2
timeout_seconds: 120
---

small change: the logout button should say Sign out. write it up so it can go through
