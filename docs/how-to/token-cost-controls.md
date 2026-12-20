# Token-cost controls

Foundry sets three defaults that lower the token cost of a long session. This page explains each
control, how to change it and how to remove it. It also says what the doctor reports.

Why this matters: Claude Code sends the whole conversation with every request. A cached re-read is
cheaper than a fresh read, but a long conversation still costs tokens on every turn. A session that
compacts earlier, waits less in the foreground and runs its helper agents on a smaller model costs less.
Source: the [Claude Code cost guide](https://code.claude.com/docs/en/costs.md).

| Control | What Foundry sets | Where |
|---|---|---|
| Compaction window | `autoCompactWindow` with the value `250000` | `.claude/settings.json` |
| Foreground-wait warning | the hook `hooks/foundry-foreground-wait-warn.py` | the plugin |
| Subagent model | `CLAUDE_CODE_SUBAGENT_MODEL` with the value `"sonnet"`, inside `env` | `.claude/settings.json` |

The workspace installer (`create-agentic-workspace`) writes the two settings keys into a new settings
file. The updater (`npx update-agentic-workspace@latest`) and the installer with
`--existing --reconcile-floor` add each key only when it is absent. They never change a value that you
set. Run the updater to get the keys in an existing workspace.

## Compaction window

The key `autoCompactWindow` is a token count. With the value `250000`, a session compacts near `250000`
tokens. On a model with a 1M-token context window, the Claude Code default is 400K, and a session can
run later than that. The documented minimum is `100000`.

The doctor row `auto-compact` is OK when the effective value is a whole number from `100000` to `250000`. It
is advisory, never a failure, when the key is absent, is not a whole number, is below `100000` or above
`250000`, when a percentage override is set, when a user-level `modelSettings` entry holds a window above
`250000`, when the project value overrides a different user value, or when a settings file is unreadable.

The environment variable `CLAUDE_CODE_AUTO_COMPACT_WINDOW` takes precedence over the `autoCompactWindow`
setting, the `/autocompact` command and the `--autocompact` flag. The doctor reads it first.

The doctor reads the project file `.claude/settings.json`, the local file `.claude/settings.local.json`
and the user file `settings.json` in `$CLAUDE_CONFIG_DIR` (or `~/.claude`). The doctor follows a symbolic
link for the user settings file only. It does not follow a symbolic link for a workspace settings file;
it reports that source as unreadable.

### Change

Edit the value in `.claude/settings.json`. Use a whole number of `100000` or more. For one launch, start
Claude Code with `--autocompact`. For scripts, set `CLAUDE_CODE_AUTO_COMPACT_WINDOW`. The updater keeps
a value that is present, so your value stays.

### Remove

You cannot remove this key for good. The updater and the installer with `--existing --reconcile-floor` add
`autoCompactWindow` whenever it is absent at project scope, so a deleted key comes back on the next run.

To keep a user-level value, set the same key at project scope to the value you want. A project value always
wins over a user value, and the updater keeps a project value that is present. The doctor reports
`project overrides user` when the two values differ. That row is advisory, and it is the expected result
when you chose the project value on purpose.

## Foreground-wait warning

The hook `hooks/foundry-foreground-wait-warn.py` runs before each Bash command. It adds one fixed
warning to the agent's context when the command waits in the foreground. It never blocks: the command
runs. The warning points to `run_in_background: true`, the Monitor tool and `/foundry:merge-when-green`.

The hook has three categories. The first one that matches wins.

- `status-watch`: a command that watches a status, such as `gh pr checks <n> --watch`, `gh run watch`,
  `kubectl wait`, `kubectl rollout status`, `kubectl get ... -w`, a `logs -f` command, `watch`,
  `tail -f` or `journalctl -f`.
- `wait-loop`: an `until`, `while` or `for` loop that holds a `sleep`. A loop that ends with `done &` is
  not a wait in the foreground.
- `sleep`: a `sleep` of more than `10` seconds.

The hook does not catch a one-shot status check such as `gh pr checks 42`, because it sees one command at
a time. A rule sentence in the waiting skills and agents covers that case. It also does not look inside
`bash -c "..."`, a script file or `eval`.

### Change

The hook warns only. To make it quieter, set the opt-out in `.claude/settings.json`:

```json
{ "env": { "FOUNDRY_FOREGROUND_WAIT_WARN": "0" } }
```

The exact value is `0`. Any other value leaves the hook on.

### Remove

A plugin hook cannot be turned off one at a time, so use the opt-out above. To remove the hook for good,
remove its entry from the plugin's `hooks/hooks.json` in your own fork of the plugin.

## Subagent model

The key `CLAUDE_CODE_SUBAGENT_MODEL` in the `env` object, with the value `"sonnet"`, sets the default
model for subagents that no other source assigns a model. The general-purpose subagent then runs on
Sonnet, not on the model of the main conversation.

The setting does not change the built-in Explore and Plan subagents. A model that Claude passes when it
spawns a subagent, and a `model` field in an agent definition, win over it.

The three reviewer agents `security-reviewer`, `spec-reviewer` and `pr-reviewer` use `model: opus`. The
two builder agents `app-engineer` and `infra-engineer` use `model: sonnet`. These pins hold only while
`CLAUDE_CODE_SUBAGENT_MODEL_FORCE` is unset. If you set `CLAUDE_CODE_SUBAGENT_MODEL_FORCE`, it overrides
the pins, and the doctor says so.

The doctor row `subagent-model` is OK when a value is set. It is advisory when the key is absent, when
`CLAUDE_CODE_SUBAGENT_MODEL_FORCE` is set, when the project value overrides a different user value, or
when a settings file is unreadable.

### Change

Edit the value under `env` in `.claude/settings.json`, for example to `"haiku"`. The updater keeps a
value that is present.

### Remove

You cannot remove this key for good. The updater and the installer with `--existing --reconcile-floor` add
`CLAUDE_CODE_SUBAGENT_MODEL` under `env` whenever it is absent at project scope, so a deleted entry comes
back on the next run.

To keep a user-level value, set the same entry at project scope to the value you want. A project value
always wins over a user value, and the updater keeps a project value that is present.
