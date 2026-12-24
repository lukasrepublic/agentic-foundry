# Install the managed git deny rules

Foundry ships a Claude Code **managed settings** template: `managed-settings/managed-settings.json`. It holds one
list, `permissions.deny`. A managed deny rule binds every session on the machine. A session, a plugin or a project
file cannot turn it off. Claude Code refuses a matching command at once, with no prompt, and the agent goes on with
its next step.

The rules refuse these commands:

- a force push (`--force`, `-f`, `+<refspec>`, `--mirror`; `--force-with-lease` is admitted);
- the deletion of `main` or `release/*`, on the remote or on the local clone;
- `gh pr merge --admin`;
- `git commit --no-verify`, `git commit -n`, and a changed `core.hooksPath`;
- `git filter-repo`, `git filter-branch` and `rm -rf .git`.

The rules also refuse the agent's built-in `Edit` and `Write` tools on the user and project settings files
(`~/.claude/settings.json`, `~/.claude/settings.local.json`, `**/.claude/settings.json`,
`**/.claude/settings.local.json`, and the absolute forms `//**/.claude/settings.json` and
`//**/.claude/settings.local.json`) and on the plugin cache (`~/.claude/plugins/**`). Without this part, an agent
could lift a guard by editing a settings file or a hook file. **You change those files from your own terminal.** The
agent cannot help you edit them.

The git-discipline hook stays as an early warning. The GitHub branch rules and the required CI checks stay the
control for pushes and merges. The plugin never writes the system folder. You run the `sudo` command.

## Where the file goes

| System | File | Drop-in folder |
|---|---|---|
| macOS | `/Library/Application Support/ClaudeCode/managed-settings.json` | `/Library/Application Support/ClaudeCode/managed-settings.d/` |
| Linux and WSL | `/etc/claude-code/managed-settings.json` | `/etc/claude-code/managed-settings.d/` |

Claude Code merges the file with the `*.json` files in the drop-in folder. The Foundry list goes into the drop-in
file `managed-settings.d/foundry-git-deny.json`. This is the default target for install, update and remove. A
drop-in file never overwrites a managed file that your organisation already has.

## Install

Set the plugin folder in your own terminal. Use the installed version folder, for example
`PLUGIN=~/.claude/plugins/cache/agentic-foundry/foundry/<version>`.

First check the template. The plugin cache copy is writable by the same user that could tamper with it, so do not
trust it. Do not read the expected sha256 from the plugin folder (for example the CHANGELOG file there): that file sits
next to the template and has the same risk. Use one of these two sources instead:

- Read the sha256 from the tagged release page on GitHub, and compare it with the output of the command below.
- Or make a fresh clone of the repository, and compare the two files:
  `git show vX.Y.Z:managed-settings/managed-settings.json` (use the release tag for `vX.Y.Z`) against the plugin copy.

```sh
shasum -a 256 "$PLUGIN/managed-settings/managed-settings.json"    # macOS
sha256sum "$PLUGIN/managed-settings/managed-settings.json"        # Linux
```

If the two sha256 values differ, stop. Do not install the file.

Then copy it into the drop-in folder. The parent folders are `0755`, and the file is owned by root and is `0644`.

macOS:

```sh
sudo install -d -m 0755 -o root -g wheel "/Library/Application Support/ClaudeCode/managed-settings.d"
sudo install -m 0644 -o root -g wheel "$PLUGIN/managed-settings/managed-settings.json" \
  "/Library/Application Support/ClaudeCode/managed-settings.d/foundry-git-deny.json"
```

Linux and WSL:

```sh
sudo install -d -m 0755 -o root -g root /etc/claude-code/managed-settings.d
sudo install -m 0644 -o root -g root "$PLUGIN/managed-settings/managed-settings.json" \
  /etc/claude-code/managed-settings.d/foundry-git-deny.json
```

Use the single file `managed-settings.json` only if your system has no managed file yet and you do not want a
drop-in folder. The command below checks for an existing file and copies only when there is none, so it never
overwrites a file that is there. On Linux and WSL:

```sh
DEST=/etc/claude-code/managed-settings.json
[ -e "$DEST" ] && echo "exists: use the drop-in" || \
  sudo install -m 0644 -o root -g root "$PLUGIN/managed-settings/managed-settings.json" "$DEST"
```

On macOS, set `DEST="/Library/Application Support/ClaudeCode/managed-settings.json"` and use `-g wheel`.

## Verify

1. Start a new Claude Code session and run `/status`. The settings sources must show
   `Enterprise managed settings (file)`. If they do not, the file has no effect.
2. Run the doctor: `python3 "$PLUGIN/scripts/foundry-doctor.py"`. The row `managed-deny` must read
   `OK`. It reads `MISSING` when no template entry is installed, and `DRIFT` when some entries are missing, a file
   does not parse, or a file or its folder is not root-owned, is group-writable or world-writable, or is a symbolic
   link out of the system folder. The row is advisory: it never changes the doctor verdict. `OK` shows that the
   content is complete and the files look root-owned. The `/status` check shows that Claude Code applies them.

**Warning.** A higher-priority managed source makes Claude Code ignore this file. Server-managed settings and an
MDM profile (or a registry policy) rank above a file. If your organisation uses one, the file has no effect, and
`/status` does not show it. Put the list into that source instead.

## Update

When a new Foundry release changes the template, the doctor row reads `DRIFT` and names each missing entry. Verify
the new template as above (sha256 from the tagged release on GitHub, or from `git show` in a fresh clone), and run
the same `sudo install` command for the drop-in file again. Entries that your organisation added to other files stay
valid for the row: extra entries do not change `OK`. If you added entries to the Foundry drop-in file itself, merge
them by hand first.

## Remove

```sh
sudo rm "/Library/Application Support/ClaudeCode/managed-settings.d/foundry-git-deny.json"    # macOS
sudo rm /etc/claude-code/managed-settings.d/foundry-git-deny.json                              # Linux and WSL
```

This removes only the Foundry drop-in file. It never removes a managed file that your organisation owns. If you
used the single-file path, check that the file holds only the Foundry list before you remove it. A new session
then runs without the managed rules. The doctor row reads `MISSING`.

## What a deny rule cannot match

A deny rule is text matching, not a security boundary. It matches the command text as written. It cannot match:

- `bash -c '...'`, `sh -c '...'` and `eval`;
- shell variables and other indirection (`$CMD`, `git push $FLAG`);
- a script that the session writes and then runs;
- a `gh api` call that merges a pull request (`gh api -X PUT .../pulls/N/merge`) and the web UI;
- a `core.hooksPath` that is set by other means: a `GIT_CONFIG_*` environment variable, or an edit of `.git/config`
  or another config file;
- other spellings of a git option (other unique-prefix spellings of a long option, other global options such as
  `-P` or `--work-tree=`);
- a write to a settings file through `Bash` (`sed -i`, `tee`, a redirect). The `Edit` and `Write` rules cover the
  built-in tools only.

**The control for these is the GitHub branch rules and the required CI checks**: a ruleset with an empty bypass
list on `main` and `release/*`, a token that is not an admin, and a required merge-floor check. See
[the merge floor](../merge-floor.md). Your own test pass covers the rest; that is a practice, not a control.

A text rule over-matches a commit message that holds ` -n ` or `--no-verify` as text, for example
`git commit -m "explain -n"`. Reword the message.

The rules also refuse these harmless commands, because the text looks like a guarded command:

- `gh pr create --body "..."` when the body text names a force push;
- `grep` or `rg` on a file whose name contains "git", when the search text is `core.hooksPath` or `--no-verify`;
- `git config --get core.hooksPath` and `git config --unset core.hooksPath`.

The workaround for the first case is `--body-file` (or `-F`) with a file. For the other cases, run the command in
your own terminal.

The rules refuse `rm -f .git/index.lock`, because the text matches the `rm .git` rules. If git reports a stale lock,
remove the lock file from your own terminal.

In a container, the session user can have passwordless `sudo` and so can replace the managed file there. The GitHub
branch rules stay the control for pushes.
