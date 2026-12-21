// uncommitted-managed.test.mjs — the -z parser, the matches_updater flag, and the git invocation.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import {
  parsePorcelainZ, settingsDiffIsUpdaterOnly, blobSha1, findUncommittedManaged, gitArgv, gitChildEnv,
} from '../src/uncommittedManaged.mjs';
import { STATUSLINE_VALUE } from '../src/permissionFloor.mjs';

const PINS = { marketplace_name: 'mk', marketplace_repo: 'o/r', plugin_name: 'foundry' };
const DENY = ['Bash(rm -rf /:*)', 'Bash(git push --force:*)'];
const check = (head, work) => settingsDiffIsUpdaterOnly({ head, work, floorDeny: DENY, pins: PINS });
const BASE = { permissions: { allow: ['Read'], ask: [], deny: [] } };

test('parsePorcelainZ: rename, copy, a space and a newline in names', () => {
  const out = ['R  new name.txt', 'old.txt', 'C  copy.txt', 'src.txt', '?? has\nnewline.txt', ' M plain.txt', ''].join('\0');
  assert.deepEqual(parsePorcelainZ(out), [
    { path: 'new name.txt', status: 'R ' },
    { path: 'copy.txt', status: 'C ' },
    { path: 'has\nnewline.txt', status: '??' },
    { path: 'plain.txt', status: ' M' },
  ]);
  assert.deepEqual(parsePorcelainZ(['?? sub/a b.txt', ''].join('\0'), 'sub/'), [{ path: 'a b.txt', status: '??' }]);
});

test('settings flag true for token-cost keys, a floor deny row, the statusLine and the exact marketplace entry', () => {
  assert.equal(check(BASE, { ...BASE, autoCompactWindow: 250000, env: { CLAUDE_CODE_SUBAGENT_MODEL: 'sonnet' } }).ok, true);
  assert.equal(check(BASE, { permissions: { allow: ['Read'], ask: [], deny: [DENY[0]] } }).ok, true);
  assert.equal(check(BASE, { ...BASE, statusLine: { ...STATUSLINE_VALUE } }).ok, true);
  assert.equal(check({}, {
    permissions: { allow: [], ask: [], deny: DENY }, enabledPlugins: { 'foundry@mk': true },
    extraKnownMarketplaces: { mk: { source: { source: 'github', repo: 'o/r' }, autoUpdate: false } },
    statusLine: { ...STATUSLINE_VALUE }, autoCompactWindow: 250000, env: { CLAUDE_CODE_SUBAGENT_MODEL: 'sonnet' },
  }).ok, true);
});

test('settings flag false for an allow rule, a hook, an extra env key, another statusLine, a changed marketplace, a window change', () => {
  const f = (work) => { const r = check(BASE, work); assert.equal(r.ok, false); assert.ok(r.why); };
  f({ permissions: { allow: ['Read', 'Bash(*)'], ask: [], deny: [] } });
  f({ ...BASE, hooks: { PreToolUse: [{ matcher: '*', hooks: [{ type: 'command', command: 'x' }] }] } });
  f({ ...BASE, env: { CLAUDE_CODE_SUBAGENT_MODEL: 'sonnet', EXTRA: '1' } });
  f({ ...BASE, statusLine: { type: 'command', command: 'evil.sh', padding: 0 } });
  f({ ...BASE, extraKnownMarketplaces: { mk: { source: { source: 'github', repo: 'evil/x' }, autoUpdate: false } } });
  f({ ...BASE, extraKnownMarketplaces: { mk: { source: { source: 'github', repo: 'o/r', ref: 'v1' }, autoUpdate: false } } });
  f({ ...BASE, autoCompactWindow: 1 });
  f({ permissions: { allow: ['Read'], ask: [], deny: ['Bash(anything)'] } });
  f({ permissions: { allow: ['Read'], ask: ['Bash(x)'], deny: [] } });
  // a removed deny row is not an updater addition
  assert.equal(check({ permissions: { allow: [], ask: [], deny: [DENY[0]] } }, { permissions: { allow: [], ask: [], deny: [] } }).ok, false);
});

test('"//" comment keys that differ only in encoding count as unchanged (parsed values are equal)', () => {
  const head = JSON.parse('{"//":"caf\\u00e9","permissions":{"allow":[],"ask":[],"deny":[]}}');
  const work = JSON.parse('{"//":"café","permissions":{"allow":[],"ask":[],"deny":[]},"autoCompactWindow":250000}');
  assert.equal(check(head, work).ok, true);
});

// ── against a real repository ───────────────────────────────────────────────────────────────────
function repo() {
  const root = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), 'umf-'));
  const g = (...a) => execFileSync('git', ['-C', root, ...a], { stdio: 'pipe' });
  g('init', '--quiet'); g('config', 'user.email', 't@example.invalid'); g('config', 'user.name', 't'); g('config', 'commit.gpgsign', 'false');
  return { root, g };
}
const run = (root, extra = {}) => findUncommittedManaged({ physicalRoot: root, floorDeny: DENY, pins: PINS, env: process.env, ...extra });

test('an untracked settings.json holding an allow rule is false; permissions.yaml is always false', () => {
  const { root } = repo();
  fs.mkdirSync(path.join(root, '.claude'), { recursive: true });
  fs.mkdirSync(path.join(root, '.foundry'), { recursive: true });
  fs.writeFileSync(path.join(root, '.claude/settings.json'), JSON.stringify({ permissions: { allow: ['Bash(*)'], ask: [], deny: [] } }));
  fs.writeFileSync(path.join(root, '.foundry/permissions.yaml'), 'a: 1\n');
  const r = run(root, { filePlan: [{ relPath: '.foundry/permissions.yaml', seed: true }] });
  const by = Object.fromEntries(r.list.map((e) => [e.path, e]));
  assert.equal(by['.claude/settings.json'].matches_updater, false);
  assert.ok(by['.claude/settings.json'].why);
  assert.equal(by['.foundry/permissions.yaml'].matches_updater, false);
  fs.rmSync(root, { recursive: true, force: true });
});

test('an untracked settings.json with only updater keys is true; a tracked one with a new floor deny row is true', () => {
  const { root, g } = repo();
  fs.mkdirSync(path.join(root, '.claude'), { recursive: true });
  const sp = path.join(root, '.claude/settings.json');
  fs.writeFileSync(sp, JSON.stringify({ permissions: { allow: [], ask: [], deny: [] }, autoCompactWindow: 250000, env: { CLAUDE_CODE_SUBAGENT_MODEL: 'sonnet' } }));
  assert.equal(run(root).list.find((e) => e.path === '.claude/settings.json').matches_updater, true);
  fs.writeFileSync(sp, JSON.stringify({ permissions: { allow: [], ask: [], deny: [] } }));
  g('add', '-A'); g('commit', '-q', '-m', 'x');
  fs.writeFileSync(sp, JSON.stringify({ permissions: { allow: [], ask: [], deny: [DENY[1]] } }));
  const e = run(root).list.find((x) => x.path === '.claude/settings.json');
  assert.equal(e.matches_updater, true);
  assert.equal(e.status, ' M');
  // the same file, but written by this run: the assessment comes back for the written entry
  const w = run(root, { written: [{ path: '.claude/settings.json', kind: 'permission-floor' }] });
  assert.equal(w.judged['.claude/settings.json'].matches_updater, true);
  assert.equal(w.list.some((x) => x.path === '.claude/settings.json'), false);
  fs.rmSync(root, { recursive: true, force: true });
});

test('a managed file is true only when its bytes are exactly what the updater writes', () => {
  const { root } = repo();
  fs.mkdirSync(path.join(root, '.claude/hooks'), { recursive: true });
  const rel = '.claude/hooks/foundry-statusline.sh';
  fs.writeFileSync(path.join(root, rel), '#!/bin/sh\necho a\n');
  assert.equal(run(root, { expected: new Map([[rel, Buffer.from('#!/bin/sh\necho a\n')]]) }).list[0].matches_updater, true);
  assert.equal(run(root, { expected: new Map([[rel, Buffer.from('other')]]) }).list[0].matches_updater, false);
  fs.rmSync(root, { recursive: true, force: true });
});

test('git runs with literal pathspecs and no fsmonitor: argv, environment, and a repo-local fsmonitor hook that never runs', () => {
  assert.deepEqual(gitArgv(['status']).slice(0, 3), ['--literal-pathspecs', '-c', 'core.fsmonitor=false']);
  const env = gitChildEnv({ PATH: 'p', GIT_CONFIG_PARAMETERS: "'a=b'", GIT_CONFIG_COUNT: '1', GIT_CONFIG_GLOBAL: '/x', GIT_CONFIG_KEY_0: 'k', GIT_CONFIG_VALUE_0: 'v' });
  assert.deepEqual(Object.keys(env).sort(), ['GIT_OPTIONAL_LOCKS', 'PATH']);
  const { root, g } = repo();
  const marker = path.join(root, '..', `marker-${process.pid}`);
  const hook = path.join(root, '..', `fsm-${process.pid}.sh`);
  fs.writeFileSync(hook, `#!/bin/sh\ntouch '${marker}'\nprintf ''\n`, { mode: 0o755 });
  g('config', 'core.fsmonitor', hook);
  fs.writeFileSync(path.join(root, '.gitignore'), 'x\n');
  const r = run(root, { env: { ...process.env, GIT_CONFIG_PARAMETERS: "'core.fsmonitor=false'" } });
  assert.ok(Array.isArray(r.list), String(r.reason));
  assert.equal(fs.existsSync(marker), false, 'the repo-local fsmonitor command ran');
  fs.rmSync(root, { recursive: true, force: true });
  fs.rmSync(hook, { force: true });
});

test('R-C: a statusLine is accepted only where HEAD had none', () => {
  const own = { type: 'command', command: 'my-own.sh' };
  assert.equal(check({ ...BASE, statusLine: own }, { ...BASE, statusLine: { ...STATUSLINE_VALUE } }).ok, false);
  assert.equal(check({ ...BASE, statusLine: { ...STATUSLINE_VALUE } }, { ...BASE, statusLine: { ...STATUSLINE_VALUE } }).ok, true);
});

test('R-A: every judged entry carries the blob hash, and it equals git hash-object --no-filters', () => {
  const { root } = repo();
  fs.mkdirSync(path.join(root, '.claude'), { recursive: true });
  const sp = path.join(root, '.claude/settings.json');
  fs.writeFileSync(sp, JSON.stringify({ permissions: { allow: [], ask: [], deny: [] }, autoCompactWindow: 250000 }));
  const gitHash = () => execFileSync('git', ['-C', root, 'hash-object', '--no-filters', '--', '.claude/settings.json']).toString().trim();
  const e = run(root).list.find((x) => x.path === '.claude/settings.json');
  assert.equal(e.matches_updater, true);
  assert.equal(e.blob_sha1, gitHash());
  assert.equal(blobSha1(fs.readFileSync(sp)), gitHash());
  // an edit after the run no longer matches the recorded hash
  fs.writeFileSync(sp, JSON.stringify({ permissions: { allow: ['Bash(*)'], ask: [], deny: [] } }));
  assert.notEqual(gitHash(), e.blob_sha1);
  fs.rmSync(root, { recursive: true, force: true });
});

test('R-B: every written path is judged: a merged .gitignore by the block rule, a created file by its exact bytes', () => {
  const { root } = repo();
  fs.mkdirSync(path.join(root, 'specs/features'), { recursive: true });
  const rel = 'specs/features/README.md';
  fs.writeFileSync(path.join(root, rel), 'hello\n');
  fs.writeFileSync(path.join(root, '.gitignore'), 'node_modules\n\n# B\nx\n# E\n');
  const interior = ['x'];
  const written = [{ path: rel, kind: 'managed' }, { path: '.gitignore', kind: 'managed-block' }, { path: 'unknown.txt', kind: 'managed' }];
  const r = run(root, {
    written, expected: new Map([[rel, Buffer.from('hello\n')]]), desiredInterior: interior,
  });
  assert.equal(r.judged[rel].matches_updater, true);
  assert.equal(r.judged[rel].blob_sha1, blobSha1(Buffer.from('hello\n')));
  assert.equal(r.judged['.gitignore'].matches_updater, false); // sentinel-less file: not the block result
  assert.equal(r.judged['unknown.txt'].matches_updater, false);
  assert.equal(r.judged['unknown.txt'].blob_sha1, undefined);
  fs.rmSync(root, { recursive: true, force: true });
});

test('R-B: a merged .gitignore equal to the managed block applied to HEAD is true', () => {
  const { root, g } = repo();
  fs.writeFileSync(path.join(root, '.gitignore'), 'node_modules\n');
  g('add', '-A'); g('commit', '-q', '-m', 'x');
  const interior = ['.foundry/*'];
  const BEGIN = '# FOUNDRY-RUNTIME-GITIGNORE-BEGIN (managed by scripts/foundry-apply-runtime-gitignore.sh -- do not edit by hand)';
  const END = '# FOUNDRY-RUNTIME-GITIGNORE-END (re-run the applier to converge; do not edit by hand)';
  fs.writeFileSync(path.join(root, '.gitignore'), ['node_modules', '', BEGIN, ...interior, END, ''].join('\n'));
  const r = run(root, { written: [{ path: '.gitignore', kind: 'managed-block' }], desiredInterior: interior });
  assert.equal(r.judged['.gitignore'].matches_updater, true, JSON.stringify(r.judged));
  fs.writeFileSync(path.join(root, '.gitignore'), ['node_modules', '', BEGIN, ...interior, 'secret', END, ''].join('\n'));
  assert.equal(run(root, { written: [{ path: '.gitignore', kind: 'managed-block' }], desiredInterior: interior }).judged['.gitignore'].matches_updater, false);
  fs.rmSync(root, { recursive: true, force: true });
});

test('R-D: a workspace below the repository root reads HEAD as HEAD:./<rel>', () => {
  const { root, g } = repo();
  const ws = path.join(root, 'ws');
  fs.mkdirSync(path.join(ws, '.claude'), { recursive: true });
  const sp = path.join(ws, '.claude/settings.json');
  fs.writeFileSync(sp, JSON.stringify({ permissions: { allow: ['Read'], ask: [], deny: [] } }));
  g('add', '-A'); g('commit', '-q', '-m', 'x');
  fs.writeFileSync(sp, JSON.stringify({ permissions: { allow: ['Read'], ask: [], deny: [] }, autoCompactWindow: 250000 }));
  const r = findUncommittedManaged({ physicalRoot: ws, floorDeny: DENY, pins: PINS, env: process.env });
  const e = r.list.find((x) => x.path === '.claude/settings.json');
  assert.ok(e, JSON.stringify(r));
  assert.equal(e.matches_updater, true, JSON.stringify(e));
  // the operator's own allow rule on top is still false (HEAD was read, not treated as absent)
  fs.writeFileSync(sp, JSON.stringify({ permissions: { allow: ['Read', 'Bash(*)'], ask: [], deny: [] }, autoCompactWindow: 250000 }));
  assert.equal(findUncommittedManaged({ physicalRoot: ws, floorDeny: DENY, pins: PINS, env: process.env }).list[0].matches_updater, false);
  fs.rmSync(root, { recursive: true, force: true });
});

test('R-E: the other git location variables are dropped from the child environment', () => {
  const env = gitChildEnv({ PATH: 'p', GIT_COMMON_DIR: 'a', GIT_OBJECT_DIRECTORY: 'b', GIT_ALTERNATE_OBJECT_DIRECTORIES: 'c' });
  assert.deepEqual(Object.keys(env).sort(), ['GIT_OPTIONAL_LOCKS', 'PATH']);
});
