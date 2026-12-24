# Native-replacement evidence tests T9 and T14

Date: 2026-12-24. Release 1.30.0, atom `native-tests-review-usage`.
Claude Code version for both tests: 2.1.357 (output of `claude --version`).

This file holds two verdicts. T9 could not run, because the sample it needs does not exist. T14 ran and
counted zero invocations, but some sources do not cover the full 60 days. Neither verdict authorises a replace
or delete action.

### T9 Review recall of `/code-review` against `pr-reviewer` VERDICT: NOT-RUN

**Version.** Claude Code 2.1.357. Foundry plugin tree at release/1.30.0 commit 04a189b.

**Setup.** AC-NTR-1 asks for the 10 most recently merged atom pull requests into a `release/*` branch of
agentic-foundry that carry a `review.result` outcome record. The record is written by
`scripts/foundry-outcome.py review` into the outcome ledger (`.foundry/outcomes.jsonl`). The ledger is a local
file and is not in git. I looked for the records in every ledger that this workstation holds:

| Source (neutral label) | Kind | `review.result` events |
|---|---|---|
| control-center ledger | outcome ledger, local file | 0 (event types present: `merge.result` 209, `spec_review.result` 25, `ready.result` 25, `release.verify` 12, `quality.snapshot` 2, `build.result` 1) |
| handbook repo ledger | outcome ledger, local file | 0 (3 events, all `merge.result`) |
| foundry repo ledger | outcome ledger, local file | absent (no file) |
| pull requests 436, 433, 430, 429 (spot check) | GitHub labels, reviews, comments | no review record; only CI checks and a `security-reviewed:` label |

The recent pull requests merged into `release/*` are listed with `gh pr list --state merged`
(numbers 398 to 438). None can be tied to a first `pr-reviewer` pass, because no record of that pass survives.

**Command.**

```
gh pr list --repo lukasrepublic/agentic-foundry --state merged --limit 60 --json number,baseRefName,mergedAt
python3 -I (count events by type in each ledger file)
gh pr view <n> --repo lukasrepublic/agentic-foundry --json labels,reviews,comments,statusCheckRollup
```

**Output.** Usable pull requests: k/n = 0/10 (n is the sample size of 10 that AC-NTR-1 sets). Part (a) of the
ground truth (the `Block` findings of the first pass) is empty. Without the first-pass head commit, part (b)
cannot be built either, because the SZZ step needs the exact diff that `pr-reviewer` reviewed. `/code-review`
was run 0 times, so the token use is 0. No `--comment` was used and nothing was posted. The documentation URL
and access date for the `high` and `--comment` arguments were not recorded, because no run needed them.
Recall of `/code-review` on part (b): not measured. Recall of `pr-reviewer` on part (b): not measured.
Precision of both reviewers: not measured.

Fewer than 5 pull requests give a usable result (0 do), so AC-NTR-5 sets the verdict to NOT-RUN.

Missing step: the 10 first-pass records of `pr-reviewer` (`review.result` events with the pull request URL and
the first-pass head commit) do not exist in any ledger that could be read. The step that must happen first is to
record them for new atom pull requests (run `foundry-outcome.py review` after each first pass), then to repeat T9
on the 10 most recent ones. If the ledger of another machine holds the records, that source must be listed and
read.

**Verdict.** NOT-RUN. The `review` skill and `pr-reviewer` stay. The gaps already written in the charter stand:
no spec lens, advisory only, no Block severity. This result adds no new evidence for or against removal.

### T14 Use of `spec-grounding` in the last 60 days VERDICT: PARTIAL

**Version.** Claude Code 2.1.357. Window: the 60 days up to 2026-12-24, so 2026-10-25 to 2026-12-24.

**Setup.** The count reads session transcript JSONL files and nothing else. It counts three kinds of record:

1. a Skill tool-use record whose skill is `foundry:spec-grounding`;
2. a user command record for `/foundry:spec-grounding`;
3. a Bash tool-use record that runs `scripts/foundry_grounding_conformance.py`.

It ignores skill listings and prompt text. No transcript text is copied into this file. Only counts are.
For repository history it counts commits found by `git log --since=60.days -S foundry_grounding_conformance.py`,
limited to CI workflow and script paths. The GitHub Projects sync scripts are not gated by this test (the
operator ordered them deleted on 2026-12-23), so they are not counted.

Sources:

| Source (neutral label) | Kind | Transcript files in window | Records dated | Skill | Command | Bash run |
|---|---|---|---|---|---|---|
| host transcripts | host session store | 667 | 2026-10-30 to 2026-12-24 | 0 | 0 | 0 |
| container transcript volume 1 | container session store | 1259 | 2026-11-19 to 2026-12-24 | 0 | 0 | 0 |
| container transcript volume 2 | container session store | 1294 | 2026-11-23 to 2026-12-24 | 0 | 0 | 0 |
| container transcript volume 3 | container session store | 1 | 2026-12-24 to 2026-12-24 | 0 | 0 | 0 |
| repository history | git, CI workflow and script paths | not applicable | 60 days | 0 commits | | |

Two further running containers are network sidecars. They hold no session store, so they are not listed as
sources. No other container was running.

**Command.**

```
python3 -I count.py <session store>      # run on the host, and inside each container with the file on stdin
git log --since=60.days -S foundry_grounding_conformance.py --oneline -- .github scripts
```

**Output.** Real invocations in every readable source: 0. Counts total k/n: 0 invocations in 4 of 4 readable
transcript sources. The Bash matcher found 6 records on the host that only name the script (a `grep`, a `cat`,
a file listing, and the tool calls that built this test). None of them runs the script, so none counts.
Repository history: 0 commits in the script and workflow paths. A search without the path limit finds 4 commits;
they touch documents, which the charter excludes.

**Coverage gap (unfilled).** No source holds records for the whole 60 days. The oldest record of the host store
is 2026-10-30, which leaves 5 days of the window unread. Volume 1 starts 2026-11-19 (about 36 days), volume 2
starts 2026-11-23 (about 32 days), and volume 3 holds one day. Older transcripts were not available to read. The
earlier part of the window is therefore unfilled for the containers. This follows AC-NTR-5: a source that cannot
cover its range makes the verdict PARTIAL.

**Verdict.** PARTIAL. The count is 0 wherever data exists, which is consistent with "unused". It is not proof
for the full 60 days in every source. PARTIAL never authorises a delete, so `spec-grounding` stays. To reach a
PASS (delete), read the older transcripts for the gap, or repeat the count after the stores cover the window.
