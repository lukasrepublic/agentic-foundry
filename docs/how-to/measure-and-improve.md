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

## What the model writes

The model writes only item text, analysis text and PR content. Scripts compute every number, status
and signal. No learning item is loaded into a prompt, `CLAUDE.md` or memory.
