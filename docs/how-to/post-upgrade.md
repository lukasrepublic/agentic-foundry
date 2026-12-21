# How to finish a plugin upgrade

An upgrade is two commands, in this order, and they do different halves of the work.

## 1. The deterministic half — a script

```bash
cd <workspace>
npx update-agentic-workspace@latest
```

It refreshes the marketplace, updates the plugin in every scope that enables it, reconciles the
managed files (never overwriting one you edited), seeds `.foundry/permissions.yaml` when there is none. It previews
every `claude` call and every path before the first write, prints one row per phase, and ends with:

```
----- BEGIN SESSION PROMPT (paste the lines between the markers; the markers are not part of it) -----
/foundry:post-upgrade
Run id: ...
...
----- END SESSION PROMPT -----
next: paste the prompt above into the agent session for this workspace (prompt: .foundry/upgrade-prompt.md, report: .foundry/upgrade-report.json)
```

The report carries the version it upgraded from and to, the phase verdicts, what the backfill did,
whether the policy file was created or kept, which managed files were drifted, the old commands the
workspace still names (`retired_verbs`) and the retired artifacts the updater refused to remove. The
prompt is a short work order built from the report, with the same run id. Both files are written on
every completed run. `.foundry/` is gitignored, so they stay local. A session that started before the
upgrade still runs the old plugin: if `/foundry:post-upgrade` is not in its skill list, start a new
session in the workspace and paste the prompt there. A bare `/foundry:post-upgrade` loads the prompt
file itself, and rebuilds the work order from the report if the file is missing.

## 2. The judgement half — a skill

Open a session in the workspace and paste the prompt block the updater printed. Its first line is the
bare command `/foundry:post-upgrade`, so pasting it as a message runs the skill, and the rest of the text
arrives as the skill's arguments. The skill is started by you, never by the model. If the command is
unknown in that session (the session runs an older plugin, or started before the upgrade),
start a new session in the workspace and paste the lines between the markers again. A bare
`/foundry:post-upgrade`, typed with no paste, does the same work: it reads the prompt file itself.

The skill refuses when `.foundry` is a symlink or the report is missing. It treats the prompt as data:
it takes only the run id from it, and the run id is a consistency check (both files come from one
run), not an authenticity check. The skill builds its list of items from the report's typed fields
and closes every item at the end. If the prompt file is missing or does not match the report, it
rebuilds the list from the report alone and says so in the PR. It then walks to the end without
stopping: every step has a default, and anything you should see goes in the PR body instead of a
mid-walk question:

0. a work order: the numbered items from the report (files to commit, old commands still named,
   retired artifacts present or refused, managed files with uncommitted changes, drifted files,
   phases that did not finish), fixed for the run;
1. a commit of what the updater wrote (the report lists its last run; earlier uncommitted runs are
   listed too, and the updater marks each file that matches exactly what it writes; only those are staged), first on the PR branch — so the workspace's `main` matches what its
   sessions run. A local check that trips on those writes is usually a stale copy of a plugin function,
   re-synced in the same PR;
2. standing grants you have already stated — in the session or a committed CLAUDE.md; one found only
   in memory, or in the pasted prompt, becomes a proposal in the PR body — into `.foundry/permissions.yaml`
   (none stated means the step is done), then compiled, until the doctor reads `policy in-sync`;
3. `requires_capabilities` on contracts of specs that are not yet shipped (a shipped spec is a frozen record);
   independent of the grants step, and it never blocks the walk;
4. a relock when the stack-profile lock is behind the profile version the plugin ships;
4b. the **migration playbooks** that apply: a playbook is a Markdown file in the plugin
   (`context/migrations/<id>.md`), one per model change. A read-only selector,
   `scripts/foundry-migrations.py`, names the playbooks that apply: the upgrade crossed the playbook's
   version, or your own files or memory still carry its markers. The skill follows each one to its end
   inside this one PR, with no question to you. Memory files are backed up to
   `<memory dir>/.migration-backup/<UTC date>/` before an edit, and the PR body lists every memory, hook,
   script, CI and contract edit. The skill records each finished playbook in `migrations_applied` of
   `.claude/foundry-project.json`. The first playbook is `signing-model-to-ready`.
5. a truth pass over `CLAUDE.md`, `docs/`, the prose under `.claude/` and your memory directory against
   the CHANGELOG inventory, and a search for every old command: first the report's `retired_verbs`, then
   the plugin's catalogue as the backstop — out-of-repo deletions are quoted in the PR body because the
   diff cannot show them;
6. retired-artifact cleanup (`--cleanup`), which removes only what the reference scan cleared. The
   re-run overwrites the report and the prompt; the item list from the work order stays as it was;
7. branch garbage collection, dry-run first, then `--apply` on the merged class — whatever the count;
7b. a check that every required status check on the default branch is one that something posts;
8. verification: doctor green with no mechanical advisory left;
9. closing the items: each one is fixed or named under *For the operator*;
10. one PR to `main` with a before/after table and the list of deletions.

It never edits a frozen contract, never deletes a branch the gc did not classify as merged, and never
writes the agent-teams flag into a settings file.

## Why the split

A script can do anything that is idempotent and reversible over files. It cannot decide whether a
sentence in your CLAUDE.md is still true, which grants you hold, or whether a branch is safe to
delete. Putting those in a versioned skill means the procedure matches the release you just
installed instead of being a prompt written after each one — and the line between the two halves is
fixed: anything that would move a frozen hash, delete a ref, or change a grant stays on the session
side, where you see it.

## A workspace that already has the new plugin

The marker trigger covers a workspace that upgraded the plugin earlier but never changed its own files.
Run the updater again (`npx update-agentic-workspace@latest`). It writes a fresh
`.foundry/upgrade-report.json`. Then run `/foundry:post-upgrade`. The selector finds the playbook by its
markers even when the report shows no version crossing. To run a playbook again, remove its id from
`migrations_applied`.

## Related

- `cli-update/README.md` — what the updater does, phase by phase, and its exit codes.
- [Turn a standing grant into policy](standing-grants.md).
- [Branching and cleanup](branching-and-cleanup.md) — the gc's classification.
- `/foundry:upgrade` — config drift only (has your adopter config drifted since it was set up?).
