---
name: revert
description: 'Governed incident revert (/foundry:revert): cut a revert PR that restores a prior Ready state, still subject to the merge floor. Use when a merged change needs rollback.'
---

# /foundry:revert

> **Scope and triggers** (kept out of the frontmatter description so the skill listing stays small): Governed incident-revert (/foundry:revert) — first-class, NOT a bypass of the no-skip Definition of Ready gate. Cuts a revert PR restoring a previously-READY state, reusing the prior Ready spec and contract (no new contract), still subject to the merge floor + re-certified. Trigger on an escaped-defect merge needing rollback.

The steady-state incident-response path. Definition of Ready is
unconditional (no skip), so an emergency revert is neither impossible nor an un-gated
hole: it REUSES the prior good state (you are restoring something that was
already Ready + that was proven at its own release), and still clears the merge floor + re-certification.

## When to trigger

- A staging/prod escape defect on a merged atom (the governed trigger fires a
  the operator flags the incident); resolution is a forward-fix OR this revert.
- "/foundry:revert `<bad-merge-sha|PR>`".

## Procedure

1. **Identify** the bad merge `<bad-sha>` and the prior good state `<good-sha>` to
   restore (a state that was READY + proven at its own release). A revert to never-Ready
   history (e.g. pre-Foundry) requires a NORMAL Ready spec, not this path.
2. **Write the revert record** (action `revert-authorization`, a kept name) to the fail-closed audit trail (reuses the
   prior Ready spec and contract; does NOT author a new acceptance-contract):
   ```bash
   python3 -c "import sys; sys.path.insert(0,'${CLAUDE_PLUGIN_ROOT}/scripts'); \
     import foundry_audit_log as al; \
     al.append_record({'action':'revert-authorization','operator_id':'<op>', \
       'reverts':'<bad-sha>','restores':'<good-sha>','restores_contract_sha256':'<good contract_sha256>', \
       'reason':'<incident reason>'})"
   ```
3. **Cut the revert PR** (`git revert <bad-sha>` or restore `<good-sha>`'s tree) →
   `gh pr create`. Title a revert PR `Revert "<original title>"`, and name a hotfix branch with the prefix
   `hotfix/`; the merge script reads both to classify the change. The committed `.foundry/build-provenance.yaml` marker of the restored
   state records the prior pinned spec and contract for traceability; the merge floor (branch
   protection / required CI checks, plus `hooks/foundry-git-discipline.sh` within sessions —
   see `docs/merge-floor.md`) governs admission the same as any PR.
4. **Re-certify the reverted candidate** — `/foundry:certify-local` re-runs the restored
   state's journeys (they passed at that release; they must pass again — a broken revert
   surfaces here). Expedited (operator-attested) but NEVER skips the check that the restored state was Ready
   or re-certification.
5. **Merge** via the merge floor like any merge.

## Anti-patterns

- **Treating revert as a skip** of the Definition of Ready gate — it REUSES a prior Ready state; it does not bypass it.
- **Skipping re-certification** of the reverted candidate — a broken revert must be caught before acceptance.
- **Reverting to never-Ready history** without a normal Ready spec.
