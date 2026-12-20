// retiredArtifacts.mjs — the sweep for workspace-side files an earlier release wrote and no current
// release reads (hotfix-v1.17.4, ER #236). Driven by the shipped catalogue `cli/retired-artifacts.json`:
// every present entry is reported `[stale]` on every run; removal happens only under `--cleanup`,
// only for catalogued paths, only when the path is exactly the catalogued kind (a regular file, or a
// real directory) — a symlink or the other kind is reported `[refused]` and left alone, and so is a
// hook under `.claude/hooks/` that a hook command in `.claude/settings*.json` still names, and so is
// any path a workspace wiring file (CI, scripts, settings, root docs — the catalogue's reference_scan)
// still names by its full relative path (ER #241). Nothing
// outside the catalogue is ever a candidate: `.claude/skills`, `.claude/agents` and every operator
// file are invisible to this module by construction.
import fs from 'node:fs';
import path from 'node:path';
import { confinedJoin } from './util.mjs';

export const CATALOGUE_REL = 'retired-artifacts.json';

/** Load and validate the catalogue shipped beside `src/` (the package root). Refuses a malformed
 * entry loudly rather than sweeping with a half-read list. */
export function loadRetiredCatalogue(pkgDir) {
  const doc = JSON.parse(fs.readFileSync(path.join(pkgDir, CATALOGUE_REL), 'utf-8'));
  if (!doc || doc.schema_version !== 1 || !Array.isArray(doc.entries)) {
    throw new Error('retired-artifacts.json: unrecognised schema');
  }
  const rs = doc.reference_scan;
  const relOk = (x) => typeof x === 'string' && x.length > 0 && !path.isAbsolute(x) && !x.split(/[\\/]+/).includes('..');
  if (!rs || !Array.isArray(rs.files) || !Array.isArray(rs.dirs) || !Array.isArray(rs.root_suffixes)
    || !rs.files.every(relOk) || !rs.dirs.every(relOk) || !rs.root_suffixes.every((x) => typeof x === 'string' && x.startsWith('.'))
    || !['max_files', 'max_dirs', 'max_bytes', 'max_total_bytes'].every((k) => Number.isInteger(rs[k]) && rs[k] >= 1)) {
    throw new Error('retired-artifacts.json: reference_scan missing or malformed');
  }
  for (const e of doc.entries) {
    if (typeof e.path !== 'string' || path.isAbsolute(e.path) || e.path.split(/[\\/]+/).includes('..')) {
      throw new Error(`retired-artifacts.json: bad path ${JSON.stringify(e.path)}`);
    }
    if (e.kind !== 'file' && e.kind !== 'dir') throw new Error(`retired-artifacts.json: bad kind for ${e.path}`);
    const star = e.path.indexOf('*');
    if (star !== -1 && (e.path.lastIndexOf('*') !== star || e.path.slice(star).includes('/'))) {
      throw new Error(`retired-artifacts.json: only one '*' in the last segment is allowed (${e.path})`);
    }
  }
  const rv = doc.retired_verbs;
  if (rv !== undefined) {
    // 1.27.0: an optional `namespace` (absent = `foundry`) names the plugin; both it and `name` are
    // validated BEFORE any of them is built into a match pattern.
    if (!rv || !Array.isArray(rv.names) || !rv.names.every((v) => v && typeof v.name === 'string'
      && VERB_TOKEN.test(v.name) && (v.namespace === undefined || (typeof v.namespace === 'string' && VERB_TOKEN.test(v.namespace)))
      && typeof v.removed_in === 'string' && typeof v.use === 'string')) {
      throw new Error('retired-artifacts.json: retired_verbs malformed');
    }
  }
  const ra = doc.retired_agents;
  if (ra !== undefined) {
    if (!ra || !Array.isArray(ra.names) || !ra.names.every((v) => v && typeof v.name === 'string'
      && /^[a-z0-9][a-z0-9-]*$/.test(v.name) && typeof v.removed_in === 'string'
      && typeof v.use === 'string' && v.use.length > 0)) {
      throw new Error('retired-artifacts.json: retired_agents malformed');
    }
  }
  return doc;
}

/** Remove every non-printable character (ANSI escape sequences first, then control, format,
 * separator other than the space, surrogate, private-use and unassigned code points) from text a
 * report row prints, so a crafted file name or catalogue value cannot drive the terminal. */
export function stripNonPrintable(s) {
  return String(s)
    .replace(/\x1b\[[0-9;?]*[ -\/]*[@-~]|\x1b[@-Z\\-_]/g, '')
    .replace(/[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Cn}\p{Zl}\p{Zp}]|(?! )\p{Zs}/gu, '');
}

/** The agent-name pattern for a removed agent `<name>`: `foundry:<name>` not preceded by a word
 * character, `/` or `-` (so `/foundry:<name>` and `foundry-infra:<name>` do not match) and not
 * followed by a word character or `-`. `name` is validated by `loadRetiredCatalogue`. */
export function retiredAgentPattern(name) {
  return new RegExp(`(?<![A-Za-z0-9_/-])foundry:${name}(?![A-Za-z0-9_-])`);
}

/** feat-foundry-agents-roster-trim: the removed plugin agents a workspace file still names. Report-only
 * — nothing is ever removed or rewritten. Returns `{ rows: [{ name, removed_in, use, ref }], incomplete }`
 * with one row per matching file and agent; `incomplete` (the reference scan could not finish) means
 * "unknown", never "none". */
export function planRetiredAgents({ physicalRoot, catalogue }) {
  const names = (catalogue.retired_agents && catalogue.retired_agents.names) || [];
  if (names.length === 0) return { rows: [], incomplete: null };
  const refs = scanReferenceTexts(physicalRoot, catalogue.reference_scan, { releaseDirs: true });
  if (refs.incomplete) return { rows: [], incomplete: refs.incomplete };
  const rows = [];
  for (const [rel, text] of refs.texts) {
    for (const v of names) {
      if (retiredAgentPattern(v.name).test(text)) rows.push({ name: v.name, removed_in: v.removed_in, use: v.use, ref: rel });
    }
  }
  return { rows, incomplete: null };
}

/** One `[retired agent]` row per matching file and agent; one `[unknown]` row when the scan could not
 * finish. The file name and the `use` value are printed with non-printable characters removed. */
export function renderRetiredAgentRows(plan) {
  if (plan.incomplete) return [`  [unknown] retired agents — the reference scan could not finish (${stripNonPrintable(plan.incomplete)})`];
  return plan.rows.map((r) => `  [retired agent] ${stripNonPrintable(r.ref)} names foundry:${r.name} — removed in v${stripNonPrintable(r.removed_in)}; use ${stripNonPrintable(r.use)}`);
}

const VERB_TOKEN = /^[a-z0-9][a-z0-9-]*$/;
/** A row lists at most this many files (scan order), then ` +N more`. */
export const RETIRED_VERB_FILE_CAP = 5;
export const DEFAULT_VERB_NAMESPACE = 'foundry';

/** The `(namespace, name, use)` triples of the catalogue's retired verbs, an absent namespace read as
 * `foundry` (the doctor's `_retired_verb_triples` returns the same list). */
export function retiredVerbTriples(catalogue) {
  const names = (catalogue.retired_verbs && catalogue.retired_verbs.names) || [];
  return names.map((v) => [v.namespace === undefined ? DEFAULT_VERB_NAMESPACE : v.namespace, v.name, v.use]);
}

/** The search pattern for one retired verb: `/<namespace>:<name>` built from the escaped namespace and
 * name, not followed by a letter, digit, `_` or `-`. The doctor's `_retired_verb_pattern` is the
 * mirror; each reader uses only its helper. */
export function retiredVerbPattern(namespace, name) {
  const esc = (t) => String(t).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return new RegExp(`/${esc(namespace)}:${esc(name)}(?![A-Za-z0-9_-])`);
}

/** context-diet-r1 D4: the removed plugin verbs a workspace file still names. Report-only — nothing is
 * ever removed or rewritten. Returns `{ rows: [{ namespace, name, removed_in, use, refs }], incomplete }`;
 * `incomplete` (the reference scan could not finish) means "unknown", never "none". */
export function planRetiredVerbs({ physicalRoot, catalogue }) {
  const names = (catalogue.retired_verbs && catalogue.retired_verbs.names) || [];
  if (names.length === 0) return { rows: [], incomplete: null };
  const refs = scanReferenceTexts(physicalRoot, catalogue.reference_scan, { releaseDirs: true });
  if (refs.incomplete) return { rows: [], incomplete: refs.incomplete };
  const rows = [];
  for (const v of names) {
    const namespace = v.namespace === undefined ? DEFAULT_VERB_NAMESPACE : v.namespace;
    if (!VERB_TOKEN.test(namespace) || !VERB_TOKEN.test(v.name)) throw new Error('retired-artifacts.json: retired_verbs malformed');
    const re = retiredVerbPattern(namespace, v.name);
    const by = refs.texts.filter(([, text]) => re.test(text)).map(([rel]) => rel);
    if (by.length > 0) rows.push({ namespace, name: v.name, removed_in: v.removed_in, use: v.use, refs: by });
  }
  return { rows, incomplete: null };
}

/** One `[retired verb]` row per removed verb a workspace file still names; one `[unknown]` row when
 * the scan could not finish. Empty when nothing names a removed verb. */
export function renderRetiredVerbRows(plan) {
  // The file names, `removed_in` and `use` are printed with non-printable characters removed, as the
  // retired-agent rows are (security review of #405); namespace and name are validated tokens.
  if (plan.incomplete) return [`  [unknown] retired verbs — the reference scan could not finish (${stripNonPrintable(plan.incomplete)})`];
  return plan.rows.map((r) => `  [retired verb] /${r.namespace || DEFAULT_VERB_NAMESPACE}:${r.name} — removed in v${stripNonPrintable(r.removed_in)}; use ${stripNonPrintable(r.use)} — named by ${r.refs.slice(0, RETIRED_VERB_FILE_CAP).map(stripNonPrintable).join(', ')}${r.refs.length > RETIRED_VERB_FILE_CAP ? ` +${r.refs.length - RETIRED_VERB_FILE_CAP} more` : ''}`);
}

/** Expand an entry to concrete relative paths present on disk: the path itself, or, for a
 * basename glob, every directory entry that matches (names starting with `exclude_prefix` skipped). */
function candidates(physicalRoot, entry) {
  if (!entry.path.includes('*')) return [entry.path];
  const dirRel = path.posix.dirname(entry.path);
  const pattern = path.posix.basename(entry.path);
  const [pre, post] = pattern.split('*');
  const dirAbs = confinedJoin(physicalRoot, dirRel);
  if (!dirAbs) return [];
  let names;
  try {
    names = fs.readdirSync(dirAbs);
  } catch {
    return [];
  }
  return names
    .filter((n) => n.startsWith(pre) && n.endsWith(post) && n.length >= pre.length + post.length)
    .filter((n) => !(entry.exclude_prefix && n.startsWith(entry.exclude_prefix)))
    .map((n) => path.posix.join(dirRel, n));
}

const HOOKS_DIR_REL = '.claude/hooks/';
const SETTINGS_FILES = ['.claude/settings.json', '.claude/settings.local.json'];

/** Every `command` string under `hooks` in the two workspace settings files, joined — the text a
 * hook candidate's basename is checked against (PR #237 security review Risk 1: a basename glob
 * must never take a hook the operator still wires). `unreadable` is true when a settings file
 * exists but does not parse: then nothing under `.claude/hooks/` is planned removable (fail-closed). */
function hookCommandText(physicalRoot) {
  const parts = [];
  let unreadable = false;
  for (const rel of SETTINGS_FILES) {
    const abs = confinedJoin(physicalRoot, rel);
    if (!abs) continue;
    let raw;
    try {
      if (!fs.lstatSync(abs).isFile()) continue;
      raw = fs.readFileSync(abs, 'utf-8');
    } catch {
      continue; // absent: nothing wired there
    }
    let obj;
    try {
      obj = JSON.parse(raw);
    } catch {
      unreadable = true;
      continue;
    }
    const walk = (v) => {
      if (Array.isArray(v)) { for (const x of v) walk(x); return; }
      if (v && typeof v === 'object') {
        if (typeof v.command === 'string') parts.push(v.command);
        for (const x of Object.values(v)) walk(x);
      }
    };
    if (obj && typeof obj === 'object' && obj.hooks) walk(obj.hooks);
  }
  return { text: parts.join('\n'), unreadable };
}

// Skipped at ANY depth: version-control internals and installed dependencies only (PR #242 review
// Risk 1 — `build`/`dist`/`venv` inside a wiring dir may hold wiring, so they are read).
const SKIP_DIRS = new Set(['.git', 'node_modules']);
const ABSENT = new Set(['ENOENT', 'ENOTDIR']);

/** ER #241: read every file the catalogue's `reference_scan` names (explicit files, the tree under each
 * listed dir, and workspace-root files with a listed suffix). Returns `{ texts: [[relPath, text]],
 * incomplete: null | '<why>' }`. Links are never followed and never skipped silently: a symlink, a
 * path escaping the root, a non-ENOENT stat error, an unreadable entry, or any budget exceeded
 * (`max_files`, `max_dirs`, `max_bytes` per file, `max_total_bytes`) makes the scan `incomplete`, and
 * the caller then refuses every row (PR #242 review Risks 2 and 5). Iterative, so depth cannot throw.
 * With `releaseDirs` (the removed-agent and removed-verb scans only, never the retired-path staleness
 * check) it also reads the `.md`/`.yaml`/`.yml` files directly inside each `.foundry/releases/<id>/`
 * whose `release.yaml` state is not `completed`. */
export function scanReferenceTexts(physicalRoot, rs, { releaseDirs = false } = {}) {
  const texts = [];
  let files = 0;
  let dirs = 0;
  let bytes = 0;
  let incomplete = null;
  const fail = (why) => { if (!incomplete) incomplete = why; };
  const statOf = (rel) => {
    const abs = confinedJoin(physicalRoot, rel);
    if (!abs) { fail(`${rel} resolves outside the workspace`); return null; }
    try {
      return { abs, st: fs.lstatSync(abs) };
    } catch (e) {
      if (!ABSENT.has(e.code)) fail(`${rel} unreadable (${e.code || 'error'})`);
      return null; // absent: nothing wired there
    }
  };
  const readCounted = (rel, abs, st) => {
    files += 1;
    if (files > rs.max_files) { fail(`more than ${rs.max_files} files to scan`); return null; }
    if (st.size > rs.max_bytes) { fail(`${rel} is larger than ${rs.max_bytes} bytes`); return null; }
    bytes += st.size;
    if (bytes > rs.max_total_bytes) { fail(`more than ${rs.max_total_bytes} bytes to scan`); return null; }
    try { return fs.readFileSync(abs, 'utf-8'); } catch (e) { fail(`${rel} unreadable (${e.code || 'error'})`); return null; }
  };
  const readFile = (rel, abs, st) => {
    const text = readCounted(rel, abs, st);
    if (text !== null) texts.push([rel, text]);
  };
  const visit = (rel, { treeRoot }) => {
    const hit = statOf(rel);
    if (!hit) return [];
    const { abs, st } = hit;
    if (st.isSymbolicLink()) { fail(`${rel} is a symlink (not followed)`); return []; }
    if (st.isFile()) { readFile(rel, abs, st); return []; }
    if (!st.isDirectory() || !treeRoot) return [];
    dirs += 1;
    if (dirs > rs.max_dirs) { fail(`more than ${rs.max_dirs} directories to scan`); return []; }
    let names;
    try { names = fs.readdirSync(abs).sort(); } catch (e) { fail(`${rel} unreadable (${e.code || 'error'})`); return []; }
    return names.filter((n) => !SKIP_DIRS.has(n)).map((n) => path.posix.join(rel, n));
  };
  for (const f of rs.files) { visit(f, { treeRoot: false }); if (incomplete) return { texts, incomplete }; }
  for (const d of rs.dirs) {
    const stack = [d];
    while (stack.length > 0 && !incomplete) stack.push(...visit(stack.pop(), { treeRoot: true }).reverse());
    if (incomplete) return { texts, incomplete };
  }
  let rootNames = [];
  try { rootNames = fs.readdirSync(physicalRoot).sort(); } catch (e) { fail(`workspace root unreadable (${e.code || 'error'})`); }
  const explicit = new Set(rs.files);
  for (const n of rootNames) {
    if (incomplete) break;
    if (explicit.has(n) || !rs.root_suffixes.some((suf) => n.endsWith(suf))) continue;
    visit(n, { treeRoot: false });
  }
  if (!releaseDirs || incomplete) return { texts, incomplete };
  // 1.27.1: the text files directly inside each release dir that is not completed — a command deck's
  // tick extension, appendix, PROGRAM.md and release.yaml dispatch agents and name verbs. Same
  // budgets and fail-closed rules as above; a completed release is a record and is not read further.
  for (const base of ['.foundry', RELEASES_REL]) {
    const hit = statOf(base);
    if (incomplete) return { texts, incomplete };
    if (!hit) return { texts, incomplete };
    if (hit.st.isSymbolicLink()) { fail(`${base} is a symlink (not followed)`); return { texts, incomplete }; }
    if (!hit.st.isDirectory()) return { texts, incomplete };
  }
  let releaseNames;
  try { releaseNames = fs.readdirSync(confinedJoin(physicalRoot, RELEASES_REL)).sort(); } catch (e) { fail(`${RELEASES_REL} unreadable (${e.code || 'error'})`); return { texts, incomplete }; }
  for (const id of releaseNames) {
    const rel = path.posix.join(RELEASES_REL, id);
    const hit = statOf(rel);
    if (incomplete) break;
    if (!hit) continue;
    if (hit.st.isSymbolicLink()) { fail(`${rel} is a symlink (not followed)`); break; }
    if (!hit.st.isDirectory()) continue;
    dirs += 1;
    if (dirs > rs.max_dirs) { fail(`more than ${rs.max_dirs} directories to scan`); break; }
    let names;
    try { names = fs.readdirSync(hit.abs).sort(); } catch (e) { fail(`${rel} unreadable (${e.code || 'error'})`); break; }
    const manifestRel = path.posix.join(rel, RELEASE_MANIFEST);
    let manifest = null;
    const mHit = statOf(manifestRel);
    if (incomplete) break;
    if (mHit) {
      if (mHit.st.isSymbolicLink()) { fail(`${manifestRel} is a symlink (not followed)`); break; }
      if (mHit.st.isFile()) {
        manifest = readCounted(manifestRel, mHit.abs, mHit.st);
        if (incomplete) break;
      }
    }
    if (manifest !== null && releaseIsCompleted(manifest)) continue;
    for (const n of names) {
      if (incomplete) break;
      if (!RELEASE_TEXT_SUFFIXES.some((suf) => n.endsWith(suf))) continue;
      if (n === RELEASE_MANIFEST) {
        if (manifest !== null) texts.push([manifestRel, manifest]);
        continue;
      }
      visit(path.posix.join(rel, n), { treeRoot: false });
    }
  }
  return { texts, incomplete };
}

const RELEASES_REL = '.foundry/releases';
const RELEASE_MANIFEST = 'release.yaml';
export const RELEASE_TEXT_SUFFIXES = Object.freeze(['.md', '.yaml', '.yml']);
// The top-level `state:` line of a release manifest, read line-level (as manifestTrueUp.mjs reads it)
// so the doctor's mirror reads the same value without a YAML parser. `released` and `done` are the
// legacy names `foundry_release.py` reads as `completed`. The text is split on `\n` only, after
// `\r\n` and a lone `\r` become `\n`; U+2028/U+2029 are ordinary characters (no `m` flag, and the
// comment tail is `[\s\S]*`), so the doctor's reader sees exactly the same lines (security review of
// #410, Risk 2).
const RELEASE_STATE_LINE = /^state:[ \t]*(["']?)([A-Za-z_-]+)\1[ \t]*(?:#[\s\S]*)?$/;
const RELEASE_DOC_SEPARATOR = /^---(?:[ \t][\s\S]*)?$/;
const COMPLETED_STATES = new Set(['completed', 'released', 'done']);

/** True only when a release manifest's top-level `state` reads as `completed`. Not completed (its dir
 * is read: report rather than miss a live deck) when the manifest has no readable state, more than
 * one column-0 `state:` line, or a `---` document separator after the first document's content. */
export function releaseIsCompleted(text) {
  const lines = String(text).replace(/\r\n?/g, '\n').split('\n');
  let seenContent = false;
  let stateLines = 0;
  let state = null;
  for (const line of lines) {
    if (RELEASE_DOC_SEPARATOR.test(line)) {
      if (seenContent) return false;
      continue;
    }
    const bare = line.replace(/^[ \t]+/, '');
    if (bare !== '' && !bare.startsWith('#')) seenContent = true;
    if (line.startsWith('state:')) {
      stateLines += 1;
      const m = RELEASE_STATE_LINE.exec(line);
      state = m ? m[2] : null;
    }
  }
  return stateLines === 1 && state !== null && COMPLETED_STATES.has(state);
}

/** Plan: `{ rows: [{ relPath, kind, retired_in, reason, state, why?, entries? }], present, refused }`
 * where `state` is `stale` (present, of the catalogued kind, and not wired) or `refused` (present
 * but a symlink, the other kind, escaping the root, or — for a hook — still named by a hook command
 * in `.claude/settings*.json`, or those files unreadable); absent paths are omitted. A `dir` row
 * carries `entries` (its direct entry count) so the operator sees what a removal takes. Pure over
 * the filesystem — nothing is written. */
export function planRetiredArtifacts({ physicalRoot, catalogue }) {
  const rows = [];
  let hooks = null; // read lazily, once, only when a hook candidate is present
  let refs = null;  // ER #241: the reference scan, read lazily, once, only when a stale candidate exists
  for (const entry of catalogue.entries) {
    for (const relPath of candidates(physicalRoot, entry)) {
      const abs = confinedJoin(physicalRoot, relPath);
      let st = null;
      if (abs) {
        try {
          st = fs.lstatSync(abs);
        } catch {
          continue; // absent: nothing to say
        }
      } else {
        // the path resolves OUTSIDE the workspace (a symlink escaping the root): present, reported,
        // never touched
        try {
          st = fs.lstatSync(path.join(physicalRoot, relPath));
        } catch {
          continue;
        }
      }
      const kindOk = abs && !st.isSymbolicLink() && (entry.kind === 'dir' ? st.isDirectory() : st.isFile());
      const row = { relPath, kind: entry.kind, retired_in: entry.retired_in, reason: entry.reason, state: kindOk ? 'stale' : 'refused', why: kindOk ? null : 'kind' };
      if (row.state === 'stale' && relPath.startsWith(HOOKS_DIR_REL)) {
        if (hooks === null) hooks = hookCommandText(physicalRoot);
        if (hooks.unreadable) { row.state = 'refused'; row.why = 'settings-unreadable'; }
        else if (hooks.text.includes(path.posix.basename(relPath))) { row.state = 'refused'; row.why = 'referenced'; }
      }
      if (row.state === 'stale') {
        // ER #241: an adopter may re-adopt a retired path for their own CI or tooling. A path named
        // (full relative path) by any file the catalogue's reference_scan lists is refused, never
        // removed; a scan that could not finish refuses every row (fail-closed).
        if (refs === null) refs = scanReferenceTexts(physicalRoot, catalogue.reference_scan);
        if (refs.incomplete) { row.state = 'refused'; row.why = 'scan-incomplete'; row.detail = refs.incomplete; }
        else {
          // full relative path anywhere in the scan set; for a hook, also its basename in any OTHER
          // hook script (a live hook that sources `$(dirname "$0")/<name>` — PR #242 review Risk 3)
          const base = relPath.startsWith(HOOKS_DIR_REL) ? path.posix.basename(relPath) : null;
          const by = refs.texts.filter(([rel, text]) => rel !== relPath
            && (text.includes(relPath) || (base && rel.startsWith(HOOKS_DIR_REL) && text.includes(base)))).map(([rel]) => rel);
          if (by.length > 0) { row.state = 'refused'; row.why = 'referenced'; row.refs = by.slice(0, 3); }
        }
      }
      if (row.state === 'stale' && entry.kind === 'dir') {
        try { row.entries = fs.readdirSync(abs).length; } catch { row.entries = null; }
      }
      rows.push(row);
    }
  }
  return {
    rows,
    present: rows.filter((r) => r.state === 'stale').length,
    refused: rows.filter((r) => r.state === 'refused').length,
  };
}

/** Remove every `stale` row (re-checked with lstat immediately before each removal). Returns the
 * count removed. A row whose state changed between plan and apply is skipped, never forced. */
export function applyRetiredArtifacts(plan, physicalRoot) {
  let removed = 0;
  for (const row of plan.rows) {
    if (row.state !== 'stale') continue;
    const abs = confinedJoin(physicalRoot, row.relPath);
    if (!abs) continue;
    let st;
    try {
      st = fs.lstatSync(abs);
    } catch {
      continue;
    }
    if (st.isSymbolicLink()) continue;
    if (row.kind === 'dir' ? !st.isDirectory() : !st.isFile()) continue;
    try {
      if (row.kind === 'dir') fs.rmSync(abs, { recursive: true, force: false });
      else fs.unlinkSync(abs);
      removed += 1;
      row.state = 'removed';
    } catch (e) {
      row.state = 'refused';
      row.why = 'remove-failed';
      row.error = e && e.code ? e.code : 'error';
    }
  }
  plan.removed = removed;
  return removed;
}

/** The rows every writer prints. `phase` is `'preview'` (before the first write) or `'result'`
 * (after apply; the default). `cleanup` false → `[stale] …; remove with --cleanup` in both phases.
 * `cleanup` true → the preview says `; will be removed`; after apply, `[removed]` for what went,
 * `[refused]` for what was never removable, and `— NOT removed (changed since the plan)` only for a
 * row apply skipped because it changed between plan and apply (hotfix-v1.17.5: the preview used to
 * print that last wording, contradicting the `[removed]` row the same run printed next). Empty when
 * nothing catalogued is present. */
export function renderRetiredArtifactRows(plan, { cleanup, phase = 'result' }) {
  const out = [];
  for (const r of plan.rows) {
    const size = r.kind === 'dir' && typeof r.entries === 'number' ? ` [${r.entries} entr${r.entries === 1 ? 'y' : 'ies'}]` : '';
    if (r.state === 'stale') {
      const tail = !cleanup ? '; remove with --cleanup'
        : phase === 'preview' ? '; will be removed'
          : ' — NOT removed (changed since the plan)';
      out.push(`  [stale] ${r.relPath}${size} — retired in v${r.retired_in} (${r.reason})${tail}`);
    } else if (r.state === 'removed') {
      out.push(`  [removed] ${r.relPath}${size} — retired in v${r.retired_in}`);
    } else if (r.why === 'referenced' && r.refs) {
      out.push(`  [refused] ${r.relPath} — still referenced by ${r.refs.join(', ')} — left alone`);
    } else if (r.why === 'referenced') {
      out.push(`  [refused] ${r.relPath} — still named by a hook command in .claude/settings*.json — left alone`);
    } else if (r.why === 'scan-incomplete') {
      out.push(`  [refused] ${r.relPath} — the reference scan could not finish (${r.detail}) — left alone`);
    } else if (r.why === 'remove-failed') {
      out.push(`  [refused] ${r.relPath} — removal failed (${r.error}) — left in place`);
    } else if (r.why === 'settings-unreadable') {
      out.push(`  [refused] ${r.relPath} — .claude/settings*.json does not parse, so its hook wiring is unknown — left alone`);
    } else {
      out.push(`  [refused] ${r.relPath} — present but not a regular ${r.kind} (a link, or the other kind) — left alone`);
    }
  }
  return out;
}
