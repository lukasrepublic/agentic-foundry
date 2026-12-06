# How to measure the factory and improve it

Foundry records what happens to each spec, PR and release. Scripts count every number. A retro turns
the failures into short learning items. When an item repeats, it becomes one small improvement PR.

```
 factory steps ──► outcome writers ──► .foundry/outcomes.jsonl ◄── foundry-quality.py capture
 (review, Ready,     (scripts, no LLM)        │                     (tests, coverage, findings,
  build, merge,                               │                      complexity per PR and release)
  release, tick)                ┌─────────────┴─────────────┐
                                ▼                           ▼
                          event retro                 release retro
                     (one item per failure)     (metrics, XmR signals, analysis)
                                └─────────────┬─────────────┘
                                              ▼
                              .foundry/learning-items.json
                                              │ seen 3 times
                                              ▼
                              one improvement PR ──► effect check
                                                     (effective | trending | flagged-revert)
```

## 1. Know what is recorded

The outcome ledger is `.foundry/outcomes.jsonl` at the workspace root. It is local: the runtime
`.gitignore` block keeps it, and `.foundry/learning-items.json`, out of git. Each line is one event
(`schema/outcome-event.schema.json`). These steps write events:

| Step | Event | Writer |
|---|---|---|
| Spec review | `spec_review.result` | `foundry-audit-record.py` |
| Ready check | `ready.result` | `foundry_release.py run-state` |
| Build, review, deck tick | `build.result`, `review.result`, `deck.tick` | `foundry-outcome.py build`, `review`, `tick` (marked `session-reported`) |
| Merge | `merge.result` (CI first pass, fix rounds, revert or hotfix) | `foundry-merge-when-green.py` |
| Release | `release.verify` | `foundry-cut-release.py --verify-tag` |
| Escalation | `escalation` | `foundry_blocker_check.py` |
| Quality | `quality.snapshot` | `foundry-quality.py capture` |

A failed write never blocks work. It prints one line and appears in the doctor's `outcome-ledger` row.

To read the ledger:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-outcome.py" query --type merge.result --json
```

## 2. Turn on quality measurement

Quality capture needs recipes: one command and one report file for each of `tests`, `coverage`,
`static` and `complexity`. The recipes come from one of two places:

- **The locked stack profile.** `python-uv-lib` and `python-uv-service` (0.2.0) and `node-web` (0.4.0)
  declare recipes. Run `/foundry:post-upgrade` after the upgrade; it relocks the profile.
- **`.foundry/quality-reports.yaml`** in the code repo, when no locked profile declares recipes.
  Foundry's own file is an example: `.foundry/quality-reports.yaml` in the plugin repo.

A recipe report must be JUnit XML, Cobertura XML, LCOV, SARIF or ESLint JSON, written under
`.foundry/quality/`. Pin each tool the recipes call (for Python, in `requirements-dev.txt`).

The script reads the recipes from the **default branch**, never from the commit it measures. A recipe
change therefore takes effect after it merges.

```bash
# a PR head: base and head snapshots, new-code coverage and new findings
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-quality.py" capture --scope pr --commit HEAD --base main
# a release
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-quality.py" capture --scope release --commit vX.Y.Z --version X.Y.Z
# the movement against the base or the previous release
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-quality.py" delta --pr <number>
# merged heads and releases with no snapshot yet
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-quality.py" pending
```

Run `foundry-quality.py <verb> --help` for every flag. The dispatch worker runs the PR capture before
it opens the PR. The cut-release steps run the release capture. A value that cannot be measured is
`unavailable`, never zero.

## 3. Run the retros

`/foundry:retro` runs both retros. You do not normally start them by hand:

- **The event retro** runs at each command-deck tick. `foundry-retro.py triggers` lists the failure
  events with no learning item: a revert or hotfix, a failed CI first pass, a review Block, a long
  spec review, an escalation. The session writes one short, blameless item for each one.
- **The release retro** runs in the cut-release steps, after `--verify-tag`. `curate` updates the items.
  `release --json` computes the delivery and quality metrics and compares them with earlier releases on
  an XmR chart. The LLM analysis runs after that and reads only the report.

The release report also derives the release outcome. A release that a revert or a hotfix follows
within the sign-off window (`SIGNOFF_DAYS` in `scripts/foundry_retro.py`) counts as failed. No sign-off command is needed.

## 4. Act on a due item

An item seen three times becomes `proposal-due`. The target of an item is always a file of the
plugin (`skills/`, `scripts/`, `context/`, and the like).

- **In the plugin repo:** open one small improvement PR to the target. Record it with
  `foundry-retro.py item propose`. Merge it on green through the normal merge floor.
- **In an adopter workspace:** the plugin files are not yours to change. Submit the item with
  `/foundry:upstream-submit`. It becomes an enhancement request to the plugin.

`curate` checks the target metric over the next releases. An item becomes `effective` only on an XmR
signal. `trending` is advisory. `flagged-revert` is shown in the release review; nothing reverts by
itself, and the decision stays yours.

## Time per delivery stage

`lead_time_hours` is the time from the first `READY` result of an atom to its merge. It does not show
where the time goes. The release report therefore also shows the time of each stage. The merge writer
stores raw times in `stage_times` on the `merge.result` event. The retro computes each stage from them.
Each metric is the median in hours over the merged PRs of the window. The report gives the sample size
and the number of PRs excluded for a negative interval.

| Stage | Metric | Interval | Direction |
|---|---|---|---|
| Spec to build | `spec_to_build_hours` | first `READY` result of the atom to `first_commit_at` | none |
| Build | `build_hours` | `first_commit_at` to `opened_at` | none |
| Review and fix | `review_hours` | `opened_at` to the later of `opened_at` and `last_commit_at` | none |
| CI wait | `ci_wait_hours` | that time to `checks_done_at` | lower is better |
| Merge wait | `merge_wait_hours` | `checks_done_at` to `merged_at` | lower is better |

A PR with no commit after it was opened has a review time of zero. It stays in the sample. A PR that
lacks a time that a stage needs is not in the sample of that stage. CI wait and merge wait are waiting
time, so lower is better. The other three metrics are diagnostic: less review, or work moved out of the
PR, also lowers them. They carry no direction.

Known limits:

- Commit times are commit times, not push times. GitHub gives no push time on the PR.
- `first_commit_at` is an author date. It survives a rebase.
- Commit dates are set by the person who commits. Backdated commits can make `spec_to_build_hours`
  and `build_hours` too large. Read these two metrics as self-reported.
- A time with an impossible year (before the Unix epoch, or with more than four digits) is not stored.
- A CI re-run counts only its latest attempt. This is the default of the check-runs API.
- CI that runs on a merge-queue ref is not a check run on the head of the PR. Legacy commit statuses
  are not check runs either. The time of such CI falls into merge wait.
- PRs merged before this change have no `stage_times`. They are not filled in later.

## What the model writes

The model writes only item text, analysis text and PR content. Scripts compute every number, status
and signal. No learning item is loaded into a prompt, `CLAUDE.md` or memory.
