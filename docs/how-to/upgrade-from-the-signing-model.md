# How to upgrade a workspace from the signing model (1.18.x or earlier)

Use this guide when a workspace runs Foundry 1.18.x or earlier and you upgrade it to the current
release. Those workspaces use the signing model: an operator signs (front-authorizes) each spec with
`/foundry:authorize` before a build. The current release has no signing. A spec is **Ready** when it
passes the Definition of Ready and is committed.

The upgrade itself is one updater run and one PR. `/foundry:post-upgrade` runs the migration playbook
`signing-model-to-ready` (`context/migrations/signing-model-to-ready.md` in the plugin) for you, inside
that one PR and without questions. The playbook does the work of the sections below: your rules, memory,
living docs, templates, calls to removed scripts, configuration comments and open-release preconditions.
The sections below say what it does and what stays for you, so that you can review the PR or do a step
by hand.

A workspace that already runs the new plugin but still has signing-model files: run the updater again
(`npx update-agentic-workspace@latest`, which writes a fresh `.foundry/upgrade-report.json`), then run
`/foundry:post-upgrade`. The selector finds the playbook by the retired names that your files still carry.

## What changed, in order of impact

| Change | Effect on your workspace | What to do |
|---|---|---|
| **Signing is replaced by the Definition of Ready** | `/foundry:authorize`, `/foundry:authorize-release`, `/foundry:amend` and `/foundry:drift-sweep` are gone. `foundry-authorize.py` and `foundry-amend.py` are gone. `authorized:` blocks in contracts are ignored. | See "Signing scripts" and "Living docs" |
| **Legacy preconditions can block Ready** | A blocking `dependency-merged` precondition with no `spec_ref` makes the Ready check return DRAFT ("prerequisite uncheckable"). A `spec-authorized` precondition with no `spec_ref` does not block. | See "Legacy preconditions" |
| **One delivery process** | The session modes (`factory`, `noninteractive`, `interactive`) and the stage mode (`lean`, `scale`) are gone, with `/foundry:mode`, `/foundry:mode-autonomous` and `/foundry:mode-interactive`. The fork policy is `fork_policy` in `.claude/foundry-project.json` (default `park`). | See "Living docs" |
| **Infrastructure verbs moved to the `foundry-infra` plugin** | `/foundry:id-*` and the other infra verbs are now `/foundry-infra:<name>` (for example `/foundry-infra:plan`). | See "Infrastructure" |
| **Renamed and removed verbs** | `sd-*` is `dev-*`, `learn-distill` is `retro`, `index` is `help`. `/foundry:citation-graph`, `/foundry:retro-capture` and the session-learnings hooks are gone. A later release merged three of the `dev-*` verbs: `sd-verify` and `dev-verify` are now `/foundry:verify static`, `sd-test` and `dev-test` are `/foundry:verify tests`, and `sd-review` and `dev-review` are `/foundry:review` (see the changelog). | See "Living docs" |
| **Permission floor deny rows** (new if you come from 1.17 or earlier) | The updater writes the floor's deny rows into `.claude/settings.json` on each run: `gh pr merge --admin`, `docker system prune`, `tofu destroy -auto-approve`. | Keep them. Remove any test or rule of your own that says the settings hold no deny rows. |
| **Template docs are not synced** | The root `README.md`, `CONTRIBUTING.md` and `WORKFLOW.md` of a workspace made from the handbook template are copies. No tool updates them. | See "Living docs" |
| **New: outcome ledger, quality metrics, retros** | Scripts record outcomes in `.foundry/outcomes.jsonl` (local, gitignored). | Optional: [Measure the factory and improve it](measure-and-improve.md) |

## Steps

### Run the updater

From the workspace root:

```bash
npx update-agentic-workspace@latest
```

Exit `0` and exit `2` are both success. Read the summary rows, not only the exit code. Each
`[retired verb]` line names a file of yours that still mentions a removed verb, and the replacement.
Keep that list for the living-docs step.

### Restart Claude Code, then run `/foundry:post-upgrade`

A session that was open during the updater run still has the old skills. Restart it first.
`/foundry:post-upgrade` commits the updater writes, relocks the stack profiles, removes retired files
and opens one PR. It also runs the migration playbooks that apply to your workspace (see above). It runs to the end with a default for every step. It does not ask you questions;
anything for you goes in the PR body. If a session asks you to decide step by step, tell it to take
the skill defaults and run to the end.

### Stop calling the signing scripts

Search for callers outside your frozen specs:

```bash
git grep -nE 'foundry-authorize|foundry-amend|foundry:authorize|foundry:amend' -- . ':!specs' ':!docs/audits'
```

Remove each call in scripts, hooks, CI and skills. A call that still works does so only because an
old plugin version is still in the local plugin cache. It stops when that cache entry goes.

### Rewrite your living docs to the Ready model

Find the files:

```bash
git grep -liE 'foundry:authorize|front-authoriz|live[- ]seam|merge[- ]gate|foundry:mode|stage[_ -]mode' -- . ':!specs' ':!docs/audits' ':!.foundry'
```

Typical hits: `CLAUDE.md`, `README.md`, `CONTRIBUTING.md`, `WORKFLOW.md`, onboarding and setup docs,
your glossary, `context/feat-spec-template.md`, `context/acceptance-contract-template.yaml`, and
your own skills under `.claude/skills/`.

- Replace signing with: "a spec is Ready after `/foundry:spec-review` passes and the spec is
  committed".
- Replace the merge gate with: "the merge floor is branch protection plus the required CI checks,
  and the git-discipline hook inside sessions".
- Remove the `authorized:` block from your contract template.
- For `README.md`, `CONTRIBUTING.md` and `WORKFLOW.md`, edit your own files in place. The playbook does not
  copy files from the `agentic-handbook` repository: a copy can drop your own sections.
- Do not edit frozen specs or dated audit notes. They are history.
- Do not hand-edit `.claude/foundry-operators.json`.

This is one PR.

### Fix legacy preconditions only where a spec is still to be built

A shipped spec is a frozen record. It never needs to become Ready again, so leave its contract alone.

For a spec that is not built yet, run the spec lint:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-spec-lint.py" <spec>
```

In a terminal, replace `${CLAUDE_PLUGIN_ROOT}` with the installed plugin directory
(`~/.claude/plugins/cache/agentic-foundry/foundry/<version>`). A `PREREQUISITE-UNCHECKABLE:` line names a blocking precondition that has a wrong `spec_ref`, or a
`dependency-merged` precondition with no `spec_ref`. Fix it in the contract.

A `spec-authorized` precondition with no `spec_ref` does not block Ready. The lint prints one
`NOTE: LEGACY-PRECONDITION:` line for such items. The note is not a finding and the lint result does not change.
If an item names another spec, add a `spec_ref` to it. Otherwise leave it, or delete it.

- A `spec-authorized` precondition that meant "this spec is signed": leave it or delete it. The Ready
  check does that job.
- A precondition on another spec: add `spec_ref: specs/<path to that spec>.md`. The Ready check then
  verifies it (merged for `dependency-merged`, Ready for `spec-authorized`).
- A precondition you only want as a note: set `blocking: false`.

Then commit the contract. You do not need to add `done_when` to existing contracts: it is optional,
and the Ready check validates it only when it is present.

### Infrastructure workspaces only

Install the infra plugin and use the new names:

```bash
claude plugin install foundry-infra@agentic-foundry --scope project
```

Rename `/foundry:id-<verb>` to `/foundry-infra:<verb>` in your docs and scheduled prompts.
Three infra verbs were later removed: use `/foundry:review` for `id-review`, `/foundry-infra:validate`
for `id-test`. `infra-sandboxed-apply` has no replacement: it never ran. `/foundry-infra:apply` is the apply
verb, and it changes live infrastructure.
`/foundry:doctor` prints an `infra-plugin` advisory when a locked stack profile needs the plugin and it
is not enabled.

### Check

- `/foundry:doctor` prints `DOCTOR-GREEN`.
- The searches of the signing-scripts and living-docs steps return no match.
- The spec lint is clean for each spec you plan to build next.

## What you do not need to do

- Re-sign, re-review or re-approve shipped specs.
- Add `done_when` to existing contracts.
- Change your release manifests: the release schema did not change.
- Migrate data: the outcome ledger starts empty and fills from the next run.
