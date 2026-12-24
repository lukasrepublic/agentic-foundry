# Native tests, workflow group: T3, T4, T7, T8, T12, T13

Charter: `specs/features/foundry/native-replacement/tests-workflow/charter-foundry-native-tests-workflow.md` (workspace 042fc48).
Run date: 2026-12-24. Claude Code: 2.1.357 (`claude --version`). Foundry plugin: 1.29.0 (pinned cache,
`~/.claude/plugins/cache/agentic-foundry/foundry/1.29.0`). Python 3.15.2.

## Summary (read this first)

No test ended in PASS or FAIL. All six are NOT-RUN. The reason is one shared blocker plus two single ones.

1. **No authenticated model session was possible without touching the operator's `~/.claude`.** A throwaway
   `CLAUDE_CONFIG_DIR` is not logged in (`claude -p "say ok"` printed `Not logged in · Please run /login`). The charter
   forbids changing host settings, and the agent must not use credentials it did not receive. T3 (a)(b), T4, T7, T12
   and T13 need a live model session. Owner of the missing step: operator (provide a throwaway authenticated
   environment, for example a container with its own login).
2. **`tmux` is not installed** on this host (`which tmux` found nothing). T8 needs `tmux capture-pane`. Owner: operator
   (install tmux or run in the container).
3. **T13 is an operator step** by charter (routine creation, confirmation, deletion).

What did run is recorded below as supplementary evidence. It does not decide any verdict, because each Pass
condition needs the full run. The model id is "none: no model session ran" for every section.

Supplementary facts that the later waves can use:
- The Foundry `TaskCreated` and `TaskCompleted` hooks, called directly with a synthetic payload, refuse (exit 2) an
  `atom:<id>` task whose release has no manifest, and admit (exit 0) a plain task. This does not show that Claude Code
  calls them (the part T4 asks).
- The Foundry `WorktreeCreate` hook, called directly, made a worktree in the current repo only, not in a second repo.
- `git branch --merged main` does not list a squash-merged branch. `foundry-worktree-gc.py --dry-run --no-gh` also
  does not classify it as merged (it classed both branches `unmerged-no-pr`). The `gh pr list` fallback is what the
  script adds. This was not tested against GitHub.
- `claude plugin validate` accepts a minimal plugin with a root `settings.json` `statusLine` (exit 0, no error about
  `settings.json`).

### T3 Multi-repo worktrees (native `--worktree` / Agent `isolation: worktree` vs `foundry-wt`) VERDICT: NOT-RUN

- Claude Code 2.1.357; model id: none (no model session ran); Foundry plugin 1.29.0.
- Setup: throwaway workspace `ntw-scratch/t3/ws` and second repo `ntw-scratch/t3/repo2`, both `git init`, no remote.
- Runs (a) `claude --worktree` and (b) Agent tool `isolation: worktree`: **not run**.
  Missing step: an authenticated model session that does not use the operator's `~/.claude`, plus the recorded `/hooks`
  listing with the plugin disabled. Owner: operator.
- Run (c), partial: the Foundry hook called directly (no Claude Code in the loop, empty dispatch queue):
  ```
  $ echo '{"session_id":"s","name":"probe","cwd":"<ws>","hook_event_name":"WorktreeCreate"}' \
      | CLAUDE_PROJECT_DIR=<ws> /bin/bash <plugin>/hooks/foundry-worktree-create.sh
  <ws>/.worktrees/workspace/probe/s          (stdout, exit 0)
  $ git worktree list            (ws)
  <ws>                                  ab1b37c [main]
  <ws>/.worktrees/workspace/probe/s     ab1b37c [probe/s]
  $ git -C repo2 worktree list
  <repo2>                               ab1b37c [main]
  ```
  With an empty queue the hook makes a worktree of the current repo, not of the second repo. A second-repo worktree
  needs a dispatch manifest, which this run did not make.
- Verdict line cites: no (a)/(b) output exists, so no Pass decision. Expected ("only (c) does") is a forecast and is
  not confirmed.

### T4 Task hooks (`TaskCreated`, `TaskCompleted`) VERDICT: NOT-RUN

- Claude Code 2.1.357; model id: none; plugin 1.29.0.
- Setup: throwaway git project `ntw-scratch/t4`, no `.foundry/releases`.
- Runs with the model calling `TaskCreate`/`TaskUpdate` (default tools, and `CLAUDE_CODE_ENABLE_TODO_TOOLS=1`): **not run**.
  Missing step: authenticated model session (same blocker as above); the tool list, firing signal and block result
  of both runs are therefore not recorded. Owner: operator.
- Partial, hook scripts called directly with synthetic payloads (this shows the hook logic, not that Claude Code fires it):
  ```
  TaskCreated   atom:rel-x/not-ready-atom -> exit 2
    foundry-task-created: REFUSED task_subject='atom:rel-x/not-ready-atom' — release 'rel-x': no manifest at <t4>/.foundry/releases/rel-x/release.yaml
  TaskCompleted atom:rel-x/not-ready-atom -> exit 2
    foundry-task-completed: REFUSED ... (same reason)
  TaskCreated   "plain task" -> exit 0
  ```
- The charter's FAIL consequence (issue, "hook protects nothing today") does not apply, because no FAIL was recorded.

### T7 Worktree clean-up (`foundry-worktree-gc.py` vs native / git-native) VERDICT: NOT-RUN

- Claude Code 2.1.357; model id: none; plugin 1.29.0.
- Missing steps: a GitHub throwaway repo with a PR merged by squash and "Automatically delete head branches" on, and an
  interactive session ended through the native exit prompt. Owner: operator. Not run: the hook-made worktree through
  Claude Code, the exit prompt, the remote-branch check, the `git fetch --prune` check against GitHub.
- Partial, local only (bare repo as a dummy remote, no PR, squash done by `git merge --squash`):
  ```
  branches atom/sq (squash-merged into main, pushed), atom/unmerged (pushed, not merged); both in worktrees
  $ git branch --merged main
  * main
  $ HOME=<scratch> python3 foundry-worktree-gc.py --repo <ws> --dry-run --no-gh
  counts: {"merged": 0, "open-pr": 0, "unmerged-no-pr": 2, "protected": 1}
  ```
  `git branch --merged` leaves the squash-merged branch. The script without `gh` also leaves it. So this run gives
  no sign that git-native clean-up replaces the script, and it does not decide the verdict. Note: the script refuses a
  `--repo` outside the operator's home, so `HOME` was set to the scratch dir for this run only.

### T8 Plugin status line (plugin `settings.json` `statusLine` vs `foundry-statusline-wrapper.sh`) VERDICT: NOT-RUN

- Claude Code 2.1.357; model id: none; plugin: throwaway `ntw-marker` 0.0.1 (version bump not run).
- Setup: `ntw-scratch/t8/plug` with `.claude-plugin/plugin.json`, `scripts/marker.sh` (prints `NTW-MARKER-7f3a91`) and root
  `settings.json` = `{"statusLine":{"type":"command","command":"${CLAUDE_PLUGIN_ROOT}/scripts/marker.sh"}}`.
  Throwaway `CLAUDE_CONFIG_DIR` has no user or project `statusLine`.
- `claude plugin validate plug`: exit 0. One manifest warning (no author). Directory-submission checks reported
  README and LICENSE missing; these are not manifest errors. No message about `settings.json`.
- Interactive marker check after install and after a version bump: **not run**.
  Missing step: `tmux` (not installed) and a logged-in interactive session. Owner: operator.
- Throttle and path-lookup gap check: not run, same missing step. Verdict cannot be PASS without it.

### T12 Foreground-wait nudge (`foundry-foreground-wait-warn.py`) VERDICT: NOT-RUN

- Claude Code 2.1.357; model id: none; plugin 1.29.0.
- Not run: 10 trials (5 polling, 5 `watch`-style) need a model that chooses how to wait.
  Missing step: authenticated model session. Owner: operator.
- `slow-check.sh` for the later run (not created in this run; no trial used it):
  ```
  #!/bin/sh
  sleep 90
  echo done
  ```

### T13 Cloud routine that wakes the command deck (`/schedule` `TICK` vs `foundry-routine-wake-prompt.py`) VERDICT: NOT-RUN

- Claude Code 2.1.357; model id: none; plugin 1.29.0.
- Not run: operator step by charter. Missing steps (owner: operator): confirm the exact `/schedule` line, create one
  one-time routine with read-only access to one throwaway repo, send `TICK <programme> <UTC>` to a running local deck
  session, record `pwd`, `ls -a`, `git -C <path> remote -v`, the routine id and scope, then delete the routine and record
  the routine list after deletion with the date. The charter keeps the verdict NOT-RUN until that deletion is recorded.
- No routine was created by this run. Nothing live exists to delete.

## Files and cleanup

Scratch work lived under `scratchpad/ntw-scratch/` and holds no credentials. No host or managed setting changed.
