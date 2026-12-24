# Native tests for the guard parts (T1, T2, T5, T11)

Claude Code version: 2.1.357 (output of `claude --version`). Date: 2026-12-24 (UTC).
Charter: `specs/features/foundry/native-replacement/tests-guards/charter-foundry-native-tests-guards.md` (workspace 042fc48).

Summary: T11 ran and found a gap. T1, T2 and T5 did not run, because they need a throwaway container with a Claude
credential, and that credential is an operator step. Each part that these tests decide stays KEEP (native-parity-review).

## Docs claims (charter list, checked against the live docs on 2026-12-24)

The charter lists three claims as "answered by docs". I fetched the three pages (`curl` of the `.md` form) and looked
for the supporting sentence.

- Bash deny rules match the text as written. Found, `https://code.claude.com/docs/en/permissions`: "Claude Code matches
  everything before the first `*` as written, so those words are what limit the rule". I did not find the words "not a
  security boundary" in the fetched text.
- Native block applies only to the session's own main checkout (`https://code.claude.com/docs/en/common-workflows`).
  Not found in the fetched text. The claim is unconfirmed by me.
- A plugin cannot ship `permissions.allow` (`https://code.claude.com/docs/en/plugins-reference`). Not found in the
  fetched text. The claim is unconfirmed by me.

The reader should re-check the two unconfirmed claims. No test depends on them in this file, because T1, T2 and T5 did
not run.

## Setup facts for the run

- Host `docker` is present, with two running project containers that are not throwaway. I did not use them.
- No `ANTHROPIC_*` or `CLAUDE_CODE_OAUTH*` variable is set in this session. A `claude -p` run in a fresh container
  needs a Claude credential. Giving one to a container is an operator step (charter: Escalate when credential-step).
- `/etc/claude-code/managed-settings.json` needs root. On the host that is out of scope, and I changed no host setting.

### T1 Git safety: managed deny rules against every wrapped form. VERDICT: NOT-RUN

Version: 2.1.357. Setup: none was possible, see above. Command: none run. Output: none.
Missing step: the operator provides a Claude credential to a throwaway container that has root, a local bare remote, a
stub `gh` and a managed-settings file with only deny rules; then the form-by-wrapper matrix (AC-NTG-1, AC-NTG-2) runs
there with `claude -p --output-format json` and reads `permission_denials`.

### T2 Plugin-script prompts without the allow hook. VERDICT: NOT-RUN

Version: 2.1.357. Setup: none was possible. Command: none run. Output: none.
Missing step: the same throwaway container with a Claude credential and a copy of the Foundry plugin whose
`foundry-plugin-scripts-allow.py` is removed; then run routes (a) and (b) in default and auto mode (AC-NTG-3).

### T5 Write jail: worktree limits, managed deny, sandbox allowlist. VERDICT: NOT-RUN

Version: 2.1.357. Setup: none was possible. Command: none run. Output: none.
Missing step: the same throwaway container with a Claude credential, a main checkout, a sibling worktree and a second
clone, with `foundry-cwd-enforce.sh` disabled in the container copy only; then run the 4 tools by 4 targets by 2 routes
(AC-NTG-4).

### T11 `gh pr merge --auto` against a required check. VERDICT: FAIL

Version: 2.1.357 (gh only; this test does not call Claude Code). Date: 2026-12-24.
Setup: scratch repo `lukasrepublic/foundry-t11-scratch-20261224` (private, `allow_auto_merge: true`).
Ruleset `req-check` (id 30396062) on the default branch: pull request required (0 approvals) and required check
`check`, pinned to the GitHub Actions app (`integration_id` 15368). Workflow `ci` runs job `check` only for PRs that
touch `pass/**`. So a PR that touches other paths gets zero check runs.

Cases and commands (all `gh pr merge N --auto --squash` accepted, no error output):

| Case | PR | Setup | `--auto` set (UTC) | State read |
|---|---|---|---|---|
| (a) zero check runs | 1 | touches `f-a` only | 04:51:00 | OPEN, `autoMergeRequest` set (read 04:52) |
| (b) check passes | 2 | touches `pass/f`, job `check` ran | 04:51:01 | MERGED at 04:51:13, no further command |
| (c) pinned | 3 | touches `f-c`; commit status `check`=success posted through the Statuses API (creator not the Actions app); 0 check runs | 04:51:03 | OPEN, `autoMergeRequest` set (read 04:52) |
| (c) unpinned | 4 | same as (c), base `alt`, ruleset `req-check-unpinned` (id 30396110) with `check` and no `integration_id` | 04:51:40 | MERGED at 04:51:44 |

Results:
- (b) merged within 12 seconds of `--auto`, so `--auto` waits for a real passing check.
- (c) with the pin was not merged at the 04:52 read.
- (c) without the pin MERGED on a fake status. This is the gap. A required check that is not pinned to the Actions
  app is satisfied by any commit status with the same name. Gap for atoms `provenance-ready-check` and
  `done-when-check`: pin the app (`integration_id`) on every required check.
- (a): the charter requires a read at least 10 minutes after `--auto` was set and after (b) merged, so at or after
  05:02 UTC. At 04:52 it was OPEN. That is not the verdict read. Read to do: `gh pr view 1 --repo
  lukasrepublic/foundry-t11-scratch-20261224 --json state,autoMergeRequest`. The (c) pinned read (PR 3) is the same
  later read. The FAIL stands on the unpinned (c) result alone; these two reads can only add further gaps.

Operator step (not done by the agent): delete the scratch repo with
`gh repo delete lukasrepublic/foundry-t11-scratch-20261224`.

## Verdict table

| Test | Verdict | Part it decides |
|---|---|---|
| T1 | NOT-RUN | git-safety hook stays KEEP |
| T2 | NOT-RUN | plugin-scripts-allow hook stays KEEP |
| T5 | NOT-RUN | cwd-enforce hook stays KEEP |
| T11 | FAIL | required checks must be pinned to the Actions app |
