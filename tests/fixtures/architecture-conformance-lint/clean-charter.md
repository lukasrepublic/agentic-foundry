# Clean charter

<!-- normative -->
- **AC-FX-1** (Requirement): When X, the system SHALL Y.
- **AC-FX-2** (Requirement): When Z, the system SHALL W.
<!-- /normative -->

## Architecture conformance

Searched: skills/arch; found 3; relied on 3

| Rule | Code location | Gap | Behaviour to keep | Covering AC | Decision | Follow-up or reason |
|---|---|---|---|---|---|---|
| skills/a/SKILL.md | src/a.py:10 | breaks the rule | keeps output | AC-FX-1 | refactor-now | AC-FX-2 |
| skills/b/SKILL.md | src/b.py:20 | breaks it | keeps api | AC-FX-1 | refactor-later | acme/widgets#12 |
| skills/c/SKILL.md | src/c.py:30 | breaks it | keeps cli | AC-FX-2 | exception | operator chose this; legacy shim |
