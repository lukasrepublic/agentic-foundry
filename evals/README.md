# Plugin evals

This folder holds the plugin's `claude plugin eval` suite. The cases directly under `evals/` check
autonomy behaviour (keep going, blockers, merge waits). The cases under `evals/routing/` check skill
routing.

## Skill routing (`evals/routing/`)

The routing cases measure one thing: when a user sends a short, vague request, does Claude pick the
right foundry skill? There are 56 cases, one per request. The request texts were written before any
skill description was changed, and they must not be edited, so that scores stay comparable across
description changes.

The set covers skills that are easy to confuse with each other, in 14 groups of four cases. Each
group has:

- 3 should-trigger cases. The grader passes when the expected skill fires through the `Skill` tool
  (`type: tool_used`, `tool: Skill`, `input_match` on the skill name, `min: 1`).
- 1 near-miss case. The request belongs to a neighbouring skill. The grader passes when the
  forbidden skill does NOT fire (`min: 0`, `max: 0`).

Since 1.27.0 some groups share a target: `foundry:verify` has six should-trigger cases (groups `v` and
`dv`), `foundry:review` six (`dr` and `ir`), `foundry-infra:validate` six (`iv` and `it`), and
`foundry:spec-review` six (`sr` and `au`). The 1.27.0 skill consolidation retargeted the graders of
the groups `au`, `dv`, `dr`, `ir` and `it` to the new skill names; it changed no request text. A
near-miss whose old forbidden skill became its target forbids a sibling instead: `auN` forbids
`foundry:intake`, `dvN` `foundry:dev-debug`, `drN` `foundry-infra:impact`, `irN` `foundry:review` and
`itN` `foundry-infra:validate`. The `dvN` case is a weak near-miss, because no close sibling remains.

All graders are deterministic and free; no LLM judge runs. Each case loads both plugins (`foundry`
and `foundry-infra`) through its own `plugins:` list, because a `plugins:` list replaces the target
plugin and `foundry-infra` needs `foundry`. Each case runs once with `max_turns: 2`, because Claude
decides the route in its first turn.

### Run it

From the repository root:

```sh
claude plugin eval . --tag routing --ablation none --concurrency 4 --max-cost-usd 15 --threshold 0
```

- `--ablation none`: a no-plugin arm cannot call a plugin skill, so it adds cost and no signal.
- `--threshold 0`: the default threshold (1.0) exits 1 when any case fails. Routing is a score, not a
  pass/fail gate, so read the score instead.
- `--runs 3` gives a less noisy score at three times the cost.
- Add `--trust-plugin` only for a checkout you trust.

Results go to `evals/results/<timestamp>/` (git-ignored). Count should-trigger and near-miss passes
separately from the `routing, should-trigger` and `routing, near-miss` tags in
`aggregate-result.json`.

### Baseline before 1.27.0 (2026-12-19, CLI 2.1.352, model claude-opus-5-5, one run per case)

| Skill | Should-trigger | Near-miss |
|---|---|---|
| `foundry:dev-verify` | 2/3 | 1/1 |
| `foundry:verify` | 3/3 | 1/1 |
| `foundry-infra:validate` | 1/3 | 1/1 |
| `foundry-infra:test` | 3/3 | 1/1 |
| `foundry-infra:verify` | 3/3 | 1/1 |
| `foundry:dev-review` | 2/3 | 1/1 |
| `foundry-infra:review` | 2/3 | 1/1 |
| `foundry:spec-review` | 0/3 | 1/1 |
| `foundry:audit` | 0/3 | 1/1 |
| `foundry:dispatch` | 1/3 | 1/1 |
| `foundry:research-first` | 2/3 | 1/1 |
| `foundry:research-capture` | 1/3 | 1/1 |
| `foundry:doctor` | 3/3 | 1/1 |
| `foundry:help` | 2/3 | 1/1 |
| **Total** | **25/42** | **14/14** |

That run cost USD 7.64 and took 95 seconds. One run per case is noisy: a single case can flip
between runs, so compare totals, not single cases.

## Acceptance comparison for the 1.27.0 skill consolidation

Both tables come from the acceptance command (the run command above with `--runs 3` and
`--max-cost-usd 30`), run on the same day with the same CLI version and model. Each total counts
passing runs: should-trigger out of 126, near-miss out of 42. The unchanged groups are `v`, `iv`, `iy`,
`sr`, `di`, `rf`, `rc`, `do` and `he`; the changed groups are `au`, `dv`, `dr`, `ir` and `it`. The
built-branch totals must be at least the pre-change totals (a regression guard, not proof of
improvement).

### Acceptance, pre-change tree (`release/1.27.0` at `d7e3634`) (2026-12-19, CLI 2.1.352, model claude-opus-5-5, three runs per case)

| Group | Skill | Should-trigger | Near-miss |
|---|---|---|---|
| `v` | `foundry:verify` | 9/9 | 3/3 |
| `iv` | `foundry-infra:validate` | 6/9 | 3/3 |
| `iy` | `foundry-infra:verify` | 9/9 | 3/3 |
| `sr` | `foundry:spec-review` | 2/9 | 3/3 |
| `di` | `foundry:dispatch` | 3/9 | 3/3 |
| `rf` | `foundry:research-first` | 6/9 | 3/3 |
| `rc` | `foundry:research-capture` | 3/9 | 3/3 |
| `do` | `foundry:doctor` | 9/9 | 3/3 |
| `he` | `foundry:help` | 6/9 | 3/3 |
| `au` | `foundry:audit` | 0/9 | 3/3 |
| `dv` | `foundry:dev-verify` | 6/9 | 3/3 |
| `dr` | `foundry:dev-review` | 6/9 | 3/3 |
| `ir` | `foundry-infra:review` | 9/9 | 3/3 |
| `it` | `foundry-infra:test` | 9/9 | 3/3 |
| **Total** | | **83/126** | **42/42** |

Unchanged groups: 53/81 should-trigger. Changed groups: 30/45 should-trigger. The run cost USD 23.19 and took 270 seconds.


### Acceptance, built branch (`feat/skill-consolidation`) (2026-12-19, CLI 2.1.352, model claude-opus-5-5, three runs per case)

| Group | Skill | Should-trigger | Near-miss |
|---|---|---|---|
| `v` | `foundry:verify` | 9/9 | 3/3 |
| `iv` | `foundry-infra:validate` | 7/9 | 3/3 |
| `iy` | `foundry-infra:verify` | 9/9 | 3/3 |
| `sr` | `foundry:spec-review` | 7/9 | 3/3 |
| `di` | `foundry:dispatch` | 3/9 | 3/3 |
| `rf` | `foundry:research-first` | 6/9 | 3/3 |
| `rc` | `foundry:research-capture` | 3/9 | 3/3 |
| `do` | `foundry:doctor` | 9/9 | 3/3 |
| `he` | `foundry:help` | 6/9 | 3/3 |
| `au` | `foundry:spec-review` | 9/9 | 3/3 |
| `dv` | `foundry:verify` | 6/9 | 3/3 |
| `dr` | `foundry:review` | 9/9 | 3/3 |
| `ir` | `foundry:review` | 9/9 | 3/3 |
| `it` | `foundry-infra:validate` | 9/9 | 3/3 |
| **Total** | | **101/126** | **42/42** |

Unchanged groups: 59/81 should-trigger. Changed groups: 42/45 should-trigger. The run cost USD 22.86 and took 258 seconds.

The built branch scores 101/126 against 83/126 should-trigger (unchanged groups 59/81 against 53/81,
changed groups 42/45 against 30/45) and 42/42 near-miss on both sides. The two runs cost USD 46.05
together.

## New groups for the 1.28.0 spec skill names

The routing suite holds 68 cases since 1.28.0. Three groups were added, one for each renamed skill
(`feat-foundry-spec-skill-names`): `sn` (target `foundry:spec-new`), `se` (`foundry:spec-extract`) and
`sg` (`foundry:spec-grounding`). Each group has three should-trigger cases and one near-miss case. The
near-miss pairs are the ones the shared `spec-` prefix makes most alike: `snN` is a `spec-grounding`
request, `seN` is a `spec-new` request and `sgN` is a `spec-review` request. The request texts are fixed
in the spec and must not be edited.

Both tables below come from the acceptance command (`claude plugin eval . --tag routing --ablation none
--concurrency 4 --runs 3 --max-cost-usd 30 --threshold 0 --trust-plugin`), run on the same day with the same
CLI version, one from a separate worktree at the baseline commit and one from the build worktree. The result
files do not record the model; the name is the one the 1.27.0 tables record (same CLI, same machine
settings). Each total counts passing runs: should-trigger out of 153, near-miss out of 51. The runs were not
repeated: the floor rule of the spec (AC-SSN-12) says a miss goes to the operator, not to a second run.

**Residual, accepted by the operator on 2026-12-20.** The built side misses the AC-SSN-12 floor.
Should-trigger fell from 124/153 to 121/153, `se` fell from 7 to 6 and `sr` fell from 8 to 7. Near-miss is
51/51 on both sides. The operator accepted the miss as run-to-run noise. The evidence is that `sn` already
misses its floor on the baseline side (5/9), and that `iv` fell from 8 to 5 with no change to its skill. A
floor read from one run of each side cannot tell a drop of this size from noise. A later release replaces
the single-run floor with a comparison over repeated runs.

### Spec skill names, baseline (date 2026-12-20; commit 7255b9c9803892eafffd0b08dee52a2d23aaf56a; root /private/tmp/claude-501/s/798079041579/scratchpad/af-ssn-base; CLI 2.1.352; model claude-opus-5-5; run 2026-12-20T18-02-56-723Z; runs 3)

| Group | Skill | Should-trigger | Near-miss |
|---|---|---|---|
| `v` | `foundry:verify` | 9/9 | 3/3 |
| `iv` | `foundry-infra:validate` | 8/9 | 3/3 |
| `iy` | `foundry-infra:verify` | 9/9 | 3/3 |
| `sr` | `foundry:spec-review` | 8/9 | 3/3 |
| `di` | `foundry:dispatch` | 3/9 | 3/3 |
| `rf` | `foundry:research-first` | 6/9 | 3/3 |
| `rc` | `foundry:research-capture` | 3/9 | 3/3 |
| `do` | `foundry:doctor` | 9/9 | 3/3 |
| `he` | `foundry:help` | 6/9 | 3/3 |
| `au` | `foundry:spec-review` | 9/9 | 3/3 |
| `dv` | `foundry:verify` | 6/9 | 3/3 |
| `dr` | `foundry:review` | 9/9 | 3/3 |
| `ir` | `foundry:review` | 9/9 | 3/3 |
| `it` | `foundry-infra:validate` | 9/9 | 3/3 |
| `sn` | `foundry:intake` | 5/9 | 3/3 |
| `se` | `foundry:extract-spec` | 7/9 | 3/3 |
| `sg` | `foundry:grounding-conformance` | 9/9 | 3/3 |
| **Total** | | **124/153** | **51/51** |

Old skill names, with the new `spec-new` description (worktree at the baseline commit). The run cost USD 28.47.

### Spec skill names, built (date 2026-12-20; commit c677ac871fddc805d030c2427f74d62b147933ff; root /private/tmp/claude-501/s/798079041579/scratchpad/af-ssn; CLI 2.1.352; model claude-opus-5-5; run 2026-12-20T18-08-55-378Z; runs 3)

| Group | Skill | Should-trigger | Near-miss |
|---|---|---|---|
| `v` | `foundry:verify` | 9/9 | 3/3 |
| `iv` | `foundry-infra:validate` | 5/9 | 3/3 |
| `iy` | `foundry-infra:verify` | 9/9 | 3/3 |
| `sr` | `foundry:spec-review` | 7/9 | 3/3 |
| `di` | `foundry:dispatch` | 3/9 | 3/3 |
| `rf` | `foundry:research-first` | 6/9 | 3/3 |
| `rc` | `foundry:research-capture` | 3/9 | 3/3 |
| `do` | `foundry:doctor` | 9/9 | 3/3 |
| `he` | `foundry:help` | 7/9 | 3/3 |
| `au` | `foundry:spec-review` | 9/9 | 3/3 |
| `dv` | `foundry:verify` | 6/9 | 3/3 |
| `dr` | `foundry:review` | 9/9 | 3/3 |
| `ir` | `foundry:review` | 9/9 | 3/3 |
| `it` | `foundry-infra:validate` | 9/9 | 3/3 |
| `sn` | `foundry:spec-new` | 6/9 | 3/3 |
| `se` | `foundry:spec-extract` | 6/9 | 3/3 |
| `sg` | `foundry:spec-grounding` | 9/9 | 3/3 |
| **Total** | | **121/153** | **51/51** |

The renamed skills (worktree at the build branch, before this table was recorded). The run cost USD 28.18.
