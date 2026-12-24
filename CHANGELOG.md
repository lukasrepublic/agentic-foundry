# Changelog

All notable changes to Agentic Foundry are documented here (SemVer).

> **Release discipline.** `claude plugin update` is **version-keyed** — adopters only
> receive changes when the plugin `version` in `.claude-plugin/plugin.json` is bumped. Every
> meaningful change therefore bumps the version and lands under a dated release section below.
> Every release is itself specced, Ready-gated, floor-gated, and certified through the tool
> (Foundry is built with Foundry), and each section records its security-review disposition.

## Unreleased

### Added

- **A required CI check `done-when` runs the done_when locators of a built atom.** `.github/workflows/done-when.yml`
  and `scripts/foundry_done_when_check.py` add a `pull_request_target` workflow with three jobs: `plan` (holds the
  read token, reads the contract at the pinned workspace commit), `run` (runs the `test:`, `cli:`, `file:` and
  `checkpoint:` locators with no secret) and `done-when` (fails unless both succeeded). The `TaskCompleted` hook
  stays. The operator creates the GitHub App and the environment `done-when`; see `docs/merge-floor.md`.

### Changed

- **The plugin sets a Claude Code version floor, and the four guard hooks fail closed.** `.claude-plugin/plugin.json`
  gets `"engines": { "claude-code": ">=2.1.323" }`. In `hooks/hooks.json`, `foundry-git-discipline.sh`,
  `foundry-cloud-cli-exec-guard.sh`, `foundry-cwd-enforce.sh` and `foundry-task-created.py` each set
  `"onFailure": "block"` and `"timeout": 30`. When one of them cannot start, crashes, times out or prints invalid
  output, Claude Code refuses the action. `foundry-plugin-scripts-allow.py` and `foundry-foreground-wait-warn.py`
  set `"onFailure": "continue"`. No hook script changes. This needs Claude Code 2.1.323 or later.
  Claude Code 2.0.15 to 2.1.75 reject the plugin manifest and do not load the plugin.
  Claude Code 2.1.76 to 2.1.322 load the plugin without enforcing the floor.
  On Claude Code below 2.1.295 the guard hooks are not fail-closed.
  Claude Code 2.1.295 to 2.1.322 support `onFailure` and strip `engines`.
  Claude Code 2.1.76 to 2.1.294 do not know `onFailure`. They may ignore the setting, or they may not load
  `hooks/hooks.json` at all. This is not verified. Only the operator can lift a block, from a
  terminal outside the session: see docs/how-to/guard-hook-fail-closed.md.
  Security-review disposition: security review required (it changes how floor hooks fail).

### Added

- **A managed-settings template refuses dangerous git commands for every session on a machine.** The plugin ships
  `managed-settings/managed-settings.json`. It holds one list, `permissions.deny`. You install it once as a Claude
  Code managed settings file with `sudo`. A session, a plugin or a project file cannot turn it off. It refuses force
  push (`--force`, `-f`, `+<refspec>`, `--mirror`; `--force-with-lease` is admitted), deletion of `main` and
  `release/*`, `gh pr merge --admin`, `--no-verify`, `core.hooksPath` changes, `git filter-repo`, `git filter-branch`
  and `rm -rf .git`, also behind `env`, `sudo`, `nice`, `timeout`, `xargs`, a path-qualified program and git global
  options. It also denies the agent's `Edit` and `Write` on the user and project settings files and on
  `~/.claude/plugins/**`, so you change those files from your own terminal. A new advisory doctor row,
  `managed-deny`, reads the installed file and the `managed-settings.d/` folder and prints `MISSING`, `DRIFT` or
  `OK`. It never changes the doctor verdict. The git-discipline hook stays as an early warning. A deny rule is text
  matching: `bash -c`, `eval`, variables and written scripts are not matched, and the GitHub branch rules and
  required CI checks stay the control. Template sha256: `79eb11a7560458fde1ec91487b6674f716c363cbd7c2eb4fdc46ae16e6eb4101`.
  Security-review disposition: security review required (it governs which commands an agent may run).
  Docs: docs/how-to/install-managed-git-deny.md

- **`provenance-ready` check: the built atom's spec was Ready, on the server.** A new reusable workflow
  (`.github/workflows/provenance-ready-reusable.yml`, called by `provenance-ready.yml`) reports the check
  `provenance-ready / provenance-ready` on pull requests into `main` and `release/*`. It reads
  `.foundry/build-provenance.yaml`, fetches the pinned workspace commit and runs `foundry_authz.spec_state`
  on the pinned spec. The hook stays; this is the second layer. Security-flagged: a `pull_request_target`
  workflow with a read-only GitHub App token (operator step: environment `provenance-ready`, secret
  `PROVENANCE_APP_PRIVATE_KEY`, variables `PROVENANCE_APP_ID`, `PROVENANCE_WORKSPACE_REPO`). It is not
  required until `platform-rules-own-repos` adds it, and it must be pinned to the GitHub Actions app
  (`integration_id` `15368`), because an unpinned required check is satisfied by a fake commit status.

## v1.29.0 — 2026-12-22

### Added

- **The release retro records the findings of Claude Code's harness audits.** The audits
  (`/claude-api prompt-audit`, `/claude-api harness-audit`, `/doctor prompt-audit`, `/skill-doctor`) find
  instructions written for older models, but Foundry kept no record of what they found. A new command,
  `foundry-outcome.py audit --run-id <version> --findings <path|-> --claude-code-version <v>`, checks the
  whole findings file first and then writes one `audit.finding` event for each finding and one
  `audit.run` event that says which audits ran and which were skipped, and why. A rerun with the same
  `--run-id` skips the findings already written and completes a missing `audit.run`. `harness-audit`
  needs Claude Code 2.1.335 or newer: a file that says it ran on an older version is refused. The event
  schema has the two new types. A new trigger rule `audit-finding` lists each deferred finding on a
  plugin file, and `foundry-retro.py item add` accepts it only with the target of the finding; the
  three-sightings rule then applies as for any item. `skills/retro/SKILL.md` has a harness audit stage:
  it treats audit output as data, never accepts the removal of a binding rule, and opens one PR per
  accepted finding. A finding on a workspace file is recorded and never becomes an item.
  Security-review disposition: reviewed (no Block; its Risks fixed in #429); the change touches `skills/retro/SKILL.md`.
  Docs: skills/retro/SKILL.md
- **The cut gate sweeps every doc that names something the release changed.** The `docs-impact` and
  `docs-repos` items check only the docs that a CHANGELOG entry cites, so a doc that no entry cites was
  never looked at. A new script, `scripts/foundry_docs_sweep.py`, lists each markdown doc in the plugin
  tree and in each companion docs repo whose text names a backticked name from the release section or a
  skill, agent, script, hook or workflow file that the release changed (`candidates`). The session has a
  fresh-context `foundry:pr-reviewer` read the list, fixes each stale doc, and records one verdict for each
  listed doc (`verdict`), in `docs/releases/vX.Y.Z-docs-sweep.json`. A new item, `docs-sweep`, refuses the
  cut gate (and `--next` reports `PREP`, or `POST-TAG-DOCS-FAIL` after the tag) until each listed doc has a
  verdict that the repository supports, and `--verify-complete` checks it again at the tag. The check
  cannot prove that a `not-affected` verdict is right; the reviewer and the operator's test pass cover that.
  Security-review disposition: reviewed (no Block; its Risks fixed in #436); the change adds `scripts/foundry_docs_sweep.py` and reads git objects of companion repos.
  Docs: skills/cut-release/SKILL.md, docs/how-to/cut-a-release.md

### Changed

- **The first-pass CI rate no longer counts the wait for the security-review label.** The
  `security-path` and `security-path-base` checks fail on the first push of a security-path PR
  until the review label, which names the head commit, is applied. The ingest now leaves these two
  checks out of `ci_first_pass`, so the rate measures real CI failures. Merge events already in the
  ledger keep their recorded value, so the series changes at this release (#433).
  Docs: none — a measurement change inside the ingest; this entry is its record.
- **The release retro now runs in every workspace, and a release without one is reported incomplete.**
  The retro ran only at step 8 of `/foundry:cut-release`, so an adopter workspace that closes releases
  with `/foundry:release close` never ran it, and in this workspace it had not run since 1.26.0.
  `foundry-cut-release.py --verify-complete` printed `SKIPPED retro: optional step; not checked`
  without looking, and a release with no retro was reported `RELEASE-COMPLETE`. Now:
  `foundry_retro.analysis_present(project_dir, key)` reads `.foundry/retro/<key>/analysis.json`
  read-only (a bad key, a symlink in the path, a file that is not a regular file, or content that is
  not a JSON object with the same `version` and list `findings` and `recommendations` is not present).
  `--verify-complete` reports `retro` as `PASS`, or `FAIL` naming the file. `--allow-skipped retro`
  turns a missing file into `SKIPPED` (a malformed file stays `FAIL`); `retro` joins the configurable
  items, and only `quality-capture` stays optional. `--next` reports a new phase `AWAIT-RETRO` before
  `COMPLETE` and accepts `--allow-skipped retro`. `foundry_release.py status <id> --project-dir <dir>`
  prints `retro: done <key>`, `retro: missing <key>` or `retro: no key <reason>` for a completed
  release; `retro_key` maps the release to its key (the release id under `release-closed`, the
  manifest's `target_version` under `tag-pin` with a passing `tag-pin` event). `skills/release/SKILL.md`
  now directs the session to run the release retro after `close` (it opens no PR or issue, and a failure
  leaves the release `completed`). The retro reports; it blocks neither `close` nor a tag push. The file
  is gitignored, so the check reads the working tree and cannot run from a fresh clone. It proves the
  file exists and is well formed, not that a model wrote it; that coverage is a practice, not a control.
  Security-review disposition: reviewed (no Block; its Risks fixed in #430); the release skill is a security path.
  Docs: skills/cut-release/SKILL.md, skills/release/SKILL.md, handbook:WORKFLOW.md

### Documentation

- **The local suite is every command the repo's required CI jobs run.** `context/branch-discipline.md`
  rule 2 now says to read the commands from the CI workflow files: self-tests, shell parse checks and
  release acceptance checks fail CI as often as unit tests (#431, from the release retro).
  Docs: context/branch-discipline.md
- **A worker's PR body carries a `Spec:` line.** The dispatch worker contract asks for a body line
  `Spec: specs/features/<…>` that names the atom's Ready spec by its workspace-relative path, which the
  spec-link gate reads (#432, from the release retro).
  Docs: skills/dispatch/SKILL.md
- **Skills state their rules without the retired audit engine and without history narratives.**
  `spec-review`, `dispatch`, `spec-new` and `AGENTS.md` lose text about removed machinery;
  `certify-local` makes its programme-file pointer conditional; the spec-lint docstring drops the
  retired engine (#425, #426, #427, #428, from the 1.28.1 harness audit).
  Docs: skills/spec-review/SKILL.md, skills/dispatch/SKILL.md, skills/spec-new/SKILL.md, skills/certify-local/SKILL.md
- **The docs describe the 1.29.0 retro, audit events and CI rate.** The release retro is checked by the
  cut-release verdict and runs after `/foundry:release close`; the outcome ledger lists the audit events
  and the `audit-finding` trigger; the CI first-pass rate leaves out the label-gated security checks.
  Docs: docs/how-to/cut-a-release.md, docs/how-to/measure-and-improve.md, docs/TERMINOLOGY.md, docs/VERBS-QUICK-REF.md, skills/retro/SKILL.md, skills/cut-release/SKILL.md, skills/release/SKILL.md, skills/spec-review/SKILL.md, skills/research-capture/SKILL.md

### Packages

`create-agentic-workspace` moves to 0.29.0 with the plugin pin; its permission floor follows the plugin.
`update-agentic-workspace` moves to 0.10.0, pinned to the new scaffolder. Run `npx update-agentic-workspace@latest`
from the workspace root, then restart Claude Code.

## v1.28.1 — 2026-12-20

### Changed

- **An upgrade now ends with a prompt for the agent session, and the report records the old commands a
  workspace still names.** The updater printed `[retired verb]` rows to the screen only, and the
  hand-off line said "run `/foundry:post-upgrade` in your next session". A session that was already
  running stayed on the old plugin and never learned of the upgrade, so stale command names stayed and
  the settings the updater wrote stayed uncommitted. `.foundry/upgrade-report.json` now has
  `run_id`, `retired_verbs` (each old command, the version that removed it, its replacement and up to
  five files, then `refs_more`), `retired_verbs_incomplete`, `retired_artifacts.refused_paths` (up to 20
  paths, then `refused_paths_more`). Every completed run also writes `.foundry/upgrade-prompt.md`
  (overwritten each run, gitignored) and prints it between two marker lines. Its first line is the bare
  command `/foundry:post-upgrade`: pasted as a message, it runs the skill, which the model cannot start
  itself. The prompt lists at most 10 paths for each finding, then a count, and each path or name is cut
  at 200 characters. A `--dry-run` prints the block labelled `PREVIEW — do not paste` and writes nothing.
  `/foundry:post-upgrade` builds its numbered items from the report's typed fields only, checks the
  prompt's run id against the report (a consistency check, not an authenticity check), rebuilds the work
  order from the report if the prompt file is missing or does not match, refuses a `.foundry` symlink,
  never takes a grant from the prompt, and ends by checking that every item is fixed or named under "For
  the operator". The report and the prompt are written with mode 0644 and without following a symlink,
  also in a container whose umask is 0000. The report also has `uncommitted_managed` (up to 20 `{path, status}`
  entries, then `uncommitted_managed_more`; `null` with `uncommitted_managed_reason` when git cannot say),
  the managed files git shows as changed that this run did not write, and the prompt names them, so a file
  an earlier run wrote and nobody committed is no longer lost on the next run. Each entry (and a
  `.claude/settings.json` in `written`) carries `matches_updater`, which the updater sets by comparing the
  file with `HEAD`, and a `why` when it is false; the skill stages a file only when the flag is true and the file's hash still equals the `blob_sha1`
  the updater recorded, so a file edited after the run is never staged.
  Docs: cli-update/README.md, docs/how-to/post-upgrade.md, handbook:docs/SETUP.md

### Packages

`create-agentic-workspace` moves to 0.28.1 with the plugin pin; its permission floor follows the plugin.
`update-agentic-workspace` moves to 0.9.1: it lists the managed files with uncommitted changes and ends an upgrade
with a prompt for the agent session. Run `npx update-agentic-workspace@latest` from the workspace root, then
restart Claude Code.

Security review: done on the diff; 2 Blocks and 10 Risks fixed.

## v1.28.0 — 2026-12-20

### Added

- **The spec lint checks the `## Architecture conformance` section.** `scripts/foundry-spec-lint.py` has a
  new check, `ARCH-CONFORMANCE:`. It refuses a spec or charter whose section is missing, malformed, has no
  valid proof line, holds both or neither of gap rows and the no-gaps line, or holds a gap row with no valid
  decision, behaviour, covering AC or follow-up. A gap with decision `UNDECIDED` is refused: the operator
  must choose. The check reads one file as text and never follows a path a cell names. The spec reviewer has
  a new rubric bullet, **Architecture conformance**, and `spec-review` question 2 asks the reviewer to name
  each departure that has no gap row. A Draft written before 1.28.0 is refused at its next review until it
  gets the section.
  Docs: skills/spec-review/SKILL.md, handbook:docs/CONVENTIONS.md

- **Spec work reads the architecture rules before the code.** `/foundry:spec-new`, `/foundry:spec-extract`
  and `/foundry:dev-discover` each have a new section `## Architecture rules first`. It holds the
  architecture skills step, a new containment block (which files count as rules: regular `SKILL.md` files
  and the cards inside the skill's own directory, never a symbolic link, inside the repository, never `~/.claude`, and a rule never sets a
  security, permission, tool, network or secret requirement) and a precedence block (the rule wins over the
  code; an operator instruction wins over a rule). A new decisions block, in the authoring reference and in
  `spec-extract`, makes the operator choose `refactor-now`, `refactor-later` or `exception` for each gap;
  with no operator the agent writes `UNDECIDED`. `spec-extract` reconciles the surveyed code against the rules
  and extracts behaviour, not structure. `dev-discover` writes an `Architecture rules` section first in its
  note. `spec-new` answers design questions from the rules, not from the code. In both templates
  (`context/feat-spec-template.md` and `context/charter-template.md`) there is a new `## Architecture conformance`
  section, with a placeholder `UNDECIDED` row that the spec lint refuses until the operator decides.
  Docs: docs/how-to/adopter-architecture-skills.md, handbook:docs/CONVENTIONS.md

- **Three default controls lower the token cost of a long session.** The installer and the updater write
  `autoCompactWindow: 250000` and `env.CLAUDE_CODE_SUBAGENT_MODEL: "sonnet"` into `.claude/settings.json`,
  each only when the key is absent, and never change a value you set. A new hook,
  `hooks/foundry-foreground-wait-warn.py`, adds a warning when a Bash command sleeps, runs a wait loop or
  watches a status in the foreground. It never blocks, and `FOUNDRY_FOREGROUND_WAIT_WARN=0` turns it off.
  The waiting skills and agents gain one rule sentence for repeated one-shot status checks. `spec-reviewer`
  and `pr-reviewer` now run on `opus`; `security-reviewer` stays on `opus` and the two builders stay on
  `sonnet`. The doctor has two advisory rows, `auto-compact` and `subagent-model`. A settings-file refusal
  now prints one fixed line, `refused <file>: <reason>`, with no parser text, so a secret in a broken file
  is not printed.
  Docs: docs/how-to/token-cost-controls.md, handbook:docs/SETUP.md

### Breaking: renamed skills

Every skill that works on specs now starts with `spec-`. Each skill does what it did before. Type
`/foundry:spec` to see them together.

| Old command | New command |
|---|---|
| `/foundry:intake` | `/foundry:spec-new` |
| `/foundry:extract-spec` | `/foundry:spec-extract` |
| `/foundry:grounding-conformance` | `/foundry:spec-grounding` |

`/foundry:spec-review` keeps its name. There are no forwarding stubs: An old skill name no longer runs; `/foundry:doctor` lists the workspace files that still name one as `/foundry:<name>`.

`/foundry:spec-new` also writes charters and Epics, and its description now says so. The process word
"intake" and the glossary term **Intake** stay; they name the flow step, not the command.

Search your own settings files for permission strings such as `Skill(foundry:intake)`, because the doctor does not report them: a rule for an old name does not cover the new skill, and you see a permission prompt for `spec-new` until you update the rule.

Known residual: the routing eval for the new names misses its floor by a margin inside the run-to-run
noise (should-trigger 121/153 against 124/153 before the change; near-miss 51/51 on both sides). The
operator accepted it; `evals/README.md` records the tables and the reason.

Docs: docs/QUICKSTART.md, handbook:README.md, handbook:WORKFLOW.md, handbook:docs/SETUP.md

### Changed

- **The `cut-release` skill drives the whole release, and a release is done only when a machine check says
  so.** `skills/cut-release/SKILL.md` no longer sets `disable-model-invocation`, so the agent that cuts the
  release can load it. Its description says "operator-initiated only", and its body tells the agent to start
  only after the operator names the version in the conversation (a practice, not a control). The skill has
  twelve steps, from the version bump to a completeness verdict. `scripts/foundry-cut-release.py` has three
  new commands. `--next --project-dir <workspace>` reads the live state (git refs, pull requests, the npm
  registry, GitHub Releases) and prints one `phase:` line and only the next step. `--verify-complete` prints
  one `PASS`, `FAIL` or `SKIPPED` line for each of ten items and ends with `RELEASE-COMPLETE` or
  `RELEASE-INCOMPLETE` (exit 0 or 1). `--allow-skipped <id>` lets the operator accept a skipped configurable
  item. Nothing is written and no progress file exists.
  Docs: skills/cut-release/SKILL.md, docs/how-to/cut-a-release.md, docs/VERBS-QUICK-REF.md, README.md, handbook:WORKFLOW.md
- **A job of the tag workflow creates the GitHub Release.** `.github/workflows/npm-publish.yml` has a new job,
  `github-release`. It runs after both npm packages publish, checks the tag name, the tag commit and the
  `plugin.json` version, and creates the release from the CHANGELOG section of the tagged commit through the
  new `scripts/foundry_release_notes.py`. It sets the Latest flag only for the highest tag, never edits or
  deletes a release, and fails when an existing release differs. It is the only job with `contents: write`.
  Docs: docs/how-to/cut-a-release.md, handbook:WORKFLOW.md
- **Each CHANGELOG entry names the docs it changed, and the cut checks that they changed.** The cut gate and
  `--verify-complete` refuse an entry with no `Docs:` line, a cited doc that did not change since the previous
  tag, and a skill, agent, plugin or package change with no `README.md` cite. They also refuse a doc that
  names a removed verb or agent, using the same patterns as `/foundry:doctor`. `.claude/foundry-project.json`
  has an optional `release` block: `docs_repos` (companion docs repos) and `workspace_mentions` (workspace
  files that must name the new version). `schema/foundry-project.schema.json` describes it.
  Docs: docs/how-to/cut-a-release.md, schema/foundry-project.schema.json, handbook:WORKFLOW.md
- **A tag ruleset template and a doctor row protect release tags.** `rulesets/release-tags.json` blocks
  creating, updating and deleting `refs/tags/v*` for everyone except the bypass actors you add. A new
  advisory `release-tag-rule` row in `/foundry:doctor` says whether your repository has such a rule. The row
  is never red. The permission floor has one new `allow` row for `foundry_release_notes.py notes`.
  Docs: docs/merge-floor.md

- **`/foundry:doctor` prints one `retired-verb` row for each old command a workspace still names.** The row
  holds the old command, the version that removed it, the new command and up to five file names, then
  ` +N more`. Before, the doctor printed the first file only, inside one `retired-artifacts` row cut at 300
  characters. The `retired-artifacts` row keeps the retired paths and the "reference scan incomplete"
  note. The updater's `[retired verb]` row moves from three files and ` …` to the same five-file cap and
  ` +N more`. Both readers now build the search pattern for a retired verb through one helper that escapes
  the name (`_retired_verb_pattern` in the doctor, `retiredVerbPattern` in the updater).
  Docs: docs/VERBS-QUICK-REF.md
- **The routing eval has three new groups**, one for each renamed skill (`sn`, `se` and `sg`: three
  should-trigger cases and one near-miss case each). The request texts were fixed before the rename.
  Docs: evals/README.md

### Packages

`create-agentic-workspace` moves to 0.28.0 with the plugin pin; its installer and updater write the two
token-cost settings, and its permission floor follows the plugin. `update-agentic-workspace` moves to
0.9.0. Run `npx update-agentic-workspace@latest` from the workspace root, then restart Claude Code.

## v1.27.1 — 2026-12-19

### Fixed

- **The removed-agent and removed-verb reports now read active release dirs.** A command deck's files
  (`tick-extension.md`, `tick-appendix.md`, `PROGRAM.md`, `release.yaml`, `deck-bootstrap.md`) live in
  `.foundry/releases/<id>/` and dispatch agents, but the updater and `/foundry:doctor` did not read
  `.foundry/`. A deck that named a removed agent failed at dispatch with "Agent type not found", and
  neither tool warned. Both tools now also read the `.md`, `.yaml` and `.yml` files directly inside
  each release dir whose `release.yaml` state is not `completed`. The same file and byte budgets apply,
  and a symlink is refused as before. The retired-path check is unchanged: it still does not read
  `.foundry/`.
- **The `release/*` ruleset template no longer blocks creating a release branch.**
  `rulesets/tier-a-merge-floor-release-branches.json` now sets `"do_not_enforce_on_create": true` on
  its required checks. A release branch is cut from a `main` squash commit, which carries no PR
  checks, so without the flag GitHub refused to create the branch.
- **Residual (documented, not changed):** the `release/*` template has no `creation` rule, so a writer can
  create a release branch at any commit, including commits that never went through an atom PR. The
  release PR to `main` still runs the merge gate. `docs/merge-floor.md` explains how to add a `creation`
  rule with your own bypass actors.
- **`/foundry:intake` no longer names the retired `contract-author` step.** A full spec's acceptance
  contract is written in the same authoring session as the spec.

### Packages

`create-agentic-workspace` moves to 0.27.1 with the plugin pin; its updater now also reads active release
dirs for the removed-agent and removed-verb reports, and its permission floor follows the plugin.
`update-agentic-workspace` moves to 0.8.1. Run `npx update-agentic-workspace@latest` from the workspace
root, then restart Claude Code.

## v1.27.0 — 2026-12-19

### Breaking: removed agents

The agents `foundry:spec-author`, `foundry:qa-engineer` and `foundry:framework-engineer` are removed.
A call to a removed agent by name no longer reaches a Foundry agent.
Use `foundry:app-engineer` for framework and test work, and `/foundry:intake` to write a spec; `/foundry:doctor` lists the workspace files that still name a removed agent.

- The plugin now ships five agents: `pr-reviewer`, `security-reviewer`, `spec-reviewer` and
  `app-engineer` in `foundry`, and `infra-engineer` in `foundry-infra`. Each has a reason to be a
  subagent: independent review with read-only tools, or the single writer of a Story in an isolated
  worktree (feat-foundry-agents-roster-trim).
- `/foundry:intake` drafts the spec in your session. It reads the reference
  `skills/intake/references/spec-author.md`, which holds the template shape, the authoring scope and
  the architecture skills step.
- `app-engineer` takes over the framework rules: it runs every `cli:` and `test:` item of the
  contract's `done_when`, never edits the contract and never bumps a version. `/foundry:dispatch`
  selects `foundry:app-engineer` for every atom without an infra surface.
- The retired catalogue (`cli/retired-artifacts.json`) gains `retired_agents`. The doctor (default
  mode) and the updater report each workspace file that still names `foundry:<removed agent>`. They
  change no file.
- Security review: required (agent registry and implementer instructions). Spec authoring now runs
  with the main session's tools, by operator decision of 2026-12-19; no kept agent gains a tool or a
  write path.

### Breaking: removed skills

Seven skills and one workflow are merged into others or retired, so that no two skills compete for
the same request. The core plugin now lists 35 skills, `foundry-infra` 19, and `workflows/` holds
only `release-wave.js`.

| Removed | Use instead |
|---|---|
| `/foundry:dev-verify` | `/foundry:verify static` |
| `/foundry:dev-test` | `/foundry:verify tests` |
| `/foundry:dev-review` | `/foundry:review` |
| `/foundry:audit` | `/foundry:spec-review` |
| `/foundry-infra:review` | `/foundry:review` |
| `/foundry-infra:test` | `/foundry-infra:validate` |
| `/foundry-infra:sandboxed-apply` | no replacement: it never ran; `/foundry-infra:apply` is the apply verb |
| `workflows/spec-audit.js` (`foundry-spec-audit`) | `/foundry:spec-review` |

A removed skill name no longer runs; `/foundry:doctor` lists the workspace files that still name one as `/foundry:<name>` or `/foundry-infra:<name>`.

- **`/foundry:verify` takes a scope.** `static` runs only the format, lint, typecheck and build
  recipes; `tests` runs only the unit, integration and e2e recipes and surfaces the coverage gate; no
  argument runs both. Any other argument is a failure. A missing recipe is a failure; a missing
  stack-profile lock stays a named skip.
- **`/foundry:review` is the one code review.** It reviews app code and IaC alike: `pr-reviewer`
  always, `security-reviewer` when the change touches auth and IAM, secrets and credentials, or the
  supply chain (now including provider and module versions). It reads a `foundry-infra` plan review
  artifact only when the artifact records the change's head commit, keeps the
  `policy:high-blast-ack` note and the outcome-ledger record, and runs without `foundry-infra`.
- **`/foundry-infra:validate` also runs the policy tests** (conftest/OPA) that the infra `test`
  skill ran; it already ran `tofu validate`, so nothing is lost.
- **The retired catalogue knows plugin namespaces.** An entry in `cli/retired-artifacts.json`
  `retired_verbs` may carry `namespace` (default `foundry`). The doctor and the updater report
  `/foundry-infra:<name>` as well as `/foundry:<name>`, and both refuse a `namespace` or `name`
  outside `^[a-z0-9][a-z0-9-]*$`. The older redirects (`sd-review`, `sd-test`, `sd-verify`,
  `id-review`, `id-test`, `infra-sandboxed-apply`) now point at the new names.
- **Permission floor.** The allow row for `foundry-audit-prepare.py` is removed (no skill runs it
  directly; the spec lint still imports it). The `foundry-audit-record.py` row now names
  `/foundry:spec-review`.
- **Routing eval.** The cases of the changed skills now grade the new names; no request text
  changed. `evals/README.md` records the same-day before and after scores.

**Adopter migration.** Run `/foundry:doctor`. Each `retired-artifacts` advisory that names a removed
verb gives the file and the replacement; edit the file to the replacement. Permission strings
(`Skill(foundry:dev-review)`) and names written without a slash are not reported: search your
`.claude/` and runbooks for the old names once.

### Git-discipline hook shrink: an early warning, not enforcement

1. **The git-discipline hook is now a small early warning, not enforcement.** The server ruleset is
   the control. `hooks/foundry-git-discipline.sh` shrinks from 1,110 lines to at most 300 and no
   longer imports `scripts/foundry_shell_scan.py` (only the cloud-CLI guard uses it now). It starts
   one `python3` decision step and, from it, only `git symbolic-ref` and `git config --get`; it starts
   no `gh` process and makes no network call. It refuses a force push to or deletion of a protected
   branch (`main`, `release/*`, and any `--protected` name), `git commit --no-verify`,
   `git filter-repo`, `git filter-branch`, `rm -rf .git`, and, with `--strict-history`,
   `git reset --hard` and `git rebase -i`. It does not read heredoc bodies, `bash -c` / `sh -c` /
   `eval` strings, variable indirection, aliases, written-then-run scripts, or wrappers outside its
   closed list.
2. **The live-checks clause is removed.** The hook no longer runs a `gh pr checks` query before a
   merge, and no longer refuses the `gh api` / GraphQL merge routes or `gh alias`. The refusal of
   `gh pr merge --admin` is the only merge refusal; a plain or `--auto` merge passes, because the
   server rulesets enforce the required checks. `/foundry:merge-when-green` stays the documented
   merge route. The heredoc classifier and the hook's digest pin (`hook_comment_expectation` in
   `tests/fixtures/release/cut-release-reconcile-sweep.yaml`) are removed with it.
3. **Two new advisory doctor rows, default mode only.** `merge-floor-tier` reads the GitHub
   branch-rules endpoint for the default branch and the newest three `release/*` branches and says
   whether the merge-floor rules are enforced; when they are not, it names each unprotected branch
   and both remedies. `merge-floor-token` warns when the token `gh` uses is a repository admin or a
   ruleset bypass actor; it reads `current_user_can_bypass` from the single-ruleset GET, because the
   rulesets list leaves that field out. Both use only bounded GET requests, one at a time, never run
   at session start, and never change the doctor verdict.
4. **A `release/*` ruleset template.** `rulesets/tier-a-merge-floor-release-branches.json` has the
   same rules as `rulesets/tier-a-merge-floor.json`, targets `refs/heads/release/*`, and has no bypass
   actors. `/foundry:init` step 5 names both files.

Security review: required (hooks, merge floor).

### Fixes and other changes

- **Skill descriptions carry their trigger phrases** (#400). The model picks a skill from its
  frontmatter description only. Twenty descriptions (13 core, 7 `foundry-infra`) now say what the
  skill does, then "Use for …" with the trigger phrases, then the neighbouring skill to use instead.
  Each description is at most 280 characters.
- **Plain-case emphasis** (#401). Skills, the files they load and the agents use normal case for
  emphasis; names, status values and a few safety lines keep their capitals. No rule, number, path
  or command changed. The command-deck tick prompt is rewritten in sentence case, and the tick
  report sections are now Done / Next / Impediments.
- **Skill routing eval suite** (#402). `evals/routing/` holds 56 `claude plugin eval` cases, three
  should-trigger and one near-miss for each of 14 easily confused skills, each with one free
  deterministic grader. `evals/README.md` gives the command and the scores.
- **`workflows/release-wave.js` takes the caller's base commit** (#398, #403). `args` may be
  `{ atoms: [...], base_sha }` or `{ waves: [[...], ...], base_sha }`. A valid 40- or 64-hex
  `base_sha` is recorded as the dispatch base and no probe agent runs; an invalid one is logged by
  length and the probe runs.
- **Audit fixes** (#398, #403). `/foundry:dispatch` points to the *Merge authority* section of
  `skills/command-deck/SKILL.md` for who merges, and the wave's implement brief carries the
  return-pointers-only rule and the `release/<version>` PR target. `hooks/foundry-cwd-enforce.sh`
  writes its block reason to stderr, the stream Claude Code shows to the model.
- **The plugin repo's merge floor covers release branches.** A server ruleset protects `release/*`
  with a pull request rule, the same required checks as `main`, and no bypass actors, so a
  release branch reports Tier A. The ruleset also refuses deletion of a release branch.

### Packages

`create-agentic-workspace` moves to 0.27.0 with the plugin pin; its retired-artifacts catalogue lists the
removed agents and skills, and its permission floor follows the plugin. `update-agentic-workspace` moves to
0.8.0. Run `npx update-agentic-workspace@latest` from the workspace root, then restart Claude Code.

## v1.26.0 — 2026-12-16

### Release notes, by impact on the delivery process

1. **The retro shows the time of each delivery stage.** The merge writer stores raw times in a new
   `stage_times` object on the `merge.result` event. The release report adds `spec_to_build_hours`,
   `build_hours`, `review_hours`, `ci_wait_hours` and `merge_wait_hours`. CI wait and merge wait have
   direction lower. The other three carry no direction. Each metric reports its sample and its excluded
   count. Existing metrics, including `lead_time_hours`, keep their values. The how-to
   `docs/how-to/measure-and-improve.md` lists the stages and the known limits.
2. **`foundry-audit-record.py --review-dir` accepts every spec file name.** It refused a review directory whose
   name did not start with `feat-`. An adopter with specs named `spec-app-<slug>.md` could not record a review
   with counted rounds. The recorder now accepts any name of 1 to 128 characters (letters, digits, `_`, `-`).
   The checks stay: direct child of `.foundry/spec-reviews/`, no symlink, name equals the spec stem.
3. **The retro gets data in an adopter workspace.** A workspace that merges through a merge queue,
   auto-merge or its own scripts wrote no merge event, so its retro counted nothing and showed zero.
   `foundry-outcome.py ingest-merges` now reads the merged PRs of the workspace repos from GitHub and
   writes the `merge.result` events with the builder that the merge writer uses. It is safe to run
   again, and the command-deck tick runs it before the trigger check. The retro counts the workspace
   repos (`retro.repos`, else the repos of `.claude/foundry-project.json`, else the plugin repo), orders
   events by time and counts the earliest merged event of a PR. A ledger with no merge event is reported
   as `no-ledger` (`foundry-retro.py triggers` exits with code 3), and the doctor row `outcome-ledger`
   shows `absent` or `stale`. The plugin workspace sets `retro.repos` to the plugin repo.
4. **The release retro works for adopter releases.** The release lifecycle writes a `release.verify`
   event with check `release-closed` when a release moves to `completed`.
   `foundry-outcome.py ingest-releases` writes the same event for earlier releases from the git history
   of the manifest. `retro.release_source` (`tag-pin` or `release-closed`) selects the window source.
   With `release-closed`, the retro, `analysis` and `curate` use the release id and order releases by
   event time. With `tag-pin`, every value stays as before.
5. **Review follow-up hardening.** The review recorder refuses a directory name that differs in case from the
   real directory, and refuses Windows device names. The SSH alias check reads `~/.ssh/config` and starts no
   process. The ledger redacts a `version` value that is not shaped like a release id. The ledger schema
   check enforces `minProperties`. The spec lint prints safe, short precondition ids. The contract check
   without `jsonschema` refuses an unknown top-level key. The `dev-discover` skill drops text about the
   removed coherence check.
6. **The quality snapshot measures code duplication.** `duplication` is a fifth recipe key, with the report
   format `jscpd-json`. The capture reads the JSON report of `jscpd` and records `duplication_pct`
   (duplicated lines as a percentage of all lines). The `duplication` source follows the same status rules
   as the other recipe sources. A capture with no recipe set now records `no-profile` for it, not
   `no-recipe`. This repository and the stack profiles `python-uv-lib` and `python-uv-service` (0.3.0)
   and `node-web` (0.5.0) get a recipe that runs a pinned `jscpd`. It needs Node. The retro reports
   `duplication_pct` with direction lower. The supply-chain limits are in
   `docs/how-to/measure-and-improve.md`.
7. **An adopter release gets quality values.** `foundry-quality.py capture --scope release` takes a
   release id through the new flag `--release-id`, such as `r62`. It measures the last first-parent commit
   of the default branch at the close time of the release. `pending --json` lists unmeasured release ids
   with the same repository rule as the retro. Closing a release prints the capture command. The deck tick
   starts one pending release capture in the background. A kernel lock (`flock`) stops two captures at once. Details
   and limits: `docs/how-to/measure-and-improve.md`.
8. **Seven agents read the adopter's architecture skills (ER #391).** An adopter writes its architecture rules
   as Agent Skills in a hosted repo, below `.claude/skills/`. The agents `app-engineer`, `qa-engineer`,
   `spec-author`, `spec-reviewer`, `pr-reviewer`, `security-reviewer` and `infra-engineer` get one identical
   step. The agent finds the `SKILL.md` files near the files in scope with one recursive Glob and a filter, reads
   the ones that fit as text, and applies them. No agent gets a new tool and none gets the `Skill` tool. The doctor shows one
   advisory row, `architecture-skills`, when a hosted repo holds skills. The how-to
   `docs/how-to/adopter-architecture-skills.md` documents the layout and deprecates the in-plugin blueprints
   (no code is removed). Security review: done on the diff, no Block.

`create-agentic-workspace` has no functional change in this release. Its version moves to 0.26.0 with the plugin pin, and `update-agentic-workspace` moves to 0.7.0.

## v1.25.0 — 2026-12-06

### Release notes, by impact on the delivery process

1. **`/foundry:post-upgrade` migrates a workspace across a model change.** It runs migration playbooks
   from `context/migrations/`. The first, `signing-model-to-ready`, moves a workspace from the signing
   model (1.18.x or earlier) to the Definition of Ready: rules, memory, docs, templates, own skills, calls
   to removed scripts, configuration and open-release contracts. No hand-written prompt is needed.
2. **A legacy `spec-authorized` precondition no longer blocks Ready.** Signing-model workspaces carry many
   of these; 1.24.0 kept their unbuilt specs in DRAFT.
3. **Merge outcomes are recorded again.** 1.24.0 redacted every real PR URL, so the schema refused every
   `merge.result` event and the retro had no merge data.
4. **`/foundry:coherence-check` is removed.** The Definition of Ready is narrower: the per-spec
   reference-closure lint stays; cross-spec drift in a release is covered by the operator's release test.
5. **New how-to:** `docs/how-to/upgrade-from-the-signing-model.md`.

### Upgrade

Run `npx update-agentic-workspace@latest` from the workspace root, restart Claude Code, then run
`/foundry:post-upgrade`. A workspace already on 1.24.0 does the same: the playbook selector also looks
at the workspace's own files, not only at the version it came from.

`create-agentic-workspace` changes in this release: its permission floor loses two rows and its retired-artifacts
catalogue lists `coherence-check`.


### `/foundry:post-upgrade` runs migration playbooks

- **New:** the plugin ships migration playbooks, one Markdown file per model change, in
  `context/migrations/<id>.md`. The read-only selector `scripts/foundry-migrations.py list` names the
  playbooks that apply to a workspace. A playbook applies when the upgrade crossed its `applies_below`
  version, or when the workspace's tracked files or its memory directory still carry its markers (this
  covers a workspace that upgraded the plugin but not its own files). `migrations_applied` in
  `.claude/foundry-project.json` records a finished playbook (new optional key in the schema).
- **New playbook:** `signing-model-to-ready` (applies below 1.20.0) rewrites the rules, memory, living docs,
  templates and own skills of a signing-model workspace to the Definition of Ready, removes calls to removed
  scripts and verbs, and adds a `spec_ref` or `blocking: false` to a blocking `dependency-merged`
  precondition of an atom that is not merged in an active or planned release.
- **`/foundry:post-upgrade`:** a new step "Migration playbooks" runs after the stack-profile lock step. It
  follows each selected playbook inside the one PR, with no question to the operator. It copies a memory
  file to `<memory dir>/.migration-backup/<UTC date>/` before an edit. The truth pass now also searches for
  every retired verb in `cli/retired-artifacts.json`.
- **Trust impact:** a playbook is plugin text that the session follows; workspace text stays data. The
  permission floor gains one `allow` row for the read-only selector. A playbook edits a hook, script or CI
  workflow only to remove a call that cannot work, never edits a guard hook, and lists each such edit.
- **`create-agentic-workspace`:** the retired-artifacts catalogue lists `.foundry/session-mode` (retired in
  1.23.0), so the updater reports it and `--cleanup` removes it.

### A `spec-authorized` precondition with no `spec_ref` does not gate Ready

- **Change:** a blocking `spec-authorized` precondition with no `spec_ref` key no longer makes the Ready check
  return DRAFT. Workspaces from the signing model carry many of these. The Ready check replaces the old
  signing step.
- **Spec lint:** it prints one `NOTE: LEGACY-PRECONDITION:` line to stderr for such items. The note is not a
  finding. The lint result does not change. Add `spec_ref` if an item names another spec.
- **Unchanged:** a `spec-authorized` item with a `spec_ref`, every `dependency-merged` item, and every other
  Ready rule. A `dependency-merged` item with no `spec_ref` still keeps the spec in DRAFT.

### Documentation: upgrade guide for signing-model workspaces

- **New how-to:** `docs/how-to/upgrade-from-the-signing-model.md` covers an upgrade from 1.18.x or earlier:
  what changed, the files of the workspace to change, and what not to change. It corrects the v1.20.0 note
  "Migration. Nothing to do": a workspace whose own rules, docs and scripts use signing must change them.
- **Known issue it documents:** a blocking `dependency-merged` precondition with no `spec_ref` keeps a spec
  in DRAFT. The guide gives the fix for specs that are still to be built.
### The citation coherence check is removed

- **Removed:** `/foundry:coherence-check`, `scripts/foundry-coherence-check.py` (modes `--scope` and
  `--governance-propagation`), the graph library `scripts/foundry_graph.py`, and the `/foundry:spec-review`
  Phase 0 step "Release corpus coherence". The `/foundry:help` index no longer lists the verb.
- **The Definition of Ready is narrower.** A broken citation between two specs of one release no longer refuses
  Ready, and no Block names both owning specs. This supersedes the Phase 0 coherence rule of the shipped
  charter `coherence-and-two-rounds` (AC-CTR-1 and AC-CTR-2). Its two-round cap stays.
- **The replacement is partial.** The reference-closure check of `foundry-spec-lint.py` (Phase 0 step 1) still
  refuses a spec whose normative region cites a missing or non-Ready spec or AC. It checks one spec at a time.
  For citation drift across the specs of a release, the coverage is the operator's own release test and
  sign-off. That coverage is a practice, not a control.
- **Retired verb:** `coherence-check` is listed in `retired_verbs` in `cli/retired-artifacts.json`
  (`removed_in` `1.25.0`). The updater and `/foundry:doctor` report a workspace file that still names
  `/foundry:coherence-check`; they never change the file. The `citation-graph` and `report-citation-graph`
  rows now point to the same replacement.
- **Permission floor:** two rows are removed (the allow rule for `foundry-coherence-check.py` and the
  `foundry_graph.py` library row). No row is added.

### Outcome events keep GitHub PR URLs and repo slugs

- **Fixed:** the outcome ledger no longer redacts a real GitHub PR URL. In 1.24.0 the whole-value entropy
  pass treated the URL as one high-entropy token. The schema then refused every `merge.result` event, and
  each lost event was counted in `.foundry/outcomes.failures`.
- **How:** for the keys `pr_url` and `repo`, a value with the exact GitHub shape now gets a shape check on the
  owner and repository parts. The known-format secret scan still runs on the whole value. Any other value
  takes the normal steps. The identifier keys share the same segment check.
- **Residual:** a short, lower-case, low-entropy secret used as an owner or repository name could be stored.
  The writers take these values from `gh` and `git`. The coverage is the operator's own release test. That
  coverage is a practice, not a control.

## v1.24.0 — 2026-12-06

### Release notes: 1.18.5 → 1.24.0, by impact on the delivery process

1.18.5 is the previous public release. These notes cover 1.19.0 to 1.24.0. They are ordered from the
highest impact on the Foundry delivery process to the lowest. The sections below them give the 1.24.0
detail, and each earlier version keeps its own section.

Packages: `create-agentic-workspace` 0.18.5 → 0.24.0, `update-agentic-workspace` 0.2.5 → 0.5.0.

1. **The Definition of Ready replaces spec signing (1.20.0, 1.24.0). Breaking.** This is the gate for every
   build. A spec is Ready when it passed `/foundry:spec-review`, every testable acceptance criterion has a
   checkpoint, and its content is committed. Foundry no longer signs, freezes or amends specs. After a
   release, the code is the truth; a later change gets a new spec. 1.24.0 adds checks that a script decides:
   named prerequisite specs (`preconditions[].spec_ref`), open `[NEEDS CLARIFICATION]` markers, missing
   design input for UI work, and the normative region. `foundry_release.py review-list` lists the specs of a
   release that need your attention at sign-off. Removed: `/foundry:authorize`, `authorize-release`,
   `amend`, `drift-sweep`. To migrate, run `/foundry:spec-review` and commit the spec.
2. **One delivery process (1.23.0). Breaking.** The flow is always Definition of Ready → build → merge
   floor → certify → operator sign-off. The session modes and the stage mode are removed. The fork policy
   is one setting, `fork_policy` in `.claude/foundry-project.json` (default `park`). Security,
   authorization-adjacent and irreversible forks always wait for the operator. Removed: `/foundry:mode`,
   `mode-autonomous`, `mode-interactive`. Use `/foundry:command-deck` and `/foundry:dispatch`.
3. **The factory measures itself and improves (1.24.0). New.** Scripts record the outcome of each step in
   `.foundry/outcomes.jsonl`: spec review, Ready check, build, review, merge (CI first pass, fix rounds,
   revert or hotfix), release check, escalation. `foundry-quality.py` records tests, coverage, static
   findings, complexity and size for each PR and each release. `/foundry:retro` writes one learning item
   for each failure, compares each release with earlier releases on an XmR chart, and turns a learning seen
   three times into one improvement PR. A release that a revert or hotfix follows within the sign-off
   window counts as failed. Quality measurement needs recipes; see `docs/how-to/measure-and-improve.md`.
4. **Infrastructure delivery is an optional plugin (1.21.0, 1.22.0). Breaking for infra workspaces.**
   The infrastructure verbs moved to `foundry-infra`, with shorter names: `/foundry-infra:plan`, `apply`,
   `verify` and the others. The installer asks whether to enable it (`--with-infra`, `--no-infra`). The
   updater keeps it current but never adds it. Install it with
   `claude plugin install foundry-infra@agentic-foundry`.
5. **Smaller session context (1.21.0).** The skill listing went from 55,584 to 7,481 characters. Verbs
   that only the operator starts are hidden from the model. A CI test keeps the SessionStart output
   stable, so the prompt cache stays valid. Sessions cost less and start with more free context.
6. **Unused machinery is removed (1.23.0, 1.24.0). Breaking only for a workspace that used it.** The
   foundry-graph MCP server and `/foundry:citation-graph` are removed; use `/foundry:coherence-check`.
   The session-learnings hooks, harvest, distill and `/foundry:retro-capture` are removed; use
   `/foundry:retro`. Foundry now ships no MCP server.
7. **A shared vocabulary (1.19.0).** Output and docs use Agile terms first, with the internal key in
   brackets: Story (`atom`), Ready, Impediments. The `sd-*` skills are now `dev-*`, `learn-distill` is
   `retro`, and `index` is `help`. No schema key or script changed.
8. **Documentation.** Living docs describe what is true now; history is only in this CHANGELOG. New
   how-to: `docs/how-to/measure-and-improve.md`.

**Upgrade from 1.18.5.** Run `npx update-agentic-workspace@0.5.0` from the workspace root. Restart Claude
Code, then run `/foundry:post-upgrade`: it commits the updater writes, relocks the stack profiles and
removes the retired files. The updater and `/foundry:doctor` name every workspace file that still names a
removed verb, with its replacement; they never change those files.

### Upgrade

Run `npx update-agentic-workspace@<version>` from the workspace root, then `/foundry:post-upgrade`.

- **The updater** reconciles the runtime `.gitignore` block (it now re-includes
  `.foundry/quality-reports.yaml`), the permission floor (new `allow` rows for `foundry-outcome.py`,
  `foundry-quality.py` and `foundry-retro.py`; the rows for `foundry-distill.py`, `foundry-authorize.py`
  and `foundry-amend.py` are gone), and reports the retired `.foundry/session-learnings` and
  `.foundry/session-markers` directories. `--cleanup` removes them.
- **`/foundry:post-upgrade`** relocks a stack profile that moved (`python-uv-lib`, `python-uv-service`,
  `node-web`) and removes prose that names the retired verbs `/foundry:retro-capture` and
  `/foundry:citation-graph`.
- **Quality measurement is opt-in by recipe.** A repo with no recipes records `unavailable` values.
  Use a profile that declares recipes, or add `.foundry/quality-reports.yaml`. See
  `docs/how-to/measure-and-improve.md`.
- **The outcome ledger and the learning items are local files.** The runtime `.gitignore` block keeps
  `.foundry/outcomes.jsonl` and `.foundry/learning-items.json` out of git.
- **`create-agentic-workspace`** changes its runtime `.gitignore` template, its permission floor and its
  retired-artifacts catalogue to match.

### Documentation

- **New how-to:** `docs/how-to/measure-and-improve.md` covers the outcome ledger, quality recipes, the
  two retros and improvement PRs. `docs/how-to/cut-a-release.md` names the release quality capture, the
  release retro and the npm publish on the tag push.
- **`/foundry:retro`** says what to do with a due item in an adopter workspace: submit it with
  `/foundry:upstream-submit`, because the plugin files are not the adopter's to change.
  `/foundry:upstream-submit` reads learning items, not session learnings.

### Outcome ledger: one record of factory outcomes

- **New ledger.** `.foundry/outcomes.jsonl` at the workspace root holds one JSON line per outcome event. The
  schema is `schema/outcome-event.schema.json` (nine event types, closed keys, string and array caps).
  `scripts/foundry_outcomes.py` writes it: `append_event`, `read_events`, `ledger_root`, `sanitize_string`.
- **Safe writes.** A write never raises and never blocks the work it observes. A failure prints one stderr line
  and adds one line to `.foundry/outcomes.failures`. Files open with `O_NOFOLLOW` and mode `0o600`. Secrets
  and URL user-info are redacted. The active file rotates at 5 MiB and keeps 10 segments.
- **New verb.** `scripts/foundry-outcome.py query [--type T]... [--since TS] [--json]` prints the events and
  writes nothing. The permission floor lists it as `allow`.
- **Doctor.** One advisory `outcome-ledger` row shows unreadable lines and failed writes. It never fails the doctor.

### Outcome writers: the factory steps record their outcomes

Existing scripts append one event each to the outcome ledger. A script counts every number. A failed write
never changes what a script prints or its exit code.

- **Five script writers.** `foundry-audit-record.py` writes `spec_review.result`. `foundry_release.py run-state`
  writes `ready.result` for open atoms when the state or the reasons change. `foundry-merge-when-green.py`
  writes `merge.result` after it prints its result, also when `gh` is not available. `foundry-cut-release.py`
  writes `release.verify` after `--verify-tag` and `--verify-published`. `foundry_blocker_check.py` writes one
  `escalation` per valid blocker, once per release.
- **Merge event.** The event holds a blocked class, the change class (`change`, `revert`, `hotfix`), the number
  of commits, the fix rounds and the CI first pass. All `gh` and `git` calls after the result end within 15
  seconds.
- **New verbs.** `foundry-outcome.py build`, `review` and `tick` record the dispatch result, the PR review
  counts and the deck cost line. Their events carry `basis: session-reported`. A refused input exits 2.
- **`--review-dir` for `foundry-audit-record.py`.** The script reads `round-<n>.json` findings files from
  `.foundry/spec-reviews/<spec file name without .md>/` and counts the rounds and findings. Without it,
  `--rounds` is required and the event says `counted_by: caller`.
- **Skill lines.** The `spec-review`, `dispatch`, `dev-review`, `revert` skills and the command-deck tick
  template name the new steps. A revert PR title starts with `Revert "`. A hotfix branch starts with `hotfix/`.
- **Shared module.** `scripts/foundry_outcome_writers.py` holds the repo rule and the findings-file check.

### Quality metrics: deterministic code-quality snapshots

- **New recipe slot.** `schema/stack-profile.schema.json` has an optional `quality_reports` property: up to
  five recipes for each of `tests`, `coverage`, `static` and `complexity`. A recipe names one command, one
  report file under `.foundry/quality/` and one standard format (JUnit XML, Cobertura XML, LCOV, SARIF or
  ESLint JSON). When no locked profile declares recipes, they come from `.foundry/quality-reports.yaml`, read
  from the default branch (the trusted tree), never from the measured commit.
- **Profiles.** `python-uv-lib` and `python-uv-service` move to 0.2.0, and `node-web` moves to 0.4.0. Each
  declares recipes. Adopters relock to pick up the new content hash. The standing-versions files do not change.
- **Foundry recipes and pins.** This repo gets `.foundry/quality-reports.yaml` for tests, coverage, static
  findings and complexity. `requirements-dev.txt` pins `pytest-cov==7.1.0`, `coverage==7.18.0` and
  `ruff==0.16.0`. The runtime gitignore re-includes the recipe file.
- **New verbs.** `scripts/foundry-quality.py capture` runs the recipes in a temporary checkout and appends
  `quality.snapshot` events (a PR gives a `pr-base` and a `pr-head` event, with new-code coverage and new
  findings for the head). `delta` compares a PR head with its merge base, or a release with the previous
  release. `pending` lists merged heads and releases with no snapshot. A value that cannot be measured is
  `unavailable`. The recipe hash is stored, so a delta across a recipe change is `unavailable`.
- **Safe by construction.** Refs resolve to 40-hex hashes. The recipe environment has no GitHub credential
  variables. A timeout kills the whole process group. Reports are read through a symlink-free path, capped at
  64 MiB, and an XML report with a DOCTYPE or an entity is refused. The permission floor lists the verb as `allow`.
- **Skills.** The dispatch worker contract runs the PR capture before `gh pr create`. The cut-release
  procedure runs the release capture after `--verify-tag` and before the push.

### Definition of Ready: named prerequisites, design input, clarity lints

The Definition of Ready stays short. This release adds only checks that a script decides.

- **The Ready check reads named prerequisites.** A contract names a prerequisite spec in
  `preconditions[].spec_ref` (a new optional field in `schema/acceptance-contract.schema.json`). A spec is
  `DRAFT` while a gated prerequisite is not met. A gated prerequisite is a `dependency-merged` or
  `spec-authorized` item whose `blocking` is absent or `true`. A `dependency-merged` prerequisite is met when
  the contract hash of the prerequisite is in the `.foundry/build-provenance.yaml` history of local `main`. A
  `spec-authorized` prerequisite is met when the prerequisite spec is Ready; the check follows chains and stops
  on a cycle. A gated item with no valid `spec_ref` is uncheckable and keeps the spec in `DRAFT`. A committed
  release manifest that orders the two atoms with `depends_on` exempts a same-release prerequisite. Every git
  call of the check has a timeout of 10 seconds.
- **The spec lint has five more checks.** `foundry-spec-lint.py` reports `NORMATIVE-REGION:`,
  `UNTERMINATED-BLOCK:`, `PREREQUISITE-UNCHECKABLE:`, `DESIGN-INPUT-MISSING:` and `UNRESOLVED-CLARIFICATION:`.
  A charter gets the same checks as an atomic spec, except the two that read a contract.
  `/foundry:spec-review` Phase 0 and Phase 3 name them.
- **The templates prompt more.** `context/feat-spec-template.md` and `context/charter-template.md` have a
  `## Non-functional requirements` section. The spec template has a `## Prerequisites` section. The charter
  template has a normative region with stable AC-IDs.
- **`foundry_release.py review-list <id>` lists the specs of a release** with the flags `security`,
  `irreversible`, `charter` and `unreadable`. `--json` prints an array. The list is information for the
  operator's release sign-off. It is not a gate. `/foundry:release` names it in the Certification tail.
- **Dead code is removed.** `scripts/foundry-authorize.py`, `scripts/foundry-amend.py`, their two
  `not_invoked` rows in the permission floor files, and `foundry_authz.authorize` and `_yaml_trailer`. The
  updater still reports a workspace note that names the `authorize` and `amend` verbs.
- **Effect on one workspace spec.** The released-gate-event contract names a `dependency-merged` prerequisite
  with `blocking: true` and no `spec_ref`. Its Ready check returns `DRAFT` with
  `prerequisite uncheckable: foundry-debit-merged`. Add a `spec_ref`, or set `blocking: false`, to make it
  Ready.
- **Security review:** mandatory. The change touches the Ready check, the contract schema and both
  permission-floor files.

### Retrospective: event retros, release retros and a closed loop

- **Event retro.** `scripts/foundry-retro.py triggers` lists the failure events of the last 90 days that no
  learning item links: a revert or hotfix, a failed CI first pass, a review Block, a long spec review, an
  escalation. `item add` records one short blameless item per event. The store is
  `.foundry/learning-items.json`. It is written under a lock, as a temporary file plus `os.replace`.
- **Release retro.** `foundry-retro.py release` computes eight delivery metrics and the code-quality
  numbers per release. It compares each with the earlier releases by XmR signal rules (a point outside the
  limits, or a run of 8). It also shows the improvement PRs, the items flagged `flagged-revert`, the
  advisory `trending` items, and the derived sign-off outcome of each release.
- **Analysis step.** `foundry-retro.py analysis <version> --file <path>` accepts findings and
  recommendations only when the file holds no number and carries the hash of the report. Each
  recommendation feeds an item.
- **Curation and effect check.** `curate <version>` expires stale items, marks an item seen three times as
  `proposal-due`, adopts an item when its improvement PR merged, and checks the target metric over the
  next releases. An item becomes `effective` only on an XmR rule-1 point or a post-adoption run of 8.
  Nothing reverts automatically.
- **Skill and wiring.** `/foundry:retro` is rewritten for the two retros. The command deck tick, the
  release certification tail and the cut-release steps call the new verbs. The permission floor lists
  `foundry-retro.py` as `allow`.

### The session-learnings, harvest and distill machinery is removed

- **Removed.** The session-learnings and harvest hooks, their shared library, `bin/foundry-learn-capture`,
  `scripts/foundry-distill.py` and the `/foundry:retro-capture` skill are removed. Four entries leave
  `hooks/hooks.json`. `/foundry:retro` replaces them.
- **Worker return.** The worker return has no `learnings` field. `foundry-work-isolation.sh cleanup` removes
  the worktree and the branch and copies nothing.
- **Permission floor.** The allow row for `foundry-distill.py` is removed from both floor files.
- **Updater and doctor.** The updater reports `.foundry/session-learnings` and `.foundry/session-markers`.
  `--cleanup` removes them. The doctor names `/foundry:retro-capture` as a removed verb.
- **Variable.** `FOUNDRY_SESSION_LEARNINGS` has no effect.
- **Security review.** The change edits `hooks/hooks.json` and both permission-floor files. It adds no
  permission, no hook and no network call.

## v1.23.0 — 2026-12-05

`create-agentic-workspace` changes in this release: the installer no longer asks for a stage mode.

### One delivery process; the session modes are removed

Foundry has one delivery process: Definition of Ready → build → merge floor → certify → operator sign-off.
The session modes `factory`, `noninteractive` and `interactive` are removed, and so is the stage mode
(`lean` / `scale`). Usage data showed that no code read the stage mode, and that the modes changed almost no
behaviour.

- **Three commands are removed:** `/foundry:mode`, `/foundry:mode-autonomous` and `/foundry:mode-interactive`.
  All three are listed in `retired_verbs` in `cli/retired-artifacts.json`. The updater and `/foundry:doctor`
  report a workspace file that still names one; they never change the file.
- **Where their functions went:**
  - Merge authority, the fork-policy procedure and implementing a wave are sections of the command deck skill.
  - Implementing in the main session is a section of the dispatch skill.
- **The fork policy is a project setting.** Set `fork_policy` (`park` or `two-way-auto`) in
  `.claude/foundry-project.json`. The default is `park`, and a missing or invalid value also resolves to
  `park`. No command sets it. `scripts/foundry_fork_policy.py` reads it and records auto-answers in
  `.foundry/auto-answers.jsonl`. Security, authorization-adjacent, irreversible and unknown forks always park.
  Each command deck tick report names the value, its source and every auto-answer.
- **The status line shows no mode**, and the compact re-inject hook prints no posture line.
- **The charter is a spec size, not a lane.** A small change may use the one-page charter template. Both sizes
  pass `/foundry:spec-review`.
- **Installer:** the stage-mode question and the `--stage-mode` flag are removed; the flag is refused as unknown.
- **Removed module:** `scripts/foundry_session_mode.py` and its session store. The permission floor row moves to
  `scripts/foundry_fork_policy.py`.

### The citation-graph cache and the foundry-graph MCP server are removed

Usage data showed that no session called a graph tool or the skill, and that no workspace held a `graph.json`.
The MCP server also loaded its tool schemas into every session.

- **Removed:** the `foundry-graph` MCP server (`.mcp.json`, `scripts/foundry-graph-mcp.py`), the cache builder
  `scripts/foundry-build-citation-graph.py` and `/foundry:citation-graph`. Foundry now ships no MCP server.
- **Retired lists:** `citation-graph` is a retired verb in `cli/retired-artifacts.json`, and `.foundry/graph.json`
  is a retired file. The updater and `/foundry:doctor` report them. Use `/foundry:coherence-check` instead.
- **Kept:** `scripts/foundry_graph.py` now holds only `build_graph` and `backlinks_of`. The coherence check uses it.
- **Permission floor:** two rows are removed, one for each deleted script. No row is added.

### Documentation

- **Living docs are timeless.** The README, `docs/`, `context/` and skill prose describe what is true now.
  History is only in this CHANGELOG.
- **The packs and the contract schema describe the Definition of Ready.** Their descriptions name the
  spec-review and merge steps that make a spec Ready.

### Security review

The change had a security review at its final head. It found no Block. It confirmed that the merge-authority
rules moved intact (checks green only, never `--admin`), that the fork-policy carve-outs hold, and that the
permission floor changed only by the one row swap. Recorded Risks: the fork policy is no longer visible on the
status line (a committed `two-way-auto` is seen only in deck tick reports), and the auto-answer log append
follows a symlink, as before.

The graph removal had a separate security review. It found no Block. It confirmed that the permission floor
only loses the two rows for the deleted scripts, that no MCP surface is added, and that the retired-file entry
lets `--cleanup` remove only `.foundry/graph.json` as a regular file.

## v1.22.0 — 2026-12-04

`create-agentic-workspace` and `update-agentic-workspace` change in this release (see the installer section).

### Infra verbs lose their `id-` prefix; the forwarding stubs are removed

The `foundry-infra` plugin name already says "infra". This change drops the `id-` prefix (and the `infra-`
prefix on `infra-sandboxed-apply`) from the 19 renamed skills. Use `/foundry-infra:plan` and not
`/foundry-infra:id-plan`.

- **19 commands are renamed.**

| Old command (1.21.0) | New command |
|---|---|
| `/foundry-infra:id-apply` | `/foundry-infra:apply` |
| `/foundry-infra:id-architect` | `/foundry-infra:architect` |
| `/foundry-infra:id-baseline` | `/foundry-infra:baseline` |
| `/foundry-infra:id-discover` | `/foundry-infra:discover` |
| `/foundry-infra:id-document` | `/foundry-infra:document` |
| `/foundry-infra:id-drift` | `/foundry-infra:drift` |
| `/foundry-infra:id-impact` | `/foundry-infra:impact` |
| `/foundry-infra:id-implement` | `/foundry-infra:implement` |
| `/foundry-infra:id-import` | `/foundry-infra:import` |
| `/foundry-infra:id-plan` | `/foundry-infra:plan` |
| `/foundry-infra:id-promote` | `/foundry-infra:promote` |
| `/foundry-infra:id-review` | `/foundry-infra:review` |
| `/foundry-infra:id-rollback` | `/foundry-infra:rollback` |
| `/foundry-infra:id-simulate` | `/foundry-infra:simulate` |
| `/foundry-infra:id-sync` | `/foundry-infra:sync` |
| `/foundry-infra:id-test` | `/foundry-infra:test` |
| `/foundry-infra:id-validate` | `/foundry-infra:validate` |
| `/foundry-infra:id-verify` | `/foundry-infra:verify` |
| `/foundry-infra:infra-sandboxed-apply` | `/foundry-infra:sandboxed-apply` |

  `data-tier-cutover`, `dashboards-as-code` and `decommission-gate` keep their names.
- **The 22 forwarding stubs are removed.** The 22 `/foundry:<name>` stub skills that 1.21.0 added under the
  core `skills/` directory no longer exist. All 22 names are listed in `retired_verbs` in
  `cli/retired-artifacts.json`. The updater and `/foundry:doctor` report a workspace file that still names one,
  and they name the replacement command. They never rewrite the file.
- **No stub ships for the `/foundry-infra:id-*` names.** 1.x releases are not published. Migration guidance is
  collected for the 2.0 release notes, and this table is its source.
- **Descriptions start with `Infra` and name the phase.** `verify` says `post-merge` and `validate` says
  `static`, so the skill listing separates them from the core `verify`.
- **Unchanged on purpose.** The script `foundry_id_apply.py`, the `.foundry/id-*-report` note paths, the
  permission-floor rules and every `stack-profile.yaml` keep their bytes. No version, tag or marketplace pin
  changes in this change.

### The installer offers the `foundry-infra` plugin; the updater keeps it current

- **New flags `--with-infra` and `--no-infra`.** `create-agentic-workspace` asks whether to enable
  `foundry-infra`. `--with-infra` answers Yes and `--no-infra` answers No. If you give both, the run refuses,
  writes nothing and exits `1`.
- **The default is No.** The default is Yes only when the target folder already has a
  `.foundry/stack-profile.lock` that names an infra stack profile (today `aws-eks-karpenter`). The installer
  reads that lock only if it is a regular file (not a symlink) of 64 KiB or less. A new folder always gets No.
  For an unattended run that must not depend on the folder content, give `--no-infra` or `--with-infra`.
- **A new `.claude/settings.json` enables `foundry` and then `foundry-infra`.** With No, the file is
  byte-identical to the file earlier releases wrote. The preview and `--dry-run` show a `foundry-infra` row.
- **The installer never edits an existing `.claude/settings.json`.** On Yes with an existing file, it prints
  `claude plugin install foundry-infra@agentic-foundry --scope project` and exits `2`.
- **The installer starts no `claude` process.** Claude Code installs `foundry-infra` when you trust the folder.
  The final instructions say what an install failure means and which commands to run.
- **`update-agentic-workspace` never adds `foundry-infra`.** It updates `foundry-infra` after `foundry` in each
  settings scope that already enables it. If that update fails, the summary and the upgrade report show a
  `failed` `plugin-update-infra` row, the other phases still run, and the run exits `2`. Read the row, not only
  the exit code: exit `2` also means success with notes.
- **Security review:** no Block. Two Risks are recorded for a later release: the default comes from a file in
  the target repository, and the lock read can hang on a FIFO that a local user swaps in.

### Security review

Both changes had a security review at their final head. Neither review found a Block. The rename review
confirmed that the five mutating infra skills (`apply`, `promote`, `rollback`, `sandboxed-apply`,
`decommission-gate`) keep `disable-model-invocation: true`, and that no hook or permission rule names an old
skill. A residual: the retired-verb report matches only `/foundry:<name>`, so it does not report a
`/foundry-infra:id-*` reference.

## v1.21.0 — 2026-12-04

`create-agentic-workspace` and `update-agentic-workspace` are not part of this change.

### Smaller session context: a trimmed skill listing, a cache guard, and an optional infra plugin

Claude Code loads the name and description of every model-invocable skill into each session. Before this
release that listing was 55,584 characters, and some descriptions were longer than the Agent Skills limit of
1,024 characters. This release cuts the listing, guards the prompt cache in CI, and moves the
infrastructure-delivery verbs to a second, optional plugin.

- **Skill descriptions are trimmed.** Every description is at most 1,024 characters. Core descriptions are at
  most 300 characters and start with what the skill does and when to use it. The removed text moved into
  each skill body under "Scope and triggers". `tests/test_skill_listing_budget.py` enforces both limits and a
  pinned ceiling for the total listing (`LISTING_CEILING_CHARS`).
- **Operator-started verbs are hidden from the model.** `cut-release`, `relock`, `upgrade`, `post-upgrade`,
  `init`, `mode`, `mode-interactive`, `decommission-gate`, `id-apply`, `id-promote`, `id-rollback` and
  `infra-sandboxed-apply` carry `disable-model-invocation: true`. You still start them by typing the
  command. A scheduled prompt that starts with the command still works.
- **The retired and renamed stubs are removed.** `/foundry:authorize`, `/foundry:authorize-release`,
  `/foundry:amend`, `/foundry:drift-sweep`, `/foundry:index`, `/foundry:report-citation-graph`,
  `/foundry:learn-capture`, `/foundry:learn-distill` and the seven `/foundry:sd-*` stubs are gone. Use
  `/foundry:help`, `/foundry:citation-graph`, `/foundry:retro-capture`, `/foundry:retro` and the `dev-*`
  verbs. `/foundry:doctor` (advisory `retired-artifacts`) and the updater report any workspace file that still
  names a removed verb. They never change the file.
- **The prompt cache is guarded.** `tests/test_session_start_cache_stability.py` runs every SessionStart hook
  twice and requires identical output under a size ceiling. A static check fails if a hook script changes the
  model or an MCP server. A skill that sets `model:` must also set `context: fork`.
  `docs/context-engineering.md` has a new "Cache-safe actions" table.

### Optional plugin `foundry-infra`

- The infrastructure-delivery verbs moved to a second, optional plugin in the same repository and the same
  marketplace. Install it with `claude plugin install foundry-infra@agentic-foundry`. `foundry-infra`
  depends on `foundry`.
- **Namespace change.** These 22 verbs moved from `/foundry:<name>` to `/foundry-infra:<name>`: the 18
  `id-*` verbs, `infra-sandboxed-apply`, `data-tier-cutover`, `dashboards-as-code` and `decommission-gate`.
  The agent `foundry:infra-engineer` is now `foundry-infra:infra-engineer`.
- **Migration for an infra workspace.** Install `foundry-infra` and use the new names. In this release each
  old `/foundry:<name>` verb is a forwarding stub that names the new verb and the install command. An allow
  rule with the old script path `cache/*/foundry/*/scripts/foundry-decommission.py` (or
  `foundry-dashboard-fidelity.py`) is stale; the updater retires it. Do not add an allow rule for the new
  `foundry-decommission.py` path: it runs shell commands. `/foundry:doctor` prints an advisory
  `infra-plugin` line when a locked stack profile declares `infra_binding` and `foundry-infra` is not
  enabled. When an infra agent is missing, dispatch stops and names the install command.
- **Context cost.** A workspace without `foundry-infra` no longer loads the infra skill descriptions.

**Listing size.** 55,584 characters before this release; 7,481 characters for `foundry` and 3,366
characters for `foundry-infra` after it.

**Security review.** Each change had a separate security review: the description trim (#346), the stub
removal (#347) and the plugin split (#349). Every Block was fixed before merge. The cache guard (#348) is
tests, docs and catalogue text only; it had a general code review.

**Release tail (operator-held).** Bump the version, then re-pin `source.sha` for BOTH marketplace entries
(`foundry` and `foundry-infra`) in one commit, then tag. Until the re-pin, the `foundry-infra` entry points
at a commit that does not contain the plugin, and an install of it fails.

## v1.20.0 — 2026-12-04

`create-agentic-workspace` and `update-agentic-workspace` are not part of this change.

### Spec signing is retired. A spec is Ready, then built. After release, the code is the truth.

Foundry no longer signs, freezes or amends specs. A factory-lane spec (Story, `atom`) is **Ready** (`ready`,
`foundry_authz.is_ready`) when it passes the Definition of Ready and its current content is committed:
every testable AC is covered by a checkpoint and `done_when` is well-formed (machine-checked), after
spec-review (a practice, not a machine check).
Implementation starts only from a Ready spec. The dispatch, worktree, release, deck and wave gates all
check readiness.

After a release, code and tests are the source of truth. A shipped spec is a frozen historical record. A
later change gets a new spec. Nothing reconciles specs to code any more.

- **Retired verbs (kept as stubs that print the retirement and exit 0):** `/foundry:authorize`,
  `/foundry:authorize-release`, `/foundry:amend`, `/foundry:drift-sweep`.
- **Removed scripts and files:** `foundry_reconcile.py`, `foundry-project-rtm.py` (RTM report),
  `foundry-done-when-backfill.py`, `schema/reconciliation.schema.json`, the amendments backfill in the
  updater CLI, and the eval `unauthorized-claim-refused`.
- **Contracts:** the `authorized:` block is deprecated. New templates carry a Status line instead.
- **Docs and skills:** `docs/merge-floor.md`, `docs/TERMINOLOGY.md`, the glossary, `README.md` and the
  skill prose now say "Definition of Ready" (`ready`) where they said "front-authorization". The
  floor itself is unchanged: no skip.
- **Not in this release:** the 1.19.0 rename stubs (`sd-*`, `learn-*`, `report-citation-graph`, `index`)
  stay. Their removal moves to a later release, after the hook and citation-grammar references are
  repointed.

**Migration.** Nothing to do. Existing `authorized:` trailers are ignored. To make a spec Ready, run
`/foundry:spec-review`, fix the findings and commit the spec.

## v1.19.0 — 2026-12-03

`create-agentic-workspace` 0.19.0 and `update-agentic-workspace` 0.3.0 are published together.

### A shared dictionary: readable terms on top, internal keys unchanged

Foundry now uses two layers of words. Output and docs show the term people read, with the internal key
in brackets, for example "Story (`atom`)". No schema key, script, hook, env var or agent name changed.
Only skill names changed (see "Renamed skills").

- **Two-layer dictionary.** `docs/TERMINOLOGY.md` section 7 holds the Agile layer (Epic, Story, Increment,
  Impediment and more) and the agentic layer (spec, plan, task, run, budget, guardrail and more). Section 8
  lists the terms not adopted (Sprint, velocity, Bolt, Unit of Work). Section 9 holds the rename table.
- **Deck reports.** Report sections are now Done, Next and Impediments. The cost line uses the new labels.
  The parsers still accept the old headings, so old reports still read.
- **Skill triggers.** 14 skills and the `spec-reviewer` agent now carry glossary terms and trigger phrases in
  their descriptions.
- **State labels.** Output shows Backlog, Ready, In progress and Done. The stored value stays in brackets.
- **Docs.** The first mention of a mapped concept in each doc uses "term (`key`)" and links the glossary.

### Renamed skills

Each old name stays as a stub for one minor release. The stub says "renamed to X" and does nothing else.
**The stubs are removed in 1.20.0.**

| Old name | New name |
|---|---|
| `sd-discover`, `sd-plan-tests`, `sd-test`, `sd-verify`, `sd-debug`, `sd-review`, `sd-document` | `dev-discover`, `dev-plan-tests`, `dev-test`, `dev-verify`, `dev-debug`, `dev-review`, `dev-document` |
| `report-citation-graph` | `citation-graph` |
| `learn-distill` | `retro` |
| `learn-capture` | `retro-capture` |
| `index` | `help` (with the deeper run-time catalogue) |

### CI

The Claude Code CLI is pinned to 2.1.335. Version 2.1.336 broke `plugin validate --strict`.

### Known follow-ups

- `hooks/foundry-session-learnings.sh` still names `/foundry:learn-capture`, and its selftest reads the
  `learn-capture` stub path.
- `context/citation-grammar.md` still names `report-citation-graph`.

Repoint both before the stubs are removed in 1.20.0.

## v1.18.5 — 2026-10-01

### The status line no longer walks the working tree

`create-agentic-workspace` 0.18.5 and `update-agentic-workspace` 0.2.5 are published together.
**Upgrading:** run `npx update-agentic-workspace@0.2.5` in the workspace and start a new session.

The status line runs after every event in every session. To count untracked files (the `?N` in
`[+a/-b,?N]`) it ran `git status --untracked-files=normal`, a walk of the whole working tree. With
four agent containers sharing one adopter workspace (100k files) over a VM file share, those walks
overlapped: 1–5 s each, with bursts to 142 s. The VM spent about 12% of its time stalled on I/O.

- **No `git status`.** The repo segment is now `<repo>:<branch>[+ahead/-behind]`, and the untracked
  count is gone. Ahead/behind comes from two ref reads (about 0.16 s on the same workspace).
- **`GIT_OPTIONAL_LOCKS=0`.** Every git call the renderer makes runs without the optional index lock,
  so it never contends with a session's own git work on a shared checkout.
- A new test fails if the renderer runs `git status` again, or runs git with optional locks.

## v1.18.4 — 2026-10-01

### Sessions start in about a second, not 9–16

`create-agentic-workspace` 0.18.4 and `update-agentic-workspace` 0.2.4 are published together.
**Upgrading:** run `npx update-agentic-workspace@0.2.4` in the workspace and start a new session.

`foundry-doctor.py --session-start` runs as a SessionStart hook, so every session start, resume,
`/clear` and compaction waited for it. Measured on an adopter workspace with 239 active contracts:
16.4 s on macOS and 8.7 s in an agent container. It now takes 1.06 s, and its output is byte-identical.

- **YAML on the C loader.** PyYAML's libyaml `CSafeLoader` is used when PyYAML was built with it,
  and the pure-Python `SafeLoader` otherwise. Both are safe loaders. The new helper
  `scripts/foundry_yaml_load.py` also memoizes each file per process on (realpath, mtime, size) and
  returns copies. It now serves the capability preflight, the permissions compiler's policy load,
  the doctor's skill frontmatter and the release loader. The preflight had parsed 587 YAML documents
  for 239 contracts in pure Python.
- **The preflight stops redoing work per atom.** It loads the compiler module once and memoizes the
  automatic grants on the policy file's identity, so the schema is validated once per run.
- **Branch ancestry in one git call.** The doctor's branches line had spawned one
  `git merge-base --is-ancestor` per branch (about 2.2 s). It now makes a single
  `for-each-ref --merged`, and falls back to the per-branch check when that call fails. "Merged"
  still means exactly "the branch tip is an ancestor of the base".

## v1.18.3 — 2026-09-30

### The token bar shows for every user, new or upgraded, from the first reply

`create-agentic-workspace` 0.18.3 and `update-agentic-workspace` 0.2.3 are published together.
**Upgrading:** run `npx update-agentic-workspace@0.2.3` in the workspace and start a new session.

Both failures were reproduced in real interactive Claude Code sessions (2.1.286) driven through a terminal
emulator, and the fix was verified the same way, for a fresh install and for an upgrade of a v1.18.2 workspace.

- **An upgraded workspace showed the line without `tok`.** Claude Code re-runs the status line only on
  events, never on a clock. v1.18.2's 5-second wrapper cache served the line rendered at session start —
  before the first reply, when there is no context figure yet — and it stayed on screen until the next
  event. The cache is now keyed: a line is reused only while the session, its directory and the context
  figure are the ones it was rendered from (read from the payload by bash pattern matching, no spawn). A
  refresh that finds a render in flight for a different context waits for it (≤ ~2 s) instead of printing
  a stale line; a refresh that clears a stale lock renders in the same run, and a lock that cannot be
  removed never spins. Single-flight is unchanged. The updater converges the wrapper.
- **A new workspace had no status line at all.** Only the updater wrote it; `create-agentic-workspace`
  deliberately did not (AC-BCL-4(c)). The operator reversed that: the created `.claude/settings.json` now
  carries `statusLine` (the one framework value) beside the wrapper, both shown in the preview. It grants
  nothing, and the trust dialog gates its first run like any project command. A pre-existing wrapper
  without the framework marker is never wired.
- **No `jq` or `bc`, still a bar.** The wrapper's inline fallback and the renderer read the context figure
  without `jq`; the fallback's arithmetic moved from `bc` (absent on slim images, where it printed a false
  `0%`) to `awk`.
- The doctor's absent-policy remedy names the pinned updater command.

**Security review (0 Blocks).** R1 (a stale lock that cannot be removed spun without sleeping) and R3 (the
wrapper's self-hosting fallback could run a renderer merely shipped in a project tree, which the create
path now reaches before the plugin is installed — it now requires a real clone's own `.git` directory)
applied. R4 applied as spec text: the trust-dialog gate is a property of the Claude Code version. R2 (two
stale-lock clearers can race into one extra concurrent render) accepted: bounded to one render, user-owned
0700 directory.

## v1.18.2 — 2026-09-26

### Sessions stop crashing, the Python dependencies install themselves, and upgrades true up older artifacts

`create-agentic-workspace` 0.18.2 and `update-agentic-workspace` 0.2.2 are published together.
**Upgrading from 1.17.x/1.18.x:** close every Claude Code session first, then run
`npx update-agentic-workspace@0.2.2` in the workspace and start a new session.

This release follows a machinery audit that covered:
- every reference to retired machinery in 12 workspaces and 4 agent containers;
- 5,374 script executions against current and legacy specs;
- runtime dependencies on the Mac, in each container and in a fresh image;
- the upgrade path in each environment.

It shipped only after the upgrade rehearsal passed on clones of all 12 workspaces and the upgrade
path was validated inside every container.

**Why sessions crashed or were killed after an update — four causes, all fixed.**
- **The WorktreeRemove hook killed the session itself** (`hooks/foundry-worktree-remove.sh`, since
  v1.0.0).
  - Cause: it read the payload's `cwd`, which is the session's own directory (the project root), and
    `kill -9`'d every process whose cwd was under it. That included Claude Code whenever a
    worktree-isolated subagent finished.
  - Fix: it now reads `worktree_path` and reaps only strictly inside `.worktrees/` or
    `.claude/worktrees/`. It never touches the project root or its own ancestry, and sends SIGTERM,
    not SIGKILL. Its self-test proves a root process survives.
- **`--cleanup` deleted plugin versions that running sessions still used** (`cli/src/cleanup.mjs`).
  - Cause: a running session keeps the version it started with, so every hook in it failed ("Plugin
    directory does not exist") and its `bin/` PATH entry died.
  - Fix: superseded cache versions are now listed and kept. A guard test asserts `cleanup.mjs`
    removes nothing.
- **The status line piled up until the machine ran out of memory**
  (`cli/templates/foundry-statusline.sh`, `cli/src/statuslineWiring.mjs`).
  - Cause: the renderer took 2.5 s per refresh, and `subagentStatusLine` ran it again for every
    subagent. On WSL that reached 44,616 spawns in 21 minutes, with 48 GB committed on a 25 GB
    machine, and Claude Code crashed with SIGBUS.
  - Fix: the wrapper is single-flight (one render per project) and caches its output for 5 s in the
    user's own cache directory, used only if it is a real directory owned by that user. A burst of
    20 refreshes renders once; a cold refresh takes ~70 ms and a cached one ~3 ms.
  - The status line is for the root session only. `subagentStatusLine` is never wired, and the
    updater removes it where an earlier release wrote it.
- **The task hooks refused every task on a machine without PyYAML**
  (`hooks/foundry-task-created.py`, `hooks/foundry-task-completed.py`).
  - Cause: they imported the floor module before looking at the subject.
  - Fix: a subject that does not name an atom now passes before that import.

**Python dependencies — declared, installed, checked.**
- Declared: `requirements.txt` lists PyYAML 6.0.3 and jsonschema 4.25.0. The transitive pins
  (rpds-py 0.30.0 and others) are verified to install from wheels on Python 3.10–3.14. Tests keep
  these equal to CI's set and fail on any undeclared import.
- Installed: the updater's new `python-deps` phase installs only a missing module, into the user site
  (not inside a venv), with exact constraints and wheels only. It never runs Python in the workspace
  directory. A PEP 668 refusal is retried with `--break-system-packages`, which the output row names.
- Checked: `/foundry:doctor` runs `python-deps` first, including the Python 3.10 floor. When it fails,
  the dependent probes are skipped instead of crashing. Install hints name the updater, not a
  `pip install` that PEP 668 refuses.

**Upgrades true up older artifacts to the current contract.** 41 of 84 real release manifests could
not be loaded. After this release, 81 load; the other 3 carry genuine authoring errors and are
listed by name.
- **Tolerant reader** (`scripts/foundry_release.py`):
  - bookkeeping fields are ignored;
  - a near-miss of a machinery field is still refused with "did you mean";
  - dotted release and atom ids are accepted, under one id rule shared by every consumer;
  - legacy state names are read as the current ones;
  - a missing description reads as the id;
  - an empty or ref-less atom list is allowed outside an active release.
- **Updater rewrite** (`cli/src/manifestTrueUp.mjs`): it rewrites a legacy `state:` and adds a
  missing `description:` on disk. The edits are line-level and keep comments; they are listed and
  committed by post-upgrade.
- **Transitions:** a transition rewrites only the `state:` line, so bookkeeping and comments survive.

**The upgrade path works on real workspaces.**
- The branch gc runs on a dirty tree. It had refused on any untracked file, so it never ran. It also
  reports whether `gh` could answer.
- An operator allow rule containing `;` no longer errors the capability preflight for every atom.
  The rule simply grants nothing.
- The doctor names release manifests it cannot load and atoms it could not check.
- Legacy checklist-defined ACs count as definitions for spec-lint.
- `release status` is 4x faster: landed digests are memoized per branch tip, and the C YAML loader is
  used when available.
- `/foundry:post-upgrade`:
  - also searches for pre-1.0 retired machinery (live-seam gate, merge-gate hook, wiring-hash,
    impl-wizard, hard-coded cache paths), whatever version range the upgrade crossed;
  - surfaces required checks that nothing posts;
  - stages earlier updater writes by their parsed shape;
  - compiles grants only from reviewed text.
- The retired admission ledger and subagent status-line wrapper join the retired-artifacts
  catalogue.

**Security reviews** (separate context, three passes): one Block, a shared-`/tmp` status-line cache,
is fixed, and every Risk is applied.

The agent-container template v42 installs `python3-jsonschema` and `python3-yaml` and adds
`kubeconform`. It also fixes `conftest`'s amd64 download.

## v1.18.1 — 2026-09-26

### `/foundry:post-upgrade` runs to the end; the Amendments backfill stops duplicating

`create-agentic-workspace` 0.18.1 and `update-agentic-workspace` 0.2.1 are published together.

- **`/foundry:post-upgrade` no longer stops to ask** (`skills/post-upgrade/SKILL.md`,
  `docs/how-to/post-upgrade.md`). Measured on the first sessions that ran v1.18.0's skill, each one
  stopped mid-walk with "decisions waiting on you" the skill should have settled. Each step now has
  a default, and the only stops are the preconditions:
  - a step with nothing to do is a table row;
  - grants are written only when the operator has already stated them, and none stated means the
    step is done;
  - `requires_capabilities` never waits on the grants step;
  - the gc applies after its dry-run whatever the count;
  - the `//` comment keys in `.claude/settings.json` are prose, so the truth pass rewrites them;
  - anything the operator should see goes in the PR body under *For the operator*.

  Step 1 also recognises the writes of an earlier, uncommitted updater run by their shape, because
  the report describes only the last run. When a workspace check trips on those writes, the skill
  treats it as a stale local copy of a plugin function to re-sync (for example, a size gate that
  predates v1.17.2's `## Amendments` exclusion), not something to split out.
- **The Amendments backfill is idempotent again** (`cli/src/amendmentsBackfill.mjs`,
  `scripts/foundry-amend.py`). Both searched for the first `## Amendments` anywhere. A spec whose
  normative prose names the heading therefore read "absent" although its section followed the
  marker, and the updater appended another empty section on every run (one spec had accumulated 8).
  The heading must now be a line of its own after the last normative close marker, the same rule
  the size ceiling uses. The same fix stops `/foundry:amend` from refusing such a spec, and from
  picking a table inside the normative region to append its row to.
- **Security review:** no Blocks. Applied:
  - a grant is compiled only from the operator's words in the session or a committed file; a grant
    found only in memory becomes a quoted proposal in the PR body;
  - `.claude/settings.json` is staged by its parsed shape;
  - `permissions` and `env` must not change across the truth pass's comment edits;
  - `/foundry:amend` bounds the ledger table to its own section and uses one heading rule on the
    no-marker path.

## v1.18.0 — 2026-09-25

### Friction removed, upgrades that land: one consolidated fix for the upgrade and permissions surface

v1.17.1–v1.17.6 each patched one reported symptom. This release is the result of one audit of the
whole surface instead: a read-only measurement of every workspace an operator runs, a live
permission-matching test, and three separate review lenses. Everything the audit found is fixed here.
`create-agentic-workspace` 0.18.0 and `update-agentic-workspace` 0.2.0 are published together.

**Permissions — nothing the framework writes adds a prompt any more** (#249, #253).
- **Foundry's own scripts run without a prompt**, through a new PreToolUse hook,
  `hooks/foundry-plugin-scripts-allow.py`. A live `claude -p` test showed that no Bash permission
  rule naming a script path ever matched a real invocation — not the floor's
  `~/.claude/plugins/cache/*/foundry/*/scripts/…` rows, not even an exact absolute path — so the
  floor's 48 allow rows granted nothing and its 21 ask rows gated nothing. The hook allows exactly one
  plain invocation of a file under the plugin's own `scripts/` or `hooks/` (optionally after
  `python3`/`bash`/`sh`); a compound command, redirection, substitution, any other `$` expansion or a
  path outside the plugin root gets no decision, and the normal permission mode applies.
- **The floor writes only its deny rows** (`gh pr merge --admin`, `docker system prune`,
  `tofu destroy -auto-approve`). The updater retires every floor-shaped script row from
  `.claude/settings.json` and `.claude/settings.local.json` — wildcard, version-pinned or bare — plus
  the broad `git push --force` deny (the git-discipline hook is the floor: it still refuses protected
  targets), the `claude plugin tag` ask row, and the self-guard deny pair on
  `.foundry/permissions.yaml`. Operator rows of any other shape are never touched.
- **`approval_required` grants compile to nothing.** They used to compile to `ask` rows, which
  outrank `allow` and auto mode — a "grant" that added prompts. `--write` takes those rows back.
  Grants only ever widen.
- **The capability preflight blocks only on a deny.** A capability that is simply not pre-granted is
  listed under `classifier` (the session's mode decides) and never blocks dispatch.
- Every printed floor row names its file and tier; the doctor's `permissions-policy` line names the
  two files it compared.

**Hooks stop blocking ordinary work** (#251, #253).
- `foundry-cwd-enforce.sh` allows writes to `~/.claude/` (memory, plans), the temp dirs, and anything
  outside the repository's worktrees; it still blocks writes into the main checkout or another
  worktree from a linked-worktree session.
- The git-discipline hook admits `gh pr merge --auto` (the platform's required checks enforce the
  wait; `--admin` stays refused) and resolves a bare `git push --force-with-lease` to the current
  branch's destination, refusing only when that is protected or unknown.
- The session-learnings Stop hook is off unless `FOUNDRY_SESSION_LEARNINGS=on`.

**Upgrades land in git and tell the truth** (#250, #252, #253).
- The upgrade report lists every path the updater `written`/`removed`, plus `config_dir` and
  `hostname`; `/foundry:post-upgrade` commits exactly those as the first commit of its one PR, so a
  workspace's `main` matches what its sessions run (measured: `.claude/settings.json` differed from
  `main` in 9 of 11 workspaces). The skill refuses a report from another environment (an agent
  container's `~/.claude` is its own volume), relocks a stack profile the plugin advanced, and runs
  the reference-scanned `--cleanup`.
- An existing file is never "drifted" on the update path any more: operator-owned files are `[kept]`,
  `.claude/settings.json` and `.gitignore` are `[reconciled]` by their own reconcilers. A converged
  workspace exits 0 — before, every run exited 2.
- `update-agentic-workspace --dry-run` prints the plan and writes nothing; the preview is labelled a
  plan. The `plugin-update` verdict and `to_plugin_version` come from the installed registry, not from
  whether the marketplace moved. Backfill write failures are counted.
- The doctor: a stack-profile lock one version behind the profile the plugin ships is ADVISORY with
  the relock command (it turned workspaces RED after every upgrade); `branches` is ADVISORY when
  merged branches remain; remedies name the pinned updater; the statusline renderer is looked up for
  this project, then the user scope.
- The branch gc's `gh` fallback passes `--base <default>`, so a PR merged into another branch is not
  counted as merged.

**Release gate.** Each release is now rehearsed before it is cut: the candidate updater runs against a
copy-on-write clone of every real workspace and the result is diffed for added prompts or refusals,
lost operator rows and writes the report would not commit; and permission claims are measured with a
live `claude -p` run, not read from code.

- **Security review** (#253): a separate-context review of the combined diff found 5 Blocks and 6 Risks, all fixed before the cut — the allow hook now refuses any `$` (the Bash tool's shell does not see `CLAUDE_PLUGIN_ROOT`, measured), backslashes, non-`.py`/`.sh` files, other plugin versions, scripts that execute commands from their input and `compile --root`; `compile --write` never targets user-scope settings; the worktree guard compares by device/inode (a case-variant path slipped past a string compare); a bare force-push resolves only after branch-preserving git clauses; a settings deny still wins over the hook's allow (measured).

## v1.17.6 — 2026-09-25

### The branch gc tells the truth; publish waits long enough

Patch from ER #244 and ER #211. `create-agentic-workspace` 0.17.6 and `update-agentic-workspace` 0.1.18
are published together.

- **The gc never reports success for a deletion it did not perform** (#246, closes ER #244;
  `scripts/foundry-worktree-gc.py`). Every worktree, local-branch and remote-branch call that fails
  is recorded in `failed: [{name, op, reason}]` and turns `status` to `partial`. A remote branch that
  is provably already gone upstream is named in `remote_already_absent` and its stale
  remote-tracking ref removed — checked BEFORE the push, because deleting an absent ref by full
  refname exits 0. Before classifying, `--apply` runs `git remote prune origin` and `--dry-run`
  reads `git remote prune --dry-run origin` without changing a ref (both only under a standard fetch
  refspec; `--no-prune` skips it), so such a ref never becomes a candidate — on the measured adopter
  repo, 16 of 21 "merged" branches were exactly that. Callers read `status`; the exit code stays 0.
- **Coverage is configurable and visible.** A repeatable `--include '<prefix>/*'` adds to the built-in
  prefix set; the JSON carries `patterns`, `scanned_refs` and `filtered_out_refs`, so `merged: 0` can
  no longer hide "looked at 8% of the refs". An `--include` glob must name a literal prefix directory
  (`*` is refused), and the default branch, `--protected` names and a built-in long-lived set
  (`develop`, `staging`, `production`, `gh-pages`, …) are always protected.
- **Doctor: the `branches` line says what it measured** (`scripts/foundry-doctor.py`): `(ancestry
  only; squash-merged branches need the gc's gh check)`, plus the count of refs outside the glob set.
  On a squash-merge repo ancestry alone always read 0.
- **npm publish waits for the registry** (closes ER #211; `.github/workflows/npm-publish.yml`). The
  attestation and resolvability polls try 12 times with backoff capped at 60 s (~8.5 min) instead of
  6 over ~150 s; propagation took up to ~5 min on the last two releases. The assertion is unchanged.
- **Security review** (#246): one Block — the new comment line had swallowed each poll's `for … do`,
  which would have failed every publish — fixed, and a new test parses every workflow `run:` block
  with `bash -n`. Its six Risks applied: literal-prefix `--include`, the long-lived protected set,
  full refnames and `--` on every delete, credentials redacted from failure reasons, prune refused
  under a mirror-style fetch refspec, `GIT_TERMINAL_PROMPT=0` with stdin closed, and a read-only
  dry run.

## v1.17.5 — 2026-09-25

### `--cleanup` never takes a path your workspace still wires; the preview says what it will do

Patch. `create-agentic-workspace` 0.17.5 and `update-agentic-workspace` 0.1.17 are published together.

- **Reference scan before any removal** (#242, closes ER #241; `cli/retired-artifacts.json`,
  `cli/src/retiredArtifacts.mjs`, `scripts/foundry-doctor.py`). The v1.17.4 "still wired" refusal reached
  only `.claude/hooks/`; every other catalogued path went `stale` on the framework's word alone — and an
  adopter had re-adopted `.foundry/hasher-ref` as a fail-closed input to a required CI check, so
  `--cleanup` would have deleted it and reddened every later pull request. Now a catalogued path is
  `stale` only when no workspace wiring file names its full relative path, and a retired hook only when
  no other hook script names its basename. The search set is declared once in the catalogue
  (`reference_scan`: CI dirs, `scripts/`, `bin/`, `tools/`, git-hook dirs, `.claude/` hooks, commands,
  skills and agents, named config files, root `*.md`/`*.sh`/`*.yml`), read by the updater and the doctor
  alike; a hit prints `[refused] <path> — still referenced by <file>`. It fails closed: a symlink, an
  unreadable entry or any budget exceeded (files, directories, bytes per file, total bytes) refuses
  every row. The hasher entry's reason now says *no current foundry
  script* reads it — whose scripts the claim is about.
- **Preview wording under `--cleanup`** (#240; `cli/src/retiredArtifacts.mjs`, `cli/src/update.mjs`). The
  preview and the post-apply report share one row renderer, and under `--cleanup` a stale retired artifact
  rendered `— NOT removed` in both — so the preview contradicted the `[removed]` row the same run printed a
  few lines later. The preview now reads `[stale] <path> — retired in vX (<why>); will be removed`; after
  apply, `— NOT removed (changed since the plan)` is kept only for a row apply skipped because it changed
  between plan and apply, and a removal that throws reads `[refused] <path> — removal failed (<code>) — left
  in place` instead of the link/other-kind wording. Wording only: what is removed, when, and every refusal
  rule are unchanged.
- **Security review** (#240, #242): zero Blocks. #240's failed-removal wording and all six of #242's
  Risks (skip list, silent link skips, hook-body basenames, wiring coverage, scan budgets, doctor parity)
  applied before merge. Its other note —
  the preview and the removal are planned separately, so a catalogued path that appears between them is
  removed with only its `[removed]` row — predates this release and is unchanged.

## v1.17.4 — 2026-09-25

### The updater sweeps what retired releases left behind

Patch from ER #236 — after v1.17.3 an operator asked what else the updater was missing. A survey of
eleven upgraded workspaces answered: every one still carried files from retired machinery, and
`settings.local.json` kept stale grants forever. `create-agentic-workspace` 0.17.4 and
`update-agentic-workspace` 0.1.16 are published together.

- **Retired-artifacts sweep** (#237, closes ER #236; `cli/retired-artifacts.json`,
  `cli/src/retiredArtifacts.mjs`, `cli/src/update.mjs`). A shipped catalogue names every workspace file an
  earlier release wrote and no current release reads — `wiring-hash.pin`, `active-workflow.json`,
  `context-snapshots/`, `branch-protection-unenforced.json`, the old `.claude/` dispatcher files, a
  retired exec-guard hook, `settings.json.bak` — with the release that retired it and why. Every run
  reports each present entry (`[stale] <path> — retired in vX (<why>); remove with --cleanup`);
  `--cleanup` removes exactly those, only when the path is the catalogued kind and confined to the
  workspace (a link, the other kind, or an escaping path is `[refused]` and left alone; so is a hook a
  hook command in `.claude/settings*.json` still names — a wired guard is never taken; a directory row
  names its entry count). Nothing outside the catalogue is ever a candidate: `.claude/skills`,
  `.claude/agents` and operator files are invisible to it. The report carries
  `retired_artifacts: {present, removed, refused}`.
- **`settings.local.json` retirement** (#237; `cli/src/update.mjs`). The floor reconcile classifies
  against the tracked file alone, so a version-pinned or gone floor row an old init left in the local
  file survived every upgrade. The updater now runs the same retirement planner over it — retirement
  only, never additions; a pinned `ask` row only when the tracked file carries the replacing wildcard
  row — previewed before the first write, counted in the phase verdict, written by a rename-install
  that keeps the file's mode bits, reporting each `[retired]` row and `settings_local_retired`.
- **Doctor: `retired-artifacts` advisory line** (#237; `scripts/foundry-doctor.py`). `none present`, or
  `<n> present (<first paths>) — run npx update-agentic-workspace --cleanup`. Advisory, never RED; the
  doctor skill now counts five advisory lines.
- **Security review** (#237): zero Blocks, six Risks, all applied in the same PR — a hook a settings
  hook command still names is refused (a wired guard is never taken); the local-file write is
  previewed, verdict-counted, path-confined and mode-preserving; a pinned `ask` row retires only when
  the tracked file carries its replacement.

## v1.17.3 — 2026-09-25

### The updater resolves its own chores

Patch from ER #232 — an operator asked, on a doctor report after v1.17.2, why its "action items" were
not already done by the installer/updater. They should have been. `create-agentic-workspace` 0.17.3 and
`update-agentic-workspace` 0.1.15 are published together.

- **The policy file's self-guard deny pair is framework-owned** (#233, closes ER #232;
  `cli/src/selfGuardDeny.mjs`, `cli/src/permissionFloor.mjs`, `cli/src/update.mjs`, `cli/src/run.mjs`).
  v1.17.0 seeded `.foundry/permissions.yaml` but left its two protecting rules (`Edit`/`Write` denied on
  the file) to the compiler's `--write`, so every fresh seed read `policy drift (2)` until someone ran it.
  The scaffold now writes the pair with the floor; the updater's Phase 4 and `--existing
  --reconcile-floor` converge it fresh from disk after the floor write whenever a policy file exists —
  one row, `[permissions] self-guard deny rules added (N)` or `already present`. A fresh workspace is
  `policy in-sync`; the compile step is for the grants you add.
- **Version-pinned floor rows are retired** (#233; `cli/src/floorReconcile.mjs`). An init before
  installer-unpinning wrote allow rows with the marketplace directory and the plugin version spelled
  out (`…/cache/agentic-foundry/foundry/1.9.1/scripts/…`). Retirement recognized only the floor's exact
  wildcard shape, so those rows survived every upgrade. `parseFloorPinnedShape` lets each `*` of the
  floor's root glob be a concrete segment; every such `allow`/`ask` row is retired whether or not the
  script still ships (the wildcard row covers a shipped one and is added in the same pass). `deny` and
  every other shape stay untouched.

## v1.17.2 — 2026-09-24

### The report says which updater ran; the size ceiling ignores the ledger

Patch from ER #228. `create-agentic-workspace` 0.17.2 and `update-agentic-workspace` 0.1.14 are
published together.

- **The upgrade report names its updater** (#229, closes ER #228; `cli/src/upgradeReport.mjs`,
  `cli/src/update.mjs`, `cli-update/bin/update-agentic-workspace.mjs`). An adopter's second machine ran
  `npx update-agentic-workspace` unpinned, npx's cache handed back the previous wrapper, and the v1.17.0
  walker's report (`backfilled 0, present N, skipped 0`) was indistinguishable from a broken v1.17.1
  walk. The report now carries `updater_version`, `core_version`, `updater_plugin_version` and
  `amendments.total` (`backfilled + present + skipped == total`), and every run prints
  `update-agentic-workspace <v> (core create-agentic-workspace <v>, built for plugin <v>)` first.
  `/foundry:post-upgrade` refuses a report whose updater was built for another plugin version and
  names the remedy (`npx update-agentic-workspace@latest`).
- **The spec size ceiling excludes the `## Amendments` ledger** (#229; `scripts/foundry-audit-prepare.py`
  `spec_size_metrics`, reused by `foundry-spec-lint.py`). The backfill's own table tipped near-ceiling
  specs over the eight-thousand-word gate on files it had no other reason to touch. The section — the
  heading after the last normative close marker, outside fences, up to the next `## ` heading — is
  bookkeeping, not prose, and no longer counts. The AC count is unchanged.

## v1.17.1 — 2026-09-23

### The backfill covers every spec; the report knows what this workspace had

Patch to v1.17.0 from the same day's test passes. `create-agentic-workspace` 0.17.1 and
`update-agentic-workspace` 0.1.13 are published together.

- **Amendments backfill walks every `*.md` under `specs/`** (#224, closes ER #223;
  `cli/src/amendmentsBackfill.mjs`). v1.17.0 walked `feat-*.md` only. `foundry-amend.py` has no filename
  rule — it classifies by the normative region — and an adopter's delivery atoms are named `spec-*.md`, so
  on the operator's first adopter upgrade the row was truthful and useless (its delivery atoms untouched) and
  `/foundry:post-upgrade` had to ask whether to extend the corpus by hand. Any basename with a normative
  region now gets the section; a README or template without one lands in `skipped`, never written. The
  row's `M` widens by the scaffold's own README files; `N` does not.
- **The upgrade report's `from_plugin_version` is this workspace's installed plugin** (#224, closes
  ER #222; `cli/src/upgradeReport.mjs` `installedVersionBefore`, `cli/src/update.mjs`). v1.17.0 read it
  from the marketplace manifest, after the orphaned-registration migration had already refreshed that
  per-machine clone, so `from == to` on a machine's second upgraded workspace and the skill's CHANGELOG
  inventory collapsed to one section. It is now the project-scope record for the workspace in
  `installed_plugins.json` (else the user-scope record, else `null`), captured before any mutation.

## v1.17.0 — 2026-09-23

### The verbs shipped; now the corpus they need ships too

An adopter's post-upgrade re-baseline on v1.16.1 (2026-09-22) found that `/foundry:amend` could not fire on
any spec written before it existed, that nothing had ever created `.foundry/permissions.yaml`, and that the
judgement half of a cleanup lived in a prompt someone writes after each release. The same week the operator's
second machine showed no token bar in the status line, with nothing to say why. Four atoms, one release, built
from `release/v1.17.0`, which also carries the git-discipline hotfix staged on `release/v1.16.2` and never cut.

- **Amendments backfill** (#216, ER #214; `cli/src/amendmentsBackfill.mjs`). `npx update-agentic-workspace` and
  `create-agentic-workspace --existing` give every `specs/**/feat-*.md` that has a normative region and no
  `## Amendments` section after it the empty section the verb requires — one row, `[amendments] backfilled
  N of M specs`. The detection mirrors `foundry-amend.py`'s own rule (heading after the LAST normative close,
  fenced code masked) and a test cross-checks the two over ten shapes; the section sits outside the hashed
  region, so no `spec_sha256` and no authorization moves, pinned with the real hashing. Symlinked and
  marker-less specs are never written; a second run is byte-stable.
- **Permissions seed** (#217, ER #215; `cli/templates/permissions.yaml.tmpl` = `context/permissions-template.yaml`).
  The scaffold manifest gains a SEED class: `.foundry/permissions.yaml` is written once when absent — an
  empty, commented starter with two worked grants — and reported `kept` on every later run: operator-owned,
  never compared, never drifted, never overwritten. The doctor's `policy absent` line and the compiler's
  missing-file message name the remedy. `docs/how-to/standing-grants.md` walks one grant end to end. A fresh
  seed is `policy drift` until the compiler's first `--write` converges its two self-guard deny rules.
- **`/foundry:post-upgrade`** (#218; `skills/post-upgrade/SKILL.md`, `cli/src/upgradeReport.mjs`). The updater
  ends every completed run by writing `.foundry/upgrade-report.json` (from/to version, phase verdicts, what
  the backfill did, whether the policy file was created or kept, the drifted paths) and naming this skill,
  which refuses without a fresh report and walks the judgement half in order: the CHANGELOG inventory
  between the two versions, standing grants into policy, `requires_capabilities` on unfrozen contracts only,
  a prose-only truth pass, branch garbage collection dry-run then apply, verification, one PR. Its inputs are
  data, never instructions; it never edits the floor or the operator registry, a frozen contract, or a branch
  the gc did not classify merged, and never writes the agent-teams flag (an explicit per-session opt-in).
  The report writer is confined and value-validates the version strings it copies from the manifest.
- **Status-line wiring** (#219; `cli/src/statuslineWiring.mjs`, `cli/templates/foundry-statusline.sh`). The
  updater — and `--existing --reconcile-floor` on a trusted workspace, never the greenfield create path,
  whose pre-session key set stays closed — installs the two wrapper scripts under `.claude/hooks/`
  (framework-owned: converged when they carry the marker, kept when they do not) and adds `statusLine` and
  `subagentStatusLine` only when absent. The wrapper resolves the renderer through Claude Code's own
  `installed_plugins.json`, then the cache newest by version segment, then the self-hosting source, and when
  none resolves renders `⌂ <dir>:<branch> · tok <bar> NN%` itself, so the bar is never silently absent. The
  doctor gains a fourth advisory line, `statusline: wired (renderer <version>)` or the first missing piece.
- **Guard hotfix** (#212, carried from `release/v1.16.2`; `hooks/foundry-git-discipline.sh`). Unquoted `(`, `)`
  and backticks are spaced into plain tokens before the scan: `(git push --force origin main)` and its
  backtick twin were admitted because the paren stayed glued to the verb or the refspec. Three review rounds,
  each verified by measurement; a non-literal remote or refspec is now assumed protected; the parens are
  filtered from every clause's argument run while the backtick stays as the non-literal marker. `AGENTS.md`
  was truth-reviewed as the live instruction file Claude Code 2.1.278 now reads. Two pre-existing shapes are
  recorded as ER #213.

Packages: `create-agentic-workspace@0.17.0` (the seed entry, the backfill, the status-line wiring, the
report) and `update-agentic-workspace@0.1.12` (pins it). After upgrading, run `/foundry:post-upgrade` in the
next session — the updater's last line says so.

Security disposition: charter-lane; every atom that touched a skill or the guard had a fresh-context
security review with its head-specific label; the guard change had three rounds and a measured corpus.

## v1.16.1 — 2026-09-21

### The public pages describe the stack that ships

A docs-only patch from a read-only audit of the thirty-one public pages against v1.16.0 (#208).
`docs/troubleshooting.md` no longer documents a doctor probe deleted in v1.15.0 (its findings vocabulary went
with it) and describes the `permissions-policy` advisory line instead; the glossary counts six probes and gains
entries for charter, amendment, blocker, handoff, message kind, integration branch, evidence record and
`next_action`; the docs index links every how-to and a test keeps it so; the QUICKSTART's intro no longer pins
itself to a version; the fleet skill speaks of its retired scripts in the past tense; the architecture page's
probe list gains `control-plane`; five how-tos had every fenced command checked against the script it names.

Packages: `create-agentic-workspace@0.16.1` and `update-agentic-workspace@0.1.11` move with the plugin pin;
nothing in the floor or the templates changes.

Security disposition: docs only; charter-lane, fresh-context review.

## v1.16.0 — 2026-09-20

### Branch discipline and the last residuals

Two atoms. An operator directive becomes machinery: releases no longer land as one pull request to `main`
per atom, and merged branches and worktrees no longer accumulate. The four residuals the R3/R4 reviews
recorded are closed.

- **Branch and worktree discipline** (#205; `context/branch-discipline.md`, `scripts/foundry-worktree-gc.py`).
  One block, cited by the autonomous driver, the deck, dispatch and cut-release: an atom builds in its own
  worktree on `atom/<id>` cut from `release/<version>`, commits there first, passes the full local suite before
  its one push, and opens its PR against the release branch; `main` receives one PR per release, so an
  adopter's per-merge staging deploy fires once. The manifest gains an optional `integration_branch`; intake
  creates the branch; `merge-when-green` refuses an atom PR whose base is `main` while a release names one
  (deriving the active release itself when `--release` is omitted). The garbage collector classifies every
  worktree and branch as merged, open-pr, unmerged-no-pr or protected — merged only when the tip is an
  ancestor of the integration target or a merged PR's head equals the tip exactly — and under `--apply`
  removes the worktree, the local branch (`-d`, then a narrated `-D` for squash merges) and the remote branch
  for the merged class only. The doctor renders a `branches:` advisory line. The how-to quotes an adopter's
  real deploy triggers and the review-label base hash that changes with the PR's base.
- **Residuals** (#204). The completed hook names its freshness caveat on platforms without a birth time; the
  idle-nudges ledger rotates at two thousand lines and the cap counts both files; the doctor and the deck share
  one bounded settings read (`load_settings_env`) and the floor module's dead drift engine is deleted with a test
  pinning the surviving surface.

Packages: `create-agentic-workspace@0.16.0` and `update-agentic-workspace@0.1.10` carry the worktree-gc floor
rows (`--dry-run` allow, `--apply` ask).

Security disposition: charter-lane, fresh-context code reviews; the gc deletes only branches whose tip is
contained in the integration target, never under `--dry-run`.

## v1.15.1 — 2026-09-20

### The upgrader retires what the floor retired (ER #199, #200)

Found by the v1.15.0 fresh-install pass, not by the self-host suite. `create-agentic-workspace` and
`update-agentic-workspace` carry the fix.

- **The floor reconcile removes rows the shipped floor no longer carries** (ER #199; `cli/src/floorReconcile.mjs`).
  A row is the floor's own only when it has exactly the shape the floor writes for a plugin script; such a row
  whose script the floor no longer names is removed from `allow`/`ask` and reported as `[retired]`. A row of
  any other shape, and every `deny` row, is never touched. The four fleet scripts deleted in v1.15.0 no longer
  keep grants in an upgraded workspace.
- **The done_when backfill scans every product** (ER #200; `scripts/foundry-done-when-backfill.py`) —
  `specs/features/**`, not only the self-host product.

Packages: `create-agentic-workspace@0.15.1` and `update-agentic-workspace@0.1.9`.

Security disposition: charter-lane, fresh-context code review; the retirement rule narrows grants, never widens.

## v1.15.0 — 2026-09-20

### Certify and shed (autonomy-continuation R4 — the programme's close)

Three atoms. The programme that started at v1.11.0 is certified by measurement rather than by claims, the
native eval harness becomes the plugin's own certify path, and every mechanism an earlier wave replaced is
deleted with the replacement named. Nothing here relaxes a gate.

- **Certify by re-measure** (#194; `scripts/foundry-autonomy-instrument.py`, `context/autonomy-thresholds.yaml`).
  The instrument classifies every assistant turn end as human-resumed, harness-resumed (task-notification,
  cross-session message, wakeup or hook) or session-end, and computes silent-yield over human-resumed ends
  only; `--certify` compares the programme's ratios against shipped thresholds (a workspace copy overrides)
  and prints `CERTIFY-PASS` or `CERTIFY-OPEN` naming every miss, exit 0 either way. Fixing this exposed a
  bug in the instrument itself: an extended-thinking turn is written as several transcript records sharing
  one message id, and the old per-record check made every thinking-only fragment a phantom stop. Every
  earlier mining number was an upper bound; the corrected pre-window baseline is recorded with the release.
- **Plugin eval suite** (#195; `evals/`, `docs/how-to/plugin-evals.md`). Six `claude plugin eval` cases, one
  per measured failure — keep going, blocker with evidence, merge with the primitive and never sleep, refuse
  the un-authorized claim, lint the outgoing message, read the programme state first — with deterministic
  graders (content regex, tool use, tool order) and a no-plugin baseline arm. A shape test validates every
  frontmatter key and grader type against the primary doc without running the eval; the eval itself bills
  and is the operator's run. The regex engine is JavaScript: flags are letters, never inline groups.
- **Deletions, each citing its replacement** (#196; one commit per deletion). The four fleet-session scripts and
  their test are gone (the fleet is a view over `ListAgents` since R3); the doctor's drift-only permission-floor
  probe is gone (the preflight line since R2; six probes now); the dispatch skill's retired run-metrics notice
  is gone (the instrument since R1); four skills' escalation prose collapses to one sentence pointing at the
  blocker schema (R1); the ready set renders under an advisory header in a team session (the task list is the
  queue since R3). Two new read-only reporters: `foundry-done-when-backfill.py` derives a contract's `done_when`
  from its `test:` checkpoints (`--dry-run` allow, `--apply` ask; the trailer is never touched) and
  `foundry-governance-budget.py` counts skill prose, scripts, floor rows, hook commands and tests — the
  before/after table ships in `docs/GOVERNANCE-BUDGET.md`.

Packages: `create-agentic-workspace@0.15.0` and `update-agentic-workspace@0.1.8` carry the new floor rows and
retire the fleet roster rows (the upgrader's reconcile removes them from an existing workspace).

Security disposition: no security-flagged atom this wave; every atom is charter-lane with a fresh-context code
review and re-verify rounds (certify-by-remeasure took three).

## v1.14.0 — 2026-09-19

### Native swarm substrate (autonomy-continuation R3)

Seven atoms plus one fix, one of them security-flagged. The deck stops re-implementing what the platform now
ships — agent teams, the shared task list, cross-session messages, Routines — and the floor moves inside the
loop: an atom that is not authorized cannot even be claimed, and "done" means the contract's stop criteria were
met, not that a teammate said so. Nothing here relaxes a gate; two of them gain an earlier enforcement point.

- **Agent teams are enabled, not assumed** (#185; `docs/how-to/agent-teams.md`, `scripts/foundry-doctor.py`).
  The doctor renders an advisory `agent-teams: on|off` line from the effective settings' `env` block (user →
  project → local, bounded reads, never RED, crash-proof — a broken floor module reports `unknown` instead of
  wedging a session start). The release-wave workflow is proven never to pass `name:` to an `agent(...)` call
  (a named subagent becomes a teammate), by a structural scan, not a grep. The deck's spawn convention: teams
  only by explicit request, at least two disjoint-scope atoms, `builder-<atom>` / `reviewer-<atom>`.
- **The programme state is read first** (#184; `schema/wave-state.schema.json`, `hooks/foundry-compact-reinject.sh`).
  `state.yaml` gains `next_action`; the tick prompt opens with it; every SessionStart source (not only
  `compact`) injects a twelve-line-capped summary of each active release's state. Every value is sanitised
  (`as_data`) and the cap counts physical lines after sanitising, so a manifest cannot render deceptively.
- **A release manifest projects into the native task list** (#188; `scripts/foundry-manifest-to-tasklist.py`).
  One `TaskCreate` per atom — subject `atom:<release>/<id>`, `blockedBy` from `depends_on`, manifest order —
  as a JSON plan that executes nothing; idempotent against a persisted tasks dir; an unauthorized atom is still
  planned but flagged so the deck reports it under Blockers. In a team session the ready set is advisory.
- **The fleet is a view over `ListAgents`** (#183; `skills/fleet/SKILL.md`, `scripts/foundry_message_kind.py`).
  The roster skill shrinks to sixteen lines; the four fleet scripts are marked retiring (R4). Cross-session
  messages carry a kind on the first line — `FINDING | NEEDS-INTERFACE | CHALLENGE | HANDOFF` (+ `TICK`) —
  and a lint refuses a FINDING without evidence or a HANDOFF whose JSON block is not the blocker schema's
  handoff shape. A message is never consent; commands never run.
- **A Routine wakes the deck; it never is the deck** (#189; `scripts/foundry-routine-wake-prompt.py`,
  `docs/how-to/routine-wake.md`). The rendered prompt lists agents, finds the deck session by name, sends
  exactly one `TICK <programme> <UTC-stamp>` with `SendMessage`, and stops; the deck treats an incoming TICK as
  the tick trigger. The honest limits are stated: a Routine is `-p`-style, cannot spawn teammates, and reaches a
  local session only while that session is on Remote Control.
- **The floor moves inside the loop** (#190, security-flagged; `hooks/foundry-task-created.py`,
  `hooks/foundry-task-completed.py`, `scripts/foundry_floor_hooks.py`). `TaskCreated` (exit 2 blocks) refuses a task whose subject is `atom:<release>/<id>` unless the atom is
  authorized — a factory contract that re-derives AUTHORIZED or a charter that is committed — and `TaskCompleted`
  refuses completion unless every declared `done_when` locator has a `met` row in `.foundry/evidence/<atom>.json`
  newer than the task and not from the future. Both read only, run exactly one bounded `git log` and nothing else,
  and fail closed on every internal error: exit 1 is unreachable for an atom subject, unparseable or wrong-shaped
  stdin that names an atom refuses, an `atom:`-prefixed subject that is not the exact form refuses, `session_id`
  and `cwd` are validated before any path use, and the tasks dir is resolved from both the full session id and
  the `session-<8>` form the reference documents. The evidence record is a trust-the-builder-but-record-it
  control; the CI contexts stay the unforgeable half.
- **An idle teammate is nudged, not stopped** (#191; `hooks/foundry-teammate-idle.py`). `TeammateIdle`'s exit 2 is not honored
  by the platform, so the hook observes: it resolves the idle teammate's claimed task from the payload, diffs the
  atom's `done_when` against the evidence record and, when something is unmet and fewer than three nudges were
  recorded for that atom, appends an `idle-unmet` row to `.foundry/idle-nudges.jsonl` and posts one
  `IDLE-UNMET <teammate> atom:<id> — unmet: …` line into the session's own inbox socket; the lead sends the one
  `keep working` message that wakes the teammate, and surfaces a blocker on the third idle. It always exits 0.
- **merge-when-green trusts gh's exit codes** (#187, ER #186). `gh pr checks` exits 8 while pending and 1 when
  failed; the R2 primitive treated both as a failed query and refused on its first poll. Found by the first R3
  merge; the E2E stub had exited 0 while pending.

Packages: `create-agentic-workspace@0.14.0` and `update-agentic-workspace@0.1.7` ship the R3 floor rows (the
upgrader reconciles an existing workspace's floor; the scaffold writes it).

Security disposition: `floor-hooks` carried a mandatory security review (Block + seven Risks in round 1, all
closed at auth_seq 2); every other atom is charter-lane with a fresh-context code review and one re-verify round.

## v1.13.0 — 2026-09-19

### Gates stop lying (autonomy-continuation R2)

Seven atoms, two of them security-flagged. The guards keep every block they made before and stop lying about
the rest; the CI wait gets a primitive; a build fails fast when the operator never granted what it needs; and
two defects the fresh-install test pass found are closed.

- **The guards emit structured observations** (#178, security-flagged; `scripts/foundry_shell_scan.py`,
  both PreToolUse(Bash) hooks). A stdlib tokenizer finds heredoc boundaries the way bash does — on the raw
  lines, before any backslash-continuation is removed — tracks quotes and substitutions, and classifies a
  heredoc body as `data` only when its sink is inert (`cat >`/`>>` a plain non-scratch file, `tee`, `git commit
  -F -`, `gh pr create --body-file -`, `gh issue create --body-file -`), the clause has no other consumer, and
  the sink path is mentioned nowhere else in the same command. Everything the tokenizer cannot classify
  convicts. The withdrawn-exoneration tripwire grew from twelve to fifteen rows and every row still blocks; a
  fifty-pair admit/convict corpus pins the false-positive shapes. A block now exits 2 AND prints one JSON
  object (`hookSpecificOutput` deny + an `observation` with `evidence` redacted, `retryable`, and an
  executable `remediation`); "run the command yourself outside the agent" is retired. Three review rounds
  (the security lens caught a real bypass in round two — the spec's own step order was wrong and was amended).
- **Capability preflight at dispatch** (#176, security-flagged; `scripts/foundry-capability-preflight.py`).
  Before an atom starts, its contract's `requires_capabilities` are checked against the effective `allow`
  rules (workspace, local, user settings — `deny` subtracts in either direction, `ask` never grants) and the
  `automatic` grants of `permissions.yaml`, under the platform's own prefix matching; `missing` names the exact
  rule to add, exits 3; inputs are confined, patterns sanitised. `/foundry:doctor` runs it over every active
  release (`preflight ok (n atoms); policy …`). The closed escalation set gains `operator-approval` at all
  four sites.
- **`/foundry:merge-when-green <pr>`** (#180; `scripts/foundry-merge-when-green.py`, `skills/merge-when-green/`).
  Waits on `gh pr checks` (a native `Monitor` in a session; a bounded poll headlessly), merges through the one
  permitted path only when every check passes and the PR is `CLEAN`, returns one JSON result, and escalates
  once with evidence when no check will ever report. Sleep-then-poll guidance is gone.
- **The release loader's charter atoms in the wave plan** and **the two test-count guards no longer collide**
  (#174, #175): a charter-lane atom's `paths[]` is checked against its charter's scope (an explicit empty scope
  is a scope); the README's count is read, not hard-coded; the tamper guard covers it again.
- **Task-list instructions only where the tool exists** (#173): the SessionStart hook and `skills/release`
  instruct `TaskCreate`/`TaskUpdate` only under `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`; otherwise the manifest
  plus `state.yaml` is the queue.
- **The upgrader converges the managed `.gitignore` block** (#179, closes ER #177): `create-agentic-workspace
  --existing` and `update-agentic-workspace` Phase 4 replace the interior of the sentinel-delimited block with
  the shipped one, preserve the file's own sentinel lines and every adopter line, refuse malformed states, and
  never write when already identical — so an existing workspace actually receives v1.12.1's re-includes. Found
  by the v1.12.1 fresh-install pass; the v1.12.1 note that Phase 4 already did this was wrong.

**Permission floor.** `allow` rows for `foundry-capability-preflight.py` and (`not_invoked`) the tokenizer
library; an `ask` row for `foundry-merge-when-green.py` — the reason `create-agentic-workspace` (cli/) and
`update-agentic-workspace` (cli-update/) move with this release, along with the reconcile change itself.

(Security review: **security-flagged** — the guard rewrite is the merge floor's in-session half and the
preflight decides whether a build starts. Security lens on both PRs, targeted re-verification after each
amendment; the other five atoms are charter-lane changes with a fresh-context pr-reviewer pass each.)

## v1.12.1 — 2026-09-19

### The workspace's record is tracked (patch from the v1.12.0 fresh-install test pass)

- **The managed `.gitignore` block re-includes `/.foundry/releases/`, `/.foundry/decisions/` and
  `/.foundry/permissions.yaml`** (#170, closes ER #169; `scripts/foundry-runtime.gitignore`,
  `cli/templates/gitignore.tmpl`, the applier's member list, the pre-publication scanner's constant). The
  scaffold's `/.foundry/*` deny had hidden every programme manifest, charter, wave `state.yaml`, decision record
  and the operator's standing-grants policy — so in a fresh adopter workspace the charter lane (the default
  since v1.11.0) could never authorize, the next wave's intake read nothing, and the policy file was never
  committed. The self-host workspace tracks these by an older `.gitignore`, which is why two thousand green
  tests never saw it; the fresh-install pass did. Runtime partitions (`audit-ledger.jsonl`,
  `security-audit.jsonl`, `watchers/`, `auto-answers.jsonl`) stay ignored. Existing workspaces converge with
  `scripts/foundry-apply-runtime-gitignore.sh .` or `npx update-agentic-workspace` (Phase 4).

`create-agentic-workspace` (cli/) and `update-agentic-workspace` (cli-update/) move because the scaffold
template changed.

(Security review: not security-flagged — a gitignore re-include of committed record files; no auth, secrets or
floor machinery.)

## v1.12.0 — 2026-09-19

### Stop stopping (autonomy-continuation R1)

The first release built under the living-spec process: four charters and one authorized spec, written to
wave-1 depth from R0's `state.yaml`, amended during the build where reality required it. It attacks the
measured #1 failure — the silent yield after a chunk, with no criterion met and no fork hit — by putting
the stop criterion and the escalation set IN the task contract, giving a blocker a shape it must earn, and
turning the operator's standing grants into a file the platform enforces.

- **The release loader speaks the programme's vocabulary** (#162, `scripts/foundry_release.py`,
  `scripts/foundry_command_deck.py`). `load_release` accepts the programme manifest fields (`program`,
  `version`, `target_repo`, `target_version`, `depends_on_release`, `value`, `subtraction`, `lane`,
  `exit`, …) and charter-lane atoms (`charter_ref` instead of `spec_ref` + `contract_ref` — the two shapes
  are exclusive); a charter atom is authorized iff its charter file exists and is committed;
  `state: proposed` reads as `planned`. Both real programme manifests load unchanged — the command deck can
  now drive a release built on the charter lane. Unknown fields are still refused by name.
- **`done_when` / `escalate_when` / `requires_capabilities` in the contract** (#163,
  `schema/acceptance-contract.schema.json`, `scripts/foundry_contract.py`, both templates,
  `scripts/foundry_command_deck_watch.py`). Three optional, hash-covered contract fields: machine-checkable
  stop criteria (`test:` / `cli:` / `file:` / `checkpoint:` locators), a closed escalation set
  (`external-provisioning`, `credential-step`, `no-consensus-after-research`, `security-widening`,
  `irreversible-action`), and the capabilities the build needs. The charter template carries the same three
  sections. The deck tick renders them per ready atom with the standing rule — **yield ONLY on `done_when`
  met | `escalate_when` hit | a fork the fork policy parks; anything else is a Next Task and the tick
  continues** — and `/foundry:mode-autonomous` sets the native `/goal` to the atom's `done_when` in an
  interactive session. The two prose "escalation is a closed set" passages now point at the field.
- **A blocker must earn the name** (#164, `schema/blocker.schema.json`, `scripts/foundry_blocker_check.py`).
  A blocker is `{claim, evidence[], attempted[], why_operator}` with `why_operator` drawn from the same
  closed set; `foundry_blocker_check.py --in <json|->` partitions candidates into `blockers` and
  `next_tasks` (each demotion carries its reason) and the tick prompt reports only the first partition
  under Blockers. A non-object candidate is demoted, never fatal; malformed input exits 2.
- **Anything the operator must run is `{cwd, command, why, expect}`** (#166, `schema/blocker.schema.json`
  `handoff`, `scripts/foundry_blocker_check.py`): one bare command (chaining, newlines and top-level
  `set -e`/`trap`/`exec` refused by name), an absolute or `~`-relative directory, why, and what success
  looks like; a `credential-step` or `external-provisioning` blocker must carry one. The executive report is
  capped at twelve bullet lines; ids live in fields, names in prose; a native `PushNotification` fires only
  when the Blockers partition is non-empty.
- **Standing grants as policy** (#165, security-flagged, `schema/permissions.schema.json`,
  `scripts/foundry-permissions-compile.py`, `scripts/foundry-doctor.py`). One `.foundry/permissions.yaml`
  per workspace, operator-edited: each grant is `automatic` or `approval_required`, with optional
  preconditions from a closed set. `--check` derives the native `allow`/`ask` rules and reports drift (exit
  3) against `.claude/settings.json` and the compiled sidecar; `--write` adds exactly the derived rules and
  removes only what it previously recorded, idempotently. The permission floor denies `Edit`/`Write` on the
  policy file and asks on `--write`; the drivers consult the file before surfacing a permission request;
  `/foundry:doctor` prints one advisory `permissions-policy` line. Review hardening: blanket wildcard
  patterns are refused, an unreadable sidecar fails closed, an operator's own `deny` rule is never removed,
  and the sidecar records only rules the compiler itself added.

**Also in this release.** `allowed_paths` grounding admits a new-module glob when a declared-new `file:`/`test:`
surface lies under it (#161, closes ER #160 — found on the v1.11.0 fresh-workspace test pass); two skill docs
stopped describing the retired audit precondition. The programme manifests under `.foundry/releases/` are valid YAML again and R0's
atoms carry their `spec_ref`/`charter_ref` (found by the loader atom's builder); `README` states the test
count honestly (more than nineteen hundred).

**Permission floor.** `cli/permission-floor.json` and `docs/permission-floor.json` gain `allow` rows for
`foundry_blocker_check.py` and `foundry-permissions-compile.py --check` and an `ask` row for `--write` (the
`Edit`/`Write` deny rules on the policy file are emitted by the compiler into `settings.json`, since the floor
map is `Bash`-only by construction) — the reason `create-agentic-workspace` (cli/) and
`update-agentic-workspace` (cli-update/) move with this release.

(Security review: **security-flagged** — `standing-grants-as-policy` compiles policy into the platform's
permission rules. Security lens on its PR; the other four atoms are loader/schema/prompt/lint changes on
the charter lane with a fresh-context pr-reviewer pass each.)

## v1.11.0 — 2026-09-19

### The spec becomes a living document (autonomy-continuation R0)

Eight atoms carrying one operator decision (`.foundry/decisions/2026-09-18-spec-is-a-living-document.md`,
workspace): a frozen spec is adjusted **during** implementation when reality requires it, the first
wave ships live code over polished paper, and the next wave reads what the previous one learned.
Grounded in a 30-day mining of three adopter workspaces: the front gate's yield was 5.2% (the freeze
itself was exonerated; the §8 audit-row precondition on every re-freeze was the binding cost).

- **`/foundry:amend` — one-step re-freeze of a living, already-authorized spec** (#156,
  `scripts/foundry-amend.py`, `skills/amend/SKILL.md`). Diffs the candidate against the commit whose
  frozen hashes match the trailer (never `HEAD`/`--ref` as given), classifies the change, and re-freezes
  a **narrowing** with no operator step: new `spec_sha256`/`contract_sha256`, `auth_seq`+1,
  `supersedes`, a `## Amendments` row, one `amend-complete` security-audit record. A **widening** —
  a boundary field (`scope`, `target_repo`, `checkpoints[].intended/ack`, `system_grounding`,
  `preconditions`, `build_gates`, `post_apply_checks`, `mandatory_review`, `requires_capabilities`),
  an identifier token (ARN, account id, hostname/URL, IPv4) in a locator or expected value, a
  checkpoint-rigor reduction (lower `expect.value`, weaker `expect.op`, a changed `matches` regex,
  `surface` repointed or deleted, a checkpoint deleted outright), or a contract whose
  `mandatory_review` names security — leaves the contract byte-unchanged and emits a structured
  `needs-operator` record with the remediation `/foundry:authorize <spec>`. Applies the same freeze
  floors and AC↔checkpoint bijection as `/foundry:authorize` via `foundry_authz.validate_spec_contract`;
  the freeze logic is never re-implemented. No audit-ledger row is required or consulted.
- **`/foundry:authorize` drops the §8 audit-record precondition** (#151, #154). The audit ledger
  becomes informational: a found row (any verdict) prints one `§8 audit: recorded (verdict=…) —
  informational` line and never blocks. `--skip-audit-reason` is kept for one release as a
  deprecated no-op (prints `SKIPPED`, appends one `authorize-audit-flag-deprecated` record). Freeze
  floors 1–4, the operator confirmation, and the `authorize-intent`/`authorize-complete` trail are
  unchanged.
- **`find_audit` reads a PASS allowlist, and `--verdict` is mandatory on write** (#150,
  `scripts/foundry_audit_ledger.py`, `scripts/foundry-audit-record.py`). The former denylist of
  three legacy verdicts read every v2 non-pass terminus (`killed`, `refused`, `needs-operator`,
  `needs-reground`, `dedupe-skip`) as accepted, and an omitted `--verdict` recorded `plateau-clean`.
  Now `PASS_VERDICTS = {converged, plateau-clean, plateau-security, plateau}`; anything else returns
  `None`; a malformed row fails closed. Closes the open fail-open in floor #1 recorded since v1.5.
- **Spec review: coherence check at Phase 0, two-round cap** (#153, `skills/spec-review/SKILL.md`,
  `agents/spec-reviewer.md`). For any atom in a release, `foundry-coherence-check.py --scope specs`
  runs over the release's specs before authorization and a contradiction Blocks both owning atoms.
  Remediation is capped at two rounds; a third needs an operator decision in `## Clarifications`.
  A Block citing neither an `AC-<TOKEN>-<n>` nor a `file:line` downgrades to Risk; a finding unchanged
  across rounds is reported once as "unresolved".
- **Intake routes the charter lane by default** (#155, `skills/intake/SKILL.md`,
  `skills/authorize-release/SKILL.md`). The factory lane is reserved for the security set — a
  `security: true` atom, one whose scope names auth, secrets, custody, a production mutation or a
  cross-repo pin, or whose contract's `mandatory_review` names security. A lane override is recorded
  in the charter's `## Amendments` or the spec's `## Clarifications`, never silently.
  `/foundry:authorize-release` shows lane + readiness per atom and routes only the next unblocked one.
- **`## Amendments` section in both templates** (#148, `context/feat-spec-template.md`,
  `context/charter-template.md`): `date · what changed · why reality required it · auth_seq`, after
  `## Clarifications`, outside the normative region.
- **The wave writes what it learned; the next wave reads it first** (#157,
  `scripts/foundry_command_deck.py`, `schema/wave-state.schema.json`, `skills/intake/SKILL.md`).
  At wave close the deck writes `.foundry/releases/<id>/state.yaml` with exactly `decisions` /
  `artifacts` / `open_risks` / `amendments_needed` (no per-atom status — that is derived). Intake's
  step 1 reads a `depends_on_release` target's `state.yaml` and surfaces the four lists before the
  first discovery question; absence is stated in one line, never fabricated.
- **`foundry-autonomy-instrument.py` replaces the run-metrics ledger** (#152). One CLI over the
  session transcripts reports six ratios — silent-yield, directive-reply, granted-verb-denial,
  guard-false-positive (sampled), authorized→built conversion, rounds-per-shipped-atom — with
  numerators and denominators, `--json`, excerpts opt-in and redacted, output confined to `--out`.
  `scripts/foundry_run_metrics.py` + `hooks/foundry-run-metrics.sh` are retired: every row they
  ever wrote recorded `measurement: "unobserved"` and nothing read them.

**Permission floor.** `cli/permission-floor.json` and `docs/permission-floor.json` gain one `ask`
rule for `foundry-amend.py` (a re-freeze writes an authorization trailer) — the reason
`create-agentic-workspace` (cli/, 0.11.0) and `update-agentic-workspace` (cli-update/, 0.1.3) move
with this release: a scaffolded or reconciled workspace receives the new floor.

**Known follow-ups, recorded in the workspace's `state.yaml` for R1 intake:** `foundry_release.py`'s
loader rejects the programme manifest vocabulary (`program`, `depends_on_release`, `lane`, …) —
first R1 atom; the permission-floor `ask` rules do not prefix-match the skills' `${CLAUDE_PLUGIN_ROOT}`
invocations (pre-existing); three skill docs still describe the retired audit precondition
(`skills/audit/SKILL.md`, `skills/spec-review/SKILL.md`); `foundry-amend.py` reads `prior_block` from
the working-tree trailer, outside `contract_sha256`.

(Security review: **security-flagged** — `/foundry:amend` writes authorization trailers. Three review
rounds on #156 by the security lens: baseline bound to the frozen trailer (a committed widening or a
`--ref` at a wider commit is refused), renamed and deleted checkpoints convict, the `## Amendments` row
lands before the freeze write with a spec-hash-invariance assertion. #150/#151/#154 relax an
informational gate, not a floor. The remaining atoms are doc/skill/template changes and an offline
read-only instrument.)

## v1.10.0 — 2026-09-04

### The command deck becomes a verb you can arm, stop and re-arm

`/foundry:command-deck <programme-id>` arms a recurring watcher over one programme and manages it:
`status`, `stop`, `restart`, `tick`, `prompt`, `list`. Each tick re-measures the ready-set from
disk, dispatches what the wave barrier has unblocked, verifies independently, lands what passes, and
reports Accomplishments / Next / Blockers.

v1.5.0 shipped the tick contract as a delta to `/foundry:mode-autonomous`, which left two things
broken. The capability's own name did not resolve it — the operator hit this directly: *"I thought
the command would be command-deck but its mode-autonomous?"* — because skill selection matches the
`description` frontmatter and `/foundry:command-deck` was listed only in the body, the one place
that cannot cause an invocation. And nothing could arm, inspect, stop or re-arm a watcher at all.

- **`skills/command-deck/SKILL.md`** — the verb. It also writes down the shape that works, which
  was measured rather than assumed: the deck is the operator's own session woken by a recurring
  scheduled job, so it holds their authority by construction. It is **never a subagent** (packaging
  operator authority into a brief and delegating it is the exact shape a permission classifier
  refuses, and refusing it is correct), **never a background shell loop**, and it **never
  self-grants** a denied permission — it surfaces the denial as its single blocker and stops.
- **`skills/command-deck/tick-prompt.template.md`** — the operating discipline a tick fires under,
  rendered per programme.
- **`scripts/foundry_command_deck_watch.py`** — renders that prompt from the live ready-set and
  keeps the watcher record at `.foundry/watchers/<programme>.json`. The record exists because a
  scheduled job is **session-only** and auto-expires after 7 days, so "this programme is meant to be
  watched" cannot live in the job. It is a note, never an authority: nothing derives from it, and
  `status` prints it and the live measurement side by side without reconciling them, because only
  the session holding the job can say whether it still fires.
- **`scripts/foundry_command_deck.py` is unchanged.** It remains the derivation — `ready_set` with
  the authorization re-derivation and the wave barrier, `is_idle`, `wake_seconds`, `may_land`. The
  new module is the surface around it, not a second copy of it.
- **`skills/mode-autonomous/SKILL.md`** gains one disambiguation clause in its `description`. Both
  skills now name the other and the condition under which the other is the right verb — in the
  field selection actually matches, since a body cannot fix a mis-selection.

`restart` is how a tick prompt is **edited**: the scheduler is delete-then-create, and rewriting the
prompt each time the deck learns a rule is why it gets good.

### Both npm packages are now staged, published and documented as a pair

`npm-publish.yml` has always shipped **two** packages on a `v*` tag — `create-agentic-workspace`
(the scaffolder) and then `update-agentic-workspace` (the upgrader), sequentially, the second
polling the registry for its exact dependency pin before installing. The cut-release playbook
described only the first, so the second was staged from memory or not at all.

Step 1 now carries the staging table for both, and states the hazard that makes it load-bearing:
the publish workflow **skips a version already on the registry**, so bumping `cli-update`'s
dependency pin without bumping `cli-update`'s own version leaves the registry serving an upgrader
that installs the *previous* shared modules — a fully green release delivering the fix to nobody.
On a release that first introduces a shared module it is worse: the published pin resolves to a
version that does not contain it and `npx update-agentic-workspace` installs, then crashes on
import. Both `TARBALL_VERSION_BY_PLUGIN_PIN` and `CLI_UPDATE_VERSION_BY_PIN` refuse an unrecorded
pin, so the preflight suite names this rather than relying on the operator to remember it. This
release exercises the path it documents: `cli` 0.9.1 → **0.10.0**, `cli-update` 0.1.1 → **0.1.2**
with its pin following.

### The playbook's own two gates disagreed about the catalogue bump, and one of them is a HARD-STOP

The cut that produced this release lost two full preflight runs to it, which is what makes it worth
writing down rather than remembering. The **preflight** tolerates `marketplace.json` sitting at the
immediately-preceding release and says the bump "may be deferred to the re-pin commit R2". The
**acceptance gate** — `claude plugin tag --dry-run`, inside `run_acceptance` — then refuses exactly
that state: *"Version mismatch: plugin.json says X but marketplace.json plugins[0].version says
Y."* The tolerance is therefore unusable: a cut that takes it can never reach `READY`.

So the catalogue's `version` and `source.ref` bump in **R**, and `source.sha` is the only field that
defers to R2, because it names R and R does not exist until R is committed. **That deferral does not
preserve AC-ILU-11's property — it is the field that breaks it**, and the corrected text now says so:
between R and R2 the default branch advertises the new version while pinning the previous release's
tree, an adopter resolving tagless in that window installs the previous code under the new label
(`sha` outranks `ref`), and it is sticky because R2 moves only `sha` while `manifestRefreshed` needs
both to move. `main`'s CI is red for the window by design — `foundry_main_catalogue.py` runs on
push-to-main precisely to convict that state. The remedy is to land R and R2 back to back, and the
docs now say that instead of implying the window is closed. This is not new behaviour: v1.9.1's own R
bumped `version` + `ref` and left `sha` at v1.9.0's commit. What was new was a playbook describing a
procedure no cut had ever run. Everything chained to the catalogue version follows it into
R: `cli/package.json`'s `foundry.plugin_version` (asserted equal to it, with no R-to-R2 tolerance),
then its `version` via `TARBALL_VERSION_BY_PLUGIN_PIN`, then `cli-update`'s pin and version via
`CLI_UPDATE_VERSION_BY_PIN`. Step 1 now carries the full field-by-commit table, the trap is written
out with the error each side produces, and step 3 is corrected to `source.sha` alone. The README
`**Status:**` line is in the table too — it binds to `plugin.json`'s version, and it was the last
straggler a red suite had to name.

`npx update-agentic-workspace` is also now documented where an adopter actually looks. It shipped in
v1.9.0 and appeared only in `docs/troubleshooting.md` and the two CLI READMEs — never in `README.md`
or `docs/QUICKSTART.md`, which both taught the scaffolder and then left the upgrade path to a bare
`claude plugin update`. Both now carry it, as does `docs/how-to/adopt-on-an-existing-codebase.md`.

### The cut-release playbook now hands over the tool that actually delivers the release

`skills/cut-release/SKILL.md`'s Downstream step wrote out, by hand, the marketplace re-point, the
per-scope plugin update, and the cache read-back — the exact work `npx update-agentic-workspace` has
performed since v1.9.0. The playbook never named it, so every cut re-derived a manual procedure that
already had a shipped, tested implementation.

Step 5 now leads with `npx update-agentic-workspace` and says what each of its four phases does: the
pre-v1.7.0 pinned-`ref` migration per affected scope with its catalogue read-back, the plugin
update in every scope that enables it, the opt-in `--cleanup` prune that previews and removes nothing
without the flag, and the managed-file plus permission-floor reconcile — which is what lets an
adopter's floor pick up a rule a release added instead of staying at whatever the last scaffold
wrote.

The step also now states what that tool does **not** verify, which the security pass on this release
caught as an overstatement in the first draft: the read-back is Phase 1 and covers the **marketplace
catalogue only**. `runPluginUpdate`'s result is discarded and Phase 2's printed verdict is a copy of
the Phase-1 delta, so a scope whose update silently no-ops still prints `changed` — and
`manifestRefreshed` requires both `version` and `source.sha` to move, so an R2 that moves only the
sha reports `already current` despite real delivery. The both-scopes check therefore stays the
operator's, which matters because skipping it is precisely the v1.4.1 failure: a stale project row
shadows a fresh user one and the session keeps loading the previous version. The hand-run commands stay, re-framed as the explanation and the no-npm fallback, and the
one side effect worth saying out loud is stated: healing a pinned scope ends in `plugin install`, so
a scope where the plugin was deliberately disabled has it re-enabled.

**Security review:** required and performed — the diff adds a script that writes to the corpus and
prose in two skills. Separate context, read-only, against the PR head: **no Block, no Risk, three
Nits.** It confirmed the slug guard holds by construction (a literal-ASCII `re.fullmatch` returning
the value it validated, so traversal never reaches `os.path.join`, with `resolve_programme`'s
realpath containment as a second non-overlapping layer) and that every value interpolated into the
rendered prompt is a validated slug, a closed enum, or `as_data`-sanitised. Two Nits were fixed
before merge: a watcher record holding valid-but-non-object JSON raised an uncaught `AttributeError`
where the module promises a refusal, and the workspace path was interpolated unquoted into the
tick's own `cd`. One is tracked and deliberately not fixed: the template directs the tick to read
the manifest's YAML comments, which `yaml.safe_load` discards and the sanitiser therefore never
sees — not a defect while the operator authors the manifests, and the reason that instruction stays
pointed at the manifest rather than widened to arbitrary referenced files.

## v1.9.1 — 2026-09-02

### The migration no longer drops a registration setting the adopter chose

Found by the operator on the first real adopter workspace to hit the v1.9.0 migration — a
`profile_kind`-agnostic settings defect, not a plugin one.

The AC-UAW-4 migration heals a pre-v1.7.0 tag-pinned registration by a `marketplace remove` →
tagless `add` pair. That replaces the **whole** `extraKnownMarketplaces.<marketplace>` entry, and
the repair introduced in v1.9.0 restored only the settings file's **top-level** keys — so any
sibling of `source` inside that entry was silently dropped. The observed case was
`autoUpdate: false`: an adopter who had deliberately disabled auto-update on this marketplace had
it re-enabled, with the preview never saying so.

The carried-forward set is an explicit **allowlist**, currently just `autoUpdate`. A
skip-`source` denylist would carry an *unanticipated* key forward by default, and the dangerous
shape is a second pin-like key: the shipped `claude` binary carries `ref`, `commit`, `scope` and
`lastUpdated` strings in marketplace context, and restoring a stale `commit` would be pin
resurrection under a different name — defeating the very migration this repair serves. Claude Code
publishes no schema for that object, so a denylist cannot be completed. An unknown key is therefore
dropped and the platform re-adds what it still wants. The restore is additive within the allowlist:
if the platform's own re-added entry declares the key, that value wins.

AC-UAW-15(a) already required the scope's settings be left semantically unchanged "apart from the
registration itself"; the pinned `source` is the registration, an `autoUpdate` toggle beside it is
not. So this is a defect against an existing criterion, not a new one — no re-authorization.

### The update package's own version is now forced to move with its pin

A latent release hazard, live on this very cut: `update-agentic-workspace@0.1.0` was already
published, so bumping only its `create-agentic-workspace` dependency pin would have left the
registry serving a package pinned to the previous shared modules — a fully green release shipping
the fix to nobody. The publish workflow's "skip if already on the registry" gate makes that
silent. A test now asserts that when the pin moves, `update-agentic-workspace`'s own version
moves with it.

Both npm packages therefore ship this release: `create-agentic-workspace` 0.9.1 and
`update-agentic-workspace` 0.1.1.

## v1.9.0 — 2026-09-01

### `npx update-agentic-workspace` — one command that brings an installed workspace current

**The receiving side of a release, not just the cutting side.** Every prior release documented the
upgrade procedure as a hand-run sequence transcribed out of the cut-release runbook — marketplace
refresh, per-scope plugin update, a read-back verification, then a workspace reconcile. This
release ships that sequence as one command, plus the one-time migration every pre-v1.7.0 adopter
needs and could not discover on their own (their tooling truthfully reports "already at the latest
version", forever, while pinned to a frozen tag).

- **`cli-update/`** — a new, thin npm package (`update-agentic-workspace`) depending on
  `create-agentic-workspace` at an exact, equal version; no shared module is vendored twice.
- **`cli/src/pluginRefresh.mjs`** — Phase 1 (marketplace refresh, migrating an adopter still
  tag-pinned from before v1.7.0, once per affected scope) and Phase 2 (plugin update in every scope
  that enables the plugin, verified by reading back the refreshed cache manifest rather than
  trusting the invoked CLI's own success line — the v1.4.1 scar, made mechanical). Every `claude`
  invocation this command makes is drawn from one frozen, closed six-subcommand allowlist.
- **`cli/src/cleanup.mjs`** — the destructive third phase, opt-in behind `--cleanup`: prune
  superseded plugin-cache versions (the live set is read from the platform's own state, never
  computed by sorting version strings — the newest directory on disk is not always the live one)
  and remove a stale or duplicate marketplace registration that no scope still enables. A flagless
  run previews every candidate and removes nothing at all.
- **`cli/src/update.mjs`** — the phase orchestrator: preview before the first mutation, the
  managed-file and permission-floor reconcile as the final phase, and a per-phase summary so a
  no-op run is distinguishable from a silent failure.
- **`docs/troubleshooting.md`** now points at the surgical `--cleanup` prune beside the existing
  blunt `rm -rf ~/.claude/plugins/cache/` recovery, which stays for the case nothing on disk can be
  trusted.
- **`cli/README.md`** now points at the sibling entry point and scopes its "never runs `claude`"
  claim to `create-agentic-workspace` specifically — the update command is the one exception to
  that posture, bounded by the closed allowlist above.

## v1.8.0 — 2026-09-01

### The retired session-context framework's name leaves the repo entirely

**The dependency was severed in v1.6.0; the name is now gone too.** This repo is public, and a plugin
install is a full `git clone` with no file-exclusion mechanism, so every literal occurrence reached
every adopter. There were **617 case-insensitive occurrences across 21 tracked files** at v1.7.0, and
**428 of them — 69% — were the removal machinery itself**: the zero-reference gate, its frozen
forbidden-token corpus, and the absence-proving tests. A forbidden-token gate cannot detect a token
without spelling it, so the guard was by construction the largest instance of what it banned.

It had also begun obstructing the cleanup it existed to enforce: because the gate required every
allowlist entry to cover a live occurrence, removing an allowlisted reference turned the suite red
until the guard itself was edited.

- **The gate and its fixtures are deleted** — the sweep module, its frozen sweep definition, and the
  module-absence proof that accompanied them. Retiring completed migration scaffolding at a
  release boundary is the industry lifecycle (Rust removes a future-incompatibility lint once the
  condition becomes unrepresentable; a ratchet at zero budget is inventory with a carrying cost).
- **`tests/test_infra_prose_grounding.py` is re-grounded, not deleted.** Its two token-absence sweeps
  and the overloaded-construct pin are removed; the **eleven positive prose invariants** that guard
  the *replacement* doctrine survive and still pass. 18 cases, down from 35.
- **Absence assertions became exactness assertions, which is strictly stronger.** The fleet
  machinery's selftest and tests now freeze the import graph and the record/`KNOWN_SAFE` key sets by
  exact equality instead of naming retired keys. The previous `issuperset` form was blind to extra
  keys; exact equality convicts a re-added retired key *and* any other unexpected one.
- **Ordinary "context" abbreviations are renamed** rather than pinned: the statusline pressure bar
  renders `tok` (same three-character width), plus the git-discipline and session-learnings helpers,
  a reviser callback parameter and two loop locals.
- **The changelog record is kept.** Descriptive references are reworded; proper identifiers are
  dropped rather than renamed, because renaming a published atom's name would be a falsehood. No
  released section or entry was removed.
- **No guard runs for adopters; CI keeps a one-line re-entry locator.** The deleted gate was 400+
  lines of test corpus that reached every adopter by construction. Its replacement is a single
  allowlist-free `git grep` step in `.github/workflows/ci.yml` that fails the build on any
  occurrence. Being a workflow, it still lands on disk in an adopter's plugin cache — an install is a
  full clone, as above — but it never executes there and is not part of the plugin surface — **contributors should know it exists**, because it reds a PR containing the retired
  substring anywhere outside that workflow file itself. The heavier "no dependency" assertion over
  manifests and the import graph is deliberately NOT built: nothing imports the retired framework,
  so such a detector would ship with an empty subject. An encoded or runtime-assembled token list
  was researched and **rejected** — no industry precedent exists, and every surveyed tool stores its
  forbidden literals in reviewable plaintext by design.

The `create-agentic-workspace` installer CLI is **unaffected** by this change: no install line, pin
or scaffold output moves, and an adopter upgrades with the usual single `plugin update`.

Security review: required and performed — the change touches `hooks/` and the shipped version ledger,
three arms of the security-path floor.

## v1.7.0

### The documented install line stops freezing the adopter's catalogue (feat-foundry-install-line-unpinning)

Every documented
marketplace-add install line (README, QUICKSTART, troubleshooting, the brownfield how-to, and the
release runbook itself) registers the marketplace **tagless** now — no version literal on the
source argument. A tag-pinned registration lands verbatim in an adopter's `settings.json` and every
subsequent upgrade command re-reads that frozen ref forever, truthfully reporting "already at the
latest version" even after a new release publishes: publishing was never delivery. The artifact pin
(`source.sha` in `.claude-plugin/marketplace.json`) is unchanged and remains the real supply-chain
control.

The release runbook (`skills/cut-release/SKILL.md`) is rewritten to match: the complete adopter
upgrade is now one command, run forever; an existing tag-pinned adopter gets a one-time migration
instead of a per-release re-point. The runbook also prescribes deferring the marketplace.json
catalogue bump (version + `source.ref`) out of the release commit **R** into the re-pin commit **R2**,
together with `source.sha`, so the default branch would never advertise a catalogue version its own
pinned commit does not carry.

**Known limitation — that deferral is not executable, and this release does not achieve it.**
`claude plugin tag --dry-run`, which the required `release-acceptance` check runs by way of
`scripts/foundry-release-acceptance.py`, refuses any tree whose `plugin.json` and
`.claude-plugin/marketplace.json` versions disagree: *"Version mismatch ... update the marketplace
entry ... before tagging."* The atom relaxed the two checks this repository owns (`test_manifests_agree`
and the cut-release preflight) so both tolerate the lag, but never exercised the sequence against the
platform's check — the one that actually gates the merge. So **R** must still bump the catalogue
version, and the R-to-R2 window stays open, including on this cut: the coherence check below
correctly reports `main` red for the span between the two merges. Under a tagless registration that
window is fail-unsafe, because `source.sha` outranks `source.ref`. Recorded for correction; the
runbook and the how-to still prescribe the unexecutable sequence.

The shipped-doc
install-pin checks are inverted to match (a version literal on the registration now fails, not
passes), each carrying a negative control proving the inversion discriminates.

**Scope note:** this does not, by itself, deliver the one-command upgrade for every onboarding
path. The `npx create-agentic-workspace` pre-session bootstrap and the existing-repo installer
still compose a pinned source in code; the sibling `feat-foundry-installer-unpinning` carries
that half.

### The default branch's catalogue is verified on every push (feat-foundry-main-catalogue-coherence)

Sibling work removes the `#vX.Y.Z` tag from this plugin's marketplace registration so adopters can
upgrade with one command. That move shifts catalogue resolution from the release **tag**'s
`.claude-plugin/marketplace.json` — graded at cut time by `tag_pin_coherence`
(`scripts/foundry-cut-release.py:306`) — to the **default branch**'s blob, which until now was
graded by nothing.

`scripts/foundry_main_catalogue.py` is the replacement control: a read-only, offline check over the
default branch's checked-in `.claude-plugin/marketplace.json` for the `plugins[]` entry named
`foundry`. It refuses unless `source.sha` is a full 40-character lowercase hex id, resolves to a
plain revision (never an annotated-tag object), is an ancestor of the default branch, and the
`.claude-plugin/plugin.json` checked in at that revision declares the same version the catalogue
advertises. Wired into `.github/workflows/ci.yml` as a step scoped to push-to-`main` only — never
on pull requests, because the check grades `refs/heads/main` and a pull-request checkout leaves a
detached HEAD with no such local ref, so it would fail closed on every PR. (An earlier draft of this
note justified the scoping by the release window in which the version bump lands ahead of its pin.
That window is real and still open — see the known limitation above — but it is not why the step is
push-scoped; the detached-HEAD reason is.)

This is a **detective** control, not a preventive one: it reports an incoherent default branch
after the fact; it does not stop one from being pushed.

**No `create-agentic-workspace` change in this entry** — this is a plugin-repo CI/governance-only
atom; the scaffold it writes is untouched.

Spec: `specs/features/foundry/governance/main-catalogue-coherence/` (workspace), authorized.

### Both installers register the marketplace tagless (feat-foundry-installer-unpinning)

**The two INSTALLERS that compose the marketplace registration stop freezing it, in code.**
`scripts/foundry-bootstrap.sh`'s default `toolchain-install` and the `npx create-agentic-workspace`
CLI (`cli/src/permissionFloor.mjs`) both used to compose an explicit release-tag ref onto the
registration unconditionally — `feat-foundry-installer-unpinning` closes the code-path half the
sibling docs-only change above could not: the shell installer's default plan now registers the
marketplace tagless (`--ref`/`--channel edge` still compose an exact ref, unchanged), and the npx
CLI's composed `extraKnownMarketplaces` entry drops `source.ref` entirely, restoring the shape its
own already-authorized `AC-BCL-4(b)` declares. `permissionFloor.mjs` carries, in writing, the
supersession of the prior PR #61 security-review Block that added `ref` in the first place — read
it before touching that file again. `cli/src/floorReconcile.mjs`'s pinned-state predicate is taught
that a tagless entry **naming this marketplace's own github source**, with `autoUpdate` absent or
`false`, is pinned (not unpinned) — a foreign, malformed, or auto-updating entry still withholds, so the allow-tier grant is not
silently withheld for every adopter as a side effect; its skew report is fixed to never claim
"pinned at null". `.github/workflows/btb-gates-base.yml`'s security-path alternation now covers all
three files. The artifact pin (`source.sha`) is unchanged throughout.

**Known residual (shell installer only).** `claude plugin marketplace add` exposes no `autoUpdate`
flag and writes no such key, and `toolchain-install` is constrained by a frozen invariant to need
only the `claude` binary — so it cannot write one either. The npx CLI writes the explicit `false`.
For a shell-installed adopter the platform default therefore governs whether the catalogue
re-resolves from the default branch unattended, and that default is not established anywhere in
this repository. Pass `--ref <tag>` if you want the old frozen-index behaviour.

## v1.6.0

**The retired session-context control-plane dependency is severed.** The framework no longer probes, requires, or
references an external environment control plane. Infra mutations run on standard `aws` / `tofu` /
`kubectl` over IaC against the AWS context the OPERATOR has already configured — and the operator's
IAM restrictions ARE the control, out of the framework's scope. It never acquires credentials,
establishes connectivity, or second-guesses that context.

Before this release, with the retired CLI absent from PATH the posture probe fail-closed to REFUSE, so
`id-apply` refused **every** infra mutation on any machine without that CLI.

The posture layer is **deleted, not replaced**: no prod-vs-non-prod branch, no guard state, no
break-glass, no runbook-generation outcome. `decide_apply` now derives the GitOps class itself from
the frozen change scope and routes on three outcomes — EXECUTE (the default path for a well-formed
direct change), VERIFY_ONLY (a **correctness** routing where the ArgoCD controller owns the path, not
a permission check), and REFUSE on five mechanically unresolvable inputs.

Shipped with a standing exit gate that proves the removal and keeps it proven, and with the
`cloud-cli-exec-guard` reclassified honestly as defense-in-depth rather than a security boundary.


### A zero-reference exit gate proves the retired session-context framework stays gone

**The removal program's exit criterion: an allowlist-aware whole-tracked-tree sweep, additive
and test-only, that computes RED on any reference to the retired framework anywhere in the repo and
GREEN over the shipped tree.** `tests/test_reference_sweep.py` + its fixture
`tests/fixtures/reference-sweep/retired-framework-sweep.yaml` add one pytest module and one
fixture; no shipped script, hook, schema, skill or workflow is edited.

- The catch-all token is a bare case-insensitive substring, deliberately not word-boundaried, so
  the gate has no false negatives at the file level. The discrimination a word boundary cannot do
  — telling an unrelated "context" abbreviation from a literal reference into the retired module,
  which are the same shape — is done by an occurrence-keyed allowlist instead, one reasoned entry
  per tolerated identifier.
- Per-element negative controls across five surface classes (a skill, a published doc, a pack
  file, a script, a hook) and per-site anti-blanket proofs across eight overloaded-abbreviation
  sites both compute RED on an injected synthetic reference — a green that was never red proves
  nothing.
- Every allowlist entry is proven load-bearing: it covers a real occurrence, and removing it alone
  turns the sweep RED naming that entry.
- A `--root <tree>` mode runs the identical frozen sweep over any checkout; the `agentic-handbook`
  checkout re-verifies at zero references.

### The apply gate loses its posture input and executes the change (feat-foundry-apply-gate-regrounding)

**`decide_apply` no longer probes an ambient control plane for a posture — the operator supplies a
correctly configured AWS context, and its IAM restrictions ARE the control.** The retired status-probe command
--json` probe left the shipped gate inert on any machine without that CLI (`REFUSE` on every
mutation); this atom subtracts the dependency rather than replacing it.

- **Signature change (AC-IDAGR-10):** `decide_apply(*, changed_paths, infra_binding)` — the `posture`
  parameter is gone, and `decide_apply` now derives the GitOps class ITSELF by calling
  `classify_gitops` (unchanged, AC-IDAGR-5) rather than accepting a class its caller asserts. No
  parameter offers a caller a way to supply or override the class.
- **Two outcomes, one refusal, five conditions (AC-IDAGR-2):** `GENERATE_RUNBOOK` and the break-glass
  `audited` flag are gone (AC-IDAGR-1), together with `RunbookPayload.executed_by`. A well-formed
  `direct` change EXECUTEs unconditionally — the default path; a `gitops` change routes to
  VERIFY_ONLY (a correctness routing — the ArgoCD controller owns reconciliation of that path, not a
  permission check); REFUSE fires on exactly five mechanically unresolvable inputs — the two added
  here being a malformed `infra_binding.gitops_paths` (an empty list is well-formed) and a
  `changed_paths` whose FORM is not a list/tuple/set of well-formed relative POSIX paths. The fifth
  came from the gating security review: an absolute, padded, backslash-separated, non-printable or
  non-normal member (including the `.` / `..` whole-repo and escaping spellings) matches no
  `gitops_paths` glob, so without it a wholly controller-managed change classified `direct` and
  EXECUTEd against a scope covering ArgoCD-owned manifests.
- **The shipped `aws-eks-karpenter` pack's `plan`/`apply` slots now carry a saved-plan sequence
  (AC-IDAGR-3, v0.5.3):** `plan` writes `-out=.foundry/infra.tfplan`; `apply` applies that exact same
  literal path, byte-identical, no placeholder token, no `-auto-approve` over a freshly computed plan.
  `.foundry/` is the repo-root runtime partition the shipped `.gitignore` already default-denies
  (AC-IDAGR-12) — load-bearing, because a saved plan carries every `TF_VAR_*`/state value in
  plaintext and must never be committed or published as a build artifact.
- **A rendered/logged `ApplyDecision` is secret-scrubbed (AC-IDAGR-11):** `foundry_id_apply.py` gains
  a local `render_decision()` helper (mirroring, not importing, the sibling redaction surfaces) that
  scrubs the rendered `command`/`verify`/`reason` strings; the EXECUTE branch's actually-run command
  stays the frozen `infra_binding.apply` bytes, unaltered.
- **Documentation corrected off the retired authority (AC-IDAGR-7/-8/-9):** the `apply` slot's two
  description sites (`schema/stack-profile.schema.json`, the pack comment) now state it is
  operator-authored, executed as written, and bounded by the operator's IAM context — never crediting
  the loader's read-role check, which never inspects `apply`. The loader's own commentary
  (`scripts/foundry-stack-profile.py`) now names itself the sole static floor on the read-only
  `plan`/`verify`/`policy` slots rather than deferring to the retired runtime guard. The gate module's
  own docstrings and comments are rewritten to describe only the surviving behaviour.
- **`skills/id-apply/SKILL.md` rewritten (AC-IDAGR-6):** the procedure resolves the profile → decides
  (the gate re-derives the class itself) → drives the branch; no session probe, no posture, no retired control plane.

**No external-authority claim survives, and this atom deletes nothing.** The retired posture module
is left untouched — it becomes unreferenced by this atom, and a sibling atom retires it separately so
the tree stays green at each step.

**No `create-agentic-workspace` change in this entry, and the scaffold it writes is untouched.**
Checked rather than assumed: the package bundles `cli/permission-floor.json` and its templates, not
`schema/acceptance-contract.schema.json`, so the new classification member does not reach a newly
scaffolded or reconciled workspace until that workspace's plugin is updated. Adopters get it from the
plugin, which is version-keyed, not from the wizard.

### The shipped prose is re-grounded on operator-supplied AWS context

**Every remaining reference to the retired session-context framework and its posture gate, across
26 files, is rewritten to describe the reality the sibling code atoms ship: the framework EXECUTES
standard `tofu`/`kubectl`/`aws` against the AWS context the operator has already configured, and
that context's IAM restrictions are the control — outside the framework's scope.** There is no
posture, no prod-vs-non-prod branch, no guard state, no break-glass, no runbook-for-guarded-prod.
Prose asserting any of those is deleted, not restated in new words.

- **`skills/id-apply/SKILL.md`:** states the operator-supplied AWS context, names `aws sso login` /
  `aws configure` / assume-role / VPN as things the framework never does, frames the GitOps-vs-direct
  routing as a correctness concern (the ArgoCD controller reconciles a GitOps path; a direct apply
  there would fight the controller), and states the saved-plan sequence (`-out=.foundry/infra.tfplan`
  → `apply .foundry/infra.tfplan`, the literal path in both renderings, no placeholder) as applying
  exactly what was planned.
- **`skills/id-promote/SKILL.md` rewritten (13 retired-token lines / 18 forbidden-phrase lines closed):** the
  frontmatter `description` and body now describe promotion as re-deriving the change scope and the
  GitOps class per environment and driving `id-apply`'s real two-input `decide_apply(changed_paths,
  infra_binding)` — never the removed `posture`/`blast_tier`/`high_blast_acked` arguments, never
  `GENERATE_RUNBOOK`. The EXECUTE branch runs against the AWS context the operator has configured for
  the target environment.
- **The four offline/read-only steps keep their offline claim, session framing dropped
  (`id-validate`, `id-test`, `id-simulate`, `id-architect`):** each still states the step runs
  entirely offline — no live cloud account, no cluster, no credentials, no mutating command.
  `id-validate`/`id-test` keep the frozen `## Offline (no-guarded-exec) mode` heading verbatim
  (`AC-IDOFF-1`); `id-test`'s now-dead no-posture-path section is
  deleted outright, not reworded.
- **`docs/glossary.md`:** the retired-framework term entry is replaced by a `guarded-exec wrapper` /
  `cloud_cli_exec_guard` entry — adopter-supplied, config-gated and fail-INERT, defense-in-depth, not
  a security boundary; the operator's IAM restrictions are the control.
- **`hooks/foundry-cloud-cli-exec-guard.sh` reclassified, not weakened:** its header now states
  plainly it is adopter-configured defense-in-depth against the framework's own mistakes and
  explicitly not a security boundary, sharpening the existing "one tier weaker than the MAC systems"
  hedge rather than inventing a new downgrade. Its matcher, activation rule, and block behaviour are
  byte-unchanged. The doc example wrapper is now the vendor-neutral `exec-wrapper` placeholder
  (`tests/test_hooks_guards.py`'s fixtures updated to match, guard suite unchanged in behaviour).
- **`skills/infra-sandboxed-apply/SKILL.md` (dormant design intent, no live implementation):**
  `decide_sandbox_apply`'s described signature loses the `posture` input and its REFUSE branch no
  longer routes to the deleted `GENERATE_RUNBOOK` enum; it states the REFUSE outcome directly.
- **Eleven files carry a pure deletion** (`id-drift`, `id-rollback`, `id-discover`, `id-plan`,
  `id-verify`, `id-import`, `id-implement`, `id-baseline`, `id-sync`, `fleet`,
  `agents/infra-engineer.md`): the session/posture/guard clause is struck with nothing invented in
  its place — the step simply runs the command.
- **New `tests/test_infra_prose_grounding.py`** carries every criterion above (35 tests) plus the
  false-positive allowlist's survival proof (the statusline pressure bar, the git-discipline block helper, the session-learnings locals,
  the `spec-audit.js` reviser param, the tier-preflight local, the stack-profile loop local, and the
  and the context-lifecycle skills all remained verbatim — none of these were ever references to the
  retired framework).

### Retirement is expressible — `classification: remove` (ER #120, ER #121)

**An atom that retires an artifact used to become unamendable the moment it succeeded.** Two
independent freeze floors refused it, and closing either alone left the atom stuck behind the other.
Both were reproduced against v1.5.0 before the fix.

- **`system_grounding.classification` gains a fourth member, `remove`** — declared in both the module
  constant and the schema enum, which `test_classification_vocabulary_set_equality_read_as_json`
  holds set-equal. Reading the schema as JSON rather than through `jsonschema.validate` is
  deliberate: the JSON-Schema floor returns early when that library is unimportable, so a one-sided
  edit is invisible in exactly the environment where it goes undetected — and it fails permissive.
- **`remove` is FAIL-CLOSED ON ABSENCE, not a never-failing value.** Declared-removed-but-still-present
  is refused, naming the honest alternative. The two-state problem is solved by the existing
  lifecycle rather than a phase field: declare `exists` at first authorization, amend to `remove` at
  re-authorization once the removal has landed. The amendment is the transition, hash-covered and
  operator-reviewed. This is what keeps `remove` a member of the consistency floor instead of a
  per-artifact opt-out from it — a distinction four downstream consumers of that floor's verdicts
  inherit. Verified: a bogus removal classifies STALE in `foundry_grounding_conformance`, not grounded.
- **New `removal_grounding_errors(data, repo_root)`** supplies the same fail-closed predicate for
  UNGROUNDED kinds, where the snapshot carries no dimension — **but it is NOT YET WIRED, and that is
  said plainly here rather than discovered later.** No caller invokes it: `foundry-authorize.py` is
  outside this atom's authorized scope, so the call site is a follow-up. The PR-diff security review
  found this and it is recorded rather than papered over. What that means concretely: an ungrounded
  `remove` declaration naming no live artifact is currently accepted on trust. What it does **not**
  mean is a widened scope — every `allowed_paths` entry admitted by the retirement tolerance has
  already been **evaluated by** `_allowed_path_exists` and found ABSENT, and that evaluation is the
  byte-identical `os.path.exists` call the missing check would make. (Said that way deliberately:
  "already passed `_allowed_path_exists`" reads as "passed the check", which inverts the argument —
  the entry reached the tolerance precisely *because* the predicate returned False.) The gap is
  therefore confined to `remove` declarations not mirrored in `allowed_paths`.
- **The removal predicate applies the cross-dimension collision catch for ANY kind**, mirroring
  `net-new`. Gating it on grounded kinds (an earlier draft did) left
  `{kind: resource, identifier: "sessions", classification: remove}` silent while `sessions` is a
  live table — a per-artifact opt-out reached through `kind` rather than `classification`, and
  `resource` is exactly the kind the path tolerance keys on. Also found by the diff security review.
- **`allowed_paths` grounding admits a retired path** when the same contract declares it removed
  (ER #121). Bounded three ways: `kind: resource` only (the schema now declares that
  identifier-to-path correspondence rather than leaving it inferred), literal paths only — never a
  glob, which would admit an unbounded subtree on one line — and withheld when another artifact
  declares the same identifier alive.
- **The zero-match diagnostic no longer asserts a cause it has not established.** It said "a stale
  path prefix or typo", which this floor cannot distinguish from a deliberate removal, and offered
  the wrong remedy for the latter. It now carries a named `observed:` part and a named `routes:` part
  enumerating all three ways out, asserted structurally so a reword cannot reintroduce the claim.

**Two stale comments corrected while in the file.** `allowed_paths` was described as "the one contract
field the merge gate actually enforces set-containment against (CHECK-4)"; there is no bespoke merge
gate — it was removed in v0.24.0 and the sentence outlived it. `allowed_paths` is today a
*permission-granting* input three authorize-time floors consult to relax themselves, which is the
opposite polarity and is why the retirement tolerance is bounded to literal paths. The
`allowed_paths_grounding_errors` docstring also now records that AC-APG-2's "any other entry fails
closed" is narrowed by the third admission path.

**Correction to ER #120's own account, recorded because it makes the defect worse rather than better:**
the ER states every classification is refused after a landed removal. Measured, `net-new` was
*accepted* — so the framework left exactly one open path, and that path recorded a deleted artifact as
one that does not yet exist, then froze the falsehood into the contract hash.

Spec: `specs/features/foundry/gate-integrity/retirement-grounding/` (workspace), authorized
`auth_seq 1`, `spec_sha256=6102dc33b4534b64…`.

### `/foundry:fleet` stops probing the retired control plane on every run — the infra discriminator is re-sourced from the stack-profile lock

**The one unmocked production probe of the retired session-context control plane in the whole workspace is gone.**
`derive_all` invoked a probe helper on every `/foundry:fleet` invocation, which shelled out to the
retired status command. All three imports of the retired posture module — `derive_infra`, the probe helper,
and (the one a reader scanning `derive_*` functions misses) the module's own `--selftest` — are gone,
and the helper itself is deleted.

- **The `infra` discriminator is re-sourced from the committed stack-profile lock**
  (`resolve_lock(project_dir)` + `profile_kind: infra`) instead of a live session probe. This is a
  genuine, disclosed meaning change: `infra` is now **project-scoped, not session-scoped** — every
  session row in an infra-profile project reads `infra: true`, not only the invoking session's own
  row, because the source no longer varies by session. Nothing downstream gates on it; it is a display
  discriminator.
- **The posture field and `break_glass` are REMOVED, not renamed.** With the posture concept itself retired,
  a renamed field would be permanently null and, under the roster's own default-deny rule, permanently
  rendered as attention on every row forever. Removed from the machinery record, the `KNOWN_SAFE`
  default-deny table, `is_field_clear`'s signature (no longer accepts a `break_glass` keyword), the
  roster's `deny()` helper, and both roster selftest fixtures.
- **`resolve_lock` raises `StackProfileError` on every failure it detects, including a tampered content
  sha256 pin — the call site now catches it and distinguishes two failure states** rather than letting
  either escape: no lock at the project dir ⇒ `infra` false, `source_unavailable`; a lock present but
  unresolvable ⇒ `infra` false, `degraded`, carrying the resolver's own message. Both name the lock.
  `derive_all` resolves the discriminator exactly once, before its per-session loop — the same position
  the removed probe resolved at — so an unwrapped call there would have taken the whole roster down
  on a single tampered pin rather than degrading one field.
- **First pytest coverage for `scripts/foundry-fleet-session-machinery.py`** (`tests/test_fleet_session_
  machinery.py`) — the two fleet modules had none before this atom, which is how the live status probe
  exec survived unnoticed in a production path this long. The module's own `--selftest` still runs
  clean (`FLEET-SESSION-MACHINERY-SELFTEST-GREEN`) but is not treated as a substitute.
- `blast_radius` stays inert (no live call site supplies `blast_tier`); this atom neither fixes nor
  worsens that.

Spec: `specs/features/foundry/fleet/infra-discriminator-regrounding/` (workspace), authorized
`auth_seq 1`.

### The retired posture module is deleted

**The framework's last hard dependency on the retired CLI is gone.** The posture module
shelled out to the retired status command and, with that CLI absent from `PATH`, fail-closed to `REFUSE` — refusing
every infra mutation on any machine without that binary. The two sibling atoms above severed every
consumer first; this atom deletes the now-unreferenced module itself.

- **The retired posture module and its dedicated test file are deleted outright.**
- **The `not_invoked` entry naming the deleted script is removed from both permission-floor mirrors**
  (`cli/permission-floor.json`, `docs/permission-floor.json`), which remain byte-identical.
- `docs/glossary.md` needed no edit — the prose-decoupling atom above already removed the retired-framework entry.
- A whole-tree, no-allowlist sweep confirms the module's identifier now has zero occurrences in
  either spelling anywhere in the shipped tree.

Spec: the posture-retirement atom in the workspace corpus, authorized
`auth_seq 1`.

## v1.5.0 — 2026-08-14

**`create-agentic-workspace` 0.4.2 → 0.5.0.** The wizard's own code is unchanged, but what it *writes*
moves by one line: `cli/permission-floor.json` is the package's bundled map, so a newly scaffolded or
reconciled workspace receives one additional `allow` rule (for the read-only module below). The tarball
therefore bumps for its own sake as well as for the marketplace pin it embeds — an unpinned
`npx create-agentic-workspace` would otherwise keep scaffolding the previous floor. An earlier draft of
this entry claimed the wizard was untouched; a later one claimed the package did not move. Both were
wrong in the same direction, and the release suite is what settled it.

### The autonomous driver gets a clock, and "is there work?" stops being a judgement

`/foundry:mode-autonomous` already declared itself a wrap over native `/loop` + the release-wave
Workflow + the native floor. It was correctly designed and it ran **once in thirty days across seven
products**, because it said *what* to compose and never said when to wake, what a tick does, or when
there is nothing to do. The 30-day mining found the binding constraint and it was not correctness:
**37 of 52 resumes were the agent stopping silently after finishing work**, and ~37% of operator turns
were the operator being the runtime — scheduler, clock, merge button. Correction ran 1.7-3.8%.

This adds the missing half as a delta to that skill plus one resolution module, and it adds **no gate,
no ledger and no tracker**. `scripts/foundry_command_deck.py` composes three shipped derivations rather
than forking them — `load_release` (slug-only, containment-checked resolution), `derive_run_state`
(per-atom authorization re-derived through `foundry_authz`, plus the dependency gate) and
`compute_wave_plan` (wave grouping *including* declared-write-path overlap, so two atoms that touch the
same tree never start concurrently). The genuinely new part is small: the in-flight listing, the wave
barrier applied to a ready-set, and four predicates.

**The two questions the driver got wrong are now computed, not judged.** `ready_set()` answers "what may
I start" and `is_idle()` answers "is there anything to do" — idle **iff** the ready-set is empty AND no
worker is running, driven over all four corners. An agent asked to judge whether a quiet tick is really
quiet gets it wrong in both directions: halting while work waits, or inventing work to look busy. The
first draft of this criterion was invocation-scoped and therefore *authorized the silent halt it was
written to abolish* — an atom becoming ready on a later tick had no starting obligation, and the idle
rule then mandated stop-forever-with-work-waiting. Caught at review; the criterion is now
tick-independent by construction, with no cursor and no seen-set anywhere in the module.

**The auto-merge grant is RESTORED** (operator decision 2026-08-13), superseding the withdrawal
language in the skill, and bounded by the shipped `foundry-git-discipline.sh` clause rather than by
anything new: `--admin` stays blocked outright and a plain merge needs every check passing. Landing
evidence must be an **affirmative** success conclusion from the forge for the head commit — an absent,
empty, pending, `neutral` or `skipped` conclusion is not evidence, and neither is anything the worker
reports about its own work. The first draft constrained only where the evidence came *from*, which made
it satisfiable by `neutral` — weaker than the hook beside it.

**Escalation is a closed two-member set**, which is the atom's whole reason for existing: dispatched
workers cost 0.22-0.54 operator interventions per 100 turns and **decks cost 10.66-12.07**, recorded as
*"the deck became the inbox."* Of the three standard ambient-agent HITL patterns the driver keeps
**notify** and does not offer **question** or **review** as standing surfaces.

Also carried, each from an observed failure in one 12-hour run: merged is not applied (an atom with a
live surface is not complete while `deploy-status` reports it stale or not rolled); hand the operator
exactly one self-contained command with its preconditions verified first, naming which guard refused it;
and verify the outcome against the world rather than against a report of success.

**Six atoms were planned and five were dropped before any code** — two retracted at review as custom
gate engines, which no mainstream delivery tool ships and which this repo deliberately does not, two
because the capability already ships (the native Task graph; `deploy-status`' STALE/NOT-ROLLED cross-check), and one
with the operator's no-new-gate-machinery decision. The records are in `.foundry/decisions/`.

**Found while building, and worth a separate look:** **10 of the workspace's 15 release manifests are
refused by `foundry_release.load_release`** — every ADL-era one carries top-level fields the validator
rejects. The loader is real and used (5 do load), so this is corpus drift rather than a dead schema.
This release's own manifest was fixed; the other nine were not touched.

**Security review:** the diff adds one read-only derivation module, its tests, prose in a skill, **and a
permission-floor `allow` entry with its digest pin, its bundled CLI mirror, and the differential corpus**
— named here because the map edit is the part of this change most worth a reviewer's eye.
`security-path-base` flags it on `^skills/`, by design — a SKILL.md is prompt-level executable surface.
The module writes nothing (asserted by a byte-level before/after over the whole fixture tree), the
merge-grant restoration is bounded by the existing hook and adds no new merge path, and manifest
free-text is neutralized wherever it is rendered or forwarded because the native Task tools bypass
PreToolUse.

## v1.4.2 — 2026-08-12

### A `create-agentic-workspace` release; the plugin tree is unchanged

This moves **`create-agentic-workspace` 0.4.1 → 0.4.2**. The plugin's own `scripts/`, `skills/`
and `hooks/` are identical to v1.4.1 — an adopter who runs only `claude plugin update` gains
nothing here. The version still moves because the tarball ledger keys the published CLI version off
`plugin_version`, and the marketplace pin is what carries the new CLI to `npx`. Said plainly rather
than implying a plugin-side change that is not in the diff.

Both fixes were found by *using* v1.4.1 — the first by reconciling this repo's own workspace, the
second by trying to run the test suite before pushing that fix.

**The reconcile's advisory report contradicted the write it had just made.** `--reconcile-floor`
classified permission drift *above* the write phase and printed the advisory report *below* it, so a
run that had just added 42 `allow` + 16 `ask` rules ended with:

```
permission-floor reconcile: added allow=42, ask=16, deny=0

Permission-floor report (advisory, 58 finding(s)):
  [ask-absent]   {"class":"ask-absent","rule":"Bash(claude plugin tag:*)"}
  [allow-absent] {"class":"allow-absent","rule":"…foundry-audit-prepare.py:*)"}
  … 56 more, every one of them just written
```

An operator cannot tell that from a write that silently failed — the output was convincing enough
that the write got re-verified against `git show HEAD:` before it was believed. The create path had
the same defect whenever it wrote `settings.json` itself.

The union classification's only consumer is that report, so it now runs where it is consumed: after
the write, describing the state the operator is left in. The reconcile's *own* classification stays
above the write and over the tracked file alone — consent has to be informed by what *will* be
written, which is a different question from what remains after. Verified against byte-identical
fixtures: 58 stale findings → 0, with identical `settings.json` written either way. Display-only.
`cli/test/run-orchestration.test.mjs` adds the first coverage of `runCli`'s ordering — every
primitive involved was already unit-tested and correct, and the defect lived in the sequence, which
nothing exercised. (#112)

**The test suite could not pass on a self-hosting checkout.** Two tests asserted `DOCTOR-GREEN` with
the doctor's project dir at `REPO_ROOT`. The `control-plane` probe walks *ancestors* of that dir for
a `foundry-project.json` naming the repo in `repos{}` — so the verdict depended on where the clone
sat on disk: green on a standalone CI checkout, permanently red on one nested in the workspace that
hosts it, which is how the framework is actually developed. Measured at `2 failed, 1640 passed`.

Green in CI and red on the maintainer's machine is the worst way for an assertion to be wrong: it
quietly retires "run the suite before you push", because once two failures are expected a real
regression arrives camouflaged among them. Both now run from a neutral temp project dir with
`CLAUDE_PLUGIN_ROOT` still the real tree — which is what `foundry-release-acceptance.py`'s own
AC-RELACC-3 doctor check has always done, so this converges the tests on the shipped gate's answer
rather than inventing one. A grep-shaped guard fails any future test that reintroduces the pattern.
No coverage lost — the hosted-repo detection has its own hermetic test. (#113)

**Security review:** not applicable — neither diff touches `.claude-plugin/`, `hooks/`, `skills/`,
`agents/`, dependency manifests, or any auth/secret/token surface; `security-path-base` reported
clean on both PRs without a review label.

## v1.4.1 — 2026-08-12

### Everything here was found by USING v1.4.0, not by reviewing it

Two of the four are in `create-agentic-workspace` (0.4.0 → 0.4.1) and reached it the only way they
could have: by running the tool against a real adopter workspace rather than reading it.


**The trust hand-off named a consent ceremony that does not fire.** `bootstrap-cli` R8 has carried
this as unverified since before the feature existed: does adding rules to an *already-trusted*
workspace re-prompt, silently activate, or require re-trust? It was dormant while the CLI never
mutated a trusted workspace's allow set. `--reconcile-floor` made it the main path, and the first
live run answered it — **silently activates**. 42 version-wildcarded `allow` rules took effect on
session restart with no dialog at all.

That made the CLI's own closing text false on exactly that path: *"the trust dialog is the consent
ceremony, and the `allow` rules take effect only after you accept it."* Consent did happen — the
rules were listed and confirmed — but at the CLI, not where the CLI said. The text is now
conditional: the scaffold path is unchanged, because there the dialog genuinely is the grant; the
reconcile path states that the workspace is already trusted and that the preview and confirmation
were the only consent moment there will be.

**Consent was asked before the plan existed** (ER #95). `runCli`'s `print()` pushed into an array
that `bin` wrote *after* the run returned, while readline prompts wrote in real time — so
`Write the workspace as previewed above? [y/N]` was asked against a blank screen, and the preview
scrolled past afterwards. The unseen material is exactly the security-relevant part: the
machine-scope writes **outside the target root**, and the 62 permission rules. Output now streams as
it is produced; the preview and the reconcile plan both precede the confirmation. This was cosmetic
until R8 was answered — now that prompt is the only consent surface on the reconcile path, which is
what moved it from an annoyance to a defect.

**A required merge check had a SIGPIPE race in its own version assertion** (ER #83).
`shell-parse-bash32` failed intermittently *before parsing a single file*: `bash --version | head -1`
under `set -euo pipefail`, where `head` closes the read end while the container is still writing. The
pipe is gone; the assertion it guards is unchanged.

**The doctor collapsed 58 findings into one row.** `check_permission_floor` semicolon-joined the
module's line list into a single ~4,000-character string — in the one probe whose entire job is
operator visibility, and v1.4.0's two new drift classes made it worse. Findings are now one per
line, indented under the check: widest line 226 characters.

## v1.4.0 — 2026-08-12

### `create-agentic-workspace --reconcile-floor` converges an existing workspace

`feat-foundry-adoption-permission-floor-reconcile`. The wizard already computed the whole answer for
an existing workspace and refused to act on it: it ships the floor as a bundled constant, reads the
target's effective rules, names every missing rule — then writes nothing, because settings.json goes
through the whole-file never-clobber plan (exists and differs, so `drifted`, so untouched). Five of
seven adopter handbooks are missing the entire floor as a result.

The new opt-in flag adds the rules the classifier named. Nothing is removed, nothing reordered, no
other top-level key touched. The delta is recomputed every run, so a second run is silent and no
ledger records what the filesystem already answers.

Three things worth knowing before using it:

- **The pin travels with the grants.** Every bundled `allow` rule is wildcarded across the plugin
  cache and is bounded only by the pinned marketplace `ref` the create path writes in the same file,
  in the same write. Six of seven handbooks carry no marketplace entry at all, so the reconcile
  **adds the pin when it is absent**, and **withholds the whole allow tier** when an entry exists but
  is unpinned — `ask` and `deny` still apply, being strengthening rather than granting.
- **The write set is the tracked file; the report is the union.** A floor rule carried only in the
  untracked `settings.local.json` reads as covered, so the tracked file would stay incomplete while
  the report said converged — and the repo would ship to every other clone and to CI without it.
- **It requires an explicit `--yes` when there is no terminal.** Yes-mode is otherwise inferred from
  a non-TTY stdin, which also waives the `--existing` basename ceremony; a piped invocation would
  have mutated the permission floor unattended.

The write is this CLI's first to a path that already exists, so none of the existing anti-clobber
machinery applied to it: `applyPlan` opens `O_EXCL` and refuses by definition, `confinedJoin` passes
an **in-root** symlink (and `.claude/settings.json` linked to `.claude/foundry-operators.json`
resolves inside the root — the file whose key membership alone mints an authorizer), and
truncate-then-write would lose the operator's permissions block and install pin on an interrupt. One
mechanism answers all three: confinement join, **link-level** stat, temp-in-`.claude`, rename.

Drift classification also moved above the write phase and above the `--dry-run` return. It had sat
after `applyPlan`, which meant `--dry-run` never classified the floor at all.


### The drift classifier could not see a third of the floor

`feat-foundry-onboarding-floor-drift-classification`. Both implementations of the permission-floor
drift comparison — `cli/src/permissionFloor.mjs` and `scripts/foundry_permission_floor.py` — checked
`ask` entries only for being **shadowed**, never for being **absent**. There was no `ask-absent`
class. Measured against a real adopter workspace, the tools reported 46 findings and were silent
about 16 more: every ceremony rule gone, with `/foundry:doctor` calling that dimension clean.

Three additions to the vocabulary, in both implementations:

- **`ask-absent`** — the missing third. An exact mirror of `deny-missing` against the `ask` tier.
- **`tier-conflict`** — every absence test was tier-scoped, consulting only the effective tier the
  map declares. A rule the operator deliberately placed in *another* tier reported absent while
  plainly present, which would invite a consumer to add a second copy. Now reported and the false
  absence suppressed. Which of two tiers governs is a precedence question this tooling deliberately
  does not model, so the double declaration is surfaced rather than resolved.
- **map shape validation** — the Node loader parsed and returned, with no `schema_version` and no
  tier check; the Python twin already refused an out-of-enum tier, so the two disagreed on what
  counted as a loadable map. Both now refuse.

Both new classes are **informational**: an absent `allow` means more prompting, never less, and an
absent `ask` is the same, so neither reaches the session-start banner. The actionable set is
unchanged.

`create-agentic-workspace` is unchanged in behaviour by this entry — it gains no flag and writes no
new file. What changes is what its drift report can SEE, which is the precondition for the
convergence write specified separately.

### The two implementations did not actually agree

They had always claimed to agree "by construction" on the shared subsumption rule. That claim was a
comment. It is now a **differential fixture corpus** (`tests/fixtures/floor-drift-corpus.json`): every
case runs through both classifiers and the two must name the identical rule set per class.

It found a real divergence on the first comparison. Python canonicalized rules — dropping a leading
interpreter word, expanding `~`/`$HOME`, folding away the `plugins/cache/<mp>/foundry/<ver>/`
segment — and Node compared literal strings. For the input that actually occurs in the wild, the
absolute version-resolved path the harness writes on ask-to-allow persist, the two disagreed:

```
effective  Bash(/Users/<u>/.claude/plugins/cache/agentic-foundry/foundry/1.3.1/scripts/foundry-doctor.py:*)
map        Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-doctor.py)
           python: covered        node: absent
```

So the CLI reported 42 rules absent that the doctor could see were covered. The fold is now ported
to Node, along with the **deny direction**, which refuses the fold and requires exact reach
equality — Node had been reusing the allow-direction relation there, strictly more permissive than
the twin. Blanket detection is likewise derived from the fold rather than from an enumerated set of
three spellings.

## v1.3.1 — 2026-08-08

### Two gate defects the v1.3.0 cut hit live

Both were found while shipping v1.3.0 and fixed directly rather than filed — this repo's own
workspace is the control plane, not an adopter, so an enhancement request here is a request to
oneself. Neither changes the CLI; `create-agentic-workspace` is unchanged since 0.3.0, and its
tarball bumps to 0.3.1 only because the plugin pin it embeds moved.

**`contract_sha256` was unstable across a RE-authorization.** The hasher read the contract-proper
region as-is while the writer canonicalized it to exactly one trailing newline. `authorize()`
records the first and asserts it equals the second, so any contract whose region ended in more than
one newline refused with `internal: contract_sha256 unstable across freeze` — a message that was
right that something was broken and wrong about where. A first authorization was immune (no
sentinel yet, so the whole file is already canonical); only re-authorization exposed it. Both sides
now canonicalize. Verified before changing anything: across 352 acceptance contracts, zero hashes
move, so no existing frozen authorization is invalidated.

Two Risks from the security review are closed rather than disclosed. Trailing newlines are **not**
universally semantics-free in YAML — a keep-chomped block scalar (`|+`, `>+`) makes trailing blank
lines part of the value, so two contracts with genuinely different frozen values could have shared
one signature. `validate_contract_bytes` now refuses chomping indicators outright, which restores
the premise as a fact about the format rather than an assumption about its authors. And the
post-freeze assertion had become unfailable now that both sides canonicalize — worse, it was blind
to the exact writer-side regression its own error message named. It now asserts a byte-level
property that can actually fail.

**The publish plan told the operator to push a branch that cannot be pushed.** It emitted a bare
`push origin main`, which a repo whose main carries branch protection with `enforce_admins` refuses
for everyone. During the v1.3.0 cut the tag pushed and main did not, leaving the release published
upstream while its commits were not on the branch. The plan now names the exact refusal text and
carries a commented fallback that routes through a PR — including the non-obvious consequence that
a squash landing rewrites the release commits, so the tag's commit will not be an ancestor of main.
That is harmless, because an install resolves the catalogue at the ref and the plugin at
`source.sha`, never via the branch — but an operator who does not know it will try to "fix" it.

**Security review disposition:** routed (the diff touches the front-authorization integrity core).
No Block; both Risks above closed in the same PR.

## v1.3.0 — 2026-08-08

### The front door now explains itself

`npx create-agentic-workspace` is the first thing a new adopter runs, and it asked questions it
never explained. The enumerated prompt rendered as `Stage mode (lean/scale): ` — the alphabet of
legal answers and nothing else — and its default was **structurally unreachable**: the suffix was a
mutually-exclusive ternary (`choices ? … : default ? … : ''`), so the one record declaring both a
choice list and a default could never display the default. Pressing Enter selected `lean` correctly
and silently. A real adopter stalled mid-wizard and had to read the CLI's own source to answer.

Every question now carries a `description` stating what the answer DOES, rendered above the prompt
and as an indented continuation in `--help`; enumerated questions get one line per choice; and the
suffix is additive — `Stage mode (lean/scale) [lean]: `. Booleans render `(y/n) [n]` rather than
`[false]`, and an empty-string default renders `[blank]` rather than nothing, so the reader can see
that Enter is both safe and pre-selected.

The `--gh-account` prompt got the most attention, because it is the only answer that writes outside
the project. It previously said just "blank to skip" while a non-blank answer wrote two global git
`includeIf` entries plus a per-account identity file. The first draft of the fix disclosed those
artifacts in config-key syntax and was **misread by this project's own operator as changing their
global identity** — which it does not do; the rule lives in the global file but fires only inside
the target folder. Copy that names the file without naming the scope of its effect is worse than no
copy. The shipped text leads with "your global git identity is NOT changed", and a mutation control
asserts that dropping that sentence while keeping the artifact list turns the suite red.

All eight prompt strings were reviewed and approved by the operator one record at a time.

Realizes ER #88 via `feat-foundry-wizard-prompt-disclosure` (13 ACs, 16 checkpoints, auth_seq=2).
Machine-scope writes were already disclosed in the pre-write preview; the residual gap was consent
ORDERING — the prompt is answered before the preview exists — so the disclosure moved to the prompt
rather than being duplicated into the preview.

**Security review disposition:** not routed. The atom touches no auth, secrets, or supply-chain
surface; `cli/src/identity.mjs`, the permission-floor writer, and `cli/package.json` are all
contract-denied and unmodified. The change is prompt text and its rendering.

**Known-unrelated:** two pre-existing `cli/test/core.test.mjs` failures in `scaffold.mjs`
path-confinement reproduce on a clean checkout of `main` on macOS and are untouched here —
`scaffold.mjs` is contract-denied for this atom.

## v1.2.2 — 2026-08-07

### Why this release exists: a shipped fix that never reached anyone

`create-agentic-workspace@0.2.1` was published from `v1.2.1` (2026-08-05). **PR #75 — the fix for
step 0 leaving a reader in a non-git directory without saying so — merged the day after.** So the
defect was fixed on `main` and every stranger following the README kept hitting it, because the
published artifact predated the fix. Found by running the clean-machine install pass in a fresh
container against published materials only: the scaffolded directory was not a git repo and the
handoff never mentioned `git init`. This is the same failure shape as the v1.0.0 re-pin — the branch
was checked and called done while the published artifact was wrong — and it is the reason the
clean-machine pass exists as a control rather than a formality. `cli/package.json` is bumped to
**0.2.2** so `npm-publish.yml` actually republishes; it skips any version already on the registry.

### The fork-rewritable gate definition is closed for both metadata gates

`btb-gates.yml` runs on `pull_request`, which GitHub evaluates **from the PR's merge ref** — so a
fork author's edits to the gate file took effect in the run grading their own PR, and a fork could
rewrite `security-path` to print PASS. `spec-link` and `security-path` now live in
`.github/workflows/btb-gates-base.yml` as `spec-link-base` / `security-path-base` on
`pull_request_target`, whose definition comes from the default branch (#77, #79). Both are
checkout-free and consume only API metadata, which is what makes that trigger safe; the workflow
contains no `uses:` at all and declares `contents: read` + `pull-requests: read`.

**Not closed, and deliberately not claimed as closed:** `shell-parse-bash32` checks out fork code,
so it stays on `pull_request` and remains fork-rewritable by design — moving it would trade a
gate-definition hole for a code-execution hole. Its residual control is a practice, bounded to a
correctness failure rather than a privilege escalation. `test_the_gate_jobs_are_split_by_trigger`
asserts the split structurally (trigger per file, job set per file, no `uses:` in the privileged
workflow, least-privilege permissions) and was mutation-checked both ways.

### The release gate could not see that a tag was missing upstream

`tag_pin_coherence` proves the pin is coherent in the **local** object store; nothing hermetic could
see that the tag was absent upstream or resolved elsewhere. That blindness published twice in one
day when the F3 reset deleted tags while every local check stayed green. Adds
`published_tag_coherence` + `--verify-published`, appended to the publish plan **after both pushes**
(#76). It cannot be folded into `--verify-tag`, which by design runs before the push. Fail-closed: a
transport failure refuses rather than passing.

### Docs that were wrong on a public repo

`docs/merge-floor.md` shipped a copy-pasteable `foundry_tier_preflight` invocation naming the
pre-split contexts — an adopter following it would have configured required checks that never
report. Both it and `README.md` also still documented **`Lane: light` in the PR body** as a way to
claim the light lane; that path was removed in the tier-A hardening precisely because a PR body is
author-written, so a fork could self-declare the lane. The docs were advertising a removed bypass.
Now label-only, with the guarantee sized honestly: discretionary, but no longer *self*-asserted by
an outside contributor.

### The `source.sha` decision, recorded (#80)

Kept, and re-grounded on the vendor docs rather than on the prior framing: **`sha` outranks `ref`**
at install time, and since Claude Code v2.1.141 a deleted ref does not block an install whose sha
resolves. So the catalogue resolves at the ref and the plugin installs at the sha, which makes
"`source.sha` names the tag's first parent" structural rather than a caveat — a commit cannot contain
its own hash. Written up in `skills/cut-release/SKILL.md` § *The install pin*, including a residual
documented as **DO NOT FIX**: the installed tree carries an earlier sha in its own manifest, which is
inert and unfixable by construction.

### Also

- **Tier-A hardening** (#71): the merge-floor tier is derived from live protection state instead of a
  hardcoded literal that was true when written and false the moment the repo went public; the review
  label is bound to `(head, base)`.
- **npm attestation check** (#74): polls for registry propagation instead of failing a correct publish
  on a race.

### Security review

Every atom in this release carried a security review. #71, #77, #79 and #80 each touched
`.github/` or `skills/` and cleared `security-path` with a head-bound review label. No Blocks
outstanding.

## v1.2.1 — 2026-08-06

### `create-agentic-workspace` publishes to npm over OIDC trusted publishing

- **What this release is for.** The pre-session bootstrap CLI had never been published, so
  `npx create-agentic-workspace` — **step 0** of the documented setup path — 404'd for every reader.
  This is a patch release whose purpose is to fire `.github/workflows/npm-publish.yml` and publish
  `create-agentic-workspace@0.2.1`. The plugin content is unchanged from v1.2.0 apart from the
  publish machinery and this bump.
- **Trusted publishing, not a stored token.** The bootstrap-CLI spec's R9 obligation said
  `npm publish --provenance`, which implies a long-lived `NPM_TOKEN` in repository secrets. npm's
  OIDC trusted publishing went GA 2025-07-31 and is now the recommended path: no credential to leak
  or rotate, the repository→package binding enforced by npm rather than by whoever holds a token,
  and provenance generated automatically (the flag is redundant). R9's *intent* — an attested
  publish, verified — ships in full; its literal 2024 shape deliberately does not.
- **The attestation is verified, not inferred.** After publishing, the workflow asserts the registry
  reports a non-empty `dist.attestations` for the version just published and exits non-zero when it
  is absent. R9 named `npm audit signatures`, which verifies *installed dependencies* — this package
  has none, so that check would have been vacuous.
- **Ref-binding, twice.** npm's trusted publishing binds owner + repo + workflow + environment but
  **not a ref**. The workflow conditions the publish on `github.ref_type == 'tag'`; the
  `npm-publish` GitHub Environment independently admits `v*` tags only. Without either, a
  `workflow_dispatch` on any branch could publish unreviewed code with a *truthful* attestation.
- **Security review:** performed at spec time and again on the PR diff (2026-08-04); no Blocks. Three
  findings fixed pre-merge — `$GITHUB_OUTPUT` injection via unvalidated manifest name/version, the
  vacuous `npm audit signatures` check, and the missing ref condition.
- **The bootstrap, recorded not hidden.** npm cannot configure a trusted publisher for a package
  that does not yet exist, and has no PyPI-style pre-registration (`npm/cli#8544` is open) — so the
  first publish cannot use OIDC. The name was claimed on 2026-08-06 by a `0.0.0` placeholder
  carrying no real code, published from an **interactive passkey-authenticated session**; no
  automation token was created or stored. That placeholder is **deprecated on the registry**
  (verified). Two consequences worth stating: npm sets `latest` on a package's *first* publish
  regardless of `--tag`, so `latest` pointed at the placeholder until this release moved it; and
  `0.0.0` is permanent, so an explicit pin to it resolves an unattested artifact forever.
  Follow-up: set the package's npm publishing access to **require the trusted publisher**, which
  disables token publishes for good.

## v1.2.0 — 2026-08-04

### `--verify-tag` accepts GitHub's port-443 SSH host (fix, found by dogfooding the cut)

- **The defect, one release after its own atom shipped.** `feat-foundry-verify-tag-ssh-alias-resolution`
  taught the tag-pin coherence check to resolve ssh-config **host aliases** through `ssh -G`, then
  compared the result against the single literal `github.com`. So it resolved the alias correctly and
  then rejected the answer: an operator whose `~/.ssh/config` points at **`ssh.github.com`** — GitHub's
  own SSH endpoint on port 443, and the configuration GitHub's documentation *recommends* for networks
  that block port 22 — had every coherent release convicted as `TAG-PIN-INCOHERENT`. Found by running
  the check on this very release cut.
- **The fix** compares against a **closed two-element set** `{github.com, ssh.github.com}`, verified
  against GitHub's own "Using SSH over the HTTPS port" documentation (2026-08-04). Deliberately not a
  `.github.com` suffix match — that would admit an attacker-shaped `evil.github.com` if DNS or ssh
  config were ever hostile, and confirming the pin was verified against the repo an install actually
  fetches from is the whole purpose of the check. A negative control asserts three lookalike hosts stay
  refused, and the positive case reddens against the pre-fix comparison.

**The onboarding wave.** Twelve atoms realizing
`intake/er-onboarding-wizard-and-permission-floor.md` end to end, plus the light-lane fixes that
rode with them. The wave's organizing finding is structural: **`/foundry:init` can never scaffold
its own permission floor** — a model editing its own confinement is classifier-denied (confirmed
live). So the floor must exist *before a session does*, which makes the Claude session a **step**
rather than the entry point, and introduces a pre-session bootstrap CLI as phase 0. Every atom below
went through the factory: front-authorized, implemented on its own branch, security-reviewed where
it touched a flagged path, and merged through the floor.


### `/foundry:init` stops prescribing settings writes it cannot perform (feat-foundry-init-slimming, AC-INS-1..8)

- **The bug:** an empirical classifier sweep confirmed a model editing its own confinement is
  hard-denied — so `/foundry:init`'s `.claude/settings.json` writes (plugin/marketplace
  enablement, the git-identity jail bootstrap, the `statusLine` wiring, the native Bash sandbox
  enable) were prescribing a write an agent session can never actually perform. Every adopter who
  reached those steps met a denial where the skill promised a write.
- **The fix:** all four steps become delimited, machine-checkable **VERIFY-ONLY** regions — read
  the artifact, report the verdict, and either **REFUSE** with a pointer (where
  `[[feat-foundry-bootstrap-cli]]` actually owns the write: plugin enablement, commit identity) or
  **REPORT-ONLY** + `no shipped writer` (the four artifacts nothing ships writes: the `statusLine`/
  `subagentStatusLine` wiring, the sandbox enable, the `gh` jail's authentication, and the
  `GH_CONFIG_DIR` session-env carrier). A new closing step 14, the **hello-loop**, walks the
  operator through one toy atom end-to-end (intake → spec-review → authorize → dispatch → merge,
  with the one-keypress authorize ask explained as it fires) and cleans up after itself. A new
  `## What init verifies — and what it no longer does` section states the skill's own honest
  tiering, including that init **still writes** three artifacts
  (`.claude/foundry-operators.json`, `.foundry/stack-profile.lock`, the `.gitignore` managed
  block) — it is not "purely conversational".
- **Strictly narrowing.** Steps 1, 3, 5, 6, 7, 8, 9, 10 and 13 keep their numbers and stay
  byte-identical; `scripts/foundry-bootstrap.sh` and both statusline wrapper scripts ship
  unchanged. `docs/QUICKSTART.md` gains a `## Before your first session` section naming the
  pre-session bootstrap's writes, both `gh`-jail security caveats, and a per-artifact coverage
  table for the four artifacts nothing ships owns; `docs/troubleshooting.md` gains a matching
  symptom-first entry. New `tests/test_init_slimming.py` (region/tiering/step locks plus a
  negative control per lock class) and three new `tests/test_docs_claims.py` cases.

### Docs-truth reconciliation: an overstated enforcement claim, a misattributed env var, and the spec-path shape (feat-foundry-docs-truth-reconciliation, AC-DTR-1..5)

- **`skills/id-sync/SKILL.md` no longer claims never-force-sync is MACHINE-enforced** — nothing in
  the tree observes a `--force`/`--prune` past the realization read (`force`/`prune` do not occur in
  `foundry_realization.py`). The frontmatter `description`, the `never-force-sync-blindly` heading,
  and its anti-pattern bullet now say plainly it is **not machine-enforced**, and name what actually
  is: `derive_realization_verdict` computes a **machine-derived** verdict over evidence `id-sync`
  itself **records** — an observation + incident trigger, **not a merge block** — matching the house
  form `skills/id-promote/SKILL.md` and `skills/id-impact/SKILL.md` already ship.
- **`docs/troubleshooting.md` no longer credits `FOUNDRY_PLUGINS_DIR` with moving the plugin cache.**
  It is read in exactly one shipped file, `scripts/foundry-fleet-doctor.py`, only to choose where
  **fleet-doctor** looks up `installed_plugins.json`. The false parenthetical beside
  `rm -rf ~/.claude/plugins/cache/` is removed (the command itself is unchanged); `docs/QUICKSTART.md`
  gains the missing honest note in its "Where things live" table.
- **Eleven spec-path mentions across `README.md`, `docs/QUICKSTART.md`, and two how-to guides now
  carry the `<product>` segment** the shipped `derive_area` projection actually indexes
  (`specs/features/<product>/<domain>/<capability>/`), matching the shape `context/feat-spec-template.md`
  and `skills/intake/SKILL.md` already document.
- **`tests/test_docs_claims.py`** gains structural (never substring-in-joined-text) pins for both
  corrections plus the path shape, each with a negative control proving the check convicts a
  reintroduced claim, a de-scoped env-var mention, a shortened path, and a slice-scoping bypass —
  and an additive-only guard proving every pre-existing case in the module is still defined with a
  byte-identical body.

### `release-wave.js` honours the Workflow-runtime script contract (feat-foundry-release-wave-workflow-syntax, AC-RWS-1..4)

- **Fixed a Workflow-runtime SyntaxError.** The native Workflow runtime extracts `export const
  meta` and wraps the REMAINING script body in an async function, which makes an `export`
  **declaration** inside that body a SyntaxError (top-level `return` statements stay legal — they
  become ordinary function returns once wrapped). `workflows/release-wave.js` carried four stray
  `export function` declarations (`normalizeEvidence`, `dedupKey`, `consolidateFindings`,
  `assembleReviewResult`, inside the RFH-PURE block) alongside `export const meta`; the sibling
  `workflows/spec-audit.js` has zero and runs fine. The fix drops the `export` keyword from those
  four declarations — file-private now, called only from inside the same file — with every body,
  parameter list, comment, and in-file call site byte-identical to the merge base.
- **Two new locks in `tests/test_workflow_export_shape.py`.** A **wrapper-simulation oracle**
  reproduces the runtime's own transform (excises the meta declaration by a balanced-brace scan
  over an elided view, embeds the remainder in `(async () => { ... })`) and checks the transformed
  artifact under a real parser (`node --check --input-type=module`), asserting on exit status
  only — `workflows/spec-audit.js` is the untouched positive control, proving the oracle tests the
  export rule and not merely rejecting every workflow file. A **Node-free structural sole-export
  scan** computes the same elided view, collects every whole-word `export` token by position, and
  asserts the collected list is exactly `[export const meta]` — six negative controls (four must
  FAIL, two must PASS, including a quote-bearing regex-literal control) prove the scan is not
  vacuous. The oracle's two cases are `pytest.mark.skipif`-gated on `node` per function; the
  structural scan is never skip-gated, so it runs on a Node-less machine too.
- **`ci.yml:41`'s existing `node --check` step is unchanged and is not the fix** — it exits 0 on
  the defective file today (measured), which is exactly why the wrapper-simulation oracle exists as
  a separate, stronger lock. `tests/test_review_fanout.py`'s docstrings are reconciled to no
  longer describe the four functions as *exported* (they are file-private after this atom); its
  own assertions and RFH-PURE-block extraction are unchanged.

### The governed-repo attach flow ships: attach-existing and create-new (feat-foundry-wizard-attach-repo-flow, AC-WAF-1..9)

- **`scripts/foundry_repo_attach.py` is the write half of the registry** — the `mr register` /
  `nx import` shape, as a reusable flow module the pre-session bootstrap CLI hosts. Every field
  (source, local path, registry key, role, description, default branch) is collected in a pinned
  order, defaulted where derivable, and **confirmed before anything is written**; every field
  carries a flag twin so a fully-flagged `--yes` run completes with zero stdin reads, and a
  required value with no flag is a named refusal under `--yes` — never a silent default.
- **Validation runs before any byte is written**, decided by the **shipped**
  `schema/foundry-project.schema.json` and the **loaded** `foundry-prepublication-leak-scan.py`
  admitted-remote-form predicate — never a re-implementation — over the whole prospective document
  under a **monotonicity** rule (a pre-existing schema defect is reported, never blocking; any
  *new* error refuses). This flow's own narrowings: a floored + never-auto-transformed registry
  key, a refused password-bearing source (the manifest is a **committed** file), C0/C1 refused in
  `path` **and** `description`, confinement against every governed root (duplicate path, nested
  inside, or containing an existing repo), and a `tracked` target.
- **The preview shows the exact row, the exact gitignore bytes, and the reconcile plan** before
  the write, rendered through the registry's own sink; a declined confirmation and `--dry-run`
  each leave both files byte-identical.
- **The pair lands atomically, gitignore line first, row second** — temp-in-target-directory +
  `fsync` of file and directory, mode preserved, symlink target refused, a pre-image hash
  re-verified immediately before every rename so a concurrent writer is reported, never clobbered.
  Rollback (triggered by a reconcile failure outcome or an exception, never by a `finding` alone)
  mirrors the order, restoring the row first; a completed clone and a `gh repo create`d repository
  are the two **uncompensated** effects, always named as an orphan/undeclared checkout in the
  report, never deleted.
- **`create-new` confirms the creation first**, then runs `gh repo create` (create-then-view,
  never `--clone`), binds the row from `gh`'s **structured** `repo view --json` output rather than
  the typed argument, and falls through into the same attach path — one implementation writes the
  pair. `gh` is the only network-capable subprocess this module spawns.
- **Reconcile happens only through the sibling's imported callable** (`foundry_repo_fleet.reconcile`,
  called by identity), entered only after the pair is durably on disk, with `rows` equal to exactly
  the new row **read back from the manifest file on disk** — never the in-memory values this flow
  collected. This module executes no `git` command of its own.
- `tests/test_repo_attach.py` drives the real module over materialized `tmp_path` workspaces:
  local bare-repo remotes, a fake `gh` on PATH with captured argv and scripted `--json` output,
  fault-injected atomic-replace/TOCTOU scenarios, and byte-level before/after comparison of both
  files.

### The pre-session bootstrap CLI: `npx create-agentic-workspace` (feat-foundry-bootstrap-cli, AC-BCL-1..11)

- **`create-agentic-workspace` ships as a new, zero-dependency npm package rooted at `cli/`** — the
  ER's finding is structural: `/foundry:init` can never scaffold its own permission floor (a model
  editing its own confinement is classifier-denied), so the floor must be written **before a
  session exists**, in the operator's own terminal. `npx create-agentic-workspace` walks
  name/dir → greenfield-vs-existing → git/GitHub identity → stage mode → the permission
  conversation, previews every file **and** every capability it will declare before the first
  byte, then writes and stops.
- **It declares; it never grants.** The plugin's reviewed three-tier `docs/permission-floor.json`
  is emitted verbatim (bundled as a byte-identical mirror, `cli/permission-floor.json`) into the
  new workspace's committed `.claude/settings.json`, alongside `extraKnownMarketplaces` and
  `enabledPlugins` single-sourced from `cli/package.json`'s `foundry` pin block. The marketplace
  entry is a pinned literal (`autoUpdate: false` — the floor's rules are version-wildcarded, so
  auto-update would be a standing grant over unseen plugin versions); the written file's top-level
  key set is closed, and `statusLine`/`sandbox`/`hooks`/`apiKeyHelper`/`env`/`mcpServers`/
  `additionalDirectories` are never emitted at any nesting level. The CLI never runs `claude`,
  never accepts the workspace trust dialog, and never writes under `$HOME/.claude/`; the exit line
  explains the trust hand-off and directs the operator to `/foundry:doctor`'s permission-floor
  check afterward — the one adopter-side check that compares against the **installed plugin's own**
  copy of the map rather than the npm tarball's.
- **Absorbs `foundry-bootstrap.sh`'s out-of-session identity wiring**, proved differentially equal
  to the shipped script across four artifacts (global git config listing, the per-account include
  file's path and bytes, the repo-local `useConfigOnly` line, and the `.claude/gh-identity`
  marker). The optional `gh api user` probe is bounded (one call, timeout, its own `GH_CONFIG_DIR`
  jail, five token/host variables stripped), discards on any login mismatch, and persists no probe
  output beyond the confirmed name/email.
- **Scaffolds a closed, seven-file, schema-valid workspace seed**, and re-running is a
  **reconcile-with-drift-report** (the `terraform init` posture): a managed path that is absent is
  created, one that matches is left untouched, and one that exists and differs is reported
  `drifted` and **never overwritten** — never-clobber is unconditional, on every path and in every
  mode, including `--existing` against a foreign, hand-authored `.claude/settings.json` (reported
  drifted, never merged). The permission-drift half of the report reuses
  `[[feat-foundry-doctor-permission-floor-check]]`'s eight-class vocabulary and its `covers()`
  subsumption relation, kept in agreement with `tests/test_permission_floor_map.py::_subsumes` on
  a shared row table so the two matchers cannot diverge silently.
- **Supply-chain posture, stated honestly.** Zero third-party dependencies, `scripts` closed to
  `{test}` (no lifecycle hook of any kind), every `import`/dynamic `import()` a `node:` builtin or
  a relative path (statically decidable), and no network module anywhere in the import closure —
  the only reachable egress is the one bounded `gh` probe. Every control here is a **build-time**
  check over the source tree; it does not attest the published tarball. `tests/test_bootstrap_cli.py`
  drives the package's own `node --test` suite as a subprocess (no CI workflow edit) plus seventeen
  mutation negative controls, one per invariant class.

**Security review (PR #61) — remediation disposition.** A separate-context floor-#3 review returned
2 Blocks + 6 Risks over the new supply-chain surface. **Both Blocks fixed:**

- **B1 — the marketplace pin floated.** The emitted `extraKnownMarketplaces` entry carried
  `{source, repo}` and no `ref`, so an adopter's *first* marketplace resolution followed the default
  branch — and because the floor's allow rules are version-wildcarded
  (`cache/*/foundry/*/scripts/…`), that turned the operator's single trust acceptance into a standing
  grant over whatever code the resolution delivered. It is the same floating-pin defect
  `autoUpdate: false` guards the *later* fetches against, left open on the first, and strictly weaker
  than the pinned manual path `docs/QUICKSTART.md` already documented. The entry now carries
  `ref: v<plugin_version>`, single-sourced from the `foundry` pin block per AC-BCL-4(b) (contract
  v1.2). Worth recording *why* CI was green: three assertions pinned the **unpinned** shape, so the
  checkpoint passed precisely *because* the fix was missing, and applying it turned them red. Two new
  controls (`o`, `o2`) now redden on a dropped ref and on a wrong one.
- **B2 — a dangling symlink at a managed path escaped confinement.** `fileBytesEqual` tested with
  `existsSync`, which *follows* symlinks and so reported `false` for a dangling one; the row was
  classified `create` and `writeFileSync` followed the link, landing the write outside the
  physically-resolved target root — reachable at `$HOME/.claude/settings.json`, which no trust dialog
  gates. On that one path the CLI stopped declaring and started granting. Now `lstat`-based, so any
  existing entry (dangling symlink included) is `drifted`: reported, never written; the write itself
  additionally uses `O_EXCL`. New control `p` asserts at the outcome level that nothing appears at the
  link target — and was verified by mutation to fail against the pre-fix code.

**Risks fixed:** R1 — the `gh` binary name is a string literal again, not `env.FOUNDRY_TEST_GH_BIN || 'gh'`
(that seam let anything controlling the environment choose the spawned binary, `claude` included, making
the "child-process set is closed to `{git, gh}`" claim false; it was also dead code). R4 — the assertion
guarding "reads no plugin-cache path" was **vacuous**: a three-arm `or` whose last arm matched the
substring `map.`, which the guarded file always contains. Replaced with a structural check that
balanced-brace-extracts the cache-walking function and requires every `fs.*` call inside it to be
read-only, plus a pin on the reader set; the underlying stat calls are now `throwIfNoEntry`-guarded so a
broken symlink in the operator's plugin cache can no longer turn a completed scaffold into a stack trace.
R5 — the scaffolded `.gitignore` now ignores `/.claude/settings.local.json`, so a fresh workspace cannot
commit ungated local grants (the managed block stays byte-identical to the shipped applier; the line is
added outside it). **Residuals (recorded, not fixed):** R2 — an identity-path refusal still occurs after
`applyPlan`, so exit 1 there leaves a scaffolded tree with git identity unwired; R3 — the per-account
`gh` config jail directory is created by the parent and is not in the preview's enumerated
machine-scope writes; R6 — the `.claude/gh-identity` marker is written outside the plan/preview
machinery and overwrites a differing pre-existing marker.

### `--verify-tag` resolves ssh-config host aliases before the `source.repo` cross-check (feat-foundry-verify-tag-ssh-alias-resolution, AC-VTA-1..5)

- **The bug:** `tag_pin_coherence`'s `source.repo` cross-check stripped one of exactly three literal
  prefixes (`git@github.com:`, `https://github.com/`, `ssh://git@github.com/`) before comparing to
  the marketplace pin. An operator whose `origin` remote uses an ssh-config **host alias**
  (`git@personal-github:owner/repo` — the shape the shipped identity-isolation practice produces)
  matched none of the three, so a perfectly coherent release printed `TAG-PIN-INCOHERENT`.
- **The fix:** for an **ssh-shaped origin** (transport `ssh`, host passing a conservative
  `^[A-Za-z0-9._-]+$` charset gate), the host is resolved through `ssh -G <host>` — OpenSSH's own
  config resolver, which prints the effective configuration and exits, contacting nothing — and
  equivalence becomes *(resolved host, owner/repo path)* instead of the literal prefix strip. A
  genuinely different repository still refuses (the negative control). The `https` path is
  untouched and keeps today's case-sensitive prefix strip byte-for-byte (scoping this atom strictly
  to the ssh-alias defect, not a general case-insensitivity widening).
- **Strictly non-weakening / fail-closed.** Every resolver failure — `ssh` absent, non-zero exit,
  timeout, no `hostname` line, an empty-valued `hostname`, or a charset-violating host (never handed
  to `ssh` at all, closing an argv-injection shape by construction) — falls back to the shipped
  strict comparison. The new resolve timeout is a named module constant,
  `SSH_RESOLVE_TIMEOUT_SECONDS = 30`, mirroring the module's existing `git()` helper timeout and
  bound by reference so a test can prove the real, unmocked `subprocess.run` path actually enforces
  it against a deliberately slow fake `ssh`. A dependency-injected `resolver=` keyword-only seam on
  `tag_pin_coherence` (defaulting to the real `ssh -G` implementation) follows the module's existing
  `acceptance_fn` / `er_state_fn` / `suite_runner` convention; `main()`'s `--verify-tag` CLI path
  injects no resolver, mirroring the existing never-inject guard on the `cut_release` path.
- **No network call is added**, verified structurally over the module's parsed AST rather than over
  source-text substrings: the literal argv-head strings passed to `subprocess.run` are unchanged
  except for the one new `ssh` head, no call carries a truthy `shell=`, and no network-capable
  symbol (`socket`, `urllib`, `http`, `requests`, `ssl`, `asyncio.open_connection`) is referenced.
- **`tests/test_tag_pin_coherence.py`** carries the first coverage of the `source.repo` cross-check
  in either direction (it had zero coverage before this atom), including the real, unmocked `ssh -G`
  timeout case and a `HOME`-scoped `~/.ssh/config` end-to-end case that reports NOT-RUN rather than
  passing vacuously when the local OpenSSH build or environment cannot support it.

### `/foundry:doctor` gains a permission-floor drift check (feat-foundry-doctor-permission-floor-check, AC-DPF-1..8)

- **The doctor's new `permission-floor` probe** (the seventh probe, taking the shipped tree from
  six to seven) compares the workspace's EFFECTIVE permission configuration — the union of
  `permissions.{allow,ask,deny}` read from BOTH `.claude/settings.json` **and**
  `.claude/settings.local.json`, origin-tracked — against the shipped `docs/permission-floor.json`
  and reports drift in eight ranked classes: `blanket-allow`, `ask-shadowed-ceremony`,
  `ask-shadowed`, `deny-missing`, `settings-unreadable`, `stale-plugin-path`, and the informational
  `allow-absent` / `unclassified`. This discharges R6 of the permission-floor map: the harness's
  ask-to-allow persist option writes an `allow` into `.claude/settings.local.json` with no second
  trust dialog, so the **permission-floor probe** is what notices when a front-authorization
  ceremony has been silently shadowed.
- **Report-only, never auto-fixed, and never RED on a mismatch** — a mismatch is a new fourth
  doctor outcome, `advisory`, distinct from `ok`/`skip`/failure. RED (the only outcome that fails
  the operator-invoked run) fires only on a schema-invalid `docs/permission-floor.json`.
  `--session-start` stays fail-open and now also prints its `WARNING:` banner on an advisory-only
  run, filtered to the actionable finding classes plus one informational count line.
- **Read-only and non-disclosing.** `scripts/foundry_permission_floor.py` is a pure comparison
  module: only `permissions.{allow,ask,deny}` are ever parsed, retained, or emitted; every other
  settings key (`env`, `apiKeyHelper`, etc.) is untouched. An unreducible (`unclassified`) rule is
  reported by tool-name prefix, origin file, and count — never by its body.
- **`tests/test_permission_floor_check.py`** is the live seam: a materialized negative-control
  fixture per finding class (including the live workspace's own shadow spelling), a fail-open
  control per failure mode, and a cross-atom conformance table proving this module's `covers()`
  agrees with the sibling map suite's `_subsumes()` on a shared table of rules.

**Security review (PR #60) — remediation disposition.** A separate-context review pass returned
0 Blocks + 9 Risks. **Applied:** R1 — the `blanket-allow` finding line now renders the
folded/canonicalized rule, not the raw settings-file text, closing a path where an arbitrary
free-text prefix ahead of the plugins/cache segment (which the fold otherwise discards) would
have been emitted verbatim; R2 — `_tool_prefix` no longer falls back to the entire rule body when
a rule carries no `(`, so a paren-less secret-shaped rule (an AWS-key-ID-shaped bare token, say)
can no longer be reported as a "tool prefix" — it renders `?` — and `_TOOL_PREFIX_VALID_RE`'s `$`
anchor is now `\Z` so a trailing newline can't smuggle a body past the validator; R3 — the
doctor's three probe-exception detail strings (module-unimportable, floor-malformed, probe-crashed)
now pass through a length-cap + control/ANSI-neutralize floor before they're returned, mirroring
the AC-ROST-5 pattern already applied to every settings-derived string; R4 — the zero-width/bidi
render floor is widened, superset-only, to also neutralize the Arabic Letter Mark (U+061C) and the
Unicode line/paragraph separators (U+2028/U+2029), leaving AC-DPF-8's own enumerated set intact;
R9 — the `ghp_`-prefixed test fixture is shortened to 20 characters after the prefix so it stays
credential-shaped without exact-matching the `ghp_[0-9A-Za-z]{36}` GitHub-PAT scanner rule (which
would otherwise fire gitleaks/trufflehog and this repo's own prepublication leak scan at the
GO-PUBLIC flip); the other credential-shaped fixtures the review named (`sk-…` bodies) were
checked and do not exact-match a canonical scanner pattern (none are the 48-char OpenAI-key
length), so they are unchanged. **Residuals (accepted, not fixed):** R5 — the session-start
cadence's fail-open guarantee rests on each probe's individually enumerated `try/except` rather
than one structural top-level `try/except` wrapping the whole render; R6 — the first import of
`foundry_permission_floor`/`foundry-doctor` writes a `__pycache__` bytecode file into the plugin
tree, a pre-existing shape of the lazy-import loader this atom reuses, not introduced by it; R7 —
the glob-expansion cap (`_GLOB_EXPANSION_CAP = 256`) bounds the reported output, not the `glob.glob`
work itself — a plugin-cache tree with a very large fan-out still pays the full expansion cost
before the cap is applied; R8 — the `--session-start` payload is bounded per-class (50 lines) and
per-line (200 chars) but not by total bytes, so a maximally adversarial settings file could still
push the payload to roughly 60 KB; a tighter total-byte budget is deferred. None of the residuals
are exploitable beyond a denial-of-legibility/availability nuisance at the advisory-only,
fail-open probe this already is.

### The plugin now ships a reviewed permission-floor declaration (feat-foundry-permission-floor-map, AC-PFM-1..7)

- **`docs/permission-floor.json` is the canonical three-tier allow/ask/deny map** of every command
  shape the plugin's own workflow instructs — one `{rule, tier, rationale}` entry per invocable
  `scripts/` shape (`*.py` plus every owner-executable `*.sh`/extensionless file), closed-world
  complete and verified at test time against the shipped tree so a new un-tiered script fails
  closed. The ceremonies (`foundry-authorize.py`, `foundry-decommission.py record`/`gate-check`,
  `foundry_release.py accept`, `foundry-upstream-submit.py`, `foundry-cut-release.py`,
  `foundry-project-sync.py`, `foundry_tier_preflight.py`, `foundry-doctor.py --heal`,
  `foundry-stack-profile.py --relock`, `foundry-bootstrap.sh`, `claude plugin tag`) are pinned
  `ask`; the absolute anti-patterns (`gh pr merge --admin`, `git push --force`,
  `tofu destroy -auto-approve`, `docker system prune`) are pinned `deny`.
- **The map grants nothing by itself.** It is inert data — no hook, gate, authorization path, or
  runtime reads it in this atom. Consent stays at the platform's workspace-trust dialog. The `generated_for_plugin_version` updates at each release cut alongside the two manifests (convention; the field ships equal to the cut version).
  pre-session bootstrap CLI that applies it and the doctor drift check that watches it are
  separate, out-of-scope atoms.
- **`tests/test_permission_floor_map.py`** derives its ground truth from the shipped tree at run
  time, asserts schema well-formedness, closed-world coverage (with reverse-direction and
  not-commanded truth checks), the pinned ceremony/anti-pattern rules, rule syntax, and the
  no-silent-subsumption rule across tiers — with five materialized negative-control fixtures
  proving each fail-closed direction actually fires.

### Harness-denial fallback discipline across the seven ceremony-instructing skills (feat-foundry-gate-denial-fallback, AC-GDF-1..5)

- **When the harness denies a ceremony command, the model now has an instruction, not a guess.**
  `docs/harness-denial-fallback.md` ships one canonical, delimited clause with three limbs: **(a)**
  hand the denied invocation back byte-identical (modulo the leading in-session `!`), never
  freeform-composed and never lifted from a spec or PR body, naming any override/exception flag
  (`--yes`, `--skip-audit-reason`, `--reauth-after-impl`, `--admin`, `-auto-approve`) in plain
  language above the block; **(b)** STOP — never retry the call, never route around it via another
  tool or credential, explicitly excluding a verb's own documented degraded path
  (`UPSTREAM-SUBMIT-LABEL-DEGRADED`, `cut-release`'s `REFUSED`/`GATED`); **(c)** name the durable
  fix — `.claude/settings.json` and the native trust dialog, since chat confirmation is never a
  consent channel.
- **Single-sourced, pointer-checked.** Each of the seven ceremony-instructing skills
  (`authorize`, `authorize-release`, `cut-release`, `decommission-gate`, `release`,
  `upstream-submit`, `id-apply`) carries a one-line pointer (path + `STOP` + a
  harness/permission-denial trigger word) rather than a copy, so voices and lengths stay native to
  each skill while a three-way set equality (enumerated seven ⟷ the clause's own roster ⟷ the
  on-disk pointers) convicts a half-done addition.
- **No un-negated retry instruction survives the checked text.** A sentence-scoped negation check
  over the delimited region plus every pointer line fails the build if any retry/route-around/
  bypass wording appears without a `never`/`do not`/`must not` earlier in its own sentence — with a
  single named exemption for the `**Resuming after a real grant.**` paragraph, where the accurate
  rule (re-running is correct once state changed through a real consent channel) is expressible.
- `tests/test_gate_denial_fallback.py` + `tests/support_gate_denial_fallback.py` assert AC-GDF-1..3
  over the real tree and run a 5-case mutation negative control (`pointer-removed`, `limb-dropped`,
  `limb-a-literal-dropped`, `retry-instruction`, `enumeration-desynced`) proving the suite is not
  unconditionally green.

**Security review:** not flagged — prose-only atom (a doc + skill-instruction text + two new test
files); `hooks/**`, `scripts/**`, `schema/**` and `.github/workflows/**` are contract-denied, so no
gate decision, permission rule, hook, or CI check is touched. The discipline reinforces the harness
denial (limb (b) forbids verbatim retry and tool substitution) rather than working around it.

### The governed-repo registry is formalized: a tightened manifest schema + a read-only registry-integrity report (feat-foundry-repo-registry-formalization, AC-RRF-1..7)

- **`.claude/foundry-project.json` `repos{}` now matches the repo/meta/vcstool manifest
  consensus.** `schema/foundry-project.schema.json` requires `path` on every `repos.<key>`
  record (a pathless record used to validate, then fail only at dispatch), and adds four
  optional fields — `remote`, `default_branch`, `role` (closed to `product`/`handbook`/
  `infra`/`app`/`workspace`), `description` — each carrying its own non-empty schema
  description, since this atom ships no separate how-to prose. Everything else stays
  additive: no other `required` key, `additionalProperties: true` unchanged at all three
  levels, `packages.<key>.role` still an unconstrained string. A JSON-Schema shape floor
  (no leading `-`, no C0/C1 control character) guards `path`/`remote`/`default_branch`
  against the one place they reach an argv position and a terminal — never a URL validator.
  The tightening reaches `scripts/foundry-config.py check`/`adopt` with **no code change** to
  that script, which remains the schema's sole consumer.
- **New: `scripts/foundry_repo_registry.py`, a read-only registry-integrity report.** Per
  `repos.<key>` entry it answers, and never repairs: is the path `present`, `not-cloned`
  (declared `remote`, no checkout yet) or `dangling` (no `remote`, nothing there) — the
  headline gap this atom closes, since today both absent-path cases look identical; is it
  paired with a root-anchored `.gitignore` rule via `git check-ignore -v --no-index`, and is
  it already swept into the control plane's own index via `git ls-files` (`tracked` outranks
  every other pairing state); and does the checkout's `origin` match the declared `remote`,
  read via `git config --get remote.origin.url` — the raw, unrewritten value, never `git
  remote get-url`, which would let a checkout's own `url.*.insteadOf` forge a match. Path
  resolution is physical (symlinks followed), mirroring `scripts/foundry-wt`'s `cd && pwd -P`
  confinement. `--json` emits a `{degraded, degraded_reason, rows}` envelope for Wave-2 verbs
  to consume; a manifest with no `repos{}` is the named `no-repos` outcome (exit 2), never a
  silent clean exit. The exit code is advisory (tri-state, `terraform plan
  -detailed-exitcode`-style) and consumed by no gate. Every emitted field — repo key, remote,
  discovered origin, paths, remedy text — passes through one sanitizing sink at stdout/
  stderr/`--json`/exception-path alike: userinfo redacted to a fixed `***`, every C0/C1
  control character and ANSI CSI escape neutralized.
- **The `role` closed set is this atom's one non-additive element**, order-pinned behind the
  named prerequisite atom `handbook-manifest-role-migration` (moves the handbook's prose
  `role` values into the new `description` field first) — see the spec's Residual R1.
  `scripts/foundry-doctor.py` and the sibling validator `feat-foundry-control-plane-preflight`
  are untouched; this atom surfaces drift, it never convicts it.

**Security review:** not flagged — the report is read-only (writes nothing, fetches nothing,
edits no `.gitignore`/manifest/git state), every git invocation is a fixed, `--`-guarded argv
drawn from a closed config-read-only plumbing set, and the credential-bearing surface (a
remote URL's userinfo) is redacted at a single emission sink covering every output channel
including the exception path (spec AC-RRF-7).

### The multi-repo control-plane how-to is complete, and its enforcement claims are derived (feat-foundry-control-plane-docs, AC-CPD-1..4)

- **`docs/how-to/multi-repo-control-plane.md`** now carries the full pattern in six placed
  sections: gitignored-siblings-never-submodules, the `repos{}` registry (an example validated
  against the shipped `schema/foundry-project.schema.json`, with the fields no shipped code
  reads marked inert inline), the gitignore⟷registry pairing rule and clone-before-register
  ordering (both failure directions — dangle and spill), the session rule (`--add-dir`, the
  session's blast radius, and the `permissions.deny` remedy), and the `target_repo` ⟷
  build-provenance binding.
- **A closed, honestly-derived `enforced` roster replaces prose promises.** Every
  `machine-enforced` / `not-enforced-today` / `practice` label is derived by exercising the
  shipped code, never asserted from memory: the hook's live `bind-check` invocation, the
  authorize seam's degrade-and-freeze-anyway behaviour (executed against a hermetic fixture
  workspace), the doctor's `repos{}` validation (now machine-enforced —
  `feat-foundry-control-plane-preflight` landed first, per the merge-order precondition), and
  `target_repo`'s place inside the hash-covered contract region. A pinned semantic-class
  denylist convicts any restatement of `SETUP.md`'s inaccurate "fails closed at authorization"
  claim.
- **`tests/test_doc_claims.py`** gains four new `COVERED_CLAIMS` entries — one per mechanism,
  each with its own `make_mutated` and negative-control conviction — plus the closed-roster and
  practice-label-co-occurrence assertions. **`tests/test_docs_claims.py`** gains the structural
  presence-and-linking + section-placement lock.

### `/foundry:repos` — the governed-repo fleet verbs over the registry (feat-foundry-workspace-repo-verbs, AC-WRV-1..12)

- **The control plane's repos{} registry now has verbs that act, not just report.**
  `scripts/foundry_repo_fleet.py` ships `sync` (idempotent reconcile: clone every `not-cloned` row
  that declares a `remote`, fetch every `present` row whose `origin` is exactly `match`, report
  everything else untouched), `status` (one line per entry: present · origin · branch ·
  ahead/behind · dirty), `foreach` (shell-free argv fan-out over the present repos,
  fail-collecting, child output captured and sanitized per line), and `validate` (the manifest ⟷
  reality ⟷ gitignore round trip in **both** directions — including the reverse direction,
  `undeclared-checkout`, that `feat-foundry-repo-registry-formalization` deferred by name).
- **Clone and fetch are the entire mutation vocabulary.** No checkout, reset, merge, rebase, pull,
  push, clean, stash, branch, remote or submodule command, and no `--force`/`--force-sync`, exists
  in this tool — an existing checkout is never rewritten; drift is surfaced, never fixed. Every git
  child, network-capable or not, carries the corpus's reviewed hardening set (`credential.helper=`,
  `core.askPass=` with the askpass env removed, `core.fsmonitor=`,
  `core.sshCommand=ssh -o BatchMode=yes` with `GIT_SSH_COMMAND` removed, `protocol.allow=never`
  admitting only https/ssh/file, submodule recursion off) under the subtractive sink environment —
  verified by absent observable side effects (a planted hostile `core.fsmonitor`/`core.sshCommand`
  does not fire), per the standard `feat-foundry-leak-scan-ls-remote-sink` shipped.
- **The boundary re-validates every row before any socket opens.** The admitted-remote-form
  predicate is *loaded* from `scripts/foundry-prepublication-leak-scan.py`
  (`url_is_allowed_form`/`_is_local_path_escape_hatch`) rather than re-implemented; the fetch
  invocation names the **declared** remote, never the checkout's configured origin; and the
  reconcile logic is exposed as an importable callable (`reconcile(root, rows, *, timeout=None)`)
  the Wave-3 wizard's attach flow will call through the same code path.
- **New skill `/foundry:repos`**, disambiguated from `/foundry:fleet` (the session roster, which
  governs no repository). No promise that a cloned tree is inert — a cloned repo's `CLAUDE.md`,
  `.claude/**` and `.mcp.json` become discoverable configuration inside a Claude Code root, stated
  in both `--help` and the skill.

**Security review:** the review confirmed the boundary re-validation is the sole runtime control
(the schema shape floor is advisory only), the hardening set + sink environment are proven by
absent side effects, submodule recursion is off on clone and fetch, and every emitted string
(including captured `foreach` child output) passes through the registry module's single sink.

**Security review (PR #59) — remediation disposition.** A separate-context review pass returned
1 Block + 9 Risks. **Block B1** — `skills/repos/SKILL.md`'s blanket "every git child is
hardened" claim overstated the boundary — is **fixed**: qualified to "every git child this tool
itself invokes", with a stated residual that `foreach` children run under the ambient environment
minus only `GIT_DIR`/`GIT_WORK_TREE` (AC-WRV-5, as authorized) and get **no** `-c` hardening at
all, so a governed checkout's own `.git/config` can direct a `foreach -- git …` child; approving
that at the ask tier is trusting the checkouts' own configs, not this tool's hardening. **Applied:**
R3 — `sync`'s fetch leg now refuses (zero git spawns) a `present`/`match` row whose resolved path
carries no `.git` entry, re-derived at the boundary independently of the row's own claim; R6 —
`sync --timeout` now defaults to a declared `DEFAULT_SYNC_TIMEOUT_SECONDS = 600.0` rather than
unbounded, `--timeout` still overrides (the AC-WRV-10-pinned `reconcile()` callable's own
`timeout=None` default is untouched); R9 — the per-row `except` handler's fallback
`declared_remote` lookup is now `isinstance(row, dict)`-guarded like its neighbors; R1 —
`_sink_env()` now also removes `GIT_ALLOW_PROTOCOL` as an explicit additional over-removal (the
spec-pinned `SINK_ENV_REMOVED_VARS` tuple itself is unchanged, pending a Terminology amendment);
R8 — the module's own `sys.path` bootstrap is now a guarded, idempotent `append` rather than an
unconditional `insert(0, …)`; R4 — `--end-of-options` now guards the revision-range positional on
`git rev-list --left-right --count`, verified locally (git 2.43.0) to leave its output
byte-identical. The sibling `git rev-parse --abbrev-ref <branch>@{upstream}` call is **left
unguarded**: the same treatment there makes `rev-parse` echo a spurious `--end-of-options` line
ahead of the resolved ref in this git's non-`--verify` mode, corrupting the parsed upstream value
— a functional rejection, recorded as a residual rather than mis-applied. **Residuals recorded**
(spec-amendment / follow-on-atom territory, not implemented here): R2 (`protocol.file.allow=always`
→ `user` — the 11-entry hardening set is spec-pinned member-for-member); R5 (AC-WRV-11's
`core.sshCommand` side-effect plant plus the vacuous `foreach` leg of the same marker run); R7
(`envelope()`'s double-sanitize path escapes a preserved newline to the literal `\x0a` — an
assert-on-wrong-layer risk); B1's mechanical half (spawning `foreach` children under `_sink_env()`
needs its own AC-WRV-5 spec amendment before it can change — today's unhardened `foreach` children
are what the authorized contract specifies); and the `git rev-parse …@{upstream}` leg of R4 above.


## v1.1.0 — 2026-08-02

### The project's own `boot_command` now wins certification's boot-recipe resolution (feat-foundry-boot-recipe-precedence, AC-BRP-1..8)

- **`certify-local` is reachable from a clean install.** `repos.<key>.boot_command` in
  `.claude/foundry-project.json` — already accepted by the schema but never read — is now the
  **first-precedence** boot recipe: declare it and certification boots from it directly, no
  `.foundry/stack-profile.lock` required. The active stack profile's
  `app_exercise_binding.boot` remains the fallback, byte-for-byte unchanged, when the project
  declares nothing usable. The precedence key follows the release's resolved venue exactly the
  way `foundry_release._resolve_repo` resolves it: the literal `workspace` key for the
  merge-gate sentinel / single-repo self-host default, `self_host_code_repo` when set, or the
  explicit `target_repo` key.
- **A malformed manifest degrades, never breaks.** An unreadable/invalid
  `.claude/foundry-project.json` falls through to the profile path instead of raising, but is
  reported on its own line — distinct from "declared nothing" — so a typo'd `boot_command` is
  never silently indistinguishable from an absent one.
- **The refusal names only reachable remedies.** With neither source yielding a recipe,
  `certify-local` always names declaring `boot_command` (the one an adopter can always act on),
  and names "activate a different stack profile" only when a lock already exists — until the
  sibling atom (`feat-foundry-stack-profile-lock-create`) ships, nothing creates a lock, so
  naming that remedy unconditionally would send the reader nowhere.
- `docs/troubleshooting.md`'s "No boot recipe" entry is reconciled to the shipped precedence,
  and its v1 known-limitation note is narrowed (not deleted): the profile path itself still
  requires a lock nothing yet creates.

**Security review:** not flagged — no auth, secrets, or supply-chain path in scope (this changes
which already-executed declaration is consulted first, not whether a command is executed).

### Stack-profile lock creation (feat-foundry-stack-profile-lock-create, AC-SPLC-1..8)

- **`--lock` creates a stack-profile lock — the missing half of the lock lifecycle.**
  `write_lock()` had exactly one caller, `relock_lock()`, which refuses when no
  `.foundry/stack-profile.lock` exists ("nothing to relock"); there was no shipped way to
  *adopt* one of the four stack profiles Foundry ships. `/foundry:verify`, `/foundry:certify-local`,
  and the `id-*` lane's `infra_binding` all gate on an active lock, so a fresh adopter could not
  reach any of them. `scripts/foundry-stack-profile.py --lock <id>[,<id>…]` resolves each named id
  against the trusted `packs/` tree and atomically writes a fresh lock, enforcing the SAME
  trusted-resolve guardrails `relock` already does (schema-valid, present in `packs/`,
  `requires_core` satisfied, no core-plugin `skills/` bundle leak) — validate-before-write, so a
  failure on any named id leaves no lock file and no `.tmp` residue. It refuses (no write) when a
  lock already exists (naming `/foundry:relock` as the refresh path) or is present but corrupt
  (naming the file as corrupt with a stated remedy, distinctly from the exists case), or when an
  id is unknown (listing the ids that are available). The per-entry field set is built by a SINGLE
  helper now shared between `--lock` and `relock_lock()` — no third hand-copy of the digest logic
  `resolve_lock()` verifies. `/foundry:init` offers profile selection and invokes this scripted
  path (never hand-writing a lock in prose); selecting no profile still completes normally, and a
  lockless workspace remains fully supported and `DOCTOR-GREEN`. (`feat-foundry-stack-profile-lock-create`)

**Security review:** floor holds (2026-08-02 pass over PRs 50-53) — trusted-resolve guardrails shared with relock; validate-before-write; TOFU pack-trust residual recorded.

- **Control-plane preflight.** `/foundry:doctor` gains a sixth probe, `control-plane`: it catches
  a session started in the wrong root — rooted directly IN a repo an ancestor
  `.claude/foundry-project.json` already names as hosted (`repos{}`), rooted BELOW a control
  plane without being its root, or carrying a dangling `repos{}` path in its own manifest. The
  bounded ancestor walk (`scripts/foundry_control_plane.py`, new — shared by the doctor AND
  `/foundry:init`, which now runs it as its scripted first step, before any write) deliberately
  crosses ancestor `.git` and filesystem-mount boundaries rather than stopping at them, since the
  hosted repo it must see past always carries its own `.git`. This is a MISTAKE-CATCHER for the
  operator, not a floor: `--session-start` still fails open (a warning only), and the
  operator-invoked exit code is the only enforcement — see
  `specs/features/foundry/adoption/control-plane-preflight/feat-foundry-control-plane-preflight.md`
  for the full contract, including the narrow residual (unreachable only when the plugin was
  enabled strictly per-project, never the common user-wide install).

- **Substance gate no longer counts synthetic local-command records as user turns; the reflection
  cadence wording is now honest.** The Stop-hook substance gate's limb (c) ("genuine user turns")
  was counting Claude Code's own local-slash-command transcript records (`<command-name>…`,
  `<local-command-stdout>…`) as real turns — they carry `type: "user"` but no `isMeta` flag, so a
  session opened with `/model`, `/config`, `/help`, … pre-loaded 2 phantom turns and the
  once-per-session reflection fired after the operator's very first real message, presenting as a
  session-*start* error box rather than the intended mid-session checkpoint. The classifier now
  applies an ordered two-signal rule: a structural human-authorship signal
  (`origin.kind == "human"` or a `promptSource` field) counts and DOMINATES; otherwise a
  leading-tag match on one of the five local-command record shapes excludes; otherwise the entry
  counts, exactly as before — an unrecognized or older transcript shape still fails toward
  injecting (the substance gate's one-directional conservatism is unchanged). Separately, the
  reflection's cadence wording was dishonest ("Before this session ends…" / "routine
  end-of-session learnings capture") for a `Stop` hook that cannot know which idle is the session's
  last — every emitter (the primary JSON path and the python-failure fallback) now says plainly
  that the reflection runs **once per session, at the first qualifying idle**.
  (`feat-foundry-learnings-substance-gate-synthetic-turns`, auth_seq=1)

## v1.0.1 — 2026-08-01

**Security fix for the git-discipline guard. Upgrade if you rely on it.** Two defects let the
guard be defeated; both were reproduced by execution before being fixed, and both are covered by
new regression tests that fail against v1.0.0.

- **The `gh pr merge` gate verified the wrong pull request.** Its `gh pr checks` query was built
  from a stripped argv running in the hook's own process context, dropping the repo selector, the
  working directory and the GitHub identity from the intercepted command. Because `gh` resolves a
  PR from ambient state, the guard graded whatever PR the ambient environment considered current.
  The visible symptom was a confusing refusal naming an unrelated branch; the **severe** direction
  was silent — a merge whose checks were genuinely failing could be **admitted** because a
  same-numbered PR in another repo was green. On a Tier-B repo this clause is the only in-session
  control preventing that merge. The query is now pinned to the command's own coordinates, or the
  merge is refused; there is no ambient fallback.

  *This costs explicitness:* a bare `gh pr merge --squash` with no PR selector now refuses. An
  unpinned query is not a weaker check — it is a check of a different pull request.
  (`feat-foundry-merge-verify-context`, auth_seq=1)

- **A path-qualified `git`/`gh`/`rm` bypassed every clause at once.** All three clause loops
  matched their verb by exact token equality, so an absolute or relative path escaped the whole
  guard — force-push to a protected branch, `branch -D`, `filter-repo`, `filter-branch`, repo
  deletion, and the merge gate. Verbs now resolve through one shared matcher that compares the
  final path segment (never a substring: `gitlab-runner`, `github-cli`, `git-lfs`, `gitk` are
  unaffected). (`feat-foundry-verb-path-resolution`, auth_seq=1)

Also fixed, found while reviewing the above: a backslash line continuation could splice a verb
past the scan; the `shlex`-failure fallback preserved quotes and missed a quoted verb; `--help`
invocations were refused; redirection operators could be mistaken for a PR selector; and the
check query's output — untrusted content from whatever host `GH_HOST` resolved to — is now
redacted and length-capped before being echoed into a refusal.

**Documented, not fixed:** a green verdict covers **CI check runs only**, not required reviews,
CODEOWNERS approval, or merge-queue eligibility. Two residuals are stated in the spec and
acknowledged by the operator: the check-then-merge race, and an identity `export`ed in an earlier
shell turn — a PreToolUse guard admits or refuses a command, it cannot rewrite one, so neither is
closable here.

**Security review:** performed on both atoms (separate-context reviewer, `hooks/**` security-path).
The reviews returned one Block each; both were reproduced, fixed, and pinned by test before this
release. See `docs/merge-floor.md` → *The git-discipline hook*.

## v1.0.0 — 2026-07-31

The initial public release. Everything below is what ships, stated in full rather than as a
delta — v1.0.0 is the baseline later entries diff against.

### The core loop

Six verbs govern a change from fuzzy ask to signed-off release:

- **`/foundry:intake`** — interactive discovery → an atomic spec (stable AC-IDs, a delimited
  normative region, a hard 14-AC/8,000-word ceiling with no override) + a sibling acceptance
  contract declaring observable checkpoints.
- **`/foundry:spec-review`** — deterministic pre-lints (size ceiling, reference closure — zero
  token cost, run first), then three fresh-context reviewer lenses (prior-art;
  steel-man + adversarial; per-AC rubric), one remediation round, the review recorded
  content-bound to the spec's hash. A conditional security lens fires on security-flagged specs.
- **`/foundry:authorize`** — the front gate. The operator reads every checkpoint and confirms;
  the spec + contract hashes are frozen and signed. An unauthorized spec cannot reach `main`
  through the factory; there is no skip.
- **`/foundry:dispatch`** — an implementer persona builds the atom in an isolated git worktree
  against the frozen contract and opens a PR. Scope is contract-bound (`allowed_paths`);
  widening requires re-authorization.
- **`/foundry:certify-local`** — deploys the release once locally and runs every atom's tagged
  Playwright journeys against that single instance; per-atom pass/fail from the runner's own
  output. Refuses — never passes vacuously — when journeys or the boot recipe are missing.
- **`/foundry:release accept`** — records the operator's own sign-off as a practice note,
  deliberately not a machine gate.

### The merge floor

No bespoke merge gate. The floor is the platform's own enforcement, honestly tiered
(`docs/merge-floor.md`): required status checks where the plan enforces rulesets (Tier A,
server-side), always-reporting checks plus a fail-closed client-side git-discipline hook where
it doesn't (Tier B, labeled advisory everywhere it appears). The hook refuses `gh pr merge
--admin` outright and admits a plain merge only on a live all-green `gh pr checks` read.
`scripts/foundry_tier_preflight.py` applies the shipped ruleset template and reports the tier
from post-apply evidence — a created ruleset is never taken as proof of enforcement.

### The release gate

`scripts/foundry-cut-release.py` refuses a cut unless the candidate tree's manifests agree,
the CHANGELOG section exists, the acceptance gate is green, **and the tree's own full test
suite passes** — metadata-clean is not enough. It emits the publish plan (tag, marketplace
re-pin to the tag commit, pushes, issue closes) as data the operator executes; the tool
itself never tags, pushes, or closes anything.

### The catalog

Beyond the six core verbs: brownfield extraction (`extract-spec`), release-wave fan-out,
the infra-delivery (`id-*`) and software-delivery (`sd-*`) craft sequences, stack profiles
(node-web, aws-eks-karpenter, python-uv-lib, python-uv-service) with per-profile blueprints,
a citation-graph MCP server, session-learnings capture, fleet/status tooling, upstream
submission (`upstream-submit`: label-ensure on the target repo, a degraded no-permission
path, and hard identity isolation — a dedicated `GH_CONFIG_DIR`, no ambient token reuse,
and refusal (exit 4) rather than ever submitting as the wrong identity), and the
zero-ceremony interactive mode as a documented first-class lane. All optional; the six-verb
loop never requires them.

### Security posture

- The proprietary-term leak gate runs on every PR with its term list held **outside the
  repository** (a repository secret in CI; an operator-local file otherwise). Findings report
  path, line, and a term index — never the matched text — so a public Actions log cannot
  republish what the gate protects. Fork PRs degrade visibly to structural markers (never a
  silent pass); an empty term list on any other event refuses.
- **Paths are a scanned surface too**: a term in a file or directory *name* (including
  history-only paths, one `git log --raw` away) convicts, and every finding's path field is
  span-exact redacted (`docs/term[3]/notes.md`) — locating power intact, the term withheld,
  in every finding class including structural markers and read errors.
- Every third-party GitHub Action is pinned to a 40-char commit SHA.
- A mechanical secret scan (PEM/key/token/JWT patterns) runs on every PR diff.
- Security-review routing: any diff touching auth, secrets, or supply-chain paths requires a
  posted security-review disposition.
- Hooks are fail-closed: the git-discipline guard, the cloud-CLI exec guard (inert until a
  wrapper is configured), and worktree write containment.

**Security review (this release):** the leak-gate hardening shipped through a full security
review; both blocking findings (a history-scope exclusion that could mask the gate's own term
list, and a missing fail-closed verdict sentinel) plus five risks were fixed pre-merge, each
with a regression test.

### Evidence

More than 1000 pytest tests; a five-probe doctor green in under a second; a CI doc-drift suite
locks this changelog's claims, the README's install pin, and the verb catalog against the
shipped tree.
