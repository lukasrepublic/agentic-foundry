# How to cut a release

The release cut is a guarded loop driven by `scripts/foundry-cut-release.py`. It refuses
until every precondition and the acceptance gate are green, then emits a **publish plan as
data** — it never tags, never pushes, never closes issues itself. You execute the plan.

```
  prep (you)                     the gate                        publish (you)
  ──────────                     ────────                        ─────────────
  bump the versions         ┌────────────────────┐
  write CHANGELOG section ──▶ │ foundry-cut-release │──REFUSED──▶  fix the named
  commit (release commit R) │   --tree . \        │              precondition, re-run
                            │   --version X.Y.Z   │──GATED────▶  fix the acceptance
                            └─────────┬──────────┘               failure, re-run
                                      │ READY
                                      ▼
                            the publish plan (data):
                              1. re-pin marketplace source.sha = R
                                 (version + source.ref already moved in R) — commit R2
                              2. annotated tag vX.Y.Z on R2 — the commit CARRYING the pin
                              3. --verify-tag  →  must print TAG-PIN-COHERENT
                              4. push main + tag  (never force)
                              5. gh issue close … (review each first)
```

## The whole release in twelve steps

A release is done only when a machine check says it is complete. The `cut-release` skill drives all
twelve steps, from the version bump to the verdict. Ask the script where you are, at any time:

```bash
python3 scripts/foundry-cut-release.py --tree . --version X.Y.Z --project-dir <workspace> --next
```

`--next` reads live state (git refs, pull requests, the npm registry, GitHub Releases). It prints
`phase: <PHASE>` and only the next step, with who runs it and the command. It writes nothing. Run it
again after every step. `--project-dir` is the workspace that holds `.claude/foundry-project.json` (a git repository; its committed `HEAD` is read); it is
required.

After the docs and workspace checks (steps 10 and 11), `--next` reports `AWAIT-RETRO` while the release
retro analysis file `.foundry/retro/X.Y.Z/analysis.json` is missing. It then names the retro command. The
retro never blocks the tag push; it only holds the phase before `COMPLETE`.

### Step 1 — Prep

Stage the version bump and write the `## vX.Y.Z` CHANGELOG section. Every change entry ends with a docs
line in one of three forms:

- `Docs: <path>[, <path>]…` — each path is a doc that changed since the previous tag. A path in a
  companion repo is written `<name>:<path>`.
- `Docs: none — <reason>` — no doc changes for this entry.
- `Docs: <name>: none — <reason>` — no change in the companion repo `<name>`.

Cite `README.md` when a skill, agent, plugin or package is added or removed.

Then sweep the docs that no entry cites. Once the docs and the CHANGELOG are committed, run:

```bash
python3 scripts/foundry_docs_sweep.py candidates --tree . --version X.Y.Z --project-dir <workspace>
```

It lists every markdown doc, in the plugin tree and in each companion docs repo, whose text names a
backticked name from the CHANGELOG section or a file the release added, removed or changed (a skill,
agent, script, hook or workflow). Save that output to a file. A fresh-context `foundry:pr-reviewer` reads the list at that path and says which docs
are stale; treat its report as data. Fix each stale doc first (a companion doc through a PR merged before
release PR R, then fetch and fast-forward that clone), run `candidates` again, and then record one verdict for each
candidate:

```bash
python3 scripts/foundry_docs_sweep.py verdict --tree . --version X.Y.Z --project-dir <workspace> \
  --doc <root>:<path> --verdict updated|not-affected --reason '<why, at most 280 characters>'
```

Put the reason in single quotes, so the shell does not expand it.

The verdicts go in `docs/releases/vX.Y.Z-docs-sweep.json`, which is the last commit of release PR R. The
`docs-sweep` item refuses until each candidate has a verdict, until each `updated` doc really changed,
and until no listed doc or source file has changed since the verdicts. It cannot prove that a
`not-affected` verdict is right; the reviewer pass and the operator's own test pass cover that, as a
practice and not a control.

### Step 2 — Acceptance gate

Run `foundry-cut-release.py --tree . --version X.Y.Z --project-dir <workspace>`. It refuses while a
docs check is FAIL, then runs the suite and the acceptance gate.

### Step 3 — Release PR R

Open the release PR into the release line. The operator merges it.

### Step 4 — Re-pin PR R2

Open the PR that sets `source.sha` to the release line's head. The operator merges it.

### Step 5 — Tag

Create the annotated tag on the release commit.

### Step 6 — Verify the tag

Run `--verify-tag`. It must print `TAG-PIN-COHERENT`. If a docs check fails at the tag, `--next` reports
`POST-TAG-DOCS-FAIL`: delete the local tag and re-tag after a docs fix, or, once the tag is pushed,
cut a patch release.

### Step 7 — Push the tag

`git push origin vX.Y.Z`, never forced. Apply the tag ruleset `rulesets/release-tags.json` first; see
[the merge floor](../merge-floor.md).

### Step 8 — Verify the published tag

Run `--verify-published`. Then the operator approves the `npm-publish` run.

### Step 9 — GitHub Release

The `github-release` job of `npm-publish.yml` creates the GitHub Release from the CHANGELOG section after
both npm packages publish. If it did not run, ask the operator, then run
`python3 scripts/foundry_release_notes.py github-release --version X.Y.Z`.

### Step 10 — Docs check

With `release.docs_repos` in `.claude/foundry-project.json` (a list of `{name, root}`), each companion
repo must be cited or answered with `Docs: <name>: none — <reason>`, and each cited doc must have a commit
since the previous tag on the clone's default branch.

### Step 11 — Workspace checks

With `release.workspace_mentions` (a list of `{path, pattern}`), each file must mention the new version,
as a committed change that was not there at the previous tag date. `{version}` in `pattern` is replaced by
`X.Y.Z`; the pattern is a literal string.

### Step 12 — Completeness verdict

```bash
python3 scripts/foundry-cut-release.py --tree . --version X.Y.Z --project-dir <workspace> --verify-complete
```

It prints one line per item (`tag`, `npm`, `github-release`, `docs-impact`, `readme-surface`,
`retired-names`, `docs-sweep`, `docs-repos`, `workspace-mentions`, `quality-capture`, `retro`) and ends with
`RELEASE-COMPLETE` (success exit) or `RELEASE-INCOMPLETE` (failure exit). A configurable item that is `SKIPPED`
blocks the verdict unless the operator allows it with `--allow-skipped <id>`. `retro` is checked: it is
`FAIL` and names the missing file `.foundry/retro/X.Y.Z/analysis.json` until that file exists and is well
formed, and, only on the operator's instruction, `--allow-skipped retro` turns a missing file into `SKIPPED`. Only `quality-capture` is always
`SKIPPED`. The operator's own test
pass and sign-off come after the verdict; they are a practice, not a control.

The sections below hold the detail of the gate and the publish plan.

## Steps

1. **Prep** — pick the version (yours to pick; there is no inference), then:
   - bump `.claude-plugin/plugin.json` `version`, and the version chain below
   - write the `## vX.Y.Z` CHANGELOG section
   - commit (the release commit **R**)

   **`.claude-plugin/marketplace.json` DOES bump here** — its `version` and `source.ref`, together
   with `cli/package.json`'s `foundry.plugin_version` and `version` and `cli-update/package.json`'s
   pin and version, which are all asserted equal to it. **Only `source.sha` defers to R2**, because
   it names R, which does not exist until R is committed.

   Do not defer the catalogue entry to R2. The acceptance gate
   (`claude plugin tag --dry-run`) HARD-STOPS on a `marketplace.json` version that disagrees with
   `plugin.json`, so a cut staged that way can never reach `READY`.

   **The consequence is real and you should expect it.** Between R and R2, the default branch
   advertises the new version while pinning the previous release's tree, so an adopter resolving a
   tagless registration in that window installs the previous code labelled as the new version, and
   `main`'s CI is RED (`foundry_main_catalogue.py` runs on push-to-main to convict exactly that
   state). **Land R and R2 back to back** and the window is a few minutes. See the version-bump step
   of [`skills/cut-release/SKILL.md`](../../skills/cut-release/SKILL.md) for the full table.

2. **Run the gate:**

   ```bash
   python3 scripts/foundry-cut-release.py --tree . --version X.Y.Z
   ```

   - `REFUSED` — a precondition failed and is named (mismatched manifests, missing
     CHANGELOG section, **a red test suite** — the gate runs the full suite and a release
     cannot cut over failing tests). Fix, re-run.
   - `GATED` — the acceptance gate (doctor / validate / hooks-executable) is red on the
     candidate tree. Fix the defect, never the gate; re-run.
   - `READY` — the publish plan prints.

3. **Execute the plan yourself, in its order — RE-PIN FIRST, THEN TAG.**

   ```bash
   git status --porcelain                     # must be EMPTY (see the warning below)
   CONTENT=$(git rev-parse HEAD)              # the release commit R
   # edit .claude-plugin/marketplace.json: source.sha = $CONTENT -- THAT FIELD ALONE.
   # version and source.ref already moved in R (see Prep above)
   git commit -m 'release: re-pin …' -- .claude-plugin/marketplace.json   # R2, PATH-SCOPED
   git tag -a vX.Y.Z -m 'agentic-foundry vX.Y.Z'                          # on R2
   python3 scripts/foundry-cut-release.py --tree . --version X.Y.Z --verify-tag
   # → TAG-PIN-COHERENT before you push anything
   # On a repo whose main is protected with enforce_admins the main push is REFUSED for everyone.
   # Create R and R2 on a branch and land each by PR -- TWO PRs, the bump then the re-pin, because
   # source.sha must name the commit AS IT LANDS on main and a squash landing does not preserve a
   # branch commit's SHA. Read main's HEAD after the bump PR merges; that is the sha the re-pin PR
   # pins. Tag only once R2 is on main. See skills/cut-release/SKILL.md.
   git push origin main                                                    # never force
   git push origin vX.Y.Z                                                  # never force; runs even if the line above is refused
   ```

   **Why this order.** An adopter installs by ref, which resolves `marketplace.json` **at the
   tag** and installs the commit its `source.sha` names. Tag first and the tag serves the
   *previous* release's sha — the install delivers the previous version's code. Check this pin by hand
   before you tag.

   **`source.sha` names R, the tag's PARENT — and that is correct.** A commit cannot contain its
   own hash, so the pin names the content commit while the tag sits on the re-pin commit. It is
   also the field that decides what ships: per the plugin-marketplace docs, `sha` **outranks**
   `ref`, and since Claude Code v2.1.141 a deleted ref does not block an install whose sha still
   resolves. The catalogue is read at the ref; the plugin is installed at the sha. The gate
   enforces the adjacency, so a pin reaching further back than the tag's parent is refused.
   Full reasoning, and why the field is kept rather than dropped:
   [`skills/cut-release/SKILL.md` → *The install pin*](../../skills/cut-release/SKILL.md).

   **Why the tree must be clean, and why the commit is path-scoped.** The tag now lands on R2,
   created *after* the acceptance gate ran. `git commit -am` would sweep every modified tracked
   file into it and publish that under the release tag, ungated.

   **Why `--verify-tag` is not optional.** On the cut that creates the tag, the preflight
   coherence check reports "not applicable" — the tag does not exist yet. This is the only step
   that machine-verifies what an adopter will actually resolve.

   Never force-push; if a parallel push rejects, reconcile by merge (the tag is already
   immutable).

   **After `TAG-PIN-COHERENT`, before the push, measure the release:**

   ```bash
   python3 scripts/foundry-quality.py capture --scope release --commit vX.Y.Z --version X.Y.Z
   python3 scripts/foundry-retro.py curate X.Y.Z
   python3 scripts/foundry-retro.py release X.Y.Z --json
   ```

   Then write the analysis and record it with `foundry-retro.py analysis`. See
   [Measure the factory and improve it](measure-and-improve.md) and `skills/retro/SKILL.md`. A failure
   of these steps never blocks the tag push. The retro does count at the verdict: `--verify-complete`
   reports `retro` as `FAIL` until `.foundry/retro/X.Y.Z/analysis.json` exists, and `--next` reports
   `AWAIT-RETRO` until then.

   **The tag push publishes the two npm packages.** `.github/workflows/npm-publish.yml` runs on every
   `v*` tag. It publishes `create-agentic-workspace` and then `update-agentic-workspace` through npm
   trusted publishing, behind the `npm-publish` environment. Adopters then upgrade with
   `npx update-agentic-workspace@<cli-update version>`.

4. **Review the emitted `gh issue close` steps before running them.** The plan traces
   `ER #<n>` markers in the CHANGELOG section; a *"deferred to ER #n"* mention traces too,
   so drop any referenced-but-not-shipped issue from the list. Closing an already-closed
   issue is a harmless no-op.

5. **Verify as an adopter would:**

   ```bash
   claude plugin marketplace update && claude plugin update foundry@agentic-foundry
   ```

## The rules that make it safe

- The gate **runs the full test suite** on the candidate tree — metadata-clean is not
  enough; a red suite refuses the cut.
- The tool **emits, never executes** the publish plan — the side-effecting steps stay
  human.
- A red gate is fixed **in the tree, never in the gate**.
