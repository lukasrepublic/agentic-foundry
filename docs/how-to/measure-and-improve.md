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
| Harness audit | `audit.finding` (one for each finding), `audit.run` (one for each run) | `foundry-outcome.py audit` |

A failed write never blocks work. It prints one line and appears in the doctor's `outcome-ledger` row.

To read the ledger:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-outcome.py" query --type merge.result --json
```

## 2. Turn on quality measurement

Quality capture needs recipes: one command and one report file for each of `tests`, `coverage`,
`static`, `complexity` and `duplication`. The recipes come from one of two places:

- **The locked stack profile.** `python-uv-lib` and `python-uv-service` (0.3.0) and `node-web` (0.5.0)
  declare recipes. Run `/foundry:post-upgrade` after the upgrade; it relocks the profile.
- **`.foundry/quality-reports.yaml`** in the code repo, when no locked profile declares recipes.
  Foundry's own file is an example: `.foundry/quality-reports.yaml` in the plugin repo.

A recipe report must be JUnit XML, Cobertura XML, LCOV, SARIF, ESLint JSON or jscpd JSON, written under
`.foundry/quality/`. Pin each tool the recipes call (for Python, in `requirements-dev.txt`).

### Code duplication

The `duplication` recipe runs `jscpd`, an open-source copy and paste detector (MIT licence, for many
languages). Its JSON report has the duplicated lines and the total lines. The snapshot records
`duplication_pct`: the duplicated lines as a percentage of the total lines, summed over all
`duplication` reports. The value is `0.0` when the total is zero. The retro reports it with direction
lower. Agents tend to copy code, so a rising value is a signal to reuse code.

`jscpd` needs **Node** (a release that `jscpd` supports) on the machine that runs the capture. If Node is missing,
the recipe fails, and the source is `report-unreadable` and the value is `unavailable`. The default
minimum clone size of `jscpd` applies. A `.jscpd.json` in the measured commit can change it.

The recipes run `npx --yes jscpd@5.4.3`. The top-level package has an exact version. npm resolves the
dependencies of `jscpd` from version ranges at run time, and there is no lockfile for them. A recipe
runs as the user, in no sandbox. The capture removes the GitHub token variables and `GH_CONFIG_DIR`
from its environment. Other credentials of the user, such as `~/.npmrc`, stay reachable. The `node-web`
recipe uses the locked `node_modules/.bin/jscpd` of the adopter when that file exists in the
temporary checkout, and uses `npx` when it does not. The checkout is fresh, so the file exists only
when an earlier recipe of the same capture installed the dependencies (the shared `npm ci` command)
and the adopter's lockfile includes jscpd. In most captures the `npx` path runs. The Python profiles and this repository accept the residual risk. A committed
lockfile for the tool is a possible later change. Your own release test is the remaining coverage for
this risk. That coverage is a practice, not a control.

The script reads the recipes from the **default branch**, never from the commit it measures. A recipe
change therefore takes effect after it merges.

```bash
# a PR head: base and head snapshots, new-code coverage and new findings
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-quality.py" capture --scope pr --commit HEAD --base main
# a release
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-quality.py" capture --scope release --commit vX.Y.Z --version X.Y.Z
# a release of an adopter workspace, by release id (for example r62)
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-quality.py" capture --scope release --release-id r62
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
  spec review, an escalation, a deferred audit finding on a plugin file (`audit-finding`). The session writes one short, blameless item for each one.
- **The release retro** runs in the cut-release steps, after `--verify-tag`. It also runs after
  `/foundry:release close`. The cut-release verdict checks the file for the version: `retro` is `FAIL`
  until `.foundry/retro/X.Y.Z/analysis.json` exists. The close-time retro writes
  `.foundry/retro/<key>/analysis.json`; under `retro.release_source: release-closed` the key is the release
  id, so that file satisfies the verdict only when the release id is the version. For a `completed`
  release, `foundry_release.py status <id> --project-dir <dir>` prints `retro: done <key>`,
  `retro: missing <key>` or `retro: no key <reason>`. `curate` updates the items.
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

## Retro data in an adopter workspace

Only foundry scripts write events. A workspace that merges through a merge queue, auto-merge or its own
deck scripts writes no `merge.result` event. Its ledger can be missing, and the retro has nothing to
count. The retro does not show this as zero. It reports `no-ledger`.

**Fill the ledger from GitHub.** Every merge path ends on GitHub. The ingest reads the merged PRs and
writes one `merge.result` event for each PR that has none:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-outcome.py" ingest-merges
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-outcome.py" ingest-merges --repo example-owner/example-repo --since 2026-01-01T00:00:00Z
```

- The ingest only reads GitHub (`gh pr list`, then `gh api` for commits and check runs). It writes
  nothing to GitHub.
- It is safe to run again. A PR with a merged event is skipped, so the deck tick runs it at each tick,
  and one run fills in the past (`--since`).
- Checks `security-path` and `security-path-base` are left out of `ci_first_pass`. Their verdict waits
  for a security-review label that exists only after the push, so the first push fails them by design.
- The event time is the time the PR merged. The event has the source `foundry-outcome-ingest`.
- `--max` limits the PRs listed for each repo. `--max-seconds` stops the run before the next PR. A later
  run continues where a stopped run ended. The last line of output shows the counts and whether the run
  stopped.
- `gh` must be installed and signed in. If not, the command refuses with a line that starts with `outcome: refused:`, exits with a failure code and writes nothing.
- The ingest first checks that the `gh` login can see each repo. The GitHub search returns an empty list
  for a repo the login cannot see, so a repo without access is counted as failed and named in a
  `ingest-merges: no access:` line. It is never a silent zero. Use the `gh` login that can read the
  workspace's repos.
- A remote on an SSH host alias (for example `git@github-work:owner/repo.git`) counts as GitHub only when
  `~/.ssh/config` defines the alias directly in a `Host` block whose first `HostName` is `github.com` or
  `ssh.github.com`. The check reads that file only and runs no process. It does not follow `Include` and
  does not read `Match` blocks. For any other alias, pass `--repo owner/repo`.

**The repo set.** The retro counts the repos of the workspace, not only the plugin repo. The set is, in
this order:

1. the `--repo` options of the retro verb;
2. `retro.repos` in `.claude/foundry-project.json`, a list of `owner/repo`;
3. the workspace repos: the GitHub `origin` of the workspace root and of each `repos{}` entry of
   `.claude/foundry-project.json` whose path is a git working tree with a GitHub `origin`;
4. the plugin repo, when none of the above gives a repo.

The plugin workspace itself sets `retro.repos` to the plugin repo, so its release retro counts only
plugin PRs. The ingest uses the workspace repos when it gets no `--repo`.

**`no-ledger`.** When the ledger has no `merge.result` event, `foundry-retro.py triggers` prints
`no-ledger: run foundry-outcome.py ingest-merges` and exits with its own failure code (the tick treats it as a Next Task). It never prints zero triggers.
`foundry-retro.py release` prints the same line, still succeeds and sets `"ledger": "no-ledger"` in
its report. The doctor row `outcome-ledger` shows `absent` for the same case. It shows `stale` when the
newest merge event is older than two weeks. Both are advisory.

Limits:

- From ingested events alone, only two trigger rules can fire: `revert-or-hotfix` and `ci-fail`.
  `ci-fail` needs check runs. CI that posts only commit statuses gives no CI keys.
- The escalation, review-block and long-spec-review triggers need events that only the session writers
  record. GitHub has no record of them.
- PR titles, bodies and branch names are third-party text. The ingest reads them only through fixed
  patterns and stores only enum values, ids and times.

### Release capture by release id

Use `--release-id <id>` in place of `--version` when the releases of the workspace are release ids. Give
exactly one of the two flags. An id uses lowercase letters, digits, `.` and `-`, and is as short as the
retro limit for a release id. An id that looks like `1.2.3` is still a release id. The snapshot carries
`provenance.release` equal to the id. A `--version` snapshot keeps `v<version>`.

- **The commit.** With no `--commit`, the capture reads the `release-closed` event of the id. It measures
  the commit that `git rev-list -1 --first-parent --before=<close time>` returns for the trusted default
  branch ref. It prints the ref and the commit to stderr. It refuses with a usage error when there is no event
  or no commit. An explicit `--commit` is used as given.
- **A stale ref.** The capture does not fetch. When the local branch ref is behind the remote, the chosen
  commit can be older than the true release commit. Fetch before you run the capture.
- **The repository.** The capture refuses when the repository it measures is not in the repo set of the
  retro. The refusal names the set.
- **The lock.** A release capture that measures holds an exclusive `flock` on
  `.foundry/quality/capture.lock` under the ledger root for the whole capture. A second capture refuses
  with `quality: a release capture is running`. The kernel frees the lock when the capture ends or its
  process dies, so a killed capture never blocks the next one. The file stays in place and shows the
  process id and start time of the last holder. PR captures do not use the lock.
- **Pending.** `pending --json` lists under `releases` the releases of the retro window source with no
  snapshot from a repository of the retro set, oldest first. Each entry has `version` and `kind`
  (`version` or `release-id`).
- **Closing a release.** The release lifecycle prints the capture command to stderr. It does not run the
  capture, because a capture can run for hours.
- **The tick.** The deck tick runs `pending --json` once. When `releases` is not empty, it starts one
  capture for the first entry in the background and does not wait. A refused capture is a
  Next Task line, never a blocker.

Limits: the capture measures one repository, the one it runs in. The retro reads one release snapshot
per release. A workspace with code in several hosted repositories gets the values of the repository where
the capture ran.

## Release windows in an adopter workspace

The release retro measures each release over a window: from the previous release to this one. A window
needs a source. There are two:

| Source | Release name | Event |
|---|---|---|
| `tag-pin` | `X.Y.Z` | `release.verify` with check `tag-pin`, written by `foundry-cut-release.py` |
| `release-closed` | a release id, such as `r62` | `release.verify` with check `release-closed` |

An adopter release is a manifest, `.foundry/releases/<id>/release.yaml`. When the release lifecycle moves
a manifest to `completed`, it writes a `release-closed` event. A failed write never changes the closing.

For releases that closed before this event existed, or by an edit of the manifest, run:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-outcome.py" ingest-releases
```

The command walks the git history of each completed manifest and writes the event with the commit time
of the first revision in state `completed`. It skips an untracked manifest, a manifest with no completed
revision and a shallow clone. Run again, it writes nothing new. It writes nothing to git.

A workspace uses one source at a time. The source is `retro.release_source` in
`.claude/foundry-project.json` (`tag-pin` or `release-closed`). When it is not set, the retro uses
`tag-pin` if the ledger has a `tag-pin` event, else `release-closed` if it has a `release-closed` event,
else `tag-pin`. The release report names the source in `release_source`. With `release-closed`,
`foundry-retro.py release`, `analysis` and `curate` take a release id. Releases are ordered by the time
of their event, then by id. Release ids are not versions and are never compared as versions. The quality
release delta needs version tags and is empty with this source.

## What the model writes

The model writes only item text, analysis text and PR content. Scripts compute every number, status
and signal. No learning item is loaded into a prompt, `CLAUDE.md` or memory.
