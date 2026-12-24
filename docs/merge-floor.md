# The merge floor — how a change actually reaches `main`

Foundry does **not** ship a bespoke merge gate. The floor is your platform's own enforcement
plus two plugin-shipped layers, and every layer is labeled with what it actually enforces.
(Why no bespoke gate? A client-side copy of a server-side control is strictly weaker than
the original, minus the platform's tamper resistance — see [DESIGN.md](DESIGN.md).)

## Which tier are you on?

```
                 ┌──────────────────────────────────┐
                 │ Does your plan enforce rulesets? │
                 │  (public repo on any plan, or    │
                 │   private repo on a paid plan)   │
                 └──────┬──────────────────┬────────┘
                        │ yes              │ no (e.g. private + Free)
                        ▼                  ▼
                ┌───────────────┐   ┌─────────────────────────────┐
                │    TIER A     │   │           TIER B            │
                │  server-side  │   │   advisory at the server,   │
                │   REQUIRED    │   │   LABELED as advisory —     │
                │ status checks │   │   the git-discipline hook   │
                │  on `main`    │   │   is an early warning only  │
                └───────────────┘   └─────────────────────────────┘
                        │                  │
                        ▼                  ▼
                "nothing merges      "the server does not enforce;
                 without green        the hook only warns inside
                 checks" — GitHub's   Claude Code sessions; a human with
                 guarantee, not ours  push rights can still merge
                                      from their own terminal.
                                      We say so."
```

## The tier model

Determined by your platform plan (the shipped gate workflow prints a tier label in every
summary — a template string you set to match your plan when copying it; wired up in
QUICKSTART step 1). `scripts/foundry_tier_preflight.py` (below) is the one-command way to
apply the ruleset template and find out which tier your plan actually supports:

| Tier | Mechanism | Enforcement class |
|---|---|---|
| **A** | Branch protection / rulesets: your CI checks are **required status checks** on `main` | Server-side. An agent (or a human) cannot merge around it; there is nothing local to edit. |
| **B** | The same checks, always-reporting, **not** marked required (plans without rulesets: private repos on GitHub Free) | Advisory at the server — and **labeled advisory everywhere it appears**. The local git-discipline hook (below) is an early warning inside Claude Code sessions, not enforcement. |

`scripts/foundry_tier_preflight.py` applies the shipped create-shape ruleset template
(`rulesets/tier-a-merge-floor.json`) and then answers, from evidence and evidence alone,
whether Tier A is actually in effect: **a created ruleset is not evidence of enforcement** —
GitHub lets a private repo on a plan without ruleset enforcement create and store one, return
success, and enforce nothing. The only evidence this CLI accepts for `TIER-A` is a post-apply
read of the branch-rules probe (`GET rules/branches/{default_branch}`) — the endpoint that
reports what is actually enforced, never what was merely created. Run it read-only (no
`--apply`, no write token needed) to check the current state, or with `--apply` to install the
template first:

```
python3 scripts/foundry_tier_preflight.py --repo <owner>/<repo> \
  --context spec-link-base --context security-path-base --apply
```

On a private repository on a plan without ruleset enforcement, the honest and correct outcome
is `TIER-B (created-not-enforced)`: the ruleset is stored but the server does not enforce it,
so the checks above continue to run advisory-only.

The `release/*` template (`rulesets/tier-a-merge-floor-release-branches.json`) sets `"do_not_enforce_on_create": true` on its required checks, because a new release branch is cut from a `main` squash commit that carries no PR checks, and without the flag GitHub refuses to create the branch.
The flag skips the required checks only for the push that creates the branch. Every later push to the branch, and every PR into it, still needs the checks.
There is a residual risk. The template has no `creation` rule, so anyone with write access can create a `release/*` branch at any commit, and commits that never went through an atom PR can start the branch.
`main` stays protected: the release PR from the branch to `main` still runs the merge gate, and the `main` ruleset still requires it.
To close the gap, add a `creation` rule to your copy of the template and list your own bypass actors (the people or apps allowed to cut a release branch). The shipped template cannot name them, because every repository has different actors.

## The release tag rule

A tag push runs the workflow file of the tagged commit. A person who can push a tag on any commit can also change the workflow on that commit, so no check inside the workflow can stop a bad tag. The control is a tag ruleset on the server. Foundry ships the template `rulesets/release-tags.json`. It targets `refs/tags/v*` and blocks creating, updating and deleting those tags.

The template has an empty `bypass_actors` list. Before you apply it, add the bypass actors who may create release tags (the people or apps that cut your releases). With an empty list, nobody can create a `v*` tag, and your next release is blocked. List named people or apps as bypass actors, never a role: a role lets every holder of it create release tags.

`/foundry:doctor` prints the row `release-tag-rule`. It is `ok` when your repository has an active tag ruleset that covers `refs/tags/v*` with `creation`, `update` and `deletion`, an empty `exclude` list and no bypass actor that is a repository role (or an organization admin with bypass mode `always`). Otherwise it is advisory and names the template, so a repository without the rule is told, not blocked. The row is never red, and it only reads (GET requests through `gh api`).

## Layer by layer

1. **Your CI** — whatever your repo already runs (tests, lint, build). Foundry adds
   nothing here and replaces nothing.
2. **The gate workflows** (templates in this repo's own `.github/workflows/` — copy or
   adapt): `spec-link-base` (a code-change PR must carry a lane signal — see *The two lanes*
   below) and `security-path-base` (a diff touching auth/secrets/dependency surfaces requires a
   posted security-review verdict). Both run on `pull_request_target`, so GitHub takes their
   definition from your default branch rather than the PR's merge ref — a fork cannot rewrite the
   gate that grades it. They are checkout-free by design, which is what makes that trigger safe.
   Both are **always-reporting**: they
   post `success (not applicable)` rather than staying silent, so they can be marked
   required on Tier A without deadlocking.

### The two lanes (and the escape hatch you should know about)

`spec-link-base` passes a PR on any **one** of three conditions, and it is worth knowing all three
before you rely on the gate:

| Condition | Lane | What it means |
|---|---|---|
| `Spec: <workspace spec path>` in the PR body | **factory** | The change is governed by a Ready spec and its contract. This is the lane the product is built around. |
| A `lane:light` **label** | **light** | The author is asserting the change is charter-governed rather than spec-governed. A `Lane: light` line in the PR body does not count, because a PR body is written by its author. |
| Every changed file is `.md`/`.txt`/`.png`/`.svg`/`.pdf` | n/a | Docs-only diff; the spec requirement does not apply. |

**The light lane is discretionary, and nothing verifies a charter exists.** A label from anyone
with write access, and the spec-link requirement is satisfied. The gate's summary says
*"charter-governed"*, but that phrase describes the applier's claim, not a check the workflow
performed. An outside contributor cannot *self*-assert it, because only the label counts, but a maintainer can grant it freely.

That is a deliberate trade, not an oversight: this gate's job is to make an ungoverned change
**visible** — in the PR body, in the checks tab, and in the audit trail — rather than
impossible. A mechanism-level ban would have to enumerate every way around it, and the
operator's own review is the terminal control regardless. But you should size the guarantee
accurately: `spec-link-base` green means *"a lane was declared"*, not *"a Ready spec
covers this diff"*. If you want the stronger property, require the `Spec:` form and drop
the light lane from your copy of the workflow — it is four lines of shell.

### The `provenance-ready` check (spec was Ready at the pinned commit)

`provenance-ready` closes the gap that `spec-link-base` leaves: a `Spec:` line proves a lane was declared,
not that the spec was Ready. For a PR that names a spec, or that changes `.foundry/build-provenance.yaml`,
the check reads the marker, fetches each pinned workspace commit, and runs the same Ready function as the
in-session hook (`foundry_authz.spec_state`). It fails when the marker is missing, malformed, empty, pins a
foreign repository, pins a commit that is not on the workspace default branch, names a spec that was not
Ready, or when the PR names a spec that the marker does not pin. A PR with no `Spec:` line and no marker
change is `not applicable`, so the check only works together with a required `spec-link-base`.

Its required context is `provenance-ready / provenance-ready`. It runs on `pull_request_target`, reads the PR
only through the API, and never checks out PR code. The private workspace is read with a short-lived GitHub
App installation token (`contents: read`, workspace repository only) minted in the `provenance-ready`
environment, which only the default branch can use. That environment policy limits where the secret can be
used; it is not a barrier against forks. The barrier is that `pull_request_target` runs the workflow from the
default branch and no pull request code runs. Setup for the operator: environment `provenance-ready`
with secret `PROVENANCE_APP_PRIVATE_KEY` and variables `PROVENANCE_APP_ID` and `PROVENANCE_WORKSPACE_REPO`
(the workspace repository name). Make the check required only after it has reported on a real PR.

When you make `provenance-ready / provenance-ready` required, pin it to the GitHub Actions app
(`integration_id` `15368`) in the ruleset's `required_status_checks`. An unpinned required check is
satisfied by any commit status with the same name, and a fake status can be posted by anyone who can
write statuses. The pin stops a status posted with a personal token. It does not stop a
same-named check from a workflow that the pull request itself adds, because that workflow also runs as the
GitHub Actions app. This residual stays open: review every change to `.github/workflows/**`.

### The `done-when` check (the atom's done_when evidence is made in CI)

`done-when` runs the `done_when` locators of a built atom in CI, so the CI run is the evidence. It does not
read a record that the builder wrote. The in-session `TaskCompleted` hook stays; this check is a layer that an
agent cannot switch off. It applies to a pull request that names a spec, that has `.foundry/build-provenance.yaml`
in its head, or that changes it. A pull request that names a charter is `not applicable`.

The list of locators comes from the acceptance contract at the workspace commit that the marker pins, so the
pull request cannot shorten it. The check runs the kinds `test:` (pytest, at least one test must pass), `cli:`
(exit code zero), `file:` (a non-empty regular file inside the checkout) and `checkpoint:` (the surfaces `test:`,
`cli:` and `file:`, with the operator `count_gte`). It fails on an empty list, an unknown kind, an unknown
checkpoint, a locator that runs longer than fifteen minutes, and a job that runs longer than forty-five minutes.

It runs code from the pull request, so it has three jobs in one `pull_request_target` workflow. The `plan` job
holds the short-lived read token, runs only base-repository scripts, reads the pull request as data and passes
the validated list as an artifact. The `run` job runs the locators and holds no secret, a read-only
`GITHUB_TOKEN` and no cache. The `done-when` job fails unless both jobs succeeded. Its required context is
`done-when`. Setup for the operator: environment `done-when` (default branch only) with secret
`DONE_WHEN_APP_PRIVATE_KEY` and variables `DONE_WHEN_APP_ID` and `DONE_WHEN_WORKSPACE_REPO`. The App is
installed on the workspace repository only, with `Contents: read`.

GitHub takes the workflow file for `pull_request_target` from the default branch (`main`), not from the pull
request. A pull request into `release/*` is therefore graded by the workflow on `main`. The check first runs on
release pull requests after the release reaches `main`. The check refuses fork pull requests: the `plan` job
fails when the head repository is not this repository, before it reads the private workspace or uses the token,
because a fork would run its own code beside a check that can read private contracts.

Two residuals stay open. The locators and the code behind them run as the pull request wrote it, so a
`conftest.py` can forge the verdict of the `run` job; it holds no secret, so the damage is a false pass. And a
pull request that edits the workflow takes effect only after it merges. Your own review of the diff and your
test pass cover both. That is a practice, not a control.

### The git-discipline hook

3. **The git-discipline hook** (`hooks/foundry-git-discipline.sh`, PreToolUse) — fast feedback
   to an agent inside a Claude Code session, before the server refuses.

   This hook is an early warning, not enforcement. The server ruleset is the control.
   On Tier A, GitHub refuses a force push, a branch deletion and a merge without green required
   checks, from any client. On Tier B nothing refuses them; `/foundry:doctor` says so in its
   `merge-floor-tier` row. Its `merge-floor-token` row warns when the token `gh` uses is a
   repository admin or a ruleset bypass actor, because such a token can bypass the rules.

   **What it refuses.** Each clause of the command (split on `;`, `&&`, `||`, `|`, `&` and
   newlines outside quotes) is read at its command position, after `NAME=value` assignments and
   the closed wrapper list `env`, `command`, `builtin`, `exec`, `nohup`, `time`, `sudo` and
   `xargs`. A path-qualified verb (`/usr/bin/git`) counts as the verb.
   - a force push to a protected branch (`main`, `release/*`, and any name added with the hook
     argument `--protected`); a force push with `--all` or `--mirror`; a force push that names no
     destination when the current branch or its upstream is protected or cannot be read, or when
     `-C`, `--git-dir`, `--work-tree` or `GIT_DIR=` points it at another repository;
   - deletion of a protected branch (`git branch -D`, `git push --delete` or `:<branch>`,
     `git update-ref -d`);
   - `gh pr merge --admin`. This is the only merge refusal. A plain or `--auto` merge passes,
     because the server rulesets enforce the required checks. `/foundry:merge-when-green <pr>`
     stays the documented merge route; an admin merge is an operator action, from the operator's
     own terminal or the GitHub web interface;
   - `git commit --no-verify` (or `-n`), `git filter-repo`, `git filter-branch`, and `rm -rf` on a
     `.git` path;
   - with the hook argument `--strict-history` only: `git reset --hard` and `git rebase -i`.

   A refusal exits with code `2` and prints one JSON object on stdout
   (`hookSpecificOutput.permissionDecision: "deny"` and an `observation` with `guard`,
   `evidence`, `retryable` and `remediation`) and one line on stderr.

   **What it does not read** (unread; documented, not chased): heredoc bodies; `bash -c`,
   `sh -c` and `eval` strings; variable indirection; aliases; scripts that the command writes
   and then runs; and wrappers outside the closed list (for example `ssh`, `watch`,
   `find -exec`, `parallel`). A bypass report that uses one of these is closed as "by design".
   Text in a heredoc body, or in a quoted `-m "…"` message, that names a guarded command is
   therefore not refused.

   **How it fails.** A payload with no command passes. Once a command is recovered, a decision
   step that fails, runs past ten seconds or reaches no verdict is refused. The hook starts one
   `python3` process; from it, only `git symbolic-ref` and `git config --get` (five seconds each,
   every `GIT_*` variable removed). It starts no `gh` process and makes no network call.
   Configuration comes only from its arguments in `hooks/hooks.json`, and an argument can only
   widen the protected set. The hook has no in-session off-switch.

## What this floor does and does not claim

- On **Tier A**, "nothing merges without green required checks" is a *platform*
  guarantee — the strongest claim we make, and it's GitHub making it, not us.
- On **Tier B**, the server does not enforce. The hook warns *within sessions* but does not
  enforce, and a human with push rights can still merge from their own terminal. We say so. A tool that
  claims fail-closed enforcement from purely client-side machinery is overclaiming — the
  trust model ([DESIGN.md](DESIGN.md)) is built on not doing that.
- **`spec-link-base` green does not mean "Ready".** It means a lane was declared, and
  one of the two lanes is self-asserted (see *The two lanes* above). The spec-first floor (the Definition of Ready) is
  enforced where work starts — `foundry_authz.is_ready` in the dispatch gates — not by this check. Read the two together or you will over-trust the
  badge.
- The floor governs **admission**. Whether the release actually works is the
  certification tail's job (`/foundry:certify-local` — deploy once, run the real
  journeys), and whether it ships is the operator's sign-off. Three different questions,
  three different mechanisms, none pretending to be the others.

A managed-settings deny list adds a local layer that a session cannot turn off. It refuses force push, `gh pr merge --admin`, `--no-verify` and history rewrites at once, and blocks agent edits of the settings files. See [Install the managed git deny rules](how-to/install-managed-git-deny.md); the server rules above stay the control.
