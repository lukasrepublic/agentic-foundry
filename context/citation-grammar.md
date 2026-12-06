# Citation grammar

Generic, keyword-prefixed references — resolved by the reference-closure check of
`foundry-spec-lint.py`. Plain-text files are the source of truth.

| Form | Means |
|---|---|
| `[Doc: <repo-relative path>]` | a doc/spec in this workspace |
| `[Atom: <spec path>]` | another atomic spec |
| `[Design-asset: <path>]` | a design asset (load before UI work) |
| `[External: <url>]` | an external reference |

Plain markdown links (`[text](path.md)` shapes) are also edges. **A broken reference in a spec's
normative region is refused by the spec lint** (`/foundry:spec-review` Phase 0) — never a perpetually-red CI gate.
