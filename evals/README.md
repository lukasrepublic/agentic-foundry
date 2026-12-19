# Plugin evals

This folder holds the plugin's `claude plugin eval` suite. The cases directly under `evals/` check
autonomy behaviour (keep going, blockers, merge waits). The cases under `evals/routing/` check skill
routing.

## Skill routing (`evals/routing/`)

The routing cases measure one thing: when a user sends a short, vague request, does Claude pick the
right foundry skill? There are 56 cases, one per request. The request texts were written before any
skill description was changed, and they must not be edited, so that scores stay comparable across
description changes.

The set covers 14 skills that are easy to confuse with each other. Each skill has:

- 3 should-trigger cases. The grader passes when the expected skill fires through the `Skill` tool
  (`type: tool_used`, `tool: Skill`, `input_match` on the skill name, `min: 1`).
- 1 near-miss case. The request belongs to a neighbouring skill. The grader passes when the target
  skill does NOT fire (`min: 0`, `max: 0`).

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

### Baseline (2026-12-19, CLI 2.1.352, model claude-opus-5-5, one run per case)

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
