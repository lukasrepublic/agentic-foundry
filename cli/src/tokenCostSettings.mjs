// tokenCostSettings.mjs — token-cost controls (v1.28.0, AC-TCC-1/-2/-3).
//
// Two default keys in the project's `.claude/settings.json`:
//   * `autoCompactWindow: 250000` — the session compacts near 250k tokens, not near the 400k default;
//   * `env.CLAUDE_CODE_SUBAGENT_MODEL: "sonnet"` — general-purpose subagents run on Sonnet.
// Both are ADDED ONLY WHEN ABSENT. A value the operator set — whatever it is — is never changed; the
// doctor flags an odd one. The pattern follows statuslineWiring.mjs: a plan, an apply and a render.
//
// The writer is a JSON merge: it parses the file, adds the absent keys and writes the whole object
// back by temp file and rename (floorReconcile.writeTargetAtomically). It never appends text. A file
// that does not parse as a JSON object, a symbolic link and a non-regular file are refused with a
// fixed reason and no parser text (floorReconcile.SettingsRefusal), so a secret in a broken file is
// not printed. The plan records the bytes it read; the write aborts when the file changed since.
import { resolveTarget, readTargetWithBytes, writeTargetAtomically } from './floorReconcile.mjs';

export const WINDOW_KEY = 'autoCompactWindow';
export const WINDOW_VALUE = 250000;
export const MODEL_KEY = 'env.CLAUDE_CODE_SUBAGENT_MODEL';
export const MODEL_NAME = 'CLAUDE_CODE_SUBAGENT_MODEL';
export const MODEL_VALUE = 'sonnet';

/** The two values that a creating run writes through `buildSettings`. A fresh object every call. */
export function tokenCostDefaults() {
  return { [WINDOW_KEY]: WINDOW_VALUE, env: { [MODEL_NAME]: MODEL_VALUE } };
}

const SHOWN_MODEL = /^[A-Za-z0-9._:[\]-]{1,64}$/;
const NOT_SHOWN = '(value not shown)';

/** The shown value of a value: for the window a safe integer in decimal, for the model a string that
 * fully matches the allowlist, else `(value not shown)`. Nothing else is ever printed. */
export function shownValue(v, kind) {
  if (kind === 'window') return typeof v === 'number' && Number.isSafeInteger(v) ? String(v) : NOT_SHOWN;
  if (kind === 'model') return typeof v === 'string' && SHOWN_MODEL.test(v) ? v : NOT_SHOWN;
  return NOT_SHOWN;
}

const isPlainObject = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);

/** Plan only. `rows[]`: `{ key, action: wired|kept|not-wired, shown?, reason? }`. `created` says this
 * run creates the settings file itself, with the keys from `buildSettings`: both rows are `wired` and
 * this module writes nothing. `mode: 'skip'` is a plain `--existing` run on an existing file. */
export function planTokenCost({ physicalRoot, created = false, mode = 'merge' }) {
  const plan = {
    present: false, created, skipped: false, rows: [], applied: false, aborted: false,
    path: null, bytes: null, obj: null,
  };
  if (created) {
    plan.present = true;
    plan.rows.push({ key: WINDOW_KEY, action: 'wired', shown: String(WINDOW_VALUE) });
    plan.rows.push({ key: MODEL_KEY, action: 'wired', shown: MODEL_VALUE });
    return plan;
  }
  // A plain `--existing` run never touches the settings file: it neither resolves nor reads it, so a
  // symbolic link or a special file there leaves the run exactly as it was in 1.27.x (it only says
  // that nothing was written). Reaching this branch means the file exists: otherwise the run creates it.
  if (mode === 'skip') {
    plan.present = true;
    plan.skipped = true;
    return plan;
  }
  const target = resolveTarget(physicalRoot);
  if (!target.present) return plan;
  plan.present = true;
  plan.path = target.path;
  const { obj, bytes } = readTargetWithBytes(target.path);
  plan.obj = obj;
  plan.bytes = bytes;
  if (has(obj, WINDOW_KEY)) plan.rows.push({ key: WINDOW_KEY, action: 'kept', shown: shownValue(obj[WINDOW_KEY], 'window') });
  else plan.rows.push({ key: WINDOW_KEY, action: 'wired', shown: String(WINDOW_VALUE) });
  if (has(obj, 'env') && !isPlainObject(obj.env)) {
    plan.rows.push({ key: MODEL_KEY, action: 'not-wired', reason: 'env is not an object' });
  } else if (has(obj, 'env') && has(obj.env, MODEL_NAME)) {
    plan.rows.push({ key: MODEL_KEY, action: 'kept', shown: shownValue(obj.env[MODEL_NAME], 'model') });
  } else {
    plan.rows.push({ key: MODEL_KEY, action: 'wired', shown: MODEL_VALUE });
  }
  return plan;
}

/** Apply: add the absent keys in one atomic write. A creating run, a skipped run and a run with
 * nothing to add write nothing. When the file changed since the plan read it, the write is dropped. */
export function applyTokenCost(plan) {
  if (!plan.present || plan.created || plan.skipped) { plan.applied = !plan.skipped; return plan; }
  const wired = new Set(plan.rows.filter((r) => r.action === 'wired').map((r) => r.key));
  if (wired.size === 0) { plan.applied = true; return plan; }
  const obj = plan.obj;
  if (wired.has(WINDOW_KEY)) obj[WINDOW_KEY] = WINDOW_VALUE;
  if (wired.has(MODEL_KEY)) {
    if (!has(obj, 'env')) obj.env = {};
    obj.env[MODEL_NAME] = MODEL_VALUE;
  }
  let done = false;
  try {
    done = writeTargetAtomically(plan.path, obj, plan.bytes);
  } catch (e) {
    // A crash can leave `.settings.json.<pid>.tmp` behind; if a later run has the same pid the exclusive
    // open fails. Write nothing and say so with a fixed reason (never a stack, never the system text).
    if (!e || e.code !== 'EEXIST') throw e;
    plan.blocked = true;
    plan.applied = false;
    return plan;
  }
  if (!done) plan.aborted = true;
  plan.applied = done;
  return plan;
}

/** Rows for the preview, a dry run or the report. `dryRun` prints `would wire`. */
export function renderTokenCostRows(plan, { dryRun = false } = {}) {
  if (!plan || !plan.present) return [];
  if (plan.skipped) {
    return ['  [token-cost] not written: .claude/settings.json is merged only with --reconcile-floor or by the updater'];
  }
  const out = [];
  for (const r of plan.rows) {
    if ((plan.aborted || plan.blocked) && r.action === 'wired') continue;
    if (r.action === 'not-wired') out.push(`  [token-cost] not wired ${r.key}: ${r.reason}`);
    else if (r.action === 'kept') out.push(`  [token-cost] kept ${r.key}=${r.shown}`);
    else out.push(`  [token-cost] ${dryRun ? 'would wire' : 'wired'} ${r.key}=${r.shown}`);
  }
  if (plan.aborted) out.push('  [token-cost] not written: .claude/settings.json changed during the run');
  if (plan.blocked) out.push('  [token-cost] not written: a temporary file from an earlier run is in the way');
  return out;
}

/** True when this run wrote a key into an existing settings file. */
export function tokenCostChanged(plan) {
  return Boolean(plan && plan.applied && !plan.created && !plan.skipped && plan.rows.some((r) => r.action === 'wired'));
}
