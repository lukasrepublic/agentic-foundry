---
name: dispatch
description: 'Dispatch one Ready atom''s implementation to a worker in an isolated worktree via the native Agent tool. Use for "implement <atom>", "dispatch the worker for <atom>". For several Ready atoms at once use the foundry-release-wave workflow.'
---

# /foundry:dispatch

> **Scope and triggers** (kept out of the frontmatter description so the skill listing stays small): Dispatch one Ready atom's implementation to a worker via the native Agent tool (/foundry:dispatch). The lean replacement for the bespoke dispatch-queue + dispatch-agent stack — no queue/flock/manifest for SINGLE-REPO adopters. A MULTI-REPO adopter (workspace ⟷ product-clone) adds a minimal target_repo manifest + WorktreeCreate redirect + foundry-wt. Trigger to implement a Ready atom (one that meets the Definition of Ready) in an isolated worktree, or point at workflows/release-wave.js for single-repo multi-atom fan-out.

The lean dispatch path — a native-primitive replacement for the bespoke dispatch stack. Worker spawn = the native **`Agent` tool**
(`isolation: "worktree"`, structured return); multi-atom fan-out = the native
**`Workflow` tool** (`workflows/release-wave.js`). For a **single-repo** adopter
this replaces the bespoke `dispatch-agent` + `.claude/dispatch-queue/` machinery (queue
manifests, flock, `wt claim`, WorktreeCreate prereqs, `result.json` polling, fan-out
hygiene) — native primitives subsume it.

> **Single-repo only.** Native `isolation:worktree` worktrees the **session repo** (the
> workspace). It cannot reach a separate gitignored **product clone**, so a **multi-repo**
> adopter (workspace ⟷ product-repo, e.g. acme-app, or self-hosting `agentic-foundry/`)
> still needs a re-extracted minimum: an explicit **`target_repo`** (a committed
> contract field of a Ready spec), a per-spawn **dispatch manifest**, the **`WorktreeCreate` hook**
> (`foundry-worktree-create.sh`) that redirects the worktree to the named product repo via
> **`foundry-wt`**, and worktree-time binding of the worker to that named repo (so its PR can only
> land there). See *Multi-repo dispatch* below. This is not the heavyweight bespoke queue — it is
> the one fact native isolation cannot provide (which repo to worktree).

## Native default vs. the deprecated bespoke fallback (feat-foundry-dispatch-on-native-workflow, AC-DNW-1..4)

**Native is the default, unconditionally, for both a single atom and a wave** — a single atom
dispatches via the native `Agent` tool (below); a multi-atom wave dispatches via the native
`Workflow` tool (`workflows/release-wave.js`, see *Multi-atom fan-out*). Neither routes
through the bespoke `dispatch-queue`/process-spawn machinery by default.

The bespoke process-spawn path (`foundry-fanout` / `foundry-spawn-worker` + the
`FOUNDRY_DISPATCH=bespoke` opt-in switch) went through deprecate-then-remove and was **removed** — neither script ships and nothing consumes the switch. Native
`Agent`/`Workflow` dispatch is the only path (`workflows/release-wave.js` for single-repo
multi-atom fan-out).

## When to trigger

- "implement `<atom>`", "/foundry:dispatch `<atom>`", "dispatch the worker for `<atom>`".
- For a release wave (N atoms): use `workflows/release-wave.js` via the `Workflow` tool, not N serial dispatches.

## Preconditions (fail-closed)

1. **Ready.** The atom's spec and `acceptance-contract.yaml` must be Ready
   (`foundry_authz.is_ready`: Definition of Ready passes and the current content of both files
   is committed). A DRAFT atom is never dispatched. Refuse otherwise: "atom `<x>` is not Ready:
   <reasons>; fix it to the Definition of Ready and commit the spec."
2. **Spawn context.** The `Agent` tool's worktree-isolated worker must run from a
   context whose worker writes are not hook-blocked (a real dispatcher session, not a
   plain operator `claude -n` session — there, `worker-cwd-enforcement` fail-closes a
   non-null-`agent_id` subagent that has no `assignment.json`; do the work inline
   instead).
3. **Context-diet lint (advisory).** Before spawning, run the assembled prompt through
   `python3 scripts/foundry_dispatch_lint.py <prompt-file-or-stdin>` — it flags an inlined spec/contract body or a
   per-artifact block over the inline cap, naming the offending span. Advisory / fail-open at
   dispatch time (never blocks a spawn); add `--strict` to make a non-empty finding list a hard
   gate (e.g. in a CI preflight).

## Procedure (single atom)

1. **Resolve** the atom spec + its committed `acceptance-contract.yaml`; confirm it is Ready (`foundry_authz.is_ready`: the Definition of Ready is met).
2. **Invoke the native `Agent` tool** — no queue, no manifest:
   - `subagent_type`: the engineer agent. Use `foundry-infra:infra-engineer` for an atom whose checkpoints
     use an infra surface (`tofu-plan` or `gitops-diff`), and `foundry:app-engineer` for every other atom,
     framework atoms included.
   - **Infra engineer needs `foundry-infra`.** When the atom's surface selects the infra engineer and
     `foundry-infra:infra-engineer` is not an available agent type in this session, stop before you
     start a worker. Tell the operator to run `claude plugin install foundry-infra@agentic-foundry`.
     Do not start another engineer agent in its place.
   - `isolation: "worktree"` — native worktree (auto-cleaned if unchanged). The
     `foundry-cwd-enforce` write-jail composes on top.
   - `schema`: the structured result (below) — replaces reading `.agent/result.json`.
   - `prompt`: the worker contract — a **claim check** (AC-WCD-1), not an inline payload:
     > Implement the Ready atom whose spec + committed `acceptance-contract.yaml` are by PATH
     > under `$CLAUDE_PROJECT_DIR/specs/features/…` — resolve and Read them in your own
     > context; do not expect either inlined here beyond a per-artifact cap of `<N>` chars
     > (`$CLAUDE_PROJECT_DIR/.foundry/dispatch-inline-cap`, default 2048 — a short quoted
     > checkpoint is fine, the whole normative region or the whole contract is not). Any
     > code-repo evidence artifact you produce (walk-evidence, test/build logs) resolves
     > relative to your own worktree root — never `$CLAUDE_PROJECT_DIR`. Do not weaken any
     > committed acceptance-contract checkpoint. Run the live-seam walk (real boot + Chrome
     > MCP / real seam) against each committed checkpoint's locator. Follow
     > `context/branch-discipline.md` — build on `atom/<id>` cut from the release's integration
     > branch, one push only after your local suite (and doctor) is green, and target the PR at
     > `release/<version>` (never `main`) whenever the release manifest names one. After your local
     > suite is green, run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-quality.py" capture --scope pr --commit HEAD
     > --base <PR target branch>` to record the quality snapshot (a failure of this step never blocks the PR). Then cut the PR via
     > `gh pr create`, with a body line `Spec: specs/features/<…>` that names the atom's Ready spec
     > by its workspace-relative path, never an absolute path (the spec-link gate in
     > `docs/merge-floor.md` reads it); the merge floor (branch protection / required CI checks, plus
     > `hooks/foundry-git-discipline.sh` within sessions) decides the merge. Return the structured result per the
     > worker return contract below (pointers only).
3. **Consume the structured return** (native) — `{branch, pr_url, files_touched, seam_verdict, summary}`. No `result.json` polling; the `Agent` tool returns it directly. Record the build outcome: write the structured return to a file and run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-outcome.py" build --atom <release>/<atom> --result <file>` (it keeps only `status`, `seam_verdict`, `branch` and `pr_url`).
4. **The merge floor.** The PR is admitted by the native merge floor — branch protection / required
   CI checks (`docs/merge-floor.md`), plus `hooks/foundry-git-discipline.sh` for any merge attempted
   from inside a session. Who merges is the *Merge authority* section of `skills/command-deck/SKILL.md`.

`scripts/foundry-autonomy-instrument.py` (report-only, six ratios
mined from transcripts + the spec corpus) is the standing autonomy instrument
(feat-yield-and-silent-yield-instrument, autonomy-continuation R1).

## Worker return contract (claim-check) — AC-WCD-2

RETURN POINTERS ONLY: a status enum and evidence PATHS — NEVER return a full file body.

This rule is carried by every dispatch template (this skill's step-2 worker contract above, and
the implement brief in `workflows/release-wave.js`, which states it verbatim) so a compliant worker never
round-trips an artifact it could reference by path instead: a spec, a contract, a diff, a log — the
worker Reads it directly in its own context and returns only the PATH to it (plus the structured
fields below), never its body.

## Result schema (replaces result.json)

```json
{"branch": "<str>", "pr_url": "<str|null>", "files_touched": ["<path>"],
 "seam_verdict": "PASS|FAIL|EVIDENCE-MISSING|NOT-APPLICABLE",  # worker-self-reported live-seam result ("walk_verdict" is the legacy name for this field)
 "summary": "<str>", "status": "ready|failed",
 "evidence": ["<path — walk-evidence / test / build artifact, never the artifact's body>"]}
```

`status` is a closed enum (`ready|failed`); `evidence` and `files_touched` are paths, never inlined
bodies (the claim-check rule above).

## Multi-atom fan-out

Run `workflows/release-wave.js` through the `Workflow` tool with `args` = the
list of Ready atom spec paths, or `{ atoms: [...], base_sha }` / `{ waves: [[...], ...], base_sha }`
where `base_sha` is the output of `git rev-parse HEAD` that you ran yourself before the call. With
`base_sha` given, the workflow records it as the dispatch base and starts no probe agent; without it,
the workflow spends one small agent call to read HEAD. An invalid `base_sha` (not a full 40- or 64-hex commit id) is logged and falls back to the probe. It pipelines each atom `implement → verify`
independently (native concurrency cap + journaling + `resumeFromRunId`), replacing the
bespoke fan-out-hygiene checklist + the durable queue for the in-session case.

### Per-worker ephemeral env isolation + the conductor mutex (feat-foundry-per-worker-ephemeral-env-and-conductor-mutex, AC-PWE-1..4)

Concurrent fan-out (up to the native Workflow concurrency cap) means N workers may each bring
up an ephemeral dev/test environment at once — a recorded design gap (a design-partner): identical fixed-port
compose services collided and forced live-seam walks to serialize, and a duplicate-conductor
race let two sessions drive the same release onto shared worktrees concurrently.
`scripts/foundry_env_isolation.py` fixes both:

- **Non-colliding port/namespace per worker (AC-PWE-1).** Each worker's ephemeral env claims
  its port via `allocate_ephemeral_port()` — **OS-assigned dynamic (ephemeral) ports**
  (`socket.bind((host, 0))`). The kernel's atomic `bind(2)` is the coordination: concurrently
  starting workers cannot be handed the same port (no unsynchronized read-then-bind). **Hand-off
  caveat:** that atomicity holds only while the socket is HELD OPEN — the `close()` →
  real-service-`bind()` hand-off is its own TOCTOU window, so a worker should keep the foundry
  socket open until its real service binds (or hand off via `SO_REUSEPORT`/fd-passing), never
  `close()` then assume the port is still reserved.
- **Conductor mutex — one driver per release (AC-PWE-2).** Before a driver (a `/foundry:dispatch`
  loop or `release-wave.js` orchestrator) starts driving a release wave, it acquires
  `acquire_conductor_mutex(release_id, blocking=False)` — `fcntl.flock(LOCK_EX|LOCK_NB)` keyed
  by the release id's CANONICALIZED form, so differently-spelled invocations of the same release
  (including a `v`+whitespace spelling, e.g. `"v 0.19.0"` — whitespace is collapsed before the
  leading-`v` strip) contend for the same lock. **FAIL-CLOSED**: acquisition failure means the
  driver must not proceed. A dead holder's lock is reclaimable without a separate staleness check
  — the kernel auto-releases a flock at process exit/SIGKILL, so reclaim is the same atomic
  `flock()` call, never a racy two-step client protocol.
- **Reaped on worker death (AC-PWE-3).** `hooks/foundry-env-reap.sh` (SessionEnd) also reclaims
  a worker's port allocation if it died abnormally (crash/SIGKILL) without releasing —
  preservation anchors on the holder's live start-time alone (`command` is advisory-only: a live
  worker that `exec()`s into its real service changes argv but keeps its pid+start-time), and a
  `ps`-probe FAILURE is treated as inconclusive and preserves rather than convicting a live
  worker — so it never reclaims a still-live concurrent worker's allocation, including under a
  transient probe error.
- **Single-worker path is unchanged (AC-PWE-4).** A lone dispatch acquires the conductor mutex
  without contention and the existing `env-hygiene` teardown lifecycle is untouched.

Live-seam: `python3 -m pytest tests/test_env_isolation.py -q`.

### Worker definition-of-done self-gate (feat-foundry-worker-dod-self-gate, AC-WDG-1..4)

Closes a recorded design gap (a design-partner empirical driver): a worker that is deterministically destined to BLOCK at the
merge floor can otherwise false-green into a wasted, context-rebuilding resume. Before
`release-wave.js` accepts an implement worker's `status: 'ready'` as ready, the worker's Verify stage
runs the **definition-of-done self-gate** — the ci.yml command battery + the btb-gates lane checks
— over the worker's diff (the change
between the dispatch-recorded base sha and the worktree HEAD):

What the shipped probe actually runs (its fixed prompt in `workflows/release-wave.js`): the
ci.yml command battery locally against the candidate branch, every committed `checkpoints[]`
locator (against the candidate and against the dispatch-recorded base sha), and a check that
the PR carries its btb-gates lane signal. The dispatch-recorded base sha is captured once, up
front, before any implement worker starts: from the caller's `base_sha` argument when given, else by a
fixed framework-authored probe. (The
originating spec also designed allowed-paths diff-subset and `git merge-base` equality checks
— those are design intent not yet in the shipped probe prompt; the `security-path` CI gate and
reviewer pass cover scope today.)

**Mechanized, not trust-the-worker (AC-WDG-1).** The invocation is a separate, hardcoded `agent()` step
`release-wave.js` always spawns between the implement worker's return and the Verify stage — its prompt
is fixed framework content, never assembled from anything the implement worker said, so a worker cannot
silently skip it. **Result semantics:** if the gate ran and >=1 check failed, `release-wave.js` marks
the impl `status: 'failed'` with the typed failing-check ids (a non-empty subset of `allowed-paths` /
`checkpoint` / `base-sha`) and a human reason, and skips the Verify stage (AC-WDG-2). If the gate could
not be run to a verdict — script errors/absent/crashes/never invoked, distinct from ran-and-failed — it
is treated as a fail-closed `gate-unrunnable` not-ready result; an unrunnable or un-invoked gate is
never a pass (AC-WDG-4, enforced independently by both the script's own exit code and
`normalizeSelfGateResult()`'s pure-compute floor in `release-wave.js`).

**Anti-spoof (AC-WDG-1 mechanization).** There is no bespoke merge-gate module for a worker to shadow.
The spoof-resistance comes from invocation shape: the self-gate step is a separate, framework-authored `agent()` call
with a fixed prompt (`release-wave.js`, never assembled from anything the implement worker said), so a
worker cannot talk its way past it, and `normalizeSelfGateResult()` treats any malformed/absent/never-
produced return as `gate-unrunnable` (fail-closed) rather than a silent pass.

**Not a trust boundary or security control.** A best-effort producer-side shift-left optimization only
— its sole claim is catching a deterministically-BLOCK-destined worker early. It has no merge
authority: the native merge floor (`docs/merge-floor.md` — branch protection / required CI checks, plus
`hooks/foundry-git-discipline.sh` within sessions) re-derives its own checks independently and cannot be
bypassed by anything this self-gate reports; a worker that tampers with local state to pass the
self-gate is still caught there.

Live-seam: `python3 -m pytest tests/ -q` green in the worktree (the converted suite carries the self-gate's assertions).

## Implement in the main session

For one atom or a small change, the operator paces the loop and one accountable context implements the
atom inline. No worker is dispatched and no queue is written. This is a normal session, not a separate
process: Definition of Ready, build, merge floor, certify and operator sign-off all still apply.

1. Confirm the atom is Ready (`foundry_authz.is_ready`). If it is not, finish `/foundry:spec-review` and
   commit the spec first.
2. Set the native `/goal` to the atom's `done_when` (the contract's `done_when` list, or the charter's
   `## Done when` section) at the start. The harness's own stop-tracking then reads the same criterion as
   this skill.
3. Implement inline against the committed `acceptance-contract.yaml`. Do not weaken a checkpoint.
4. Run the live-seam walk (a real boot plus a browser or the real seam) against each checkpoint locator.
   - **Fast lane for breadth (page-context fetch plus SSE tail).** For many cases against one seam, drive
     the app's API from the browser page context (real cookies and session, the real model and database
     seam, not a mocked client) and parse the streamed response.
   - **Conversation independence.** Independent single-shot page-context calls behave differently from
     multi-turn, stateful flows. Verify conversation-state independence. Do not assume it.
   - **The UI walk stays authoritative.** The fast lane is for breadth only. Do not substitute it for the
     UI walk on stateful or multi-turn paths.
5. Cut the PR (`gh pr create`). The merge floor decides. Who merges is the *Merge authority* section of
   `skills/command-deck/SKILL.md`.

Anti-patterns: skipping the live-seam walk because "it compiled" or "unit tests pass" (status is not
function); merging other than as the *Merge authority* section of `skills/command-deck/SKILL.md` allows.

## Multi-repo dispatch

When the atom's Ready contract carries a **`target_repo`** that is a product-repo key
(not `workspace`), dispatch is **main-loop only** and adds a minimal hand-off (the
`Workflow` sandbox cannot write files, so `release-wave.js` cannot drive multi-repo —
dispatch per-atom from `/foundry:dispatch` on the command-deck tick):

1. **Write the manifest** to `<workspace>/.foundry/dispatch-queue/<task>.json` *before* the
   `Agent` spawn: `{target_repo, task, agent, dispatcher_session_id, contract_ref}`
   (atomic temp+rename). `target_repo` must equal the Ready contract's `target_repo`.
2. **Spawn** the worker (`Agent`, `isolation: "worktree"`). The `WorktreeCreate` hook
   (`foundry-worktree-create.sh`) consumes the oldest manifest, runs `foundry-wt bind-check`
   (manifest == contract `target_repo`, fail-closed) + `foundry-wt claim <target_repo> …`,
   **stages the atom's spec + acceptance-contract into the claimed worktree** (stage-by-copy, same
   relative path) and **hard-preflights** the source spec + contract for readiness (`foundry_authz.is_ready`:
   committed, clean, Definition of Ready met; a legacy `authorized:` block is ignored) (feat-foundry-worktree-on-native-isolation,
   AC-WNI-1/-2 — a jail that hid the spec would report a
   false-green `exit:0`; see `skills/work-isolation/SKILL.md` → *Spec-staged-and-preflighted
   jail*), and only then prints the **product-repo** worktree path → the worker's cwd. Any
   preflight failure hard-fails the spawn instead (typed diagnostic in `.foundry/dispatch.log`,
   no stdout path). The write-jail then jails to the product worktree (unchanged).
3. **The merge venue.** Steps 1-2 already bind the worker's worktree to the Ready contract's `target_repo`
   (manifest bind-check + spec/contract preflight) — the worker's PR is cut from that worktree, so it
   can only land against its own repo. The merge floor (`docs/merge-floor.md` — branch protection /
   required CI checks, plus `hooks/foundry-git-discipline.sh` within sessions) then governs admission
   in that repo the same way it does for single-repo dispatch.

## Fan-out

Multi-atom fan-out is `workflows/release-wave.js` over native `Agent` isolation (worktrees).
Process-isolated multi-repo fan-out is a current limitation, tracked on the roadmap — not
a shipped capability.

## Context economy — AC-WCD-4

Every dispatch pays a **fixed session-preamble cost** before a worker does anything: the measured
baseline is **67,891 cache-creation tokens** for a worker that replied the single word "READY" (the
SDLC retrospective's cleanest fixed-overhead measurement;
harness-version-sensitive — record the harness version alongside any re-measurement, per this atom's
Residuals). This section documents the levers foundry controls vs. the levers it does not, so a
regression is checkable against that number:

- **foundry-owned (this atom + AC-WCD-1/-2/-3):** the claim-check I/O rule — dispatch prompts
  reference specs/contracts/evidence by PATH (never inlined beyond the per-artifact cap), and workers
  return pointers + structured fields, never full artifact bodies. This is the transport cost per
  dispatch/fan-out, and it is what a growing corpus scales with if left unchecked: inlining a large
  spec into args re-buys its tokens on every dispatch.
- **harness-owned, outside foundry's control (documented + upstreamable, not reimplemented here):**
  **deferred tool/skill loading** — the full plugin surface (skills, tool schemas) is loaded into a
  worker's preamble whether or not the dispatched task needs it; and **preamble/system-prompt size**
  more generally — the fixed 67,891-token READY cost is paid before any tool call. Where a measured
  gap exists, file it upstream via `/foundry:upstream-submit` rather than reimplementing
  harness-internal deferred loading inside foundry.

Regression check: if a fresh READY-probe measurement (same harness version) diverges materially from
67,891 tokens, treat it as a context-economy regression signal, not noise — re-baseline and record the
harness version with the new number.

## What is replaced vs retained

- **Replaced by native (SINGLE-REPO):** queue manifests, `.lock` flock, `wt claim`,
  WorktreeCreate prereqs, `result.json` polling, fan-out hygiene, deferred-cleanup — subsumed
  by `Agent`/`Workflow` **only when the product code is the session repo**.
- **Re-extracted for MULTI-REPO:** the `WorktreeCreate` hook + per-spawn manifest +
  `foundry-wt` (key→`repos.<key>.path`) + worktree-time repo binding — the irreducible minimum
  native isolation cannot provide. Generalized over `.claude/foundry-project.json` (no
  hardcoded repo names), validated by running (the source blueprint).
- **Retained as thin custom seam — scale only:** a durable cross-session queue +
  `.agent/{assignment,result}` artifact contract, because `Workflow` `resumeFromRunId`
  is same-session only. The lean single-repo default needs neither.

## Anti-patterns

- **Re-introducing a queue/flock/manifest for the SINGLE-REPO lean case.** Native worktree
  isolation + structured return already do this; the durable queue is scale-only. (The
  minimal `target_repo` manifest is required for multi-repo — that is not the bespoke queue.)
- **Driving a MULTI-REPO wave through `release-wave.js`** (the `Workflow` sandbox can't write
  the manifest) — dispatch per-atom from the main loop instead.
- **Dispatching an atom that is not Ready.** Definition of Ready is unconditional.
- **Spawning a writing subagent from a plain operator session** (hook-block) — do the work inline there.
- **Reaching for a process-spawn fallback.** None ships;
  native `Agent`/`Workflow` is the only path (AC-DNW-1/-2).
