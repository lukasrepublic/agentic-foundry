// token-cost-settings.test.mjs — feat-foundry-token-cost-controls (AC-TCC-1, -2, -3).
//
// The installer and the updater write two default keys into the project's `.claude/settings.json`
// only when they are absent: `autoCompactWindow: 250000` and `env.CLAUDE_CODE_SUBAGENT_MODEL: "sonnet"`.
// Every test runs over a hermetic temp tree; the updater runs against a stub `claude` on PATH and an
// isolated CLAUDE_CONFIG_DIR, so nothing touches the developer's real home.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { runCli } from '../src/run.mjs';
import { runUpdate } from '../src/update.mjs';
import { SettingsRefusal } from '../src/floorReconcile.mjs';
import { loadMap, buildSettings } from '../src/permissionFloor.mjs';
import {
  planTokenCost, applyTokenCost, renderTokenCostRows, shownValue,
} from '../src/tokenCostSettings.mjs';

const CLI_DIR = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const MAP = loadMap(path.join(CLI_DIR, 'permission-floor.json'));
const PINS = JSON.parse(fs.readFileSync(path.join(CLI_DIR, 'package.json'), 'utf-8')).foundry;
const MARKETPLACE = PINS.marketplace_name;
const PLUGIN_KEY = `${PINS.plugin_name}@${MARKETPLACE}`;
const SECRET = 'sk-test-0123456789abcdef';
const IS_ROOT = typeof process.getuid === 'function' && process.getuid() === 0;

const scratch = (prefix = 'tcs-') => fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), prefix));
const sink = () => {
  const chunks = [];
  return { write: (s) => chunks.push(s), text: () => chunks.join('') };
};
const settingsPath = (dir) => path.join(dir, '.claude', 'settings.json');
const writeSettings = (dir, obj) => {
  fs.mkdirSync(path.join(dir, '.claude'), { recursive: true });
  fs.writeFileSync(settingsPath(dir), `${JSON.stringify(obj, null, 2)}\n`);
};
const readSettings = (dir) => JSON.parse(fs.readFileSync(settingsPath(dir), 'utf-8'));
const rowsOf = (text) => text.split('\n').filter((l) => l.startsWith('  [token-cost] '));

const PIN = {
  [MARKETPLACE]: { source: { source: 'github', repo: PINS.marketplace_repo, ref: `v${PINS.plugin_version}` }, autoUpdate: false },
};

// ── installer ────────────────────────────────────────────────────────────────────────────────────
async function installer(dir, extra) {
  const output = sink();
  const res = await runCli(['--dir', dir, '--gh-account', '', ...extra], {
    cwd: path.dirname(dir), isTTY: false, input: process.stdin, output, homeDir: scratch('tcs-home-'), pkgDir: CLI_DIR,
  });
  return { ...res, text: output.text() };
}
const reconcile = (dir, extra = []) => installer(dir, ['--existing', '--reconcile-floor', '--yes', ...extra]);

// ── updater (stub claude on PATH, isolated config dir) ───────────────────────────────────────────
function installClaudeStub(dir) {
  const stubPath = path.join(dir, 'claude');
  fs.writeFileSync(stubPath, '#!/bin/sh\necho "claude: ok (stub)"\nexit 0\n');
  fs.chmodSync(stubPath, 0o755);
}
function updaterFixture(settings) {
  const root = scratch('tcs-upd-');
  const cwd = path.join(root, 'workspace');
  const configDir = path.join(root, 'config');
  fs.mkdirSync(cwd, { recursive: true });
  fs.mkdirSync(configDir, { recursive: true });
  const manifest = path.join(configDir, 'plugins', 'marketplaces', MARKETPLACE, '.claude-plugin', 'marketplace.json');
  fs.mkdirSync(path.dirname(manifest), { recursive: true });
  fs.writeFileSync(manifest, JSON.stringify({
    name: MARKETPLACE, owner: { name: 'lukasrepublic' },
    plugins: [{ name: PINS.plugin_name, source: { source: 'github', repo: PINS.marketplace_repo, ref: `v${PINS.plugin_version}`, sha: 'a'.repeat(40) }, version: PINS.plugin_version }],
  }));
  if (settings) writeSettings(cwd, settings);
  return { root, cwd, configDir, manifest };
}
async function updater(fx, argv = []) {
  const stubDir = scratch('tcs-stub-');
  installClaudeStub(stubDir);
  const output = sink();
  const res = await runUpdate(argv, {
    cwd: fx.cwd, configDir: fx.configDir, homeDir: os.homedir(), pkgDir: CLI_DIR, output,
    spawnEnv: {
      ...process.env,
      PATH: `${stubDir}${path.delimiter}${process.env.PATH || ''}`,
      FOUNDRY_PYTHON: '/nonexistent/python3',
      CLAUDE_STUB_MARKETPLACE_NAME: MARKETPLACE,
      CLAUDE_STUB_PLUGIN_NAME: PINS.plugin_name,
      CLAUDE_STUB_MANIFEST_PATH: fx.manifest,
    },
  });
  return { ...res, text: output.text() };
}
const BASE = () => ({ permissions: { allow: [], ask: [], deny: [] }, extraKnownMarketplaces: PIN, enabledPlugins: { [PLUGIN_KEY]: true } });

// ================================================================================================
// AC-TCC-1 — a creating run writes both keys
// ================================================================================================

test('token-cost creating run: the installer create path writes both keys and env holds only the model', async () => {
  const parent = scratch();
  const dir = path.join(parent, 'ws');
  const res = await installer(dir, ['--yes']);
  assert.equal(res.exitCode, 0, res.text);
  const obj = readSettings(dir);
  assert.equal(obj.autoCompactWindow, 250000);
  assert.deepEqual(obj.env, { CLAUDE_CODE_SUBAGENT_MODEL: 'sonnet' });
  assert.equal(typeof obj.autoCompactWindow, 'number');
});

test('token-cost creating run: every key the v1.27.1 create path wrote keeps its value', async () => {
  const parent = scratch();
  const dir = path.join(parent, 'ws');
  await installer(dir, ['--yes']);
  const obj = readSettings(dir);
  const expected = {
    permissions: { allow: [], ask: [], deny: MAP.entries.filter((e) => e.tier === 'deny').map((e) => e.rule) },
    extraKnownMarketplaces: { [MARKETPLACE]: { source: { source: 'github', repo: PINS.marketplace_repo }, autoUpdate: false } },
    enabledPlugins: { [PLUGIN_KEY]: true },
    statusLine: { type: 'command', command: '$CLAUDE_PROJECT_DIR/.claude/hooks/foundry-statusline.sh', padding: 0 },
  };
  const rest = { ...obj };
  delete rest.autoCompactWindow;
  delete rest.env;
  assert.deepEqual(rest, expected);
  assert.deepEqual(Object.keys(obj).sort(), ['autoCompactWindow', 'enabledPlugins', 'env', 'extraKnownMarketplaces', 'permissions', 'statusLine']);
  assert.deepEqual(buildSettings(MAP, PINS).env, { CLAUDE_CODE_SUBAGENT_MODEL: 'sonnet' });
});

test('token-cost creating run: the installer prints the two wired key rows and no kept row', async () => {
  const dir = path.join(scratch(), 'ws');
  const res = await installer(dir, ['--yes']);
  const rows = rowsOf(res.text);
  assert.deepEqual(rows, [
    '  [token-cost] wired autoCompactWindow=250000',
    '  [token-cost] wired env.CLAUDE_CODE_SUBAGENT_MODEL=sonnet',
  ]);
});

test('token-cost creating run: the plan of a creating updater run carries both wired rows and writes nothing itself', () => {
  // The updater refuses a workspace with no settings file before Phase 4 (the project scope is
  // required), so this is the module-level proof of the creating path Phase 4 would take.
  const root = scratch();
  const plan = planTokenCost({ physicalRoot: root, created: true });
  applyTokenCost(plan);
  assert.deepEqual(renderTokenCostRows(plan), [
    '  [token-cost] wired autoCompactWindow=250000',
    '  [token-cost] wired env.CLAUDE_CODE_SUBAGENT_MODEL=sonnet',
  ]);
  assert.equal(fs.existsSync(path.join(root, '.claude')), false, 'a creating plan wrote a file itself');
});

test('token-cost creating run: an updater run on a workspace with no settings file refuses and writes nothing', async () => {
  const fx = updaterFixture(null);
  const res = await updater(fx);
  assert.equal(res.exitCode, 1);
  assert.equal(fs.existsSync(settingsPath(fx.cwd)), false);
});

// ================================================================================================
// AC-TCC-2 — add when absent, keep when present
// ================================================================================================

test('token-cost add when absent: the updater adds both absent keys and prints wired rows', async () => {
  const fx = updaterFixture(BASE());
  const res = await updater(fx);
  assert.notEqual(res.exitCode, 1, res.text);
  assert.deepEqual(rowsOf(res.text), [
    '  [token-cost] wired autoCompactWindow=250000',
    '  [token-cost] wired env.CLAUDE_CODE_SUBAGENT_MODEL=sonnet',
  ]);
  const obj = readSettings(fx.cwd);
  assert.equal(obj.autoCompactWindow, 250000);
  assert.deepEqual(obj.env, { CLAUDE_CODE_SUBAGENT_MODEL: 'sonnet' });
});

test('token-cost add when absent: the reconcile path adds both absent keys', async () => {
  const dir = scratch();
  writeSettings(dir, BASE());
  const res = await reconcile(dir);
  assert.notEqual(res.exitCode, 1, res.text);
  assert.ok(rowsOf(res.text).includes('  [token-cost] wired autoCompactWindow=250000'), res.text);
  assert.ok(rowsOf(res.text).includes('  [token-cost] wired env.CLAUDE_CODE_SUBAGENT_MODEL=sonnet'), res.text);
  const obj = readSettings(dir);
  assert.equal(obj.autoCompactWindow, 250000);
  assert.equal(obj.env.CLAUDE_CODE_SUBAGENT_MODEL, 'sonnet');
});

for (const [label, value, shown] of [
  ['1000000', 1000000, '1000000'], ['100000', 100000, '100000'], ['the string "x"', 'x', '(value not shown)'],
]) {
  test(`token-cost add when absent: autoCompactWindow set to ${label} is kept and printed as ${shown}`, async () => {
    const fx = updaterFixture({ ...BASE(), autoCompactWindow: value });
    const res = await updater(fx);
    assert.notEqual(res.exitCode, 1, res.text);
    assert.ok(rowsOf(res.text).includes(`  [token-cost] kept autoCompactWindow=${shown}`), res.text);
    assert.deepEqual(readSettings(fx.cwd).autoCompactWindow, value);
  });
}

test('token-cost add when absent: env.CLAUDE_CODE_SUBAGENT_MODEL set to "opus" is kept', async () => {
  const fx = updaterFixture({ ...BASE(), env: { CLAUDE_CODE_SUBAGENT_MODEL: 'opus' } });
  const res = await updater(fx);
  assert.ok(rowsOf(res.text).includes('  [token-cost] kept env.CLAUDE_CODE_SUBAGENT_MODEL=opus'), res.text);
  assert.ok(rowsOf(res.text).includes('  [token-cost] wired autoCompactWindow=250000'), res.text);
  assert.equal(readSettings(fx.cwd).env.CLAUDE_CODE_SUBAGENT_MODEL, 'opus');
});

test('token-cost add when absent: one updater run where the floor write, the status line write and the token-cost write all land does not abort', async () => {
  // permissions are empty and there is no statusLine, so all three writes land in this one run.
  const fx = updaterFixture(BASE());
  const res = await updater(fx);
  assert.notEqual(res.exitCode, 1, res.text);
  assert.doesNotMatch(res.text, /changed during the run/);
  const obj = readSettings(fx.cwd);
  assert.ok(obj.permissions.deny.length > 0, 'the floor write did not land');
  assert.ok(obj.statusLine, 'the status line write did not land');
  assert.equal(obj.autoCompactWindow, 250000, 'the token-cost write did not land');
  assert.match(res.text, /\[statusline\] wired statusLine/);
  assert.match(res.text, /\[token-cost\] wired autoCompactWindow=250000/);
});

test('token-cost add when absent: a second run makes no write and the file is byte-identical', async () => {
  const fx = updaterFixture(BASE());
  await updater(fx);
  const first = fs.readFileSync(settingsPath(fx.cwd));
  const second = await updater(fx);
  assert.deepEqual(fs.readFileSync(settingsPath(fx.cwd)), first);
  assert.deepEqual(rowsOf(second.text), [
    '  [token-cost] kept autoCompactWindow=250000',
    '  [token-cost] kept env.CLAUDE_CODE_SUBAGENT_MODEL=sonnet',
  ]);
});

test('token-cost add when absent: the updater --dry-run prints would-wire rows and writes nothing', async () => {
  const fx = updaterFixture(BASE());
  const before = fs.readFileSync(settingsPath(fx.cwd));
  const res = await updater(fx, ['--dry-run']);
  assert.deepEqual(rowsOf(res.text), [
    '  [token-cost] would wire autoCompactWindow=250000',
    '  [token-cost] would wire env.CLAUDE_CODE_SUBAGENT_MODEL=sonnet',
  ]);
  assert.deepEqual(fs.readFileSync(settingsPath(fx.cwd)), before);
});

test('token-cost add when absent: the installer reconcile --dry-run prints would-wire rows and writes nothing', async () => {
  const dir = scratch();
  writeSettings(dir, BASE());
  const before = fs.readFileSync(settingsPath(dir));
  const res = await reconcile(dir, ['--dry-run']);
  assert.ok(rowsOf(res.text).includes('  [token-cost] would wire autoCompactWindow=250000'), res.text);
  assert.deepEqual(fs.readFileSync(settingsPath(dir)), before);
});

test('token-cost add when absent: a plain --existing run writes nothing and prints the not-written row', async () => {
  const dir = scratch();
  writeSettings(dir, BASE());
  const before = fs.readFileSync(settingsPath(dir));
  const res = await installer(dir, ['--existing', '--yes']);
  assert.deepEqual(rowsOf(res.text), [
    '  [token-cost] not written: .claude/settings.json is merged only with --reconcile-floor or by the updater',
  ]);
  assert.deepEqual(fs.readFileSync(settingsPath(dir)), before);
});

test('token-cost add when absent: shownValue prints only a safe integer or an allowlisted model', () => {
  assert.equal(shownValue(250000, 'window'), '250000');
  assert.equal(shownValue(1.5, 'window'), '(value not shown)');
  assert.equal(shownValue(true, 'window'), '(value not shown)');
  assert.equal(shownValue('x', 'window'), '(value not shown)');
  assert.equal(shownValue('sonnet', 'model'), 'sonnet');
  assert.equal(shownValue('a b', 'model'), '(value not shown)');
  assert.equal(shownValue(7, 'model'), '(value not shown)');
  assert.equal(shownValue('x'.repeat(65), 'model'), '(value not shown)');
  assert.equal(shownValue(`x${String.fromCharCode(0x202E)}`, 'model'), '(value not shown)');
});

// ================================================================================================
// AC-TCC-3 — refusals and the merge
// ================================================================================================

const REFUSE_RE = (file, reason) => new RegExp(`^refused ${file.replace(/\./g, '\\.')}: ${reason}$`, 'm');

test('token-cost refusals and merge: invalid JSON is refused, the file is byte-identical, the exact line is printed', async () => {
  const dir = scratch();
  fs.mkdirSync(path.join(dir, '.claude'));
  fs.writeFileSync(settingsPath(dir), '{ "a": ');
  const before = fs.readFileSync(settingsPath(dir));
  const res = await reconcile(dir);
  assert.equal(res.exitCode, 1);
  assert.match(res.text, REFUSE_RE('.claude/settings.json', 'does not parse as a JSON object'));
  assert.deepEqual(fs.readFileSync(settingsPath(dir)), before);
});

test('token-cost refusals and merge: a JSON array is refused', async () => {
  const dir = scratch();
  fs.mkdirSync(path.join(dir, '.claude'));
  fs.writeFileSync(settingsPath(dir), '[1,2]\n');
  const res = await reconcile(dir);
  assert.match(res.text, REFUSE_RE('.claude/settings.json', 'does not parse as a JSON object'));
  assert.equal(fs.readFileSync(settingsPath(dir), 'utf-8'), '[1,2]\n');
});

test('token-cost refusals and merge: a symbolic link gives "is a symbolic link" and its target stays untouched', async () => {
  const dir = scratch();
  fs.mkdirSync(path.join(dir, '.claude'));
  const real = path.join(dir, 'real.json');
  fs.writeFileSync(real, `${JSON.stringify(BASE())}\n`);
  fs.symlinkSync(real, settingsPath(dir));
  const before = fs.readFileSync(real);
  const res = await reconcile(dir);
  assert.equal(res.exitCode, 1);
  assert.match(res.text, REFUSE_RE('.claude/settings.json', 'is a symbolic link'));
  assert.deepEqual(fs.readFileSync(real), before);
  assert.ok(fs.lstatSync(settingsPath(dir)).isSymbolicLink());
});

test('token-cost refusals and merge: a non-regular file gives "is not a regular file"', async () => {
  const dir = scratch();
  fs.mkdirSync(path.join(dir, '.claude', 'settings.json'), { recursive: true });
  const res = await reconcile(dir);
  assert.equal(res.exitCode, 1);
  assert.match(res.text, REFUSE_RE('.claude/settings.json', 'is not a regular file'));
});

test('token-cost refusals and merge: a path that escapes the workspace gives "path escapes the target root"', () => {
  // The installer's scaffold step refuses an escaping path before the settings reader is reached, so
  // the shared resolver is driven directly: the same function every settings read goes through.
  const dir = scratch();
  const outside = scratch('tcs-outside-');
  fs.mkdirSync(path.join(outside, 'cfg'));
  fs.writeFileSync(path.join(outside, 'cfg', 'settings.json'), `${JSON.stringify(BASE())}\n`);
  fs.symlinkSync(path.join(outside, 'cfg'), path.join(dir, '.claude'));
  const before = fs.readFileSync(path.join(outside, 'cfg', 'settings.json'));
  assert.throws(
    () => planTokenCost({ physicalRoot: dir }),
    (e) => e instanceof SettingsRefusal && e.refusalLine === 'refused .claude/settings.json: path escapes the target root',
  );
  assert.deepEqual(fs.readFileSync(path.join(outside, 'cfg', 'settings.json')), before);
});

test('token-cost refusals and merge: the installer reconcile path never prints a secret that sits beside a syntax error', async () => {
  const dir = scratch();
  fs.mkdirSync(path.join(dir, '.claude'));
  fs.writeFileSync(settingsPath(dir), `{ "env": { "TOKEN": "${SECRET}" } "x": }`);
  const res = await reconcile(dir);
  assert.ok(!res.text.includes(SECRET), 'the secret was printed');
  assert.ok(!/Unexpected|position|JSON\.parse/.test(res.text), `a parser message was printed:\n${res.text}`);
  assert.match(res.text, REFUSE_RE('.claude/settings.json', 'does not parse as a JSON object'));
});

test('token-cost refusals and merge: the updater, whose plugin refresh reads the file first, never prints the secret', async () => {
  const fx = updaterFixture(null);
  fs.mkdirSync(path.join(fx.cwd, '.claude'));
  const bad = `{ "env": { "TOKEN": "${SECRET}" } "x": }`;
  fs.writeFileSync(settingsPath(fx.cwd), bad);
  const res = await updater(fx);
  assert.equal(res.exitCode, 1);
  assert.ok(!res.text.includes(SECRET), 'the secret was printed');
  assert.ok(!/Unexpected|position|JSON\.parse/.test(res.text), `a parser message was printed:\n${res.text}`);
  assert.match(res.text, REFUSE_RE('.claude/settings.json', 'does not parse as a JSON object'));
  assert.equal(fs.readFileSync(settingsPath(fx.cwd), 'utf-8'), bad);
});

test('token-cost refusals and merge: a broken .claude/settings.local.json is refused with a fixed line and the secret is not printed', async () => {
  const fx = updaterFixture(BASE());
  fs.writeFileSync(path.join(fx.cwd, '.claude', 'settings.local.json'), `{ "env": { "TOKEN": "${SECRET}" } "x": }`);
  const res = await updater(fx);
  assert.ok(!res.text.includes(SECRET), 'the secret was printed');
  assert.ok(!/Unexpected|position|JSON\.parse/.test(res.text), `a parser message was printed:\n${res.text}`);
  assert.match(res.text, REFUSE_RE('.claude/settings.local.json', 'does not parse as a JSON object'));
});

test('token-cost refusals and merge: an unreadable file gives "is unreadable" with no system error text', { skip: IS_ROOT }, async () => {
  const fx = updaterFixture(BASE());
  fs.chmodSync(settingsPath(fx.cwd), 0o000);
  try {
    const res = await updater(fx);
    assert.equal(res.exitCode, 1);
    assert.match(res.text, REFUSE_RE('.claude/settings.json', 'is unreadable'));
    assert.ok(!/EACCES|permission denied/i.test(res.text), res.text);
  } finally {
    fs.chmodSync(settingsPath(fx.cwd), 0o600);
  }
});

test('token-cost refusals and merge: a file changed between the plan and the rename gives the changed row, no write and no temp file', () => {
  const dir = scratch();
  writeSettings(dir, BASE());
  const plan = planTokenCost({ physicalRoot: dir });
  const changed = `${JSON.stringify({ ...BASE(), other: 1 }, null, 2)}\n`;
  fs.writeFileSync(settingsPath(dir), changed);
  applyTokenCost(plan);
  assert.equal(plan.aborted, true);
  assert.deepEqual(renderTokenCostRows(plan), ['  [token-cost] not written: .claude/settings.json changed during the run']);
  assert.equal(fs.readFileSync(settingsPath(dir), 'utf-8'), changed);
  assert.deepEqual(fs.readdirSync(path.join(dir, '.claude')), ['settings.json'], 'a temp file was left');
});

test('token-cost refusals and merge: env that is not an object stays unchanged, prints the not-wired row and still adds the window', async () => {
  for (const badEnv of ['x', [1], null]) {
    const dir = scratch();
    writeSettings(dir, { ...BASE(), env: badEnv });
    const res = await reconcile(dir);
    assert.ok(rowsOf(res.text).includes('  [token-cost] not wired env.CLAUDE_CODE_SUBAGENT_MODEL: env is not an object'), res.text);
    assert.ok(rowsOf(res.text).includes('  [token-cost] wired autoCompactWindow=250000'), res.text);
    const obj = readSettings(dir);
    assert.deepEqual(obj.env, badEnv);
    assert.equal(obj.autoCompactWindow, 250000);
  }
});

test('token-cost refusals and merge: every other key and env entry parses equal, key order is kept, and mode 0600 is kept', async () => {
  const dir = scratch();
  const original = {
    ...BASE(),
    hooks: { PreToolUse: [{ matcher: 'Bash', hooks: [{ type: 'command', command: 'x' }] }] },
    statusLine: { type: 'command', command: 'mine', padding: 1 },
    unknownKey: { a: [1, 2, { b: null }] },
    env: { ONE: '1', TWO: '2' },
  };
  writeSettings(dir, original);
  fs.chmodSync(settingsPath(dir), 0o600);
  const res = await reconcile(dir);
  assert.notEqual(res.exitCode, 1, res.text);
  const after = readSettings(dir);
  for (const k of Object.keys(original)) {
    if (k === 'env' || k === 'permissions') continue; // the floor reconcile adds deny rows to permissions
    assert.deepEqual(after[k], original[k], `top-level key ${k} changed`);
  }
  assert.deepEqual({ ONE: after.env.ONE, TWO: after.env.TWO }, { ONE: '1', TWO: '2' });
  assert.equal(after.env.CLAUDE_CODE_SUBAGENT_MODEL, 'sonnet');
  assert.deepEqual(Object.keys(after).slice(0, Object.keys(original).length), Object.keys(original), 'key order changed');
  assert.deepEqual(Object.keys(after.env), ['ONE', 'TWO', 'CLAUDE_CODE_SUBAGENT_MODEL']);
  assert.equal(fs.statSync(settingsPath(dir)).mode & 0o777, 0o600);
});

// ================================================================================================
// Review fixes (PR #418): a plain --existing run never resolves or reads the settings file
// ================================================================================================

const SKIP_ROW = '  [token-cost] not written: .claude/settings.json is merged only with --reconcile-floor or by the updater';

for (const dry of [true, false]) {
  test(`token-cost refusals and merge: plain --existing with a symlinked settings file is unchanged (${dry ? 'dry run' : 'real run'})`, async () => {
    const dir = scratch();
    fs.mkdirSync(path.join(dir, '.claude'));
    const real = path.join(dir, 'real.json');
    fs.writeFileSync(real, `${JSON.stringify(BASE())}\n`);
    fs.symlinkSync(real, settingsPath(dir));
    const before = fs.readFileSync(real);
    const res = await installer(dir, ['--existing', '--yes', ...(dry ? ['--dry-run'] : [])]);
    assert.ok(!/refused/.test(res.text), `a refusal appeared:\n${res.text}`);
    assert.notEqual(res.exitCode, 1, res.text);
    assert.deepEqual(rowsOf(res.text), [SKIP_ROW]);
    assert.ok(fs.lstatSync(settingsPath(dir)).isSymbolicLink(), 'the link was replaced');
    assert.deepEqual(fs.readFileSync(real), before);
  });
}

test('token-cost refusals and merge: plain --existing with a non-regular settings file prints only the not-written row', async () => {
  const dir = scratch();
  fs.mkdirSync(path.join(dir, '.claude', 'settings.json'), { recursive: true });
  const plan = planTokenCost({ physicalRoot: dir, mode: 'skip' });
  assert.deepEqual(renderTokenCostRows(plan), [SKIP_ROW]);
});

test('token-cost refusals and merge: skip mode neither resolves nor reads the target', () => {
  const dir = scratch(); // no .claude at all: a read would throw or find nothing
  const plan = planTokenCost({ physicalRoot: dir, mode: 'skip' });
  assert.equal(plan.skipped, true);
  assert.equal(plan.path, null);
  assert.equal(plan.bytes, null);
});

test('token-cost refusals and merge: a stale temp file prints a fixed not-written row, not a stack, and writes nothing', () => {
  const dir = scratch();
  writeSettings(dir, BASE());
  const before = fs.readFileSync(settingsPath(dir));
  const stale = path.join(dir, '.claude', `.settings.json.${process.pid}.tmp`);
  fs.writeFileSync(stale, 'stale');
  const plan = planTokenCost({ physicalRoot: dir });
  applyTokenCost(plan);
  assert.equal(plan.blocked, true);
  assert.equal(plan.applied, false);
  assert.deepEqual(renderTokenCostRows(plan), ['  [token-cost] not written: a temporary file from an earlier run is in the way']);
  assert.deepEqual(fs.readFileSync(settingsPath(dir)), before);
  assert.equal(fs.readFileSync(stale, 'utf-8'), 'stale', 'the stale file is not removed');
});
