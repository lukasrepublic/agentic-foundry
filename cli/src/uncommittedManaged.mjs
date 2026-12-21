// uncommittedManaged.mjs — the files the updater manages that git shows as changed.
//
// The report's `written` list holds only what ONE run wrote. A file written by an earlier run and
// never committed is in no later run's `written`, so the prompt and the skill lost it. This module
// asks git once, over the fixed list of paths the updater can write, and returns what is modified,
// staged or untracked. It never fails the run: if git cannot answer, the result is `null` with a reason.
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { WRAPPERS } from './statuslineWiring.mjs';
import { confinedJoin } from './util.mjs';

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

function git(args, { cwd, env }) {
  return execFileSync('git', args, { cwd, env, encoding: 'utf-8', timeout: GIT_TIMEOUT_MS, stdio: ['ignore', 'pipe', 'pipe'] });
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

/**
 * @returns {{ list: Array<{path:string,status:string}>|null, more: number, reason: string|null }}
 * Paths already in `written` (this run) are left out: the prompt names them in its own line.
 */
export function findUncommittedManaged({ physicalRoot, filePlan = [], written = [], env = process.env }) {
  const gitEnv = { ...env, GIT_OPTIONAL_LOCKS: '0' };
  for (const k of ['GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_PREFIX']) delete gitEnv[k];
  try {
    const inside = git(['rev-parse', '--is-inside-work-tree'], { cwd: physicalRoot, env: gitEnv }).trim();
    if (inside !== 'true') return { list: null, more: 0, reason: 'not a git work tree' };
    const prefix = git(['rev-parse', '--show-prefix'], { cwd: physicalRoot, env: gitEnv }).trim();
    const paths = managedPaths({ filePlan, physicalRoot });
    const out = git(['status', '--porcelain=v1', '-z', '--untracked-files=all', '--', ...paths], { cwd: physicalRoot, env: gitEnv });
    const skip = new Set((written || []).map((w) => w.path));
    const rows = parsePorcelainZ(out, prefix).filter((r) => !skip.has(r.path));
    return { list: rows.slice(0, UNCOMMITTED_CAP), more: Math.max(0, rows.length - UNCOMMITTED_CAP), reason: null };
  } catch (e) {
    const msg = String((e && e.stderr) || (e && e.message) || e).split('\n')[0].trim().slice(0, 200);
    return { list: null, more: 0, reason: /not a git repository/i.test(msg) ? 'not a git work tree' : (msg || 'git failed') };
  }
}
