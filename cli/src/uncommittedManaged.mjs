// uncommittedManaged.mjs — the files the updater manages that git shows as changed.
//
// The report's `written` list holds only what ONE run wrote. A file written by an earlier run and
// never committed is in no later run's `written`, so the prompt and the skill lost it. This module
// asks git once, over the fixed list of paths the updater can write, and returns what is modified,
// staged or untracked. It never fails the run: if git cannot answer, the result is `null` with a reason.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { WRAPPERS } from './statuslineWiring.mjs';
import { confinedJoin } from './util.mjs';
import { STATUSLINE_VALUE } from './permissionFloor.mjs';
import { WINDOW_KEY, WINDOW_VALUE, MODEL_NAME, MODEL_VALUE } from './tokenCostSettings.mjs';
import { planGitignoreBlock, splitLines } from './gitignoreReconcile.mjs';

/** The report lists at most this many paths; the rest is only counted. */
export const UNCOMMITTED_CAP = 20;
const GIT_TIMEOUT_MS = 15000;

/** The fixed list of workspace-relative paths a `wrote(...)` call site can name. Built from the same
 * plans the run used (file plan, statusline wrappers), plus the fixed settings paths and the release
 * manifests the true-up walks. */
export function managedPaths({ filePlan = [], physicalRoot }) {
  const set = new Set(['.claude/settings.json', '.claude/settings.local.json', '.gitignore']);
  for (const f of filePlan) if (f && typeof f.relPath === 'string') set.add(f.relPath);
  for (const w of WRAPPERS) set.add(w.rel);
  const dir = confinedJoin(physicalRoot, '.foundry/releases');
  const st = dir ? fs.lstatSync(dir, { throwIfNoEntry: false }) : null;
  if (st && st.isDirectory() && !st.isSymbolicLink()) {
    for (const name of fs.readdirSync(dir).sort()) set.add(path.posix.join('.foundry/releases', name, 'release.yaml'));
  }
  return [...set];
}

/** Paths the skill never stages, whatever their bytes: operator-owned or judged by hand. */
export const NEVER_STAGED = Object.freeze(['.foundry/permissions.yaml', 'CLAUDE.md', '.claude/settings.local.json']);
// Out of scope: a repo-local clean filter or hook in .git/config. Whoever can write .git/config can
// already run code through hooks, so this module does not defend against it.
const FIXED_GIT_ARGS = ['--literal-pathspecs', '-c', 'core.fsmonitor=false'];
const MAX_BYTES = 1024 * 1024;

/** The child environment for git: no config injected through the environment (GIT_CONFIG_*), and no
 * variable that moves git to another repository. */
export function gitChildEnv(env) {
  const out = { ...env, GIT_OPTIONAL_LOCKS: '0' };
  for (const k of Object.keys(out)) {
    if (/^GIT_CONFIG_(KEY|VALUE)_/.test(k)) delete out[k];
  }
  for (const k of ['GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT', 'GIT_CONFIG_GLOBAL', 'GIT_CONFIG_SYSTEM', 'GIT_CONFIG_NOSYSTEM',
    'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_PREFIX',
    'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES']) delete out[k];
  return out;
}

/** The full argv for one git call: literal pathspecs and no fsmonitor hook (a repo-local
 * `core.fsmonitor` command would otherwise run), then the subcommand. */
export function gitArgv(args) {
  return [...FIXED_GIT_ARGS, ...args];
}

function git(args, { cwd, env }) {
  return execFileSync('git', gitArgv(args), { cwd, env, encoding: 'utf-8', timeout: GIT_TIMEOUT_MS, maxBuffer: 8 * MAX_BYTES, stdio: ['ignore', 'pipe', 'pipe'] });
}

/** Pure: parse `git status --porcelain=v1 -z` output into `{ path, status }` rows. */
export function parsePorcelainZ(out, prefix = '') {
  const rows = [];
  const parts = out.split('\0');
  for (let i = 0; i < parts.length; i++) {
    const rec = parts[i];
    if (rec.length < 4) continue;
    const status = rec.slice(0, 2);
    let p = rec.slice(3);
    if (/[RC]/.test(status)) i++; // a rename or copy carries its source path as the next record
    if (prefix && p.startsWith(prefix)) p = p.slice(prefix.length);
    rows.push({ path: p, status });
  }
  return rows;
}

const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const has = (o, k) => isObj(o) && Object.prototype.hasOwnProperty.call(o, k);
function deepEq(a, b) {
  if (a === b) return true;
  if (Array.isArray(a) || Array.isArray(b)) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((x, i) => deepEq(x, b[i]));
  }
  if (isObj(a) && isObj(b)) {
    const ka = Object.keys(a); const kb = Object.keys(b);
    return ka.length === kb.length && ka.every((k) => has(b, k) && deepEq(a[k], b[k]));
  }
  return false;
}
const clone = (v) => JSON.parse(JSON.stringify(v));

/**
 * Pure: is every difference between the HEAD settings object and the working-tree one something the
 * updater writes? Anything outside the closed list below makes it false. `floorDeny` is the floor's
 * deny rows; `pins` names the marketplace and the plugin. Both arguments are parsed JSON.
 */
export function settingsDiffIsUpdaterOnly({ head, work, floorDeny, pins }) {
  if (!isObj(head) || !isObj(work)) return { ok: false, why: 'settings.json is not a JSON object' };
  const W = clone(work); const H = clone(head);
  // autoCompactWindow added with the value 250000
  if (!has(H, WINDOW_KEY) && W[WINDOW_KEY] === WINDOW_VALUE) delete W[WINDOW_KEY];
  // env.CLAUDE_CODE_SUBAGENT_MODEL added with "sonnet"
  if (isObj(W.env) && W.env[MODEL_NAME] === MODEL_VALUE && !has(H.env, MODEL_NAME) && (!has(H, 'env') || isObj(H.env))) {
    delete W.env[MODEL_NAME];
    if (!has(H, 'env') && Object.keys(W.env).length === 0) delete W.env;
  }
  // statusLine exactly the value the updater writes
  // only where HEAD had no statusLine: the operator's own value is never overwritten silently
  if (!has(H, 'statusLine') && deepEq(W.statusLine, STATUSLINE_VALUE)) delete W.statusLine;
  // permissions.deny: only floor deny rows added, none removed; allow and ask unchanged
  const wp = isObj(W.permissions) ? W.permissions : null;
  const hp = isObj(H.permissions) ? H.permissions : null;
  if (wp && Array.isArray(wp.deny) && (hp === null || hp.deny === undefined || Array.isArray(hp.deny))) {
    const hd = hp && Array.isArray(hp.deny) ? hp.deny : [];
    const floor = new Set(floorDeny || []);
    const added = wp.deny.filter((r) => !hd.includes(r));
    if (hd.every((r) => wp.deny.includes(r)) && added.every((r) => typeof r === 'string' && floor.has(r))) {
      wp.deny = wp.deny.filter((r) => hd.includes(r));
    }
  }
  // the marketplace entry, created exactly as the updater writes it, where absent
  const mk = pins && pins.marketplace_name;
  if (mk && isObj(W.extraKnownMarketplaces) && has(W.extraKnownMarketplaces, mk) && !has(H.extraKnownMarketplaces, mk)) {
    const exact = { source: { source: 'github', repo: pins.marketplace_repo }, autoUpdate: false };
    if (deepEq(W.extraKnownMarketplaces[mk], exact)) {
      delete W.extraKnownMarketplaces[mk];
      if (!has(H, 'extraKnownMarketplaces') && Object.keys(W.extraKnownMarketplaces).length === 0) delete W.extraKnownMarketplaces;
    }
  }
  // the plugin's own enable flag, as the create path writes it, where absent
  const pk = pins && pins.plugin_name && mk ? `${pins.plugin_name}@${mk}` : null;
  if (pk && isObj(W.enabledPlugins) && W.enabledPlugins[pk] === true && !has(H.enabledPlugins, pk)) {
    delete W.enabledPlugins[pk];
    if (!has(H, 'enabledPlugins') && Object.keys(W.enabledPlugins).length === 0) delete W.enabledPlugins;
  }
  // a missing permissions tier and an empty one read the same
  for (const o of [W, H]) {
    if (!has(o, 'permissions')) o.permissions = {};
    if (isObj(o.permissions)) for (const t of ['allow', 'ask', 'deny']) if (!has(o.permissions, t)) o.permissions[t] = [];
  }
  return deepEq(W, H) ? { ok: true, why: null } : { ok: false, why: 'settings.json has a change the updater does not make' };
}

function readWorkBytes(physicalRoot, rel) {
  const abs = confinedJoin(physicalRoot, rel);
  if (!abs) return null;
  const st = fs.lstatSync(abs, { throwIfNoEntry: false });
  if (!st || !st.isFile() || st.size > MAX_BYTES) return null;
  try { return fs.readFileSync(abs); } catch { return null; }
}

/** Parse bytes as JSON; null when they do not parse. */
function parseJson(buf) {
  try { return JSON.parse(buf.toString('utf-8')); } catch { return null; }
}

/** The git blob hash of some bytes (what `git hash-object --no-filters` prints for them). */
export function blobSha1(buf) {
  return createHash('sha1').update(`blob ${buf.length}\0`).update(buf).digest('hex');
}

/** The HEAD bytes of one path, read as `HEAD:./<rel>` so that a workspace below the repository root
 * works. Returns null when HEAD has no such file (untracked, or no commit yet). THROWS when git
 * cannot answer: the caller then judges the file false, never as "absent". */
function headBytes(rel, runOpts) {
  if (runOpts.gitOk === false) throw new Error('not a git work tree');
  try { git(['rev-parse', '--verify', '-q', 'HEAD'], runOpts); } catch { return null; } // no commit yet
  const listed = git(['ls-tree', '-z', '--name-only', 'HEAD', '--', rel], runOpts);
  if (listed === '') return null;
  return Buffer.from(git(['show', `HEAD:./${rel}`], runOpts), 'utf-8');
}

/** Decide `matches_updater` for one path. `expected` maps a path to the bytes the updater writes for it. */
function judgePath(rel, { physicalRoot, runOpts, expected, floorDeny, pins, desiredInterior }) {
  if (NEVER_STAGED.includes(rel) || /^\.foundry\/releases\/[^/]+\/release\.yaml$/.test(rel)) {
    return { matches_updater: false, why: 'the operator owns this file; decide by hand' };
  }
  const work = readWorkBytes(physicalRoot, rel);
  if (work === null) return { matches_updater: false, why: 'the file is missing, not a regular file, or too large' };
  if (rel === '.claude/settings.json') {
    const w = parseJson(work);
    const hb = headBytes(rel, runOpts);
    const h = hb === null ? {} : parseJson(hb);
    if (w === null || h === null) return { matches_updater: false, why: 'settings.json does not parse as JSON' };
    const r = settingsDiffIsUpdaterOnly({ head: h, work: w, floorDeny, pins });
    return { matches_updater: r.ok, why: r.ok ? null : r.why };
  }
  if (rel === '.gitignore') {
    const want = expected && expected.get(rel);
    if (want && work.equals(want)) return { matches_updater: true, why: null };
    const hb = headBytes(rel, runOpts);
    if (desiredInterior) {
      const plan = planGitignoreBlock({ currentLines: hb === null ? [] : splitLines(hb.toString('utf-8')), desiredInterior });
      const bytes = plan.nextLines ? Buffer.from(plan.nextLines.map((ln) => `${ln}\n`).join(''), 'utf-8') : (hb || Buffer.alloc(0));
      if (plan.action !== 'refused' && work.equals(bytes)) return { matches_updater: true, why: null };
    }
    return { matches_updater: false, why: '.gitignore differs from the managed block result' };
  }
  const want = expected && expected.get(rel);
  if (want && work.equals(want)) return { matches_updater: true, why: null };
  return { matches_updater: false, why: 'the bytes are not exactly what the updater writes' };
}

/** The judgement for one path, with the blob hash of the bytes judged. A file whose bytes change after
 * this run no longer matches its recorded `blob_sha1`, and the skill then refuses to stage it. */
export function assessPath(rel, args) {
  let r;
  try { r = judgePath(rel, args); } catch { r = { matches_updater: false, why: 'git could not compare the file with HEAD' }; }
  const work = readWorkBytes(args.physicalRoot, rel);
  return { ...r, ...(work === null ? {} : { blob_sha1: blobSha1(work) }) };
}

/**
 * @returns {{ list: Array<{path,status,matches_updater,why,blob_sha1}>|null, more: number,
 *   reason: string|null, judged: Object<string,{matches_updater,why,blob_sha1}> }}
 * Paths already in `written` (this run) are left out of `list`. `judged` holds the same judgement for
 * EVERY path in `written`, which the caller records on each written entry.
 */
export function findUncommittedManaged({
  physicalRoot, filePlan = [], written = [], env = process.env, expected = new Map(), floorDeny = [], pins = null, desiredInterior = null,
}) {
  const runOpts = { cwd: physicalRoot, env: gitChildEnv(env), gitOk: false };
  const assessArgs = { physicalRoot, runOpts, expected, floorDeny, pins, desiredInterior };
  const judgeWritten = () => {
    const judged = {};
    for (const w of written || []) judged[w.path] = assessPath(w.path, assessArgs);
    return judged;
  };
  try {
    const inside = git(['rev-parse', '--is-inside-work-tree'], runOpts).trim();
    if (inside !== 'true') return { list: null, more: 0, reason: 'not a git work tree', judged: judgeWritten() };
    runOpts.gitOk = true;
    const prefix = git(['rev-parse', '--show-prefix'], runOpts).trim();
    const paths = managedPaths({ filePlan, physicalRoot });
    const out = git(['status', '--porcelain=v1', '-z', '--untracked-files=all', '--', ...paths], runOpts);
    const skip = new Set((written || []).map((w) => w.path));
    const rows = parsePorcelainZ(out, prefix).filter((r) => !skip.has(r.path) && paths.includes(r.path));
    const list = rows.slice(0, UNCOMMITTED_CAP).map((r) => ({ ...r, ...assessPath(r.path, assessArgs) }));
    return { list, more: Math.max(0, rows.length - UNCOMMITTED_CAP), reason: null, judged: judgeWritten() };
  } catch (e) {
    runOpts.gitOk = false;
    const msg = String((e && e.stderr) || (e && e.message) || e).split('\n')[0].trim().slice(0, 200);
    const reason = /not a git repository/i.test(msg) ? 'not a git work tree' : (msg || 'git failed');
    return { list: null, more: 0, reason, judged: judgeWritten() };
  }
}
