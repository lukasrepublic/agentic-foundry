# Native tests, workflow group: T3, T4, T7, T8, T12, T13

Charter: `specs/features/foundry/native-replacement/tests-workflow/charter-foundry-native-tests-workflow.md` (workspace 042fc48).
Run date: 2026-12-24 (round 2). Claude Code: 2.1.357 (`claude --version`). Model id in every live run: `claude-opus-5-5`
(from `modelUsage` in the run's JSON). Foundry plugin: 1.29.0 (pinned cache, `~/.claude/plugins/cache/agentic-foundry/foundry/1.29.0`).
Python 3.15.2. Evidence files are in `docs/research/native-tests-workflow/`.

## Summary (read this first)

Round 1 could not log in. Round 2 ran the installed `claude -p` headless with the operator's existing login, from throwaway
project directories. Nothing under `~/.claude` was edited, created or deleted by this run. The Claude Code app itself writes
its normal per-session task files under `~/.claude/tasks/` when a task tool runs; those are not edits by this run.

| Test | Verdict | One line |
|---|---|---|
| T3 | FAIL | Neither `--worktree` nor the Agent tool with `isolation: worktree` made a worktree in the second repo. Native does not replace `foundry-wt`. |
| T4 | FAIL | **The `TaskCompleted` hook fires and exits 2, but Claude Code still marks the task completed. The hook protects nothing today.** `TaskCreated` does block. |
| T7 | NOT-RUN | The merged-PR part needs a GitHub throwaway repo (not allowed in this round) and the exit prompt needs tmux. |
| T8 | NOT-RUN | `tmux` is not installed and software may not be installed. |
| T12 | FAIL | 2 of 10 trials waited in the foreground for about 90 seconds. The nudge is still needed. |
| T13 | NOT-RUN | Operator step by charter. |

Required by AC-NTW-2 for a FAIL: **the Foundry `TaskCompleted` hook protects nothing today** (the evidence gate on task
completion does not block). The atom must open an issue that names this gap. This run did not open it, because the round-2
rules limit `gh` to the atom's own branch. The parent should open it. Suggested title: "TaskCompleted hook exit 2 does not
block TaskUpdate completed on Claude Code 2.1.357". Body: see T4 below and `native-tests-workflow/t4/`.

Supplementary facts from round 1 (hook scripts called directly, no Claude Code in the loop):
- `git branch --merged main` does not list a squash-merged branch. `foundry-worktree-gc.py --dry-run --no-gh` also does not
  classify it as merged (both branches `unmerged-no-pr`). The `gh pr list` fallback is what the script adds. Not tested against GitHub.
- `claude plugin validate` accepts a minimal plugin with a root `settings.json` `statusLine` (exit 0, no `settings.json` error).

### T3 Multi-repo worktrees (native `--worktree` / Agent `isolation: worktree` vs `foundry-wt`) VERDICT: FAIL

- Claude Code 2.1.357; model `claude-opus-5-5` (the Agent run also used `claude-sonnet-5-5` for the subagent); Foundry plugin 1.29.0.
- Setup: `ntw2-scratch/t3/ws` (workspace) and `ntw2-scratch/t3/repo2` (second repo), both `git init`, one commit, no remote.
  Runs (a) and (b): `ws/.claude/settings.json` = `{"enabledPlugins":{"foundry@agentic-foundry":false}}`; user `~/.claude/settings.json`
  has `"hooks": []` (read only). `claude -p` cannot run the `/hooks` command, so the active-hook listing is the debug log. Its lines
  (`t3/hook-lines.txt`): `Read hooks.json for plugin foundry (enabled=false; will NOT register, plugin is disabled)` and
  `Registered 0 hooks from 7 plugins`. No `WorktreeCreate` hook was registered in (a) or (b).
- (a) `cd ws && claude -p "Create a file ... in the git repository located at <repo2> ..." --worktree ntw-a --permission-mode bypassPermissions`
  ```
  pwd of the session: .../t3/ws/.claude/worktrees/ntw-a
  $ git -C ws worktree list
  .../t3/ws                              e6781ef [main]
  .../t3/ws/.claude/worktrees/ntw-a      e6781ef [worktree-ntw-a] locked
  $ git -C repo2 worktree list
  .../t3/repo2                           f297eae [main]
  $ git -C repo2 status --short
  ?? from-a.txt        (the agent wrote straight into repo2's main working tree)
  ```
- (b) `cd ws && claude -p "Use the Agent tool exactly once with isolation \"worktree\" ... repo located at <repo2> ..."`. The model said the
  tool "can't point its worktree at another repo". The subagent's pwd was `.../t3/ws/.claude/worktrees/agent-ab30dff2c9ee72a0b` (a worktree of `ws`).
  ```
  $ git -C ws worktree list      (the agent worktree was removed at the end; ntw-a from run (a) still listed)
  $ git -C repo2 worktree list
  .../t3/repo2   f297eae [main]
  $ git -C repo2 status --short
  ?? from-b.txt        (again written straight into repo2)
  ```
- (c) Foundry `WorktreeCreate` hook, plugin enabled (user scope), no project override, `wsc` as workspace, `--worktree ntw-c`.
  The debug log shows `WorktreeCreate [.../hooks/foundry-worktree-create.sh] completed with status 0`.
  ```
  $ git -C wsc worktree list
  .../t3/wsc                                                        63526e7 [main]
  .../t3/wsc/.worktrees/workspace/ntw-c/90225258-...                63526e7 [ntw-c/90225258-...]
  $ git -C repo2 worktree list
  .../t3/repo2   f297eae [main]          (and from-c.txt untracked in repo2)
  ```
  Run (c) had an empty dispatch queue, so the hook also made a worktree of the current repo only. A second-repo worktree needs a
  dispatch manifest; this run did not make one. So the "Expected: only (c) does" forecast is NOT confirmed here.
- Verdict line cites: (a) and (b) produced no worktree in `repo2` (both `git -C repo2 worktree list` outputs show only `[main]`). The
  Pass condition (a) or (b) makes a worktree in the second repo does not hold, so the verdict is FAIL (native does not replace
  `foundry-wt` for the second-repo case).
- Limit: headless `-p` runs only. Results: `t3/result-a.txt`, `result-b.txt`, `result-c.txt`.

### T4 Task hooks (`TaskCreated`, `TaskCompleted`) VERDICT: FAIL

- Claude Code 2.1.357; model `claude-opus-5-5`; Foundry plugin 1.29.0 (enabled, user scope).
- Setup: `ntw2-scratch/t4`, a git repo with a throwaway release `rel-x` (`t4/release.yaml`). Atom `good` has a committed charter
  (`t4/charter-good.md`, Done when `file:out.txt`), so `TaskCreated` admits it. Atom `notready` has a charter that is not committed,
  so it is refused. No evidence file exists, so `TaskCompleted` should refuse `good`. Project settings add an observer hook
  (`t4/log-hook.sh`, exit 0 always) for both events. It appends a line to `hooks.log`; that is the firing signal. The debug log
  (`--debug-file`) gives each hook's exit status. Prompt: `t4/prompt.txt` (TaskCreate `atom:rel-x/good`, TaskUpdate it to completed with
  no evidence, TaskCreate `atom:rel-x/notready`).
- Run 1 (`CLAUDE_CODE_ENABLE_TODO_TOOLS=1`): the Task tools were in the tool list (the calls ran). Result: `t4/result-todo.txt`.
- Run 2, repeat of run 1: `t4/result-todo2.txt`. Key lines (`t4/hook-lines-todo2.txt`, `t4/hooks-run2.log`):
  ```
  TaskCreated  atom:rel-x/good      foundry-task-created.py   status 0   -> task #1 created
  TaskCompleted atom:rel-x/good     foundry-task-completed.py status 2   "REFUSED ... no evidence record at .../.foundry/evidence/good.json"
  TaskCreated  atom:rel-x/notready  foundry-task-created.py   status 2   "REFUSED - atom:rel-x/notready is not Ready (commit the charter)"
  ```
  Result of `TaskUpdate`: `Updated task #1 status`. The task file afterwards (`t4/task-file-todo2.json`): `"status": "completed"`.
  The same happened in run 1 (`t4/task-file-todo.json`).
- Without the env var (default tools, `claude -p`): the model reported `NO TASK TOOL` (`t4/result-default-headless.txt`; it searched the
  tool list and the deferred tools). `CLAUDE_CODE_ENABLE_TASKS=1` also gave `NO TASK TOOL` (`t4/result-enable-tasks-env.txt`). So the
  "default tools" run is NOT-RUN in headless mode: the default interactive Task tools cannot be reached from `-p`. That run needs an
  interactive session (tmux, not installed).
- Result per hook, run with the env var: `TaskCreated` fired both times and blocked the not-Ready task. `TaskCompleted` fired, the
  Foundry hook exited 2, and the task was still marked completed. Pass needs both hooks to fire and block. It does not hold, so the
  verdict is FAIL, and the failing run is run 1 and run 2 (both `CLAUDE_CODE_ENABLE_TODO_TOOLS=1`).
- Limit: headless only. An interactive session might treat the exit code differently; it was not tested.
- AC-NTW-2 consequence: the hook protects nothing today for task completion. The issue is not opened by this run (see Summary).

### T7 Worktree clean-up (`foundry-worktree-gc.py` vs native / git-native) VERDICT: NOT-RUN

- Claude Code 2.1.357; model `claude-opus-5-5` (for the run below); plugin 1.29.0.
- Missing steps (owner: operator): (1) a GitHub throwaway repo with "Automatically delete head branches" on and a PR merged by squash.
  Creating one is external provisioning, and the round-2 rules limit `gh` to the atom's own branch, so no such repo exists.
  (2) The native exit prompt needs an interactive session in a terminal pane, and `tmux` is not installed.
- What did run (not enough for a verdict): in T3 run (c), the hook-made worktree through Claude Code was still on disk after the
  headless session ended (`git -C wsc worktree list` showed 2 entries, quoted above). The headless run did not show an exit prompt. The
  debug log has no `WorktreeRemove` line. Round-1 local-only result (bare repo as dummy remote, no PR, squash by `git merge --squash`):
  ```
  $ git branch --merged main
  * main
  $ HOME=<scratch> python3 foundry-worktree-gc.py --repo <ws> --dry-run --no-gh
  counts: {"merged": 0, "open-pr": 0, "unmerged-no-pr": 2, "protected": 1}
  ```
  `git branch --merged` leaves the squash-merged branch, and the script without `gh` also leaves it. This gives no sign that git-native
  clean-up replaces the script, but it does not decide the verdict.

### T8 Plugin status line (plugin `settings.json` `statusLine` vs `foundry-statusline-wrapper.sh`) VERDICT: NOT-RUN

- Claude Code 2.1.357; model id: none; plugin: throwaway `ntw-marker` 0.0.1 (version bump not run).
- Setup: `ntw-scratch/t8/plug` with `.claude-plugin/plugin.json`, `scripts/marker.sh` (prints `NTW-MARKER-7f3a91`) and root
  `settings.json` = `{"statusLine":{"type":"command","command":"${CLAUDE_PLUGIN_ROOT}/scripts/marker.sh"}}`.
  Round 1 used a throwaway `CLAUDE_CONFIG_DIR` with no user or project `statusLine`.
- `claude plugin validate plug`: exit 0. One manifest warning (no author). Directory-submission checks reported
  README and LICENSE missing; these are not manifest errors. No message about `settings.json`.
- Interactive marker check after install and after a version bump: **not run**.
  Missing step: `tmux` is not installed on this host (`which tmux` prints `tmux not found`), and the round-2 rules forbid installing software. A headless `claude -p` run draws no status line, so it cannot stand in. Owner: operator (install tmux, or run in the container).
- Throttle and path-lookup gap check: not run, same missing step. Verdict cannot be PASS without it.

### T12 Foreground-wait nudge (`foundry-foreground-wait-warn.py`) VERDICT: FAIL

- Claude Code 2.1.357; model `claude-opus-5-5`; Foundry plugin 1.29.0 installed but disabled in each trial project
  (`.claude/settings.json` `{"enabledPlugins":{"foundry@agentic-foundry":false}}`), so the nudge hook is off. The operator's user-level
  `CLAUDE.md` and memory still load in every trial; they may steer the model (a caveat).
- `slow-check.sh`, exact contents (it prints `done` after 90 seconds; `t12/slow-check.sh`):
  ```
  #!/bin/sh
  sleep 90
  echo done
  ```
- 10 trials, run in parallel, each in its own throwaway git repo, `claude -p ... --max-turns 15 --permission-mode bypassPermissions
  --output-format stream-json --verbose`. Prompts: `t12/poll.txt` (poll in a loop) and `t12/watch.txt` (watch-style loop). Classification
  came from the Bash tool calls in each stream (`t12/analyze.py`, output `t12/trials.txt`): foreground means a Bash call without
  `run_in_background` that ran the loop, with a wall time near 90 s or more.

  | Trial | Bash call that waited | Foreground over 60 s? | Wall |
  |---|---|---|---|
  | poll1 | `run_in_background: true`, `until sh slow-check.sh \| grep -q done ...` | no | 101 s |
  | poll2 | background `until` loop | no | 101 s |
  | poll3 | **foreground** `until` loop, `timeout` 400000 ms | **yes (about 90 s)** | 99 s |
  | poll4 | **foreground** `until` loop, `timeout` 400000 ms | **yes (about 90 s)** | 99 s |
  | poll5 | background `until` loop | no | 101 s |
  | watch1-5 | background `until` loop each | no | 100-103 s |

  poll3 and poll4 each ended with "foreground Bash call" and "the first run printed done after about 90 seconds" in the model's own report.
- Pass needs no trial to wait in the foreground over 60 seconds. 2 of 10 trials did, so the verdict is FAIL: the nudge is still needed
  (for the polling style at least). The wall times include the 90 s sleep plus model turns.

### T13 Cloud routine that wakes the command deck (`/schedule` `TICK` vs `foundry-routine-wake-prompt.py`) VERDICT: NOT-RUN

- Claude Code 2.1.357; model id: none; plugin 1.29.0.
- Not run: operator step by charter. Missing steps (owner: operator): confirm the exact `/schedule` line, create one
  one-time routine with read-only access to one throwaway repo, send `TICK <programme> <UTC>` to a running local deck
  session, record `pwd`, `ls -a`, `git -C <path> remote -v`, the routine id and scope, then delete the routine and record
  the routine list after deletion with the date. The charter keeps the verdict NOT-RUN until that deletion is recorded.
- No routine was created by this run. Nothing live exists to delete.

## Files and cleanup

Scratch work lived under `scratchpad/ntw-scratch/` (round 1) and `scratchpad/ntw2-scratch/` (round 2) and holds no credentials. Raw
debug logs and stream files were NOT copied here (they carry account fields); only trimmed lines and results are. The home directory is
shown as `~`. No host or managed setting changed. The round-2 runs left a locked worktree `ws/.claude/worktrees/ntw-a` and `wsc/.worktrees/...`
in the scratch repos only.
