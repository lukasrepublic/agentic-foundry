---
name: authorize-release
description: Retired in 1.20.0. Release-level authorization no longer exists. Use /foundry:spec-review on each spec.
---

/foundry:authorize-release is retired in 1.20.0. There is no signature, no hash freeze, no auth_seq and no amendment re-freeze.

What to do instead:

1. Run /foundry:spec-review on the spec.
2. Fix the spec until it meets the Definition of Ready (spec-review and structural lint pass).
3. Commit the spec. A committed, Ready spec is the gate.

After release, code and tests are the source of truth. A shipped spec is a frozen historical record. A later change gets a new spec.
