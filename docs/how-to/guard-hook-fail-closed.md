# Recover from a guard hook that fails closed

Four Foundry hooks are guards. Each guard sets `"onFailure": "block"` and a short `timeout` in `hooks/hooks.json`.
If a guard cannot start, crashes, exits with an unexpected code (not success and not a refusal), prints invalid JSON, or runs longer than
its timeout of half a minute, Claude Code refuses the action. The action is not carried out "just in case". This needs Claude Code
2.1.295 or later.

The cost: a broken guard can stop the Bash calls or the edits of a session. That includes the calls that would
repair it. Only you, the operator, can lift the block. This page tells you how.

## 1. Which hooks fail closed

| Hook | Event | Class | Why |
|---|---|---|---|
| `foundry-git-discipline.sh` | PreToolUse, Bash | guard: `onFailure "block"` | It refuses force push, admin merge and ref deletion. A silent failure would let them through. |
| `foundry-cloud-cli-exec-guard.sh` | PreToolUse, Bash | guard: `onFailure "block"` | It refuses a bare cloud CLI when you set a wrapper. With no wrapper it always exits with success, so it blocks nothing for a project that never set one. |
| `foundry-cwd-enforce.sh` | PreToolUse, Edit, Write, MultiEdit, NotebookEdit | guard: `onFailure "block"` | It is the write-jail of a linked worktree. |
| `foundry-task-created.py` | TaskCreated | guard: `onFailure "block"` | It refuses a task for a Story that is not Ready. |
| `foundry-plugin-scripts-allow.py` | PreToolUse, Bash | advisory: `onFailure "continue"` | It only grants permission to the plugin's own scripts. If it fails, the normal permission prompt applies. |
| `foundry-foreground-wait-warn.py` | PreToolUse, Bash | advisory: `onFailure "continue"` | It adds one warning sentence and never blocks. |
| The session start, session end, worktree and compaction hooks | SessionStart, SessionEnd, WorktreeCreate, WorktreeRemove | advisory: no key | They set up or clean up. A failure shows a notice. A failed `WorktreeCreate` already fails the worktree creation. |
| `foundry-task-completed.py`, `foundry-teammate-idle.py` | TaskCompleted, TeammateIdle | no effect: no key | Claude Code ignores `onFailure` on these events. |

The advisory hooks stay fail-open on purpose. A `block` on a convenience hook would turn a bug in it into a full
Bash outage.

## 2. The two messages

When a guard fails, Claude Code shows this text:

```text
failed; blocking because onFailure is "block"
```

When a guard runs past its timeout, the text says `timed out`. The call is blocked after half a minute, not after the
default of ten minutes.

Likely causes: the script file is missing or has lost its exec bit, `python3` is missing, the plugin cache is
half updated, or the host is slow enough that a guard takes more than half a minute.

## 3. Break-glass steps (operator only)

Run these from a terminal **outside the session** that is blocked.

1. Turn the plugin off, repair it, then turn it on again:

   ```text
   claude plugin disable foundry@agentic-foundry
   claude plugin enable foundry@agentic-foundry
   ```

2. Or start one session with every hook off. This takes precedence over project and local settings:

   ```text
   claude --settings '{"disableAllHooks": true}'
   ```

Claude Code has no way to turn off one hook and keep the others. Both steps turn off all plugin hooks until the
repair is done. Re-enable the plugin when it is repaired, and run `/foundry:doctor`.

## 4. The agent must not lift a block

The agent must not try to lift a block itself. It must not edit `hooks/hooks.json`, a settings file or the plugin
cache, and it must not start a session with hooks off.

- Where no managed settings are installed, this is a practice, not a control. An agent with `Edit` or `Write` can
  still change those files, because the write-jail admits them.
- Where the managed deny rules are installed (see [Install the managed git deny rules](install-managed-git-deny.md)),
  it is partly backed by those managed deny rules. They deny only the agent `Edit` and `Write` tools on the user and
  project settings files and on `~/.claude/plugins/**`. They do not deny a write made with `Bash` to those paths.
  That Bash write stays a practice, not a control.

## 5. Windows without Git Bash

A hook command that is written for Bash can fail on Windows when Git Bash is missing. With `block`, that failure
blocks the call. Install Git for Windows, or set `CLAUDE_CODE_GIT_BASH_PATH` to the `bash.exe` of your install.

## 6. What `onFailure` does not close

`onFailure` closes process-level failures only: the hook cannot start, exits with a bad code, times out, or prints
invalid output. The guard scripts keep their own deliberate `exit-0` paths, and this change does not touch them. For
example, the cloud-CLI guard is inert when it cannot resolve a wrapper, and the git-discipline guard exits with success on an
empty payload. The control for pushes and merges stays the GitHub branch rules and the required checks.

## Which Claude Code versions

- Claude Code 2.1.323 and later loads the plugin and enforces `engines`. The guard hooks are fail-closed.
- Claude Code 2.1.295 to 2.1.322 loads the plugin and strips `engines`. It supports `onFailure`, so the guard hooks
  are fail-closed, but the version floor is not enforced.
- Claude Code 2.1.76 to 2.1.294 loads the plugin. It does not know `onFailure`. It may ignore the setting, or it
  may not load `hooks/hooks.json` at all. This is not verified. The guard hooks are not fail-closed.
- Claude Code 2.0.15 to 2.1.75 does not load the plugin.

See the [README](../../README.md#requirements).
